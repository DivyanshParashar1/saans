package org.saans.check

import okhttp3.*
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.*
import java.util.concurrent.TimeUnit

typealias Obj = JSONObject
fun Obj.str(key: String) = if (isNull(key)) "" else optString(key)
fun Obj.obj(key: String) = optJSONObject(key) ?: Obj()
fun Obj.rows(key: String): List<Obj> {
    val list = optJSONArray(key) ?: return emptyList()
    return List(list.length()) { list.getJSONObject(it) }
}
fun Obj.lines(key: String): List<String> {
    val list = optJSONArray(key) ?: return emptyList()
    return List(list.length()) { list.getString(it) }
}
fun json(vararg fields: Pair<String, Any>) = Obj(mapOf(*fields))
class ApiError(val status: Int, val code: String, message: String, val missing: List<String>, val needsConsent: Boolean = false) : Exception(message)

// Mirrors frontend/src/api/client.ts and cognito.ts. The ID token lives only in memory.
class Api {
    private val root = "https://eeraxchsvf.execute-api.ap-southeast-2.amazonaws.com"
    private val clientId = "5rf0f24jn6u7mtbfscjbj8aqvc"
    private val http = OkHttpClient.Builder().callTimeout(55, TimeUnit.SECONDS)
        .readTimeout(50, TimeUnit.SECONDS).followRedirects(false).retryOnConnectionFailure(false).build()
    private var token = ""

    private fun request(method: String, path: String, body: Obj? = null, target: String? = null): Obj {
        val builder = Request.Builder()
        val type = if (target != null) {
            builder.url("https://cognito-idp.ap-southeast-2.amazonaws.com/")
                .header("X-Amz-Target", "AWSCognitoIdentityProviderService.$target")
            "application/x-amz-json-1.1"
        } else {
            check(token.isNotEmpty())
            builder.url(root + path).header("Authorization", "Bearer $token")
            "application/json"
        }
        val data = body?.toString()?.toByteArray()?.toRequestBody(type.toMediaType())
        http.newCall(builder.method(method, data).build()).execute().use { res ->
            val raw = res.body?.string().orEmpty()
            if (!res.isSuccessful) {
                val e = runCatching { Obj(raw) }.getOrDefault(Obj())
                val error = e.optJSONObject("error") ?: e
                throw ApiError(res.code, error.str("code").ifEmpty { e.str("__type") },
                    error.str("message").ifEmpty { "HTTP ${res.code}" }, error.lines("missing"),error.optBoolean("consentRequired"))
            }
            return if (raw.trimStart().startsWith("[")) Obj().put("items", JSONArray(raw)) else Obj(raw)
        }
    }

    fun login(phone: String, pin: String): Obj {
        val user = "+91" + phone.takeLast(10)
        val start = request("POST", "", json("ClientId" to clientId, "AuthFlow" to "CUSTOM_AUTH",
            "AuthParameters" to json("USERNAME" to user)), "InitiateAuth")
        val result = request("POST", "", json("ClientId" to clientId, "ChallengeName" to "CUSTOM_CHALLENGE",
            "Session" to start.getString("Session"), "ChallengeResponses" to json("USERNAME" to user,
                "ANSWER" to pin)), "RespondToAuthChallenge")
        token = result.obj("AuthenticationResult").str("IdToken")
        if (token.isBlank()) throw ApiError(400,"WRONG_PIN","Wrong PIN", emptyList())
        return request("GET", "/me").getJSONObject("worker")
    }

    fun children(phone: String) = request("GET", "/children?phone=$phone").rows("items")
    fun caregiver(body: Obj) = request("POST", "/caregivers", body)
    fun child(body: Obj) = request("POST", "/children", body)
    fun consent(body: Obj) = request("POST", "/consents", body)
    fun history(child: String) = request("GET", "/children/$child/visits?limit=5").rows("items")
    fun start(requestBody: Obj) = request("POST", "/visits", requestBody)
    fun decide(id: String, event: String, confirmed: Boolean, version: Int) =
        request("POST", "/visits/$id/suggestions/$event",
            json("expectedVersion" to version,"decision" to if (confirmed) "CONFIRMED" else "DISMISSED"))
    fun close(id: String, version: Int) = request("POST", "/visits/$id/status", json("expectedVersion" to version,"status" to "CLOSED"))
    fun due() = request("GET", "/follow-ups").rows("items")
    fun outcome(id: String, code: String, version: Int) = request("POST", "/visits/$id/follow-up", json("expectedVersion" to version,"outcome" to code))
    fun visit(id: String) = request("GET", "/visits/$id")
    fun talk(id: String, turn: Obj) = request("POST", "/visits/$id/talk", turn)
    fun cloudTalk(id: String, turn: Obj) = request("POST", "/visits/$id/talk/voice", turn)
    fun polly(text: String, hi: Boolean) = request("POST", "/voice/polly",
        json("text" to text, "language" to if (hi) "hi" else "en")).getString("audioBase64")
    fun record(id: String, field: String, value: Any, source: String, version: Int) =
        request("PATCH", "/visits/$id/findings", json("expectedVersion" to version,"field" to field, "value" to value, "source" to source))
    fun assess(id: String, version: Int) = request("POST", "/visits/$id/assess", json("expectedVersion" to version))
    fun slip(id: String, version: Int) = request("POST", "/visits/$id/slip", json("expectedVersion" to version))
    fun district(days: Int) = request("GET", "/analytics/district?days=$days")
    fun board(date: String) = request("GET", "/board?date=$date").rows("items").map { it.boardSummary() }
    fun received(id: String, version: Int) = request("POST", "/visits/$id/received", json("expectedVersion" to version))
    fun review(id: String, entry: Obj, version: Int) = request("POST", "/visits/$id/mo-review", entry.put("expectedVersion",version))
}
