package org.saans.check

import android.app.Activity
import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Rect
import android.os.Bundle
import android.os.CancellationSignal
import android.os.ParcelFileDescriptor
import android.print.PageRange
import android.print.PrintAttributes
import android.print.PrintDocumentAdapter
import android.print.PrintDocumentInfo
import android.print.PrintManager
import android.print.pdf.PrintedPdfDocument
import android.text.StaticLayout
import android.text.TextPaint
import androidx.compose.foundation.Image
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.heightIn
import androidx.compose.material3.Text
import androidx.compose.runtime.*
import androidx.compose.ui.graphics.FilterQuality
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.google.zxing.BarcodeFormat
import com.google.zxing.qrcode.QRCodeWriter
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter

internal fun Session.routingWarning() = t(
    "रेफ़रल नहीं भेजा गया। अस्पताल की पुष्टि करें और सीधे रेफ़रल की व्यवस्था करें।",
    "Referral not sent. Confirm the receiving facility and arrange referral directly."
)

// A restored draft or an older server may contain template text even with a successful status.
internal fun Obj.hasVerifiedSlip() =
    str("slipStatus") == "ok" && opt("fallbackUsed") == false &&
        str("writerModelId").isNotBlank() && obj("guardrail").str("action") == "NONE" &&
        str("nurseExplanation").isNotBlank() && str("moNote").isNotBlank() &&
        familyText(true, ::lines) != null

private fun Obj.verifiedFamilyText(hi: Boolean): FamilyText? =
    if (hasVerifiedSlip()) familyText(hi, ::lines) else null

@Composable
private fun Session.UnavailableSlip() {
    Copy(t("हिन्दी में सत्यापित निर्देश उपलब्ध नहीं हैं।", "Verified English instructions are unavailable."), Rust)
    if (visit.str("status") == "ASSESSED") {
        Action(t("पर्ची फिर से बनाएँ", "Regenerate slip")) { retrySlip() }
    }
    Action(t("नतीजे पर लौटें", "Back to result"), secondary = true) { go(Page.RESULT) }
}

@Composable
fun Session.Mother() {
    val assessment = visit.obj("assessment")
    val risk = visit.obj("rules").str("riskClass")
    val unresolved = visit.str("referralRouting") == "UNRESOLVED" ||
        (risk.startsWith("REFER_") && visit.obj("referral").length() == 0)
    val warning = if (unresolved) t(
        "रेफ़रल नहीं भेजा गया। अस्पताल जाने की व्यवस्था के लिए अभी नर्स से बात करें।",
        "Referral not sent. Please speak to the nurse now to arrange the referral."
    ) else ""
    if (warning.isNotBlank()) Copy(warning, Rust)
    val (family, care) = assessment.verifiedFamilyText(hi) ?: return UnavailableSlip()
    val words = (listOf(warning) + family + care).joinToString(" ").trim()
    var played by remember(id, hi, words) { mutableStateOf(false) }
    Action(when {
        voice.speaking -> t("आवाज़ रोकें", "Stop")
        played -> t("फिर से सुनें", "Hear again")
        else -> t("हिन्दी में सुनिए", "Listen in English")
    }, enabled = words.isNotBlank(), mod = full.heightIn(min = 76.dp)) {
        if (voice.speaking) voice.silence() else {
            played = true
            voice.speak(words, hi)
        }
    }
    if (played && voice.failed) Copy(t("हिन्दी की आवाज़ उपलब्ध नहीं है। कृपया नीचे की बातें पढ़कर सुनाएँ।",
        "English audio is unavailable. Please read the instructions aloud."), Rust)
    family.forEach { Text(it, color = Ink, fontSize = 32.sp, lineHeight = 46.sp, fontWeight = FontWeight.Bold) }
    Panel(Mint) {
        Heading(t("देखभाल कैसे करें", "How to care for your child"))
        care.forEachIndexed { i, line ->
            Text("${i + 1}.  $line", color = Ink, fontSize = 25.sp, lineHeight = 37.sp)
        }
    }
    val destination = visit.obj("display").str("toFacilityName")
    if (!unresolved && destination.isNotBlank()) Heading(t("कहाँ जाएँ", "Where to go")+" · $destination")
    val followUp = visit.obj("followUp")
    val due = followUp.str("dueDate")
    if (due.isNotBlank() && followUp.str("doneAt").isBlank()) Heading(t("अगली जाँच", "Follow-up")+" · $due")
    FamilyCode(rememberFamilyQr(visit, hi))
    Action(t("नर्स के पास वापस","Return to nurse"), secondary = true) { go(Page.RESULT) }
}

