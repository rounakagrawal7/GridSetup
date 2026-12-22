package ai.grid.desktop

import java.net.HttpURLConnection
import java.net.URI
import java.net.URLEncoder
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.doubleOrNull
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put

internal data class WfResult<T>(val data: T? = null, val error: String = "")

internal data class WfMeetingSummary(
    val id: String,
    val title: String,
    val createdAt: String,
    val summary: String,
    val participants: List<String>,
    val decisions: Int,
    val actions: Int,
    val openActions: Int,
)

internal data class WfMeetingItem(
    val id: String,
    val text: String,
    val speaker: String,
    val timestamp: String,
    val owner: String,
    val due: String,
    val status: String,
    val lifeCommitmentId: String,
)

internal data class WfMeetingRecord(
    val id: String,
    val title: String,
    val createdAt: String,
    val source: String,
    val participants: List<String>,
    val tags: List<String>,
    val summary: String,
    val keyPoints: List<String>,
    val decisions: List<WfMeetingItem>,
    val actionItems: List<WfMeetingItem>,
    val followUps: List<WfMeetingItem>,
    val risks: List<WfMeetingItem>,
    val quotes: List<WfMeetingItem>,
    val transcript: String,
    val linkedCommitments: List<String>,
)

internal data class WfPilotSessionSummary(
    val id: String,
    val title: String,
    val status: String,
    val dryRun: Boolean,
    val updatedAt: String,
)

internal data class WfPilotList(
    val sessions: List<WfPilotSessionSummary>,
    val driverAvailable: Boolean,
)

internal data class WfPilotApprovalState(
    val status: String,
    val approvalId: String,
    val executeAfter: Double,
    val cancelSeconds: Int,
    val notes: String,
)

internal data class WfPilotExecution(
    val status: String,
    val dryRun: Boolean,
    val undoAvailable: Boolean,
)

internal data class WfPilotAction(
    val id: String,
    val kind: String,
    val description: String,
    val risk: String,
    val requiresCountdown: Boolean,
    val approval: WfPilotApprovalState,
    val execution: WfPilotExecution,
)

internal data class WfPilotApproval(
    val id: String,
    val scope: String,
    val actionIds: List<String>,
    val status: String,
    val approvedBy: String,
    val executeAfter: Double,
    val cancelSeconds: Int,
    val countdownRequired: Boolean,
    val notes: String,
)

internal data class WfPilotSession(
    val id: String,
    val title: String,
    val goal: String,
    val status: String,
    val paused: Boolean,
    val stopped: Boolean,
    val dryRun: Boolean,
    val driver: String,
    val expiresAt: String,
    val haltedReason: String,
    val actions: List<WfPilotAction>,
    val approvals: List<WfPilotApproval>,
)

internal data class WfPilotAudit(
    val time: String,
    val event: String,
    val actor: String,
    val detail: String,
)

internal data class WfDesignVariant(
    val id: String,
    val name: String,
    val description: String,
    val notes: String,
    val html: String,
    val revision: Int,
)

internal data class WfDesignComment(
    val id: String,
    val variantId: String,
    val author: String,
    val text: String,
    val createdAt: String,
)

internal data class WfDesignSession(
    val id: String,
    val title: String,
    val brief: String,
    val context: String,
    val status: String,
    val updatedAt: String,
    val selectedVariant: String,
    val variants: List<WfDesignVariant>,
    val comments: List<WfDesignComment>,
)

internal data class WfDesignDecision(
    val selectedName: String,
    val approvedBy: String,
    val approvedAt: String,
    val notes: String,
)

internal data class WfDesignSummary(
    val id: String,
    val title: String,
    val status: String,
    val updatedAt: String,
    val variants: Int,
    val comments: Int,
    val selectedVariant: String,
)

internal data class WfDesignReviewDetail(
    val session: WfDesignSession,
    val decision: WfDesignDecision?,
)

internal data class WfFleetSummary(
    val id: String,
    val title: String,
    val agent: String,
    val status: String,
    val approval: String,
    val changedFiles: Int,
    val testsPassed: Boolean?,
    val updatedAt: String,
)

internal data class WfFleetList(
    val sessions: List<WfFleetSummary>,
    val doctorOk: Boolean,
    val repoRoot: String,
)

internal data class WfFleetTests(
    val commandText: String,
    val exitCode: Int,
    val passed: Boolean,
    val output: String,
)

