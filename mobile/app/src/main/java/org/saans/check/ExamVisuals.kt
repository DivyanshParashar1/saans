package org.saans.check

import androidx.compose.foundation.Image
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

// Open a larger, scrollable view only on request. The counting screen hides this control
// so a guide dialog can never obscure a running timer or invalidate the count.
@Composable
internal fun Session.ExamPictures(field: String) {
    val steps = examGuides[field] ?: return
    var open by remember(field) { mutableStateOf(false) }
    val first = steps.first()
    val caption = t(first.hi, first.en)
    val label = if (steps.size > 1) t("चित्र देखें · ${steps.size} चरण", "View guide · ${steps.size} steps")
        else t("चित्र बड़ा करें", "Enlarge picture")
    Surface(shape = round, color = Color.White, modifier = full) {
        Row(
            Modifier.clickable(enabled = !busy, role = Role.Button, onClickLabel = label) { open = true }
                .padding(12.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(12.dp)
        ) {
            Image(painterResource(first.image), null, Modifier.width(98.dp).aspectRatio(300f / 144f))
            Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                Text(caption, color = Ink, fontSize = 16.sp, lineHeight = 23.sp)
                Text(label + "  ›", color = Teal, fontSize = 15.sp, lineHeight = 22.sp,
                    fontWeight = FontWeight.Bold)
            }
        }
    }
    if (open) AlertDialog(
        onDismissRequest = { open = false },
        title = { Text(this.label(field), color = Ink, fontWeight = FontWeight.Bold) },
        text = {
            Column(full.verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(12.dp)) {
                steps.forEachIndexed { i, item ->
                    Image(painterResource(item.image), null, full.aspectRatio(300f / 144f))
                    val prefix = if (steps.size > 1) "${i + 1}. " else ""
                    Copy(prefix + t(item.hi, item.en))
                }
            }
        },
        confirmButton = {
            TextButton(onClick = { open = false }) { Copy(t("जाँच पर लौटें", "Back to exam"), Teal) }
        }
    )
}
