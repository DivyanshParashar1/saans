package org.saans.check

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.selection.selectableGroup
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import java.time.LocalDate
import java.time.format.DateTimeFormatter
import java.util.Locale

private fun Session.dateLabel(iso: String): String = runCatching {
    val locale = Locale.forLanguageTag(t("hi-IN", "en-IN"))
    LocalDate.parse(iso).format(DateTimeFormatter.ofPattern("d MMM", locale))
}.getOrDefault(iso)

@Composable private fun SectionHeading(label: String) {
    Text(label, Modifier.semantics { heading() }, color=Ink, fontWeight=FontWeight.Bold,
        fontSize=21.sp, lineHeight=29.sp)
}

@Composable private fun Stat(label: String, value: String, color: Color = Ink) {
    Row(full.semantics(mergeDescendants=true) {}, horizontalArrangement=Arrangement.spacedBy(10.dp)) {
        Text(label, Modifier.weight(1f), color=Ink, fontSize=17.sp, lineHeight=24.sp)
        Text(value, fontWeight=FontWeight.Bold, color=color, fontSize=18.sp, lineHeight=24.sp)
    }
}

@Composable private fun Session.ReferralShare(label: String, referred: Int, visits: Int) {
    when {
        visits == 0 -> Stat(label,t("कोई जाँच नहीं","No visits"))
        referred !in 0..visits -> Stat(label,t("उपलब्ध नहीं","Unavailable"))
        else -> {
            val locale = Locale.forLanguageTag(t("hi-IN","en-IN"))
            Stat("$label · $referred / $visits",String.format(locale,"%.1f%%",100.0 * referred / visits))
        }
    }
}

@Composable private fun CountBar(count: Int, total: Int, color: Color) {
    Box(full.height(7.dp).background(Paper,round)) {
        if (count > 0 && total > 0) {
            Box(Modifier.fillMaxHeight().fillMaxWidth((count.toFloat()/total).coerceIn(0f,1f))
                .background(color,round))
        }
    }
}

@Composable fun Session.District() {
    val report = district
    Row(full, horizontalArrangement=Arrangement.SpaceBetween) {
        TextButton(enabled=!busy, onClick={ go(Page.BOARD) }) { Copy(t("‹ रेफ़रल","‹ Referrals")) }
        TextButton(enabled=!busy, onClick={ loadDistrict(districtDays) }) {
            Copy(if (report==null && !busy) t("फिर कोशिश करें","Retry") else t("ताज़ा करें","Refresh"))
        }
    }
    Heading(t("ज़िले की रिपोर्ट","District report"))
    Row(full.selectableGroup(), horizontalArrangement=Arrangement.spacedBy(10.dp)) {
        listOf(7,30).forEach { period ->
            val selected = districtDays==period
            Box(Modifier.weight(1f).heightIn(min=52.dp).background(if (selected) Teal else Mint, round)
                .selectable(selected=selected, enabled=!busy, role=Role.RadioButton,
                    onClick={ if (!selected) loadDistrict(period) }).padding(10.dp),
                contentAlignment=Alignment.Center) {
                Copy(t("$period दिन","$period days"), if (selected) Color.White else Ink)
            }
        }
    }
    if (report==null || report.optInt("days")!=districtDays) {
        Copy(if (busy) t("रिपोर्ट आ रही है…","Loading report…")
            else t("रिपोर्ट उपलब्ध नहीं है।","Report unavailable."))
        return
    }

    val visits = report.optInt("visits")
    val referrals = report.optInt("referrals",-1)
    val unresolved = report.optInt("unresolved",-1)
    val referralLabel = if (unresolved < 0) t("दर्ज रेफ़रल","Recorded referrals")
        else t("रेफ़रल की ज़रूरत","Referrals indicated")
    val previous = report.optInt("previousVisits",-1)
    val facilities = report.optInt("facilityCount")
    val reporting = report.optInt("reportingFacilities")
    Panel(Mint) {
        SectionHeading(listOf(report.str("district"),report.str("state")).filter { it.isNotBlank() }.joinToString(", "))
        Copy(dateLabel(report.str("startDate"))+" – "+dateLabel(report.str("endDate"))+" · IST")
        Copy(t("आज समेत पिछले $districtDays दिन। आज की गिनती जारी है।",
            "Last $districtDays days including today. Today is still in progress."),Teal)
        Stat(t("पूरी हुई जाँचें","Assessed visits"),visits.toString())
        Stat(t("अलग-अलग बच्चे","Distinct children"),report.optInt("children").toString())
        Stat(t("जाँच दर्ज करने वाले केंद्र","Sites with visits"),"$reporting / $facilities")
        if (previous >= 0) {
            HorizontalDivider()
            val change = visits - previous
            val delta = if (change>0) "+$change" else change.toString()
            Stat(t("इससे पहले के $districtDays दिन की जाँचें","Visits in prior $districtDays days"),previous.toString())
            Stat(t("जाँचों में अंतर","Change in visits"),delta,Teal)
        }
        HorizontalDivider()
        SectionHeading(if (unresolved < 0) t("कितनी जाँचों में रेफ़रल दर्ज हुआ","Share of visits with recorded referrals")
            else t("कितनी जाँचों में रेफ़रल की ज़रूरत थी","Share of visits needing referral"))
        ReferralShare(t("चुने हुए दिन","Selected period"),referrals,visits)
        ReferralShare(t("इससे पहले के $districtDays दिन","Prior $districtDays days"),
            report.optInt("previousReferrals",-1),previous)
    }
    if (visits==0) {
        Copy(t("इस अवधि में कोई पूरी जाँच दर्ज नहीं हुई।",
            "No assessed visits recorded in this period."))
        return
    }

    val pending = report.optInt("pending")
    val overdue = report.optInt("overdue")
    val due = report.optInt("followUpsDue")
    Panel {
        SectionHeading(t("रेफ़रल और फ़ॉलो-अप","Referrals and follow-up"))
        Stat(t("केंद्र तय नहीं हुआ · भेजा नहीं गया","Destination unresolved · not sent"),
            if (unresolved < 0) t("उपलब्ध नहीं","Unavailable") else unresolved.toString(),
            if (unresolved > 0) Rust else Ink)
        if (referrals>0) {
            Stat(t("पहुँच दर्ज हुई","Arrival recorded"),report.optInt("arrived").toString())
            Stat(t("पहुँच दर्ज नहीं हुई","Arrival unconfirmed"),pending.toString(),if (pending>0) Rust else Ink)
            Stat(t("डॉक्टर की समीक्षा हुई","Doctor reviewed"),report.optInt("reviewed").toString())
        }
        HorizontalDivider()
        Stat(t("आज तक के फ़ॉलो-अप","Follow-ups due by today"),due.toString())
        Stat(t("पूरे हुए","Completed"),report.optInt("followUpsDone").toString())
        Stat(t("तारीख निकल गई","Overdue"),overdue.toString(),if (overdue>0) Rust else Ink)
        Copy(t("केवल चुनी अवधि की जाँचों की मौजूदा स्थिति।",
            "Current status of visits in the selected period."), Teal)
    }

    val trend = report.rows("trend")
    if (trend.isNotEmpty()) DailyChart(trend,referralLabel)
    Panel {
        SectionHeading(t("जाँच के नतीजे","Protocol results"))
        val counts = report.obj("classes")
        classes.forEach { (code, labels) ->
            val n = counts.optInt(code)
            if (n>0) {
                Stat(t(labels.first,labels.second), n.toString())
                CountBar(n,visits,if (code.startsWith("REFER_")) Rust else Teal)
            }
        }
    }
    VillageDistribution(report)
}