internal data class WfFleetScreenshot(
    val file: String,
    val name: String,
    val caption: String,
)

internal data class WfFleetCard(
    val changedFiles: List<String>,
    val diffStat: String,
    val diff: String,
    val diffSha256: String,
    val tests: WfFleetTests?,
    val testPassed: Boolean,
    val screenshots: List<WfFleetScreenshot>,
)

internal data class WfFleetSession(
    val id: String,
    val title: String,
    val agent: String,
    val status: String,
    val worktree: String,
    val baseCommit: String,
    val approvalStatus: String,
    val approvalNotes: String,
    val card: WfFleetCard?,
    val appliedAt: String,
)

private fun wfRequest(
    url: String,
    token: String,
    method: String = "GET",
    body: String? = null,
    timeoutMs: Int = 15000,
): WfResult<JsonObject> {
    return try {
        val connection = URI.create(url).toURL().openConnection() as HttpURLConnection
        connection.requestMethod = method
        connection.setRequestProperty("Authorization", "Bearer $token")
        connection.connectTimeout = 3000
        connection.readTimeout = timeoutMs
        if (body != null) {
            connection.doOutput = true
            connection.setRequestProperty("Content-Type", "application/json")
            connection.outputStream.use { it.write(body.toByteArray(Charsets.UTF_8)) }
        }
        try {
            val code = connection.responseCode
            val stream = if (code in 200..299) connection.inputStream else connection.errorStream
            val text = stream?.bufferedReader()?.use { it.readText() }.orEmpty()
            val root = if (text.isBlank()) {
                JsonObject(emptyMap())
            } else {
                runCatching { Json.parseToJsonElement(text).jsonObject }.getOrNull()
            }
            if (code in 200..299 && root != null) {
                WfResult(root)
            } else {
                WfResult(
                    error = root?.get("error")?.jsonPrimitive?.contentOrNull
                        ?: "HTTP $code"
                )
            }
        } finally {
            connection.disconnect()
        }
    } catch (exc: Exception) {
        WfResult(error = exc.message ?: "host unreachable")
    }
}

private fun wfStr(item: JsonObject?, key: String): String =
    item?.get(key)?.jsonPrimitive?.contentOrNull ?: ""

private fun wfObj(item: JsonObject?, key: String): JsonObject? =
    item?.get(key) as? JsonObject

private fun wfArr(item: JsonObject?, key: String): List<JsonElement> =
    item?.get(key) as? JsonArray ?: emptyList()

private fun wfStrings(item: JsonObject?, key: String): List<String> =
    wfArr(item, key).mapNotNull { (it as? JsonPrimitive)?.contentOrNull }

private fun wfEncode(value: String): String =
    URLEncoder.encode(value, "UTF-8")

// -- Meetings ----------------------------------------------------------------

private fun wfMeetingSummary(item: JsonObject): WfMeetingSummary = WfMeetingSummary(
    id = wfStr(item, "id"),
    title = wfStr(item, "title"),
    createdAt = wfStr(item, "created_at"),
    summary = wfStr(item, "summary"),
    participants = wfStrings(item, "participants"),
    decisions = item["decisions"]?.jsonPrimitive?.intOrNull ?: 0,
    actions = item["actions"]?.jsonPrimitive?.intOrNull ?: 0,
    openActions = item["open_actions"]?.jsonPrimitive?.intOrNull ?: 0,
)

private fun wfMeetingItem(item: JsonObject): WfMeetingItem = WfMeetingItem(
    id = wfStr(item, "id"),
    text = wfStr(item, "text"),
    speaker = wfStr(item, "speaker"),
    timestamp = wfStr(item, "timestamp"),
    owner = wfStr(item, "owner"),
    due = wfStr(item, "due"),
    status = wfStr(item, "status"),
    lifeCommitmentId = wfStr(item, "life_commitment_id"),
)

private fun wfMeetingItems(item: JsonObject, key: String): List<WfMeetingItem> =
    wfArr(item, key).mapNotNull { (it as? JsonObject)?.let(::wfMeetingItem) }

