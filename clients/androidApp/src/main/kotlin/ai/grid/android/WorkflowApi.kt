package ai.grid.android

import java.net.HttpURLConnection
import java.net.URL
import java.net.URLEncoder
import org.json.JSONArray
import org.json.JSONObject
import org.json.JSONTokener

internal data class WfApiResult<T>(val data: T? = null, val error: String = "")

internal data class WfMeetingSummary(
    val id: String,
    val title: String,
    val createdAt: String,
    val summary: String,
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

internal data class WfPilotSummary(
    val id: String,
    val title: String,
    val status: String,
    val dryRun: Boolean,
    val updatedAt: String,
)

internal data class WfPilotList(
    val sessions: List<WfPilotSummary>,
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

internal data class WfDesignDetail(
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

private fun wfJsonRequest(
    baseUrl: String,
    token: String,
    path: String,
    method: String = "GET",
    body: JSONObject? = null,
    timeoutMs: Int = 15000,
): WfApiResult<JSONObject> {
    return try {
        val connection = URL("$baseUrl$path").openConnection() as HttpURLConnection
        connection.requestMethod = method
        connection.setRequestProperty("Authorization", "Bearer $token")
        connection.connectTimeout = 3000
        connection.readTimeout = timeoutMs
        if (body != null) {
            connection.doOutput = true
            connection.setRequestProperty("Content-Type", "application/json")
            connection.outputStream.use {
                it.write(body.toString().toByteArray(Charsets.UTF_8))
            }
        }
        try {
            val code = connection.responseCode
            val stream = if (code in 200..299) connection.inputStream else connection.errorStream
            val text = stream?.bufferedReader()?.use { it.readText() }.orEmpty()
            val root = parseObject(text)
            if (code in 200..299 && root != null) {
                WfApiResult(root)
            } else {
                WfApiResult(error = root?.optString("error").orEmpty().ifBlank { "HTTP $code" })
            }
        } finally {
            connection.disconnect()
        }
    } catch (exc: Exception) {
        WfApiResult(error = exc.message ?: "host unreachable")
    }
}

private fun parseObject(text: String): JSONObject? {
    val trimmed = text.trim()
    if (trimmed.isEmpty()) return JSONObject()
    return try {
        val value = JSONTokener(trimmed).nextValue()
        when (value) {
            is JSONObject -> value
            else -> null
        }
    } catch (_: Exception) {
        null
    }
}

private fun wjStr(item: JSONObject?, key: String): String =
    item?.optString(key, "").orEmpty()

private fun wjObj(item: JSONObject?, key: String): JSONObject? =
    item?.optJSONObject(key)

private fun wjArr(item: JSONObject?, key: String): JSONArray? =
    item?.optJSONArray(key)

private fun wjStrings(item: JSONObject?, key: String): List<String> {
    val array = wjArr(item, key) ?: return emptyList()
    val result = ArrayList<String>()
    for (index in 0 until array.length()) {
        if (!array.isNull(index)) result.add(array.optString(index, ""))
    }
    return result.filter { it.isNotBlank() }
}

private fun wjEncode(value: String): String = URLEncoder.encode(value, "UTF-8")

// -- Meetings ----------------------------------------------------------------

private fun wjMeetingSummary(item: JSONObject): WfMeetingSummary = WfMeetingSummary(
    id = wjStr(item, "id"),
    title = wjStr(item, "title"),
    createdAt = wjStr(item, "created_at"),
    summary = wjStr(item, "summary"),
    decisions = item.optInt("decisions", 0),
    actions = item.optInt("actions", 0),
    openActions = item.optInt("open_actions", 0),
)

private fun wjMeetingItem(item: JSONObject): WfMeetingItem = WfMeetingItem(
    id = wjStr(item, "id"),
    text = wjStr(item, "text"),
    speaker = wjStr(item, "speaker"),
    timestamp = wjStr(item, "timestamp"),
    owner = wjStr(item, "owner"),
    due = wjStr(item, "due"),
    status = wjStr(item, "status"),
    lifeCommitmentId = wjStr(item, "life_commitment_id"),
)

private fun wjMeetingItems(item: JSONObject, key: String): List<WfMeetingItem> {
    val array = wjArr(item, key) ?: return emptyList()
    val out = ArrayList<WfMeetingItem>()
    for (index in 0 until array.length()) {
        array.optJSONObject(index)?.let { out.add(wjMeetingItem(it)) }
    }
    return out
}

private fun wjMeetingRecord(item: JSONObject): WfMeetingRecord = WfMeetingRecord(
    id = wjStr(item, "id"),
    title = wjStr(item, "title"),
    createdAt = wjStr(item, "started_at").ifBlank { wjStr(item, "created_at") },
    source = wjStr(item, "source"),
    participants = wjStrings(item, "participants"),
    tags = wjStrings(item, "tags"),
    summary = wjStr(item, "summary"),
    keyPoints = wjStrings(item, "key_points"),
    decisions = wjMeetingItems(item, "decisions"),
    actionItems = wjMeetingItems(item, "action_items"),
    followUps = wjMeetingItems(item, "follow_ups"),
    risks = wjMeetingItems(item, "risks"),
    quotes = wjMeetingItems(item, "quotes"),
    transcript = wjStr(item, "transcript"),
    linkedCommitments = wjStrings(wjObj(item, "linked"), "life_commitment_ids"),
)

internal fun wfFetchMeetings(
    baseUrl: String,
    token: String,
    query: String = "",
): WfApiResult<List<WfMeetingSummary>> {
    val suffix = if (query.isBlank()) "" else "?q=${wjEncode(query.trim())}"
    val result = wfJsonRequest(baseUrl, token, "/api/v1/meetings$suffix")
    if (result.error.isNotBlank()) return WfApiResult(error = result.error)
    val array = wjArr(result.data, "meetings") ?: JSONArray()
    val rows = ArrayList<WfMeetingSummary>()
    for (index in 0 until array.length()) {
        array.optJSONObject(index)?.let { rows.add(wjMeetingSummary(it)) }
    }
    return WfApiResult(rows)
}

internal fun wfCreateMeeting(
    baseUrl: String,
    token: String,
    title: String,
    transcript: String,
    attendees: List<String>,
    tags: List<String>,
): WfApiResult<WfMeetingRecord> {
    val body = JSONObject()
        .put("title", title)
        .put("transcript", transcript)
        .put("attendees", JSONArray(attendees))
        .put("tags", JSONArray(tags))
    val result = wfJsonRequest(baseUrl, token, "/api/v1/meetings", "POST", body)
    if (result.error.isNotBlank()) return WfApiResult(error = result.error)
    val meeting = wjObj(result.data, "meeting")?.let(::wjMeetingRecord)
        ?: return WfApiResult(error = "host returned no meeting")
    return WfApiResult(meeting)
}

internal fun wfFetchMeeting(
    baseUrl: String,
    token: String,
    id: String,
): WfApiResult<WfMeetingRecord> {
    val result = wfJsonRequest(baseUrl, token, "/api/v1/meetings/${wjEncode(id)}")
    if (result.error.isNotBlank()) return WfApiResult(error = result.error)
    val meeting = wjObj(result.data, "meeting")?.let(::wjMeetingRecord)
        ?: return WfApiResult(error = "meeting not found")
    return WfApiResult(meeting)
}

internal fun wfApplyMeetingToLife(
    baseUrl: String,
    token: String,
    id: String,
    createGoal: Boolean,
): WfApiResult<String> {
    val body = JSONObject().put("goal", createGoal)
    val result = wfJsonRequest(baseUrl, token, "/api/v1/meetings/${wjEncode(id)}/life", "POST", body)
    if (result.error.isNotBlank()) return WfApiResult(error = result.error)
    val root = result.data ?: return WfApiResult(error = "no response")
    val created = root.optJSONArray("commitments_created")?.length() ?: 0
    val skipped = root.optInt("commitments_skipped", 0)
    val goal = wjStr(root, "goal_created")
    return WfApiResult(
        "Life updated: $created commitment(s) added" +
            (if (skipped > 0) ", $skipped already linked" else "") +
            (if (goal.isNotBlank()) ", follow-up goal added" else "")
    )
}

internal fun wfExportMeetingCalendar(
    baseUrl: String,
    token: String,
    id: String,
): WfApiResult<String> {
    val result = wfJsonRequest(
        baseUrl,
        token,
        "/api/v1/meetings/${wjEncode(id)}/calendar",
        "POST",
        JSONObject(),
    )
    if (result.error.isNotBlank()) return WfApiResult(error = result.error)
    val root = result.data ?: return WfApiResult(error = "no response")
    val events = root.optInt("events", 0)
    val path = wjStr(root, "path")
    return WfApiResult("Exported $events event(s) to $path")
}

// -- Pilot -------------------------------------------------------------------

private fun wjPilotSummary(item: JSONObject): WfPilotSummary = WfPilotSummary(
    id = wjStr(item, "id"),
    title = wjStr(item, "title"),
    status = wjStr(item, "status"),
    dryRun = item.optBoolean("dry_run", false),
    updatedAt = wjStr(item, "updated_at").ifBlank { wjStr(item, "created_at") },
)

private fun wjPilotApprovalState(item: JSONObject?): WfPilotApprovalState =
    WfPilotApprovalState(
        status = wjStr(item, "status").ifBlank { "none" },
        approvalId = wjStr(item, "approval_id"),
        executeAfter = item?.optDouble("execute_after", 0.0) ?: 0.0,
        cancelSeconds = item?.optInt("cancel_seconds", 0) ?: 0,
        notes = wjStr(item, "notes"),
    )

private fun wjPilotExecution(item: JSONObject?): WfPilotExecution = WfPilotExecution(
    status = wjStr(item, "status").ifBlank { "not_run" },
    dryRun = item?.optBoolean("dry_run", false) ?: false,
    undoAvailable = item?.optBoolean("undo_available", false) ?: false,
)

private fun wjPilotSession(item: JSONObject): WfPilotSession {
    val actions = ArrayList<WfPilotAction>()
    val actionsArray = wjArr(item, "actions")
    if (actionsArray != null) {
        for (index in 0 until actionsArray.length()) {
            val action = actionsArray.optJSONObject(index) ?: continue
            actions.add(
                WfPilotAction(
                    id = wjStr(action, "id"),
                    kind = wjStr(action, "kind"),
                    description = wjStr(action, "description"),
                    risk = wjStr(action, "risk").ifBlank { "input" },
                    requiresCountdown = action.optBoolean("requires_countdown", false),
                    approval = wjPilotApprovalState(wjObj(action, "approval")),
                    execution = wjPilotExecution(wjObj(action, "execution")),
                )
            )
        }
    }
    val approvals = ArrayList<WfPilotApproval>()
    val approvalsArray = wjArr(item, "approvals")
    if (approvalsArray != null) {
        for (index in 0 until approvalsArray.length()) {
            val approval = approvalsArray.optJSONObject(index) ?: continue
            approvals.add(
                WfPilotApproval(
                    id = wjStr(approval, "id"),
                    scope = wjStr(approval, "scope"),
                    actionIds = wjStrings(approval, "action_ids"),
                    status = wjStr(approval, "status"),
                    approvedBy = wjStr(approval, "approved_by"),
                    executeAfter = approval.optDouble("execute_after", 0.0),
                    cancelSeconds = approval.optInt("cancel_seconds", 0),
                    countdownRequired = approval.optBoolean("countdown_required", false),
                    notes = wjStr(approval, "notes"),
                )
            )
        }
    }
    return WfPilotSession(
        id = wjStr(item, "id"),
        title = wjStr(item, "title"),
        goal = wjStr(item, "goal"),
        status = wjStr(item, "status").ifBlank { "draft" },
        paused = item.optBoolean("paused", false),
        stopped = item.optBoolean("stopped", false),
        dryRun = item.optBoolean("dry_run", true),
        driver = wjStr(item, "driver").ifBlank { "none" },
        expiresAt = wjStr(item, "expires_at"),
        haltedReason = wjStr(item, "halted_reason"),
        actions = actions,
        approvals = approvals,
    )
}

internal fun wfFetchPilotSessions(baseUrl: String, token: String): WfApiResult<WfPilotList> {
    val result = wfJsonRequest(baseUrl, token, "/api/v1/pilot/sessions")
    if (result.error.isNotBlank()) return WfApiResult(error = result.error)
    val root = result.data ?: return WfApiResult(error = "no response")
    val array = wjArr(root, "sessions") ?: JSONArray()
    val sessions = ArrayList<WfPilotSummary>()
    for (index in 0 until array.length()) {
        array.optJSONObject(index)?.let { sessions.add(wjPilotSummary(it)) }
    }
    return WfApiResult(
        WfPilotList(
            sessions = sessions,
            driverAvailable = root.optBoolean("driver_available", false),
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
): WfApiResult<WfPilotSession> {
    val parsed = try {
        val value = JSONTokener(actionsJson.trim()).nextValue()
        value as? JSONArray
    } catch (_: Exception) {
        null
    } ?: return WfApiResult(error = "Actions JSON must be a valid JSON list")
    if (parsed.length() == 0) return WfApiResult(error = "Actions list cannot be empty")
    val body = JSONObject()
        .put("title", title.ifBlank { "Pilot plan" })
        .put("goal", goal)
        .put("actions", parsed)
        .put("dry_run", !live)
        .put("driver", if (live) "local" else "none")
    val result = wfJsonRequest(baseUrl, token, "/api/v1/pilot/sessions", "POST", body)
    if (result.error.isNotBlank()) return WfApiResult(error = result.error)
    val session = wjObj(result.data, "session")?.let(::wjPilotSession)
        ?: return WfApiResult(error = "host returned no session")
    return WfApiResult(session)
}

internal fun wfFetchPilotSession(
    baseUrl: String,
    token: String,
    id: String,
): WfApiResult<WfPilotSession> {
    val result = wfJsonRequest(baseUrl, token, "/api/v1/pilot/sessions/${wjEncode(id)}")
    if (result.error.isNotBlank()) return WfApiResult(error = result.error)
    val root = result.data ?: return WfApiResult(error = "session not found")
    return WfApiResult(wjPilotSession(root))
}

internal fun wfPilotAction(
    baseUrl: String,
    token: String,
    id: String,
    body: JSONObject,
): WfApiResult<String> {
    val result = wfJsonRequest(
        baseUrl,
        token,
        "/api/v1/pilot/sessions/${wjEncode(id)}/action",
        "POST",
        body,
    )
    if (result.error.isNotBlank()) return WfApiResult(error = result.error)
    val root = result.data
    val message = wjStr(root, "message").ifBlank {
        val status = wjStr(root, "status")
        if (status.isNotBlank()) "Pilot: $status" else "Pilot action completed"
    }
    val warnings = root?.optJSONArray("warnings")?.let { array ->
        (0 until array.length()).mapNotNull { array.optString(it, "").takeIf { s -> s.isNotBlank() } }
            .joinToString(" ")
    }.orEmpty()
    return WfApiResult(if (warnings.isNotBlank()) "$message $warnings" else message)
}

internal fun wfFetchPilotAudit(
    baseUrl: String,
    token: String,
    id: String,
): WfApiResult<List<WfPilotAudit>> {
    val result = wfJsonRequest(baseUrl, token, "/api/v1/pilot/sessions/${wjEncode(id)}/audit")
    if (result.error.isNotBlank()) return WfApiResult(error = result.error)
    val array = wjArr(result.data, "events") ?: JSONArray()
    val events = ArrayList<WfPilotAudit>()
    for (index in 0 until array.length()) {
        val item = array.optJSONObject(index) ?: continue
        val detail = item.opt("detail")?.toString().orEmpty()
        events.add(
            WfPilotAudit(
                time = wjStr(item, "ts").ifBlank { wjStr(item, "at") },
                event = wjStr(item, "event"),
                actor = wjStr(item, "actor"),
                detail = if (detail == "{}") "" else detail,
            )
        )
    }
    return WfApiResult(events)
}

// -- Design Review ------------------------------------------------------------

private fun wjDesignSummary(item: JSONObject): WfDesignSummary = WfDesignSummary(
    id = wjStr(item, "id"),
    title = wjStr(item, "title"),
    status = wjStr(item, "status"),
    updatedAt = wjStr(item, "updated_at"),
    variants = item.optInt("variants", 0),
    comments = item.optInt("comments", 0),
    selectedVariant = wjStr(item, "selected_variant"),
)

private fun wjDesignSession(item: JSONObject): WfDesignSession {
    val variants = ArrayList<WfDesignVariant>()
    val variantsArray = wjArr(item, "variants")
    if (variantsArray != null) {
        for (index in 0 until variantsArray.length()) {
            val v = variantsArray.optJSONObject(index) ?: continue
            variants.add(
                WfDesignVariant(
                    id = wjStr(v, "id"),
                    name = wjStr(v, "name"),
                    description = wjStr(v, "description"),
                    notes = wjStr(v, "notes"),
                    html = wjStr(v, "html"),
                    revision = v.optInt("revision", 1),
                )
            )
        }
    }
    val comments = ArrayList<WfDesignComment>()
    val commentsArray = wjArr(item, "comments")
    if (commentsArray != null) {
        for (index in 0 until commentsArray.length()) {
            val c = commentsArray.optJSONObject(index) ?: continue
            comments.add(
                WfDesignComment(
                    id = wjStr(c, "id"),
                    variantId = wjStr(c, "variant_id"),
                    author = wjStr(c, "author"),
                    text = wjStr(c, "text"),
                    createdAt = wjStr(c, "created_at"),
                )
            )
        }
    }
    return WfDesignSession(
        id = wjStr(item, "id"),
        title = wjStr(item, "title"),
        brief = wjStr(item, "brief"),
        context = wjStr(item, "context"),
        status = wjStr(item, "status"),
        updatedAt = wjStr(item, "updated_at"),
        selectedVariant = wjStr(item, "selected_variant"),
        variants = variants,
        comments = comments,
    )
}

private fun wjDesignDecision(item: JSONObject?): WfDesignDecision? {
    if (item == null) return null
    val selected = wjObj(item, "selected")
    return WfDesignDecision(
        selectedName = wjStr(selected, "name").ifBlank { wjStr(item, "selected_variant") },
        approvedBy = wjStr(item, "approved_by"),
        approvedAt = wjStr(item, "approved_at"),
        notes = wjStr(item, "notes"),
    )
}

internal fun wfFetchDesignReviews(
    baseUrl: String,
    token: String,
): WfApiResult<List<WfDesignSummary>> {
    val result = wfJsonRequest(baseUrl, token, "/api/v1/design-reviews?limit=30")
    if (result.error.isNotBlank()) return WfApiResult(error = result.error)
    val array = wjArr(result.data, "sessions") ?: JSONArray()
    val rows = ArrayList<WfDesignSummary>()
    for (index in 0 until array.length()) {
        array.optJSONObject(index)?.let { rows.add(wjDesignSummary(it)) }
    }
    return WfApiResult(rows)
}

internal fun wfCreateDesignReview(
    baseUrl: String,
    token: String,
    title: String,
    brief: String,
    variantsJson: String,
): WfApiResult<WfDesignSession> {
    val parsed = try {
        JSONTokener(variantsJson.trim()).nextValue()
    } catch (_: Exception) {
        null
    } ?: return WfApiResult(error = "Variants JSON is invalid")
    val variants: JSONArray = when (parsed) {
        is JSONArray -> parsed
        is JSONObject -> parsed.optJSONArray("variants") ?: JSONArray()
        else -> JSONArray()
    }
    if (variants.length() == 0) {
        return WfApiResult(error = "Variants JSON must contain a variants list")
    }
    val body = JSONObject()
        .put("title", title.ifBlank { "Design review" })
        .put("brief", brief)
        .put("variants", variants)
    val result = wfJsonRequest(
        baseUrl,
        token,
        "/api/v1/design-reviews",
        "POST",
        body,
        timeoutMs = 30000,
    )
    if (result.error.isNotBlank()) return WfApiResult(error = result.error)
    val session = wjObj(result.data, "session")?.let(::wjDesignSession)
        ?: return WfApiResult(error = "host returned no review session")
    return WfApiResult(session)
}

internal fun wfFetchDesignReview(
    baseUrl: String,
    token: String,
    id: String,
): WfApiResult<WfDesignDetail> {
    val result = wfJsonRequest(baseUrl, token, "/api/v1/design-reviews/${wjEncode(id)}")
    if (result.error.isNotBlank()) return WfApiResult(error = result.error)
    val root = result.data ?: return WfApiResult(error = "review not found")
    val session = wjObj(root, "session")?.let(::wjDesignSession)
        ?: return WfApiResult(error = "review not found")
    return WfApiResult(WfDesignDetail(session, wjDesignDecision(root.optJSONObject("decision"))))
}

internal fun wfDesignReviewAction(
    baseUrl: String,
    token: String,
    id: String,
    body: JSONObject,
): WfApiResult<Unit> {
    val result = wfJsonRequest(
        baseUrl,
        token,
        "/api/v1/design-reviews/${wjEncode(id)}/action",
        "POST",
        body,
    )
    if (result.error.isNotBlank()) return WfApiResult(error = result.error)
    return WfApiResult(Unit)
}

// -- Coding fleet -------------------------------------------------------------

private fun wjFleetSummary(item: JSONObject): WfFleetSummary = WfFleetSummary(
    id = wjStr(item, "id"),
    title = wjStr(item, "title"),
    agent = wjStr(item, "agent"),
    status = wjStr(item, "status"),
    approval = wjStr(item, "approval"),
    changedFiles = item.optInt("changed_files", 0),
    testsPassed = if (item.has("tests_passed") && !item.isNull("tests_passed")) {
        item.optBoolean("tests_passed", false)
    } else {
        null
    },
    updatedAt = wjStr(item, "updated_at").ifBlank { wjStr(item, "created_at") },
)

private fun wjFleetSession(item: JSONObject): WfFleetSession {
    val review = wjObj(item, "review")
    val cardObj = wjObj(review, "card")
    val card = cardObj?.let { c ->
        val testsObj = wjObj(c, "tests")
        val screenshots = ArrayList<WfFleetScreenshot>()
        val shotsArray = wjArr(c, "screenshots")
        if (shotsArray != null) {
            for (index in 0 until shotsArray.length()) {
                val s = shotsArray.optJSONObject(index) ?: continue
                screenshots.add(
                    WfFleetScreenshot(
                        file = wjStr(s, "file"),
                        name = wjStr(s, "name"),
                        caption = wjStr(s, "caption"),
                    )
                )
            }
        }
        WfFleetCard(
            changedFiles = wjStrings(c, "changed_files"),
            diffStat = wjStr(c, "diff_stat"),
            diff = wjStr(c, "diff"),
            diffSha256 = wjStr(c, "diff_sha256"),
            tests = testsObj?.let { t ->
                WfFleetTests(
                    commandText = wjStr(t, "command_text"),
                    exitCode = t.optInt("exit_code", 0),
                    passed = t.optBoolean("passed", false),
                    output = wjStr(t, "output"),
                )
            },
            testPassed = c.optBoolean("test_passed", false),
            screenshots = screenshots,
        )
    }
    val approvalObj = wjObj(item, "approval")
    val applyObj = wjObj(item, "apply")
    return WfFleetSession(
        id = wjStr(item, "id"),
        title = wjStr(item, "title"),
        agent = wjStr(item, "agent"),
        status = wjStr(item, "status"),
        worktree = wjStr(item, "worktree"),
        baseCommit = wjStr(item, "base_commit"),
        approvalStatus = wjStr(approvalObj, "status").ifBlank { "pending" },
        approvalNotes = wjStr(approvalObj, "notes"),
        card = card,
        appliedAt = wjStr(applyObj, "applied_at"),
    )
}

internal fun wfFetchFleetSessions(baseUrl: String, token: String): WfApiResult<WfFleetList> {
    val result = wfJsonRequest(baseUrl, token, "/api/v1/fleet/sessions?limit=50")
    if (result.error.isNotBlank()) return WfApiResult(error = result.error)
    val root = result.data ?: return WfApiResult(error = "no response")
    val array = wjArr(root, "sessions") ?: JSONArray()
    val sessions = ArrayList<WfFleetSummary>()
    for (index in 0 until array.length()) {
        array.optJSONObject(index)?.let { sessions.add(wjFleetSummary(it)) }
    }
    val doctor = wjObj(root, "doctor")
    return WfApiResult(
        WfFleetList(
            sessions = sessions,
            doctorOk = doctor?.optBoolean("ok", false) ?: false,
            repoRoot = wjStr(doctor, "repo_root"),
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
): WfApiResult<WfFleetSession> {
    if (title.isBlank()) return WfApiResult(error = "Title is required")
    val body = JSONObject()
        .put("title", title)
        .put("agent", agent.ifBlank { "opencode" })
        .put("prompt", prompt)
        .put("base_ref", baseRef.ifBlank { "HEAD" })
    val result = wfJsonRequest(
        baseUrl,
        token,
        "/api/v1/fleet/sessions",
        "POST",
        body,
        timeoutMs = 30000,
    )
    if (result.error.isNotBlank()) return WfApiResult(error = result.error)
    val session = wjObj(result.data, "session")?.let(::wjFleetSession)
        ?: return WfApiResult(error = "host returned no fleet session")
    return WfApiResult(session)
}

internal fun wfFetchFleetSession(
    baseUrl: String,
    token: String,
    id: String,
): WfApiResult<WfFleetSession> {
    val result = wfJsonRequest(baseUrl, token, "/api/v1/fleet/sessions/${wjEncode(id)}")
    if (result.error.isNotBlank()) return WfApiResult(error = result.error)
    val session = wjObj(result.data, "session")?.let(::wjFleetSession)
        ?: return WfApiResult(error = "fleet session not found")
    return WfApiResult(session)
}

internal fun wfFleetAction(
    baseUrl: String,
    token: String,
    id: String,
    body: JSONObject,
): WfApiResult<String> {
    val result = wfJsonRequest(
        baseUrl,
        token,
        "/api/v1/fleet/sessions/${wjEncode(id)}/action",
        "POST",
        body,
        timeoutMs = 60000,
    )
    if (result.error.isNotBlank()) return WfApiResult(error = result.error)
    val root = result.data
    val resultObj = wjObj(root, "result")
    val note = wjStr(resultObj, "note")
    val session = wjObj(root, "session")
    val message = note.ifBlank {
        val status = wjStr(session, "status")
        val approval = wjStr(wjObj(session, "approval"), "status")
        when {
            status.isNotBlank() && approval.isNotBlank() -> "Fleet: $status (approval $approval)"
            status.isNotBlank() -> "Fleet: $status"
            else -> "Fleet action completed"
        }
    }
    return WfApiResult(message)
}