@Composable private fun Session.DailyChart(rows: List<Obj>, referralLabel: String) {
    var expanded by remember(rows) { mutableStateOf(false) }
    val max = rows.maxOf { it.optInt("visits") }.coerceAtLeast(1)
    Panel {
        SectionHeading(t("हर दिन की जाँचें","Daily visits"))
        Row(full, horizontalArrangement=Arrangement.SpaceBetween) {
            Copy(t("कुल जाँचें","All visits"),Teal)
            Copy(referralLabel,Rust)
        }
        // The rust segment is a subset of the total. Both use the same baseline and scale.
        Canvas(full.height(94.dp)) {
            val step = size.width / rows.size
            rows.forEachIndexed { index, row ->
                fun column(field: String, shade: Color) {
                    val h = size.height * row.optInt(field) / max
                    drawRect(shade,Offset(step*(index+0.14f),size.height-h),Size(step*0.72f,h))
                }
                column("visits",Teal)
                column("referrals",Rust)
            }
            drawLine(Ink,Offset(0f,size.height),Offset(size.width,size.height),1.dp.toPx())
        }
        Row(full, horizontalArrangement=Arrangement.SpaceBetween) {
            Copy(dateLabel(rows.first().str("date")))
            Copy(dateLabel(rows.last().str("date")))
        }
        Stat(t("एक दिन में सबसे अधिक जाँचें","Peak daily visits"),max.toString())
        TextButton(onClick={expanded=!expanded}) {
            Copy(if (expanded) t("आँकड़े छिपाएँ","Hide daily counts") else t("दिनवार आँकड़े देखें","Show daily counts"),Teal)
        }
        if (expanded) {
            Copy(t("तारीख · जाँचें / ","Date · visits / ")+referralLabel)
            rows.forEach { day ->
                Stat(dateLabel(day.str("date")),day.str("visits")+" / "+day.str("referrals"))
            }
        }
    }
}

@Composable private fun Session.VillageDistribution(report: Obj) {
    val villages = report.rows("villages")
    val total = report.optInt("visits")
    var all by remember(report) { mutableStateOf(false) }
    Panel {
        SectionHeading(t("गाँव के अनुसार जाँचें","Visits by village"))
        Copy(t("ये दर्ज जाँचें हैं। इनसे संक्रमण का फैलाव तय नहीं किया जा सकता।",
            "Recorded visits alone cannot establish disease spread."))
        Copy(t("कम से कम 5 अलग बच्चों वाले गाँवों में से बच्चों की संख्या के अनुसार पहले 10 गाँव दिखते हैं।",
            "Up to 10 villages ranked by distinct children. Groups with fewer than 5 children are hidden."),Teal)
        if (villages.isNotEmpty()) {
            Copy(t("गाँव · जाँचें / बच्चे","Village · visits / children"))
            (if (all) villages else villages.take(5)).forEach { village ->
                Stat(village.str("name"),village.str("visits")+" / "+village.str("children"))
                CountBar(village.optInt("visits"),total,Teal)
            }
            if (villages.size>5) TextButton(onClick={all=!all}) {
                Copy(if (all) t("कम दिखाएँ","Show fewer") else t("और गाँव देखें","Show more villages"),Teal)
            }
        }
        val other = report.optInt("unmappedVisits")
        if (other>0) Stat(t("गाँव अलग से नहीं दिखाया गया","Visits without a listed village"),other.toString())
    }
}