private fun wfMeetingRecord(item: JsonObject): WfMeetingRecord = WfMeetingRecord(
    id = wfStr(item, "id"),
    title = wfStr(item, "title"),
    createdAt = wfStr(item, "started_at").ifBlank { wfStr(item, "created_at") },
    source = wfStr(item, "source"),
    participants = wfStrings(item, "participants"),
    tags = wfStrings(item, "tags"),
    summary = wfStr(item, "summary"),
    keyPoints = wfStrings(item, "key_points"),
    decisions = wfMeetingItems(item, "decisions"),
    actionItems = wfMeetingItems(item, "action_items"),
    followUps = wfMeetingItems(item, "follow_ups"),
    risks = wfMeetingItems(item, "risks"),
    quotes = wfMeetingItems(item, "quotes"),
    transcript = wfStr(item, "transcript"),
    linkedCommitments = wfStrings(wfObj(item, "linked"), "life_commitment_ids"),
)

internal fun wfFetchMeetings(
    baseUrl: String,
    token: String,
    query: String = "",
): WfResult<List<WfMeetingSummary>> {
    val suffix = if (query.isBlank()) "" else "?q=${wfEncode(query.trim())}"
    val result = wfRequest("$baseUrl/api/v1/meetings$suffix", token)
    if (result.error.isNotBlank()) return WfResult(error = result.error)
    val rows = wfArr(result.data, "meetings")
        .mapNotNull { (it as? JsonObject)?.let(::wfMeetingSummary) }
    return WfResult(rows)
}

internal fun wfCreateMeeting(
    baseUrl: String,
    token: String,
    title: String,
    transcript: String,
    attendees: List<String>,
    tags: List<String>,
): WfResult<WfMeetingRecord> {
    val body = buildJsonObject {
        put("title", title)
        put("transcript", transcript)
        put("attendees", buildJsonArray { attendees.forEach { add(JsonPrimitive(it)) } })
        put("tags", buildJsonArray { tags.forEach { add(JsonPrimitive(it)) } })
    }.toString()
    val result = wfRequest("$baseUrl/api/v1/meetings", token, "POST", body)
    if (result.error.isNotBlank()) return WfResult(error = result.error)
    val meeting = wfObj(result.data, "meeting")?.let(::wfMeetingRecord)
        ?: return WfResult(error = "host returned no meeting")
    return WfResult(meeting)
}

internal fun wfFetchMeeting(baseUrl: String, token: String, id: String): WfResult<WfMeetingRecord> {
    val result = wfRequest("$baseUrl/api/v1/meetings/${wfEncode(id)}", token)
    if (result.error.isNotBlank()) return WfResult(error = result.error)
    val meeting = wfObj(result.data, "meeting")?.let(::wfMeetingRecord)
        ?: return WfResult(error = "meeting not found")
    return WfResult(meeting)
}

internal fun wfApplyMeetingToLife(
    baseUrl: String,
    token: String,
    id: String,
    createGoal: Boolean,
): WfResult<String> {
    val body = buildJsonObject { put("goal", createGoal) }.toString()
    val result = wfRequest("$baseUrl/api/v1/meetings/${wfEncode(id)}/life", token, "POST", body)
    if (result.error.isNotBlank()) return WfResult(error = result.error)
    val root = result.data ?: return WfResult(error = "no response")
    val created = (root["commitments_created"] as? JsonArray)?.size ?: 0
    val skipped = root["commitments_skipped"]?.jsonPrimitive?.intOrNull ?: 0
    val goal = wfStr(root, "goal_created")
    return WfResult(
        "Life updated: $created commitment(s) added" +
            (if (skipped > 0) ", $skipped already linked" else "") +
            (if (goal.isNotBlank()) ", follow-up goal added" else "")
    )
}

internal fun wfExportMeetingCalendar(
    baseUrl: String,
    token: String,
    id: String,
): WfResult<String> {
    val result = wfRequest(
        "$baseUrl/api/v1/meetings/${wfEncode(id)}/calendar",
        token,
        "POST",
        "{}",
    )
    if (result.error.isNotBlank()) return WfResult(error = result.error)
    val root = result.data ?: return WfResult(error = "no response")
    val events = root["events"]?.jsonPrimitive?.intOrNull ?: 0
    val path = wfStr(root, "path")
    return WfResult("Exported $events event(s) to $path")
}

// -- Pilot -------------------------------------------------------------------

private fun wfPilotSessionSummary(item: JsonObject): WfPilotSessionSummary =
    WfPilotSessionSummary(
        id = wfStr(item, "id"),
        title = wfStr(item, "title"),
        status = wfStr(item, "status"),
        dryRun = item["dry_run"]?.jsonPrimitive?.booleanOrNull ?: false,
        updatedAt = wfStr(item, "updated_at").ifBlank { wfStr(item, "created_at") },
    )