// The signed family link stays on the phone. It is never sent to an external QR service.
private data class FamilyQr(val image: Bitmap? = null, val loading: Boolean = false)

@Composable
private fun rememberFamilyQr(visit: Obj, hi: Boolean): FamilyQr {
    val outputs = visit.obj("outputs")
    val url = familyPageLink(outputs.str("familyPageUrl"), hi)
    val expiry = outputs.str("qrExpiresAt")
    return key(url, expiry) {
        val state by produceState(FamilyQr(loading = true), url, expiry) {
            val end = runCatching { Instant.parse(expiry) }.getOrNull()
            value = if (!url.startsWith("https://") || (end != null && !end.isAfter(Instant.now()))) FamilyQr()
            else withContext(Dispatchers.Default) {
                runCatching {
                    val matrix = QRCodeWriter().encode(url, BarcodeFormat.QR_CODE, 768, 768)
                    val pixels = IntArray(matrix.width * matrix.height) { i ->
                        if (matrix[i % matrix.width, i / matrix.width]) android.graphics.Color.BLACK
                        else android.graphics.Color.WHITE
                    }
                    FamilyQr(Bitmap.createBitmap(pixels, matrix.width, matrix.height, Bitmap.Config.ARGB_8888))
                }.getOrDefault(FamilyQr())
            }
        }
        state
    }
}

@Composable
private fun Session.FamilyCode(qr: FamilyQr) {
    Panel {
        when {
            qr.loading -> Copy(t("क्यूआर कोड बन रहा है…","Preparing QR code…"))
            qr.image != null -> {
                Copy(t("अपने फ़ोन पर निर्देश खोलने के लिए स्कैन करें।", "Scan to open these instructions on your phone."))
                Image(qr.image.asImageBitmap(), t("परिवार के लिए क्यूआर कोड", "Family QR code"), full.aspectRatio(1f),
                    filterQuality = FilterQuality.None)
                Copy(t("लिंक सीमित समय के लिए है। इसे केवल परिवार को दें।",
                    "This link expires. Share only with the family."))
            }
            else -> Copy(t("क्यूआर उपलब्ध नहीं है। लिखे हुए निर्देश इस्तेमाल करें।",
                "QR unavailable. Use the written instructions."))
        }
        Action(t("लिंक फिर से लें","Refresh family link"),secondary=true) { renewLink() }
    }
}

private data class Section(val title: String, val body: String)

