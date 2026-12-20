package org.saans.check

import androidx.compose.material3.TextButton
import androidx.compose.runtime.*

private val outcomes = mapOf(
    "BETTER" to ("पहले से बेहतर" to "Better"),
    "SAME" to ("कोई बदलाव नहीं" to "Unchanged"),
    "WORSE" to ("पहले से बदतर" to "Worse"),
    "ADMITTED" to ("अस्पताल में भर्ती" to "Admitted"),
    "DIED" to ("मृत्यु" to "Died"),
    "LOST_TO_FOLLOW_UP" to ("संपर्क नहीं हो पाया" to "Lost to follow-up")
)

@Composable fun Session.FollowUps() {
    Heading(t("बाकी फ़ॉलो-अप","Due follow-ups"))
    Copy(t("आज तक के बाकी मामले","Open cases through today")+" · "+due.size)
    TextButton(enabled=!busy,onClick={go(Page.FIND)}) { Copy(t("बच्चे की खोज पर वापस","Back to search")) }
    if (due.isEmpty()) Panel(Mint) { Copy(t("आज तक के सभी फ़ॉलो-अप पूरे हैं।","No follow-ups due.")) }
    due.sortedBy { it.obj("followUp").str("dueDate") }.forEach { row ->
        // Keep a choice with its visit, including when the previous card has just disappeared.
        key(row.str("visitId")) {
            var code by remember { mutableStateOf("") }
            var confirming by remember { mutableStateOf(false) }
            val date = row.obj("followUp").str("dueDate")
            val selected = outcomes[code]
            Panel {
                Heading(patient(row))
                Copy(caseRef(row))
                Copy(t("जाँच की तारीख","Visit date")+" · "+row.str("visitDate"))
                Copy(risk(row))
                Copy(t("फ़ॉलो-अप की तारीख","Due date")+" · "+date,
                    if (date.isNotBlank() && date < indiaToday().toString()) Rust else Teal)
                Choice(t("स्थिति चुनें","Select outcome"),outcomes,code) { code=it }
                if (selected != null) {
                    Action(t("स्थिति दर्ज करें","Record outcome")) { confirming=true }
                }
            }
            if (confirming && selected != null) ConfirmRecord(
                t("फ़ॉलो-अप पूरा करें?","Complete follow-up?"),row,
                t(selected.first,selected.second), { confirming=false }
            ) {
                confirming=false
                follow(row,code)
            }
        }
    }
    Action(t("ताज़ा करें","Refresh"),secondary=true) { followUps() }
}
