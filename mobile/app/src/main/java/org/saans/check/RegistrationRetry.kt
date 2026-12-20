package org.saans.check

import android.util.Base64
import java.security.MessageDigest
import java.util.UUID

// Separate encrypted slot so a failed registration never overwrites an exam draft.
// Keep replay IDs through the whole sequence, including reauthentication and process death.
// No form contents are cached. The same submitted answers find the pending ID again.
internal class RegistrationRetry(
    private val storage: Draft,
    private val touched: MutableSet<String>,
) {
    private val pending by lazy { storage.read() ?: Obj() }

    // Called on Dispatchers.IO. Android builds these request objects in a fixed field order.
    fun post(step: String, body: Obj, submit: (Obj) -> Obj): Obj {
        val digest = MessageDigest.getInstance("SHA-256").digest(body.toString().toByteArray())
        val slot = step + "/" + Base64.encodeToString(digest, Base64.NO_WRAP)
        touched.add(slot)
        val key = pending.str(slot).ifBlank {
            val fresh = UUID.randomUUID().toString()
            storage.save(pending.put(slot, fresh)) // fail before POST if the key is not durable
            fresh
        }
        return submit(Obj(body.toString()).put("requestId", key))
    }

    fun complete() {
        for (key in touched) pending.remove(key)
        if (pending.length() == 0) storage.clear() else storage.save(pending)
        touched.clear()
    }
}