private fun Session.slipContent(instructions: FamilyText): List<Section> {
    val display = visit.obj("display")
    val referral = visit.obj("referral")
    val (reasons, note) = handover()
    val readings = visit.obj("findings")
    val from = display.str("fromFacilityName").ifBlank { visit.str("facilityId") }
    val to = display.str("toFacilityName").ifBlank { referral.str("toFacilityId") }
    val timestamp = referral.str("referredAt").ifBlank { visit.str("startedAt") }
    val time = runCatching {
        Instant.parse(timestamp).atZone(ZoneId.of("Asia/Kolkata"))
            .format(DateTimeFormatter.ofPattern("dd MMM yyyy, HH:mm 'IST'"))
    }.getOrDefault(visit.str("visitDate"))
    val measurements = listOf("breathRate" to "Breaths/min", "spo2" to "SpO₂ (%)", "tempC" to "°C",
        "weightKg" to "kg", "coughDays" to "Cough (days)", "chestIndrawing" to "Chest indrawing")
        .joinToString("   ·   ") { (k, unit) -> unit+" "+pretty(readings.obj(k).str("value")) }
    val signs = listOf("dangerSigns" to "danger_signs","redFlags" to "red_flags","infantSigns" to "infant_signs")
        .flatMap { (key, prefix) ->
            val group = readings.obj(key)
            group.keys().asSequence().filter { group.obj(it).optBoolean("value") }
                .map { label("$prefix.$it") }.toList()
        }
    return buildList {
        add(Section(risk(visit),listOf(
            listOf(name(child),visit.str("ageMonths")+t(" महीने"," months"),child.str("sex"),time)
                .filter(String::isNotBlank).joinToString(" · "),
            listOf(from,name(display,"workerName")).filter(String::isNotBlank).joinToString(" · "),
            if (visit.str("referralRouting") == "UNRESOLVED") routingWarning()
            else if (to.isBlank()) "" else t("रेफ़रल","Referred to")+" → "+to,
            t("जाँच","Visit")+" "+id
        ).filter(String::isNotBlank).joinToString("\n")))
        add(Section(t("जाँच के आँकड़े","Findings"),measurements +
            if (signs.isEmpty()) "" else "\n"+t("दर्ज संकेत","Signs present")+" · "+signs.joinToString(", ")))
        add(Section(t("लागू नियम","Protocol reasons"),reasons.joinToString("\n")))
        add(Section(t("डॉक्टर के लिए","Medical officer note"),note))
        add(Section(t("परिवार के लिए", "For the family"), (instructions.family + instructions.care).joinToString("\n")))
        add(Section(t("अगली जाँच","Follow-up"),visit.obj("followUp").str("dueDate")))
        add(Section(t("स्वास्थ्यकर्मी के हस्ताक्षर","Health worker signature"),"________________________"))
    }.filter { it.body.isNotBlank() }
}

@Composable
fun Session.Slip() {
    val assessment = visit.obj("assessment")
    val instructions = assessment.verifiedFamilyText(hi) ?: return UnavailableSlip()
    val qr = rememberFamilyQr(visit, hi)
    val sections = slipContent(instructions)
    val title = if (visit.obj("referral").length()>0) t("रेफ़रल पर्ची","Referral slip") else t("जाँच पर्ची","Visit slip")
    Heading(title)
    Action(t("प्रिंट करें या PDF सहेजें","Print or save PDF"),enabled = !qr.loading) {
        try {
            val print = requireNotNull(activity.getSystemService(PrintManager::class.java))
            val attrs = PrintAttributes.Builder().setMediaSize(PrintAttributes.MediaSize.ISO_A4)
                .setColorMode(PrintAttributes.COLOR_MODE_MONOCHROME).build()
            val qrLabel = t("परिवार के लिए  ·  स्कैन करके खोलें", "For the family  ·  Scan to open")
            print.print("Saans", SlipPrinter(activity,title,sections,qr.image,qrLabel),attrs)
        } catch (_: Exception) {
            error = t("प्रिंट सेवा उपलब्ध नहीं है।","Printing unavailable on this device.")
        }
    }
    sections.forEach { section -> Panel { Heading(section.title); Copy(section.body) } }
    FamilyCode(qr)
    Action(t("नतीजे पर लौटें","Back to result"),secondary=true) { go(Page.RESULT) }
}