private fun wfPilotApprovalState(item: JsonObject?): WfPilotApprovalState =
    WfPilotApprovalState(
        status = wfStr(item, "status").ifBlank { "none" },
        approvalId = wfStr(item, "approval_id"),
        executeAfter = item?.get("execute_after")?.jsonPrimitive?.doubleOrNull ?: 0.0,
        cancelSeconds = item?.get("cancel_seconds")?.jsonPrimitive?.intOrNull ?: 0,
        notes = wfStr(item, "notes"),
    )

private fun wfPilotExecution(item: JsonObject?): WfPilotExecution = WfPilotExecution(
    status = wfStr(item, "status").ifBlank { "not_run" },
    dryRun = item?.get("dry_run")?.jsonPrimitive?.booleanOrNull ?: false,
    undoAvailable = item?.get("undo_available")?.jsonPrimitive?.booleanOrNull ?: false,
)

private fun wfPilotSession(item: JsonObject): WfPilotSession = WfPilotSession(
    id = wfStr(item, "id"),
    title = wfStr(item, "title"),
    goal = wfStr(item, "goal"),
    status = wfStr(item, "status").ifBlank { "draft" },
    paused = item["paused"]?.jsonPrimitive?.booleanOrNull ?: false,
    stopped = item["stopped"]?.jsonPrimitive?.booleanOrNull ?: false,
    dryRun = item["dry_run"]?.jsonPrimitive?.booleanOrNull ?: true,
    driver = wfStr(item, "driver").ifBlank { "none" },
    expiresAt = wfStr(item, "expires_at"),
    haltedReason = wfStr(item, "halted_reason"),
    actions = wfArr(item, "actions").mapNotNull { raw ->
        val action = raw as? JsonObject ?: return@mapNotNull null
        WfPilotAction(
            id = wfStr(action, "id"),
            kind = wfStr(action, "kind"),
            description = wfStr(action, "description"),
            risk = wfStr(action, "risk").ifBlank { "input" },
            requiresCountdown = action["requires_countdown"]?.jsonPrimitive?.booleanOrNull ?: false,
            approval = wfPilotApprovalState(wfObj(action, "approval")),
            execution = wfPilotExecution(wfObj(action, "execution")),
        )
    },
    approvals = wfArr(item, "approvals").mapNotNull { raw ->
        val approval = raw as? JsonObject ?: return@mapNotNull null
        WfPilotApproval(
            id = wfStr(approval, "id"),
            scope = wfStr(approval, "scope"),
            actionIds = wfStrings(approval, "action_ids"),
            status = wfStr(approval, "status"),
            approvedBy = wfStr(approval, "approved_by"),
            executeAfter = approval["execute_after"]?.jsonPrimitive?.doubleOrNull ?: 0.0,
            cancelSeconds = approval["cancel_seconds"]?.jsonPrimitive?.intOrNull ?: 0,
            countdownRequired = approval["countdown_required"]?.jsonPrimitive?.booleanOrNull ?: false,
            notes = wfStr(approval, "notes"),
        )
    },
)

internal fun wfFetchPilotSessions(baseUrl: String, token: String): WfResult<WfPilotList> {
    val result = wfRequest("$baseUrl/api/v1/pilot/sessions", token)
    if (result.error.isNotBlank()) return WfResult(error = result.error)
    val root = result.data ?: return WfResult(error = "no response")
    val sessions = wfArr(root, "sessions")
        .mapNotNull { (it as? JsonObject)?.let(::wfPilotSessionSummary) }
    return WfResult(
        WfPilotList(
            sessions = sessions,
            driverAvailable = root["driver_available"]?.jsonPrimitive?.booleanOrNull ?: false,
        )
    )
}

