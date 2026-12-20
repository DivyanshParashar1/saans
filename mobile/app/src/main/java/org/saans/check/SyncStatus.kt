package org.saans.check

import android.net.ConnectivityManager
import android.net.Network
import android.net.NetworkCapabilities
import android.os.Handler
import android.os.Looper
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.produceState
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

private fun NetworkCapabilities?.hasInternet() = this != null &&
    hasCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET) &&
    hasCapability(NetworkCapabilities.NET_CAPABILITY_VALIDATED)

// Connectivity is only a transport hint. Only a successful API response clears a pending answer.
@Composable
private fun Session.internetAvailable(): Boolean? {
    val manager = activity.getSystemService(ConnectivityManager::class.java) ?: return null
    val online by produceState<Boolean?>(null, manager) {
        var current: Network? = null
        var validated = false
        var blocked = false
        val callback = object : ConnectivityManager.NetworkCallback() {
            override fun onAvailable(network: Network) {
                if (current != network) {
                    current = network
                    blocked = false
                    validated = false
                    value = null
                }
            }

            override fun onCapabilitiesChanged(network: Network, capabilities: NetworkCapabilities) {
                if (current != network) return
                validated = capabilities.hasInternet()
                value = validated && !blocked
            }

            override fun onBlockedStatusChanged(network: Network, blockedStatus: Boolean) {
                if (current != network) return
                blocked = blockedStatus
                value = validated && !blocked
            }

            override fun onLost(network: Network) {
                if (current == network) {
                    current = null
                    value = false
                }
            }
        }
        try {
            // Use the main queue so the initial sample precedes any live events.
            manager.registerDefaultNetworkCallback(callback, Handler(Looper.getMainLooper()))
        } catch (_: RuntimeException) {
            return@produceState // permission or callback unavailable, leave status unknown
        }
        try {
            current = manager.activeNetwork
            validated = manager.getNetworkCapabilities(current).hasInternet()
            value = validated
        } catch (_: RuntimeException) {
            value = null
        }
        awaitDispose { manager.unregisterNetworkCallback(callback) }
    }
    return online
}

@Composable
fun Session.SyncStatus() {
    if (page == Page.MOTHER) return
    val online = internetAvailable()
    val active = page == Page.TALK || page == Page.EXAM || page == Page.REVIEW || page == Page.RESULT
    val failed = snapshotState == SnapshotState.FAILED
    if (!active && online != false && !failed && !stale) return

    val network = when (online) {
        true -> t("ऑनलाइन", "Online")
        false -> t("ऑफ़लाइन", "Offline")
        null -> t("नेटवर्क अज्ञात", "Network unknown")
    }
    val count = changes.size
    val detail = when {
        failed -> t("फ़ोन पर सेव नहीं हुआ", "Phone save failed")
        stale -> t("रिकॉर्ड फिर लोड करें", "Reload record")
        syncing -> t("सिंक जारी है", "Syncing…")
        snapshotState == SnapshotState.WRITING -> t("सेव हो रहा है", "Saving…")
        page == Page.RESULT && hasUnsentData -> t("फ़ोन के जवाब जाँचें", "Review local answers")
        page == Page.TALK && text.isNotBlank() -> t("जवाब भेजना बाकी", "Reply pending")
        count > 0 && snapshotState == SnapshotState.SAVED ->
            t("फ़ोन पर $count जवाब · सिंक बाकी", "$count on phone · sync pending")
        page == Page.RESULT && visit.has("assessment") -> t("सर्वर का नतीजा", "Server result")
        else -> ""
    }
    val warn = online == false || failed || stale || (page == Page.RESULT && hasUnsentData)
    Text(
        if (detail.isEmpty()) network else "$network · $detail",
        modifier = full.background(if (warn) Color(0xFFFFE7DC) else Mint, round)
            .padding(horizontal = 12.dp, vertical = 4.dp),
        color = if (warn) Rust else Ink,
        fontWeight = FontWeight.Medium,
        fontSize = 15.sp,
        lineHeight = 21.sp,
    )
}
