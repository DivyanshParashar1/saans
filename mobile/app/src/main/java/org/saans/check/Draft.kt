package org.saans.check

import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

// One unfinished visit per worker. No PIN, JWT or audio is persisted.
class Draft(context: Context, private val worker: String) {
    private val prefs = context.getSharedPreferences("exam", Context.MODE_PRIVATE)
    private fun key(): SecretKey {
        val alias = "saans.drafts"
        val store = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        return store.getKey(alias, null) as? SecretKey ?: KeyGenerator
            .getInstance("AES", "AndroidKeyStore").apply {
                init(KeyGenParameterSpec.Builder(alias, KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
                    .setBlockModes("GCM").setEncryptionPaddings("NoPadding").build())
            }.generateKey()
    }
    fun save(data: Obj) {
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.ENCRYPT_MODE, key())
        cipher.updateAAD(worker.toByteArray())
        val bytes = cipher.iv + cipher.doFinal(data.toString().toByteArray())
        // The caller may send a network request or leave this screen immediately.
        // Return success only after the encrypted snapshot has reached disk.
        check(prefs.edit().putString(worker, Base64.encodeToString(bytes, Base64.NO_WRAP)).commit())
    }
    fun read(): Obj? {
        val bytes = Base64.decode(prefs.getString(worker, null) ?: return null, Base64.NO_WRAP)
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.DECRYPT_MODE, key(), GCMParameterSpec(128, bytes, 0, 12))
        cipher.updateAAD(worker.toByteArray())
        return Obj(String(cipher.doFinal(bytes, 12, bytes.size - 12), Charsets.UTF_8))
    }
    fun clear() = check(prefs.edit().remove(worker).commit())
}