internal fun wfCreatePilotSession(
    baseUrl: String,
    token: String,
    title: String,
    goal: String,
    actionsJson: String,
    live: Boolean,
): WfResult<WfPilotSession> {
    val actions = runCatching { Json.parseToJsonElement(actionsJson) }.getOrNull()
        ?: return WfResult(error = "Actions JSON is invalid")
    if (actions !is JsonArray || actions.isEmpty()) {
        return WfResult(error = "Actions must be a non-empty JSON list")
    }
    val body = buildJsonObject {
        put("title", title.ifBlank { "Pilot plan" })
        put("goal", goal)
        put("actions", actions)
        put("dry_run", !live)
        put("driver", if (live) "local" else "none")
    }.toString()
    val result = wfRequest("$baseUrl/api/v1/pilot/sessions", token, "POST", body)
    if (result.error.isNotBlank()) return WfResult(error = result.error)
    val session = wfObj(result.data, "session")?.let(::wfPilotSession)
        ?: return WfResult(error = "host returned no session")
    return WfResult(session)
}

internal fun wfFetchPilotSession(
    baseUrl: String,
    token: String,
    id: String,
): WfResult<WfPilotSession> {
    val result = wfRequest("$baseUrl/api/v1/pilot/sessions/${wfEncode(id)}", token)
    if (result.error.isNotBlank()) return WfResult(error = result.error)
    val root = result.data ?: return WfResult(error = "session not found")
    return WfResult(wfPilotSession(root))
}

internal fun wfPilotAction(
    baseUrl: String,
    token: String,
    id: String,
    body: JsonObject,
): WfResult<String> {
    val result = wfRequest(
        "$baseUrl/api/v1/pilot/sessions/${wfEncode(id)}/action",
        token,
        "POST",
        body.toString(),
    )
    if (result.error.isNotBlank()) return WfResult(error = result.error)
    val root = result.data
    val message = wfStr(root, "message").ifBlank {
        val status = wfStr(root, "status")
        if (status.isNotBlank()) "Pilot: $status" else "Pilot action completed"
    }
    val warnings = (root?.get("warnings") as? JsonArray)
        ?.mapNotNull { it.jsonPrimitive.contentOrNull }
        ?.joinToString(" ")
        .orEmpty()
    return WfResult(if (warnings.isNotBlank()) "$message $warnings" else message)
}

internal fun wfFetchPilotAudit(
    baseUrl: String,
    token: String,
    id: String,
): WfResult<List<WfPilotAudit>> {
    val result = wfRequest("$baseUrl/api/v1/pilot/sessions/${wfEncode(id)}/audit", token)
    if (result.error.isNotBlank()) return WfResult(error = result.error)
    val events = wfArr(result.data, "events").mapNotNull { raw ->
        val item = raw as? JsonObject ?: return@mapNotNull null
        val detail = item["detail"]?.toString().orEmpty()
        WfPilotAudit(
            time = wfStr(item, "ts").ifBlank { wfStr(item, "at") },
            event = wfStr(item, "event"),
            actor = wfStr(item, "actor"),
            detail = if (detail == "{}") "" else detail,
        )
    }
    return WfResult(events)
}

// -- Design Review ------------------------------------------------------------

private fun wfDesignSummary(item: JsonObject): WfDesignSummary = WfDesignSummary(
    id = wfStr(item, "id"),
    title = wfStr(item, "title"),
    status = wfStr(item, "status"),
    updatedAt = wfStr(item, "updated_at"),
    variants = item["variants"]?.jsonPrimitive?.intOrNull ?: 0,
    comments = item["comments"]?.jsonPrimitive?.intOrNull ?: 0,
    selectedVariant = wfStr(item, "selected_variant"),
)

private fun wfDesignSession(item: JsonObject): WfDesignSession = WfDesignSession(
    id = wfStr(item, "id"),
    title = wfStr(item, "title"),
    brief = wfStr(item, "brief"),
    context = wfStr(item, "context"),
    status = wfStr(item, "status"),
    updatedAt = wfStr(item, "updated_at"),
    selectedVariant = wfStr(item, "selected_variant"),
    variants = wfArr(item, "variants").mapNotNull { raw ->
        val v = raw as? JsonObject ?: return@mapNotNull null
        WfDesignVariant(
            id = wfStr(v, "id"),
            name = wfStr(v, "name"),
            description = wfStr(v, "description"),
            notes = wfStr(v, "notes"),
            html = wfStr(v, "html"),
            revision = v["revision"]?.jsonPrimitive?.intOrNull ?: 1,
        )
    },
    comments = wfArr(item, "comments").mapNotNull { raw ->
        val c = raw as? JsonObject ?: return@mapNotNull null
        WfDesignComment(
            id = wfStr(c, "id"),
            variantId = wfStr(c, "variant_id"),
            author = wfStr(c, "author"),
            text = wfStr(c, "text"),
            createdAt = wfStr(c, "created_at"),
        )
    },
)