// Layout is measured in PDF points. Preserve Devanagari shaping and page breaks between lines.
private class SlipPrinter(
    private val activity: Activity, private val title: String, private val sections: List<Section>,
    private val qr: Bitmap?, private val qrLabel: String
) : PrintDocumentAdapter() {
    private var attributes: PrintAttributes? = null
    private var pages = listOf<List<(Canvas) -> Unit>>()

    // Android's PdfDocument has close() but does not implement Closeable.
    private inline fun withPdf(attrs: PrintAttributes, block: (PrintedPdfDocument) -> Unit) {
        val doc = PrintedPdfDocument(activity, attrs)
        try { block(doc) } finally { doc.close() }
    }

    override fun onLayout(oldAttributes: PrintAttributes?, newAttributes: PrintAttributes,
                          cancellationSignal: CancellationSignal, callback: LayoutResultCallback, extras: Bundle?) {
        if (cancellationSignal.isCanceled) return callback.onLayoutCancelled()
        try {
            withPdf(newAttributes) { doc ->
                val area = doc.pageContentRect
                pages = paginate(area.width()-36,area.height()-36)
            }
            attributes = newAttributes
            val info = PrintDocumentInfo.Builder("SaansCheck.pdf").setPageCount(pages.size)
                .setContentType(PrintDocumentInfo.CONTENT_TYPE_DOCUMENT).build()
            callback.onLayoutFinished(info,oldAttributes != newAttributes)
        } catch (_: Exception) { callback.onLayoutFailed("Choose A4 paper") }
    }

    private fun paginate(width: Int, height: Int): List<List<(Canvas) -> Unit>> {
        require(width >= 200 && height >= 280)
        val result = mutableListOf<MutableList<(Canvas) -> Unit>>()
        var y = 0
        fun addText(text: String, size: Float, bold: Boolean) {
            val paint = TextPaint(android.graphics.Paint.ANTI_ALIAS_FLAG).apply {
                textSize = size
                isFakeBoldText = bold
            }
            val layout = StaticLayout.Builder.obtain(text,0,text.length,paint,width).setIncludePad(false).build()
            for (i in 0 until layout.lineCount) {
                val top = layout.getLineTop(i)
                val h = layout.getLineBottom(i) - top
                if (y + h > height) {
                    result.add(mutableListOf())
                    y = 0
                }
                val pos = y
                result.last().add { canvas ->
                    canvas.save()
                    canvas.clipRect(0,pos,width,pos+h)
                    canvas.translate(0f,(pos-top).toFloat())
                    layout.draw(canvas)
                    canvas.restore()
                }
                y += h + 2
            }
        }
        fun newPage() {
            result.add(mutableListOf())
            y = 0
            addText("Saans  ·  $title  ·  ${result.size}",14f,true)
            y += 8
        }
        newPage()
        for (section in sections) {
            if (height - y < 48) newPage()
            addText(section.title,12f,true)
            addText(section.body,11f,false)
            y += 7
        }
        if (qr != null) {
            if (height - y < 190) newPage()
            addText(qrLabel,11f,true)
            val box = Rect(0,y,164,y+164)
            result.last().add { it.drawBitmap(qr,null,box,null) }
        }
        return result
    }

    override fun onWrite(ranges: Array<out PageRange>, destination: ParcelFileDescriptor,
                         cancellationSignal: CancellationSignal, callback: WriteResultCallback) {
        try {
            val written = mutableListOf<PageRange>()
            withPdf(requireNotNull(attributes)) { doc ->
                pages.forEachIndexed { index, operations ->
                    if (cancellationSignal.isCanceled) return callback.onWriteCancelled()
                    if (ranges.any { index in it.start..it.end }) {
                        val page = doc.startPage(index)
                        try {
                            page.canvas.translate(18f,18f)
                            operations.forEach { it(page.canvas) }
                        } finally { doc.finishPage(page) }
                        written.add(PageRange(index,index))
                    }
                }
                ParcelFileDescriptor.AutoCloseOutputStream(destination).use { doc.writeTo(it) }
            }
            callback.onWriteFinished(written.toTypedArray())
        } catch (_: Exception) { callback.onWriteFailed("Unable to print this slip") }
    }
}