private fun wfDesignDecision(item: JsonObject?): WfDesignDecision? {
    if (item == null) return null
    val selected = wfObj(item, "selected")
    return WfDesignDecision(
        selectedName = wfStr(selected, "name").ifBlank { wfStr(item, "selected_variant") },
        approvedBy = wfStr(item, "approved_by"),
        approvedAt = wfStr(item, "approved_at"),
        notes = wfStr(item, "notes"),
    )
}

internal fun wfFetchDesignReviews(
    baseUrl: String,
    token: String,
): WfResult<List<WfDesignSummary>> {
    val result = wfRequest("$baseUrl/api/v1/design-reviews?limit=30", token)
    if (result.error.isNotBlank()) return WfResult(error = result.error)
    val rows = wfArr(result.data, "sessions")
        .mapNotNull { (it as? JsonObject)?.let(::wfDesignSummary) }
    return WfResult(rows)
}

internal fun wfCreateDesignReview(
    baseUrl: String,
    token: String,
    title: String,
    brief: String,
    variantsJson: String,
): WfResult<WfDesignSession> {
    val parsed = runCatching { Json.parseToJsonElement(variantsJson) }.getOrNull()
        ?: return WfResult(error = "Variants JSON is invalid")
    val variants = when (parsed) {
        is JsonArray -> parsed
        is JsonObject -> parsed["variants"] as? JsonArray
        else -> null
    } ?: return WfResult(error = "Variants JSON must be a list or object with variants")
    val body = buildJsonObject {
        put("title", title.ifBlank { "Design review" })
        put("brief", brief)
        put("variants", variants)
    }.toString()
    val result = wfRequest("$baseUrl/api/v1/design-reviews", token, "POST", body, timeoutMs = 30000)
    if (result.error.isNotBlank()) return WfResult(error = result.error)
    val session = wfObj(result.data, "session")?.let(::wfDesignSession)
        ?: return WfResult(error = "host returned no review session")
    return WfResult(session)
}

internal fun wfFetchDesignReview(
    baseUrl: String,
    token: String,
    id: String,
): WfResult<WfDesignReviewDetail> {
    val result = wfRequest("$baseUrl/api/v1/design-reviews/${wfEncode(id)}", token)
    if (result.error.isNotBlank()) return WfResult(error = result.error)
    val root = result.data ?: return WfResult(error = "review not found")
    val session = wfObj(root, "session")?.let(::wfDesignSession)
        ?: return WfResult(error = "review not found")
    val decision = wfDesignDecision(root["decision"] as? JsonObject)
    return WfResult(WfDesignReviewDetail(session, decision))
}

internal fun wfDesignReviewAction(
    baseUrl: String,
    token: String,
    id: String,
    body: JsonObject,
): WfResult<Unit> {
    val result = wfRequest(
        "$baseUrl/api/v1/design-reviews/${wfEncode(id)}/action",
        token,
        "POST",
        body.toString(),
    )
    if (result.error.isNotBlank()) return WfResult(error = result.error)
    return WfResult(Unit)
}

// -- Coding fleet -------------------------------------------------------------

private fun wfFleetSummary(item: JsonObject): WfFleetSummary = WfFleetSummary(
    id = wfStr(item, "id"),
    title = wfStr(item, "title"),
    agent = wfStr(item, "agent"),
    status = wfStr(item, "status"),
    approval = wfStr(item, "approval"),
    changedFiles = item["changed_files"]?.jsonPrimitive?.intOrNull ?: 0,
    testsPassed = item["tests_passed"]?.jsonPrimitive?.booleanOrNull,
    updatedAt = wfStr(item, "updated_at").ifBlank { wfStr(item, "created_at") },
)

private fun wfFleetSession(item: JsonObject): WfFleetSession {
    val review = wfObj(item, "review")
    val cardObj = wfObj(review, "card")
    val card = cardObj?.let { c ->
        val testsObj = wfObj(c, "tests")
        WfFleetCard(
            changedFiles = wfStrings(c, "changed_files"),
            diffStat = wfStr(c, "diff_stat"),
            diff = wfStr(c, "diff"),
            diffSha256 = wfStr(c, "diff_sha256"),
            tests = testsObj?.let { t ->
                WfFleetTests(
                    commandText = wfStr(t, "command_text"),
                    exitCode = t["exit_code"]?.jsonPrimitive?.intOrNull ?: 0,
                    passed = t["passed"]?.jsonPrimitive?.booleanOrNull ?: false,
                    output = wfStr(t, "output"),
                )
            },
            testPassed = c["test_passed"]?.jsonPrimitive?.booleanOrNull ?: false,
            screenshots = wfArr(c, "screenshots").mapNotNull { raw ->
                val s = raw as? JsonObject ?: return@mapNotNull null
                WfFleetScreenshot(
                    file = wfStr(s, "file"),
                    name = wfStr(s, "name"),
                    caption = wfStr(s, "caption"),
                )
            },
        )
    }
    val approvalObj = wfObj(item, "approval")
    val applyObj = wfObj(item, "apply")
    return WfFleetSession(
        id = wfStr(item, "id"),
        title = wfStr(item, "title"),
        agent = wfStr(item, "agent"),
        status = wfStr(item, "status"),
        worktree = wfStr(item, "worktree"),
        baseCommit = wfStr(item, "base_commit"),
        approvalStatus = wfStr(approvalObj, "status").ifBlank { "pending" },
        approvalNotes = wfStr(approvalObj, "notes"),
        card = card,
        appliedAt = wfStr(applyObj, "applied_at"),
    )
}

internal fun wfFetchFleetSessions(baseUrl: String, token: String): WfResult<WfFleetList> {
    val result = wfRequest("$baseUrl/api/v1/fleet/sessions?limit=50", token)
    if (result.error.isNotBlank()) return WfResult(error = result.error)
    val root = result.data ?: return WfResult(error = "no response")
    val sessions = wfArr(root, "sessions")
        .mapNotNull { (it as? JsonObject)?.let(::wfFleetSummary) }
    val doctor = wfObj(root, "doctor")
    return WfResult(
        WfFleetList(
            sessions = sessions,
            doctorOk = doctor?.get("ok")?.jsonPrimitive?.booleanOrNull ?: false,
            repoRoot = wfStr(doctor, "repo_root"),
        )
    )
}

internal fun wfCreateFleetSession(
    baseUrl: String,
    token: String,
    title: String,
    agent: String,
    prompt: String,
    baseRef: String,
): WfResult<WfFleetSession> {
    if (title.isBlank()) return WfResult(error = "Title is required")
    val body = buildJsonObject {
        put("title", title)
        put("agent", agent.ifBlank { "opencode" })
        put("prompt", prompt)
        put("base_ref", baseRef.ifBlank { "HEAD" })
    }.toString()
    val result = wfRequest("$baseUrl/api/v1/fleet/sessions", token, "POST", body, timeoutMs = 30000)
    if (result.error.isNotBlank()) return WfResult(error = result.error)
    val session = wfObj(result.data, "session")?.let(::wfFleetSession)
        ?: return WfResult(error = "host returned no fleet session")
    return WfResult(session)
}

internal fun wfFetchFleetSession(
    baseUrl: String,
    token: String,
    id: String,
): WfResult<WfFleetSession> {
    val result = wfRequest("$baseUrl/api/v1/fleet/sessions/${wfEncode(id)}", token)
    if (result.error.isNotBlank()) return WfResult(error = result.error)
    val session = wfObj(result.data, "session")?.let(::wfFleetSession)
        ?: return WfResult(error = "fleet session not found")
    return WfResult(session)
}

internal fun wfFleetAction(
    baseUrl: String,
    token: String,
    id: String,
    body: JsonObject,
): WfResult<String> {
    val result = wfRequest(
        "$baseUrl/api/v1/fleet/sessions/${wfEncode(id)}/action",
        token,
        "POST",
        body.toString(),
        timeoutMs = 60000,
    )
    if (result.error.isNotBlank()) return WfResult(error = result.error)
    val root = result.data
    val resultObj = wfObj(root, "result")
    val note = wfStr(resultObj, "note")
    val session = wfObj(root, "session")
    val message = note.ifBlank {
        val status = wfStr(session, "status")
        val approval = wfStr(wfObj(session, "approval"), "status")
        when {
            status.isNotBlank() && approval.isNotBlank() -> "Fleet: $status (approval $approval)"
            status.isNotBlank() -> "Fleet: $status"
            else -> "Fleet action completed"
        }
    }
    return WfResult(message)
}
