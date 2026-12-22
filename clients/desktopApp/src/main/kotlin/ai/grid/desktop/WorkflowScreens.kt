// Compose UI functions use PascalCase by convention.
@file:Suppress("FunctionName")

package ai.grid.desktop

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Surface
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put

private val WfBg = Color(0xFF0F0F11)
private val WfPanel = Color(0xFF18181A)
private val WfPanelRaised = Color(0xFF2C2C2E)
private val WfAccent = Color(0xFF0A84FF)
private val WfCyan = Color(0xFF64D2FF)
private val WfMuted = Color(0xFF98989D)
private val WfDanger = Color(0xFFFF453A)
private val WfWarning = Color(0xFFFF9F0A)
private val WfSuccess = Color(0xFF30D158)
private val WfText = Color(0xFFF5F5F7)
private val WfTextSoft = Color(0xFFD1D1D6)

private const val WF_SAMPLE_ACTIONS = """[
  {"kind": "observe"},
  {"kind": "wait", "params": {"seconds": 1}}
]"""

private const val WF_SAMPLE_VARIANTS = """{
  "variants": [
    {
      "name": "Compact hero",
      "description": "Tighter headline with one primary action.",
      "notes": "Use in chat-first layout.",
      "html": "<!doctype html><html><body><h1>Compact hero</h1><p>One focused action.</p></body></html>"
    },
    {
      "name": "Bold hero",
      "description": "Larger statement copy.",
      "notes": "Better for landing pages.",
      "html": "<!doctype html><html><body><h1>Bold hero</h1><p>Say it with confidence.</p></body></html>"
    }
  ]
}"""

@Composable
private fun WfHeader(
    title: String,
    subtitle: String,
    badge: String,
    onClose: () -> Unit,
) {
    Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
        Column(Modifier.weight(1f)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(
                    title,
                    color = WfText,
                    fontSize = 22.sp,
                    fontWeight = FontWeight.SemiBold,
                    letterSpacing = (-0.3).sp,
                )
                Spacer(Modifier.width(8.dp))
                WfChip(badge)
            }
            Text(subtitle, color = WfMuted, fontSize = 11.sp)
        }
        TextButton(onClick = onClose) {
            Text("Back", color = WfCyan, fontSize = 11.sp)
        }
    }
}

@Composable
private fun WfChip(label: String, color: Color = WfMuted) {
    Surface(
        color = color.copy(alpha = 0.14f),
        shape = RoundedCornerShape(999.dp),
    ) {
        Text(
            label.uppercase(),
            color = color,
            fontSize = 8.5.sp,
            fontFamily = FontFamily.Monospace,
            modifier = Modifier.padding(horizontal = 7.dp, vertical = 2.dp),
        )
    }
}

@Composable
private fun WfNotice(message: String, color: Color) {
    if (message.isBlank()) return
    Surface(
        color = color.copy(alpha = 0.12f),
        shape = RoundedCornerShape(10.dp),
        modifier = Modifier.fillMaxWidth(),
    ) {
        Text(
            message,
            color = color,
            fontSize = 10.sp,
            modifier = Modifier.padding(horizontal = 10.dp, vertical = 6.dp),
        )
    }
}

@Composable
private fun WfField(
    label: String,
    value: String,
    onChange: (String) -> Unit,
    modifier: Modifier = Modifier,
    singleLine: Boolean = true,
    minLines: Int = 1,
    maxLines: Int = if (singleLine) 1 else 8,
) {
    OutlinedTextField(
        value = value,
        onValueChange = onChange,
        label = { Text(label, fontSize = 10.sp) },
        singleLine = singleLine,
        minLines = minLines,
        maxLines = maxLines,
        modifier = modifier,
    )
}

@Composable
private fun WfListItem(
    title: String,
    sub: String,
    active: Boolean,
    onClick: () -> Unit,
) {
    Surface(
        color = if (active) WfAccent.copy(alpha = 0.16f) else WfPanel,
        shape = RoundedCornerShape(10.dp),
        modifier = Modifier.fillMaxWidth().clickable(onClick = onClick),
    ) {
        Column(Modifier.padding(horizontal = 10.dp, vertical = 8.dp)) {
            Text(
                title,
                color = WfText,
                fontSize = 11.5.sp,
                fontWeight = FontWeight.Medium,
                maxLines = 2,
                overflow = TextOverflow.Ellipsis,
            )
            Text(
                sub,
                color = WfMuted,
                fontSize = 9.sp,
                fontFamily = FontFamily.Monospace,
                maxLines = 2,
                overflow = TextOverflow.Ellipsis,
            )
        }
    }
}

@Composable
private fun WfSectionTitle(text: String) {
    Text(
        text.uppercase(),
        color = WfMuted,
        fontSize = 9.sp,
        fontFamily = FontFamily.Monospace,
        letterSpacing = 1.2.sp,
        modifier = Modifier.padding(top = 6.dp),
    )
}

@Composable
private fun WfMeetingItemText(item: WfMeetingItem) {
    Column(Modifier.fillMaxWidth().padding(vertical = 3.dp)) {
        Text(item.text, color = WfTextSoft, fontSize = 11.sp, lineHeight = 16.sp)
        val meta = buildList {
            if (item.speaker.isNotBlank()) add(item.speaker)
            if (item.timestamp.isNotBlank()) add(item.timestamp)
            if (item.owner.isNotBlank()) add("owner: ${item.owner}")
            if (item.due.isNotBlank()) add("due: ${item.due}")
            if (item.status.isNotBlank()) add("status: ${item.status}")
            if (item.lifeCommitmentId.isNotBlank()) add("Life: ${item.lifeCommitmentId}")
        }.joinToString(" · ")
        if (meta.isNotBlank()) {
            Text(meta, color = WfMuted, fontSize = 8.5.sp, fontFamily = FontFamily.Monospace)
        }
    }
}

@Composable
internal fun MeetingsScreen(
    baseUrl: String,
    token: String,
    onClose: () -> Unit,
) {
    val scope = rememberCoroutineScope()
    var rows by remember { mutableStateOf<List<WfMeetingSummary>>(emptyList()) }
    var selected by remember { mutableStateOf("") }
    var detail by remember { mutableStateOf<WfMeetingRecord?>(null) }
    var query by remember { mutableStateOf("") }
    var loading by remember { mutableStateOf(false) }
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf("") }
    var notice by remember { mutableStateOf("") }
    var showNew by remember { mutableStateOf(false) }
    var createGoal by remember { mutableStateOf(false) }
    var title by remember { mutableStateOf("") }
    var attendees by remember { mutableStateOf("") }
    var tags by remember { mutableStateOf("") }
    var transcript by remember { mutableStateOf("") }

    fun loadList(rawQuery: String = query) {
        if (loading) return
        loading = true
        error = ""
        scope.launch {
            val res = withContext(Dispatchers.IO) {
                wfFetchMeetings(baseUrl, token, rawQuery)
            }
            loading = false
            if (res.error.isNotBlank()) {
                error = "Meetings: ${res.error}"
            } else {
                rows = res.data ?: emptyList()
                if (selected.isBlank() && rows.isNotEmpty()) selected = rows.first().id
            }
        }
    }

    fun loadDetail(id: String) {
        if (id.isBlank()) {
            detail = null
            return
        }
        scope.launch {
            val res = withContext(Dispatchers.IO) { wfFetchMeeting(baseUrl, token, id) }
            if (res.error.isNotBlank()) {
                error = "Meeting: ${res.error}"
            } else if (res.data != null) {
                detail = res.data
            }
        }
    }

    fun saveMeeting() {
        if (busy) return
        if (transcript.isBlank()) {
            error = "Paste a transcript first."
            return
        }
        busy = true
        error = ""
        scope.launch {
            val res = withContext(Dispatchers.IO) {
                wfCreateMeeting(
                    baseUrl,
                    token,
                    title.trim(),
                    transcript.trim(),
                    attendees.split(",").map { it.trim() }.filter { it.isNotEmpty() },
                    tags.split(",").map { it.trim() }.filter { it.isNotEmpty() },
                )
            }
            busy = false
            if (res.error.isNotBlank()) {
                error = "Save meeting failed: ${res.error}"
            } else {
                val created = res.data
                showNew = false
                title = ""
                attendees = ""
                tags = ""
                transcript = ""
                notice = "Meeting notes saved locally."
                if (created != null) {
                    selected = created.id
                    detail = created
                }
                loadList("")
            }
        }
    }

    fun applyLife() {
        val current = detail ?: return
        if (busy) return
        busy = true
        error = ""
        scope.launch {
            val res = withContext(Dispatchers.IO) {
                wfApplyMeetingToLife(baseUrl, token, current.id, createGoal)
            }
            busy = false
            if (res.error.isNotBlank()) error = "Apply to Life failed: ${res.error}"
            else {
                notice = res.data ?: "Life updated."
                loadDetail(current.id)
            }
        }
    }

    fun exportCalendar() {
        val current = detail ?: return
        if (busy) return
        busy = true
        error = ""
        scope.launch {
            val res = withContext(Dispatchers.IO) {
                wfExportMeetingCalendar(baseUrl, token, current.id)
            }
            busy = false
            if (res.error.isNotBlank()) error = "Calendar export failed: ${res.error}"
            else notice = res.data ?: "Calendar exported."
        }
    }

    LaunchedEffect(baseUrl, token) { loadList("") }
    LaunchedEffect(selected) { if (selected.isNotBlank()) loadDetail(selected) }

    Column(Modifier.fillMaxSize().background(WfBg).padding(18.dp)) {
        WfHeader(
            title = "Meeting Notes",
            subtitle = "Local-first transcripts, decisions, action items and opt-in Life/calendar exports",
            badge = "local only",
            onClose = onClose,
        )
        Spacer(Modifier.height(8.dp))
        WfNotice(error, WfDanger)
        WfNotice(notice, WfSuccess)
        Spacer(Modifier.height(8.dp))
        Row(Modifier.weight(1f).fillMaxWidth()) {
            Column(Modifier.width(300.dp).fillMaxHeight()) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    OutlinedTextField(
                        value = query,
                        onValueChange = { query = it },
                        placeholder = { Text("Search notes...", fontSize = 10.sp) },
                        singleLine = true,
                        modifier = Modifier.weight(1f),
                    )
                    Spacer(Modifier.width(6.dp))
                    TextButton(onClick = { loadList(query) }, enabled = !loading) {
                        Text("Search", color = WfCyan, fontSize = 10.sp)
                    }
                }
                Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    Button(
                        onClick = {
                            showNew = true
                            error = ""
                        },
                        colors = ButtonDefaults.buttonColors(
                            containerColor = WfAccent,
                            contentColor = Color.White,
                        ),
                        modifier = Modifier.weight(1f),
                    ) { Text("New", fontSize = 11.sp) }
                    OutlinedButton(
                        onClick = { loadList("") },
                        enabled = !loading,
                        modifier = Modifier.weight(1f),
                    ) { Text("Refresh", fontSize = 11.sp) }
                }
                Spacer(Modifier.height(6.dp))
                LazyColumn(
                    modifier = Modifier.weight(1f).fillMaxWidth(),
                    verticalArrangement = Arrangement.spacedBy(5.dp),
                ) {
                    items(rows, key = { it.id }) { row ->
                        WfListItem(
                            title = row.title.ifBlank { "Untitled meeting" },
                            sub = "${row.createdAt.take(16).replace('T', ' ')} · decisions ${row.decisions} · open ${row.openActions}",
                            active = selected == row.id,
                            onClick = {
                                selected = row.id
                                showNew = false
                                error = ""
                            },
                        )
                    }
                }
            }
            Spacer(Modifier.width(12.dp))
            Column(
                Modifier
                    .weight(1f)
                    .fillMaxHeight()
                    .verticalScroll(rememberScrollState())
            ) {
                if (showNew) {
                    Text("New meeting note", color = WfText, fontSize = 16.sp, fontWeight = FontWeight.SemiBold)
                    Spacer(Modifier.height(8.dp))
                    WfField("Title", title, { title = it }, Modifier.fillMaxWidth())
                    WfField("Attendees (comma separated)", attendees, { attendees = it }, Modifier.fillMaxWidth())
                    WfField("Tags (comma separated)", tags, { tags = it }, Modifier.fillMaxWidth())
                    Spacer(Modifier.height(6.dp))
                    WfField(
                        "Transcript",
                        transcript,
                        { transcript = it },
                        Modifier.fillMaxWidth().heightIn(min = 180.dp),
                        singleLine = false,
                        minLines = 7,
                        maxLines = 14,
                    )
                    Spacer(Modifier.height(8.dp))
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        Button(
                            onClick = { saveMeeting() },
                            enabled = !busy && transcript.isNotBlank(),
                            colors = ButtonDefaults.buttonColors(
                                containerColor = WfAccent,
                                contentColor = Color.White,
                            ),
                        ) { Text(if (busy) "Saving..." else "Save meeting notes", fontSize = 11.sp) }
                        OutlinedButton(onClick = { showNew = false }) { Text("Cancel", fontSize = 11.sp) }
                    }
                } else {
                    val current = detail
                    if (current == null) {
                        Text(
                            "Select a meeting or create one from a local transcript.",
                            color = WfMuted,
                            fontSize = 12.sp,
                        )
                    } else {
                        Text(
                            current.title.ifBlank { "Untitled meeting" },
                            color = WfText,
                            fontSize = 18.sp,
                            fontWeight = FontWeight.SemiBold,
                        )
                        Text(
                            listOf(
                                current.createdAt.take(16).replace('T', ' '),
                                current.source,
                                current.participants.joinToString(", "),
                                current.tags.joinToString(" ") { "#$it" },
                            ).filter { it.isNotBlank() }.joinToString(" · "),
                            color = WfMuted,
                            fontSize = 9.5.sp,
                            fontFamily = FontFamily.Monospace,
                        )
                        Spacer(Modifier.height(8.dp))
                        Row(
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(8.dp),
                            modifier = Modifier.horizontalScroll(rememberScrollState()),
                        ) {
                            Button(
                                onClick = { applyLife() },
                                enabled = !busy && current.actionItems.isNotEmpty(),
                                colors = ButtonDefaults.buttonColors(
                                    containerColor = WfAccent,
                                    contentColor = Color.White,
                                ),
                            ) { Text(if (busy) "Working..." else "Apply to Life", fontSize = 11.sp) }
                            OutlinedButton(onClick = { exportCalendar() }, enabled = !busy) {
                                Text("Export .ics", fontSize = 11.sp)
                            }
                            Text("Also create goal", color = WfTextSoft, fontSize = 10.sp)
                            Switch(checked = createGoal, onCheckedChange = { createGoal = it })
                            if (current.linkedCommitments.isNotEmpty()) {
                                Text(
                                    "${current.linkedCommitments.size} linked to Life",
                                    color = WfSuccess,
                                    fontSize = 9.5.sp,
                                    fontFamily = FontFamily.Monospace,
                                )
                            }
                        }
                        if (current.summary.isNotBlank()) {
                            WfSectionTitle("Summary")
                            Text(current.summary, color = WfTextSoft, fontSize = 11.5.sp, lineHeight = 17.sp)
                        }
                        if (current.keyPoints.isNotEmpty()) {
                            WfSectionTitle("Key points")
                            current.keyPoints.forEach { point ->
                                Text("• $point", color = WfTextSoft, fontSize = 11.sp, lineHeight = 16.sp)
                            }
                        }
                        if (current.decisions.isNotEmpty()) {
                            WfSectionTitle("Decisions (${current.decisions.size})")
                            current.decisions.forEach { WfMeetingItemText(it) }
                        }
                        if (current.actionItems.isNotEmpty()) {
                            WfSectionTitle("Action items (${current.actionItems.size})")
                            current.actionItems.forEach { WfMeetingItemText(it) }
                        }
                        if (current.followUps.isNotEmpty()) {
                            WfSectionTitle("Follow-ups")
                            current.followUps.forEach { WfMeetingItemText(it) }
                        }
                        if (current.risks.isNotEmpty()) {
                            WfSectionTitle("Risks")
                            current.risks.forEach { WfMeetingItemText(it) }
                        }
                        if (current.quotes.isNotEmpty()) {
                            WfSectionTitle("Quotes")
                            current.quotes.forEach { WfMeetingItemText(it) }
                        }
                        if (current.transcript.isNotBlank()) {
                            WfSectionTitle("Transcript")
                            Text(
                                current.transcript.take(6000),
                                color = WfMuted,
                                fontSize = 9.5.sp,
                                lineHeight = 14.sp,
                                fontFamily = FontFamily.Monospace,
                            )
                        }
                    }
                }
            }
        }
    }
}

@Composable
internal fun PilotScreen(
    baseUrl: String,
    token: String,
    onClose: () -> Unit,
) {
    val scope = rememberCoroutineScope()
    var rows by remember { mutableStateOf<List<WfPilotSessionSummary>>(emptyList()) }
    var driverAvailable by remember { mutableStateOf(false) }
    var selected by remember { mutableStateOf("") }
    var detail by remember { mutableStateOf<WfPilotSession?>(null) }
    var loading by remember { mutableStateOf(false) }
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf("") }
    var notice by remember { mutableStateOf("") }
    var showNew by remember { mutableStateOf(false) }
    var title by remember { mutableStateOf("") }
    var goal by remember { mutableStateOf("") }
    var actionsText by remember { mutableStateOf(WF_SAMPLE_ACTIONS) }
    var live by remember { mutableStateOf(false) }
    var notes by remember { mutableStateOf("") }
    var showAudit by remember { mutableStateOf(false) }
    var audit by remember { mutableStateOf<List<WfPilotAudit>>(emptyList()) }
    var nowMs by remember { mutableStateOf(System.currentTimeMillis()) }

    fun loadList() {
        if (loading) return
        loading = true
        scope.launch {
            val res = withContext(Dispatchers.IO) { wfFetchPilotSessions(baseUrl, token) }
            loading = false
            if (res.error.isNotBlank()) {
                error = "Pilot: ${res.error}"
            } else if (res.data != null) {
                rows = res.data.sessions
                driverAvailable = res.data.driverAvailable
                if (selected.isBlank() && rows.isNotEmpty()) selected = rows.first().id
            }
        }
    }

    fun loadDetail(id: String) {
        if (id.isBlank()) {
            detail = null
            return
        }
        scope.launch {
            val res = withContext(Dispatchers.IO) { wfFetchPilotSession(baseUrl, token, id) }
            if (res.error.isBlank() && res.data != null) detail = res.data
        }
    }

    fun act(label: String, body: JsonObject) {
        if (selected.isBlank() || busy) return
        busy = true
        error = ""
        scope.launch {
            val res = withContext(Dispatchers.IO) {
                wfPilotAction(baseUrl, token, selected, body)
            }
            busy = false
            if (res.error.isNotBlank()) {
                error = "Pilot $label failed: ${res.error}"
            } else {
                notice = res.data ?: "Pilot action completed."
                loadDetail(selected)
                loadList()
            }
        }
    }

    fun createPlan() {
        if (busy) return
        busy = true
        error = ""
        scope.launch {
            val res = withContext(Dispatchers.IO) {
                wfCreatePilotSession(baseUrl, token, title.trim(), goal.trim(), actionsText, live)
            }
            busy = false
            if (res.error.isNotBlank()) {
                error = "Create plan failed: ${res.error}"
            } else {
                val created = res.data
                showNew = false
                title = ""
                goal = ""
                actionsText = WF_SAMPLE_ACTIONS
                live = false
                notice = if (created?.dryRun == true) {
                    "Dry-run plan created. Nothing touches the desktop until a human approves live execution."
                } else {
                    "Live plan created. Every action needs human approval; sensitive actions get a 3-second cancel window."
                }
                if (created != null) {
                    selected = created.id
                    detail = created
                }
                loadList()
            }
        }
    }

    fun loadAudit(id: String) {
        scope.launch {
            val res = withContext(Dispatchers.IO) { wfFetchPilotAudit(baseUrl, token, id) }
            if (res.error.isBlank()) audit = res.data ?: emptyList()
        }
    }

    LaunchedEffect(baseUrl, token) { loadList() }
    LaunchedEffect(Unit) {
        while (true) {
            nowMs = System.currentTimeMillis()
            delay(250)
        }
    }
    LaunchedEffect(selected) {
        if (selected.isBlank()) {
            detail = null
            return@LaunchedEffect
        }
        while (true) {
            val res = withContext(Dispatchers.IO) { wfFetchPilotSession(baseUrl, token, selected) }
            if (res.error.isBlank() && res.data != null) detail = res.data
            delay(2000)
        }
    }

    Column(Modifier.fillMaxSize().background(WfBg).padding(18.dp)) {
        WfHeader(
            title = "Pilot Mode",
            subtitle = "Approval-first desktop plans · dry-run default · 3s cancel window for sensitive actions",
            badge = if (driverAvailable) "driver ready" else "dry-run safe",
            onClose = onClose,
        )
        Spacer(Modifier.height(8.dp))
        WfNotice(error, WfDanger)
        WfNotice(notice, WfSuccess)
        Spacer(Modifier.height(8.dp))
        Row(Modifier.weight(1f).fillMaxWidth()) {
            Column(Modifier.width(300.dp).fillMaxHeight()) {
                Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    Button(
                        onClick = {
                            showNew = true
                            error = ""
                        },
                        colors = ButtonDefaults.buttonColors(
                            containerColor = WfAccent,
                            contentColor = Color.White,
                        ),
                        modifier = Modifier.weight(1f),
                    ) { Text("New plan", fontSize = 11.sp) }
                    OutlinedButton(
                        onClick = { loadList() },
                        enabled = !loading,
                        modifier = Modifier.weight(1f),
                    ) { Text("Refresh", fontSize = 11.sp) }
                }
                Spacer(Modifier.height(6.dp))
                LazyColumn(
                    modifier = Modifier.weight(1f).fillMaxWidth(),
                    verticalArrangement = Arrangement.spacedBy(5.dp),
                ) {
                    items(rows, key = { it.id }) { row ->
                        WfListItem(
                            title = row.title.ifBlank { "Untitled plan" },
                            sub = "${row.status} · ${if (row.dryRun) "dry-run" else "live"} · ${row.updatedAt.take(16).replace('T', ' ')}",
                            active = selected == row.id,
                            onClick = {
                                selected = row.id
                                showNew = false
                                audit = emptyList()
                                showAudit = false
                                error = ""
                            },
                        )
                    }
                }
            }
            Spacer(Modifier.width(12.dp))
            Column(
                Modifier
                    .weight(1f)
                    .fillMaxHeight()
                    .verticalScroll(rememberScrollState())
            ) {
                if (showNew) {
                    Text("New Pilot plan", color = WfText, fontSize = 16.sp, fontWeight = FontWeight.SemiBold)
                    Spacer(Modifier.height(8.dp))
                    WfField("Title", title, { title = it }, Modifier.fillMaxWidth())
                    WfField("Goal", goal, { goal = it }, Modifier.fillMaxWidth())
                    WfField(
                        "Actions JSON",
                        actionsText,
                        { actionsText = it },
                        Modifier.fillMaxWidth().heightIn(min = 160.dp),
                        singleLine = false,
                        minLines = 6,
                        maxLines = 14,
                    )
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Switch(checked = live, onCheckedChange = { live = it })
                        Spacer(Modifier.width(8.dp))
                        Text(
                            "Live mode (local driver; every action still needs human approval)",
                            color = WfTextSoft,
                            fontSize = 10.sp,
                        )
                    }
                    Text(
                        "Credential-like values and blocked apps are refused. Agent tools cannot approve Pilot actions.",
                        color = WfMuted,
                        fontSize = 9.5.sp,
                    )
                    Spacer(Modifier.height(8.dp))
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        Button(
                            onClick = { createPlan() },
                            enabled = !busy,
                            colors = ButtonDefaults.buttonColors(
                                containerColor = WfAccent,
                                contentColor = Color.White,
                            ),
                        ) { Text(if (busy) "Creating..." else "Create plan", fontSize = 11.sp) }
                        OutlinedButton(onClick = { showNew = false }) { Text("Cancel", fontSize = 11.sp) }
                    }
                } else {
                    val current = detail
                    if (current == null) {
                        Text(
                            "Create a dry-run plan to preview exactly what would happen.",
                            color = WfMuted,
                            fontSize = 12.sp,
                        )
                    } else {
                        Text(
                            current.title.ifBlank { "Untitled plan" },
                            color = WfText,
                            fontSize = 18.sp,
                            fontWeight = FontWeight.SemiBold,
                        )
                        Row(
                            horizontalArrangement = Arrangement.spacedBy(6.dp),
                            modifier = Modifier.horizontalScroll(rememberScrollState()),
                        ) {
                            WfChip(current.status, if (current.status == "stopped") WfDanger else WfCyan)
                            WfChip(if (current.dryRun) "DRY-RUN" else "LIVE", WfAccent)
                            WfChip("driver: ${current.driver}")
                            if (current.paused) WfChip("PAUSED", WfWarning)
                            if (current.stopped) WfChip("STOPPED", WfDanger)
                        }
                        if (current.goal.isNotBlank()) {
                            Text(current.goal, color = WfTextSoft, fontSize = 11.5.sp)
                        }
                        if (current.haltedReason.isNotBlank()) {
                            Text(current.haltedReason, color = WfWarning, fontSize = 10.sp)
                        }
                        Spacer(Modifier.height(8.dp))
                        Row(
                            horizontalArrangement = Arrangement.spacedBy(6.dp),
                            modifier = Modifier.horizontalScroll(rememberScrollState()),
                        ) {
                            Button(
                                onClick = { act("stop", buildJsonObject { put("action", "stop") }) },
                                enabled = !busy && !current.stopped,
                                colors = ButtonDefaults.buttonColors(
                                    containerColor = WfDanger.copy(alpha = 0.85f),
                                    contentColor = Color.White,
                                ),
                            ) { Text("Stop", fontSize = 11.sp) }
                            OutlinedButton(
                                onClick = {
                                    val next = if (current.paused) "resume" else "pause"
                                    act(next, buildJsonObject { put("action", next) })
                                },
                                enabled = !busy && !current.stopped,
                            ) { Text(if (current.paused) "Resume" else "Pause", fontSize = 11.sp) }
                            OutlinedButton(
                                onClick = { act("preview", buildJsonObject { put("action", "preview") }) },
                                enabled = !busy,
                            ) { Text("Preview", fontSize = 11.sp) }
                            Button(
                                onClick = { act("run", buildJsonObject { put("action", "run") }) },
                                enabled = !busy && !current.stopped && !current.paused,
                                colors = ButtonDefaults.buttonColors(
                                    containerColor = WfAccent,
                                    contentColor = Color.White,
                                ),
                            ) {
                                Text(if (current.dryRun) "Simulate run" else "Run approved", fontSize = 11.sp)
                            }
                            OutlinedButton(
                                onClick = { act("undo", buildJsonObject { put("action", "undo") }) },
                                enabled = !busy,
                            ) { Text("Undo last", fontSize = 11.sp) }
                            OutlinedButton(
                                onClick = {
                                    showAudit = !showAudit
                                    if (showAudit) loadAudit(current.id)
                                },
                                enabled = !busy,
                            ) { Text(if (showAudit) "Hide audit" else "Audit", fontSize = 11.sp) }
                        }

                        WfSectionTitle("Approvals (${current.approvals.size})")
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            OutlinedTextField(
                                value = notes,
                                onValueChange = { notes = it },
                                placeholder = { Text("Optional note for approve / deny / request", fontSize = 10.sp) },
                                singleLine = true,
                                modifier = Modifier.weight(1f),
                            )
                            Spacer(Modifier.width(6.dp))
                            OutlinedButton(
                                onClick = {
                                    act(
                                        "request sequence",
                                        buildJsonObject {
                                            put("action", "request")
                                            put("sequence", true)
                                            put("notes", notes.trim())
                                        },
                                    )
                                },
                                enabled = !busy && !current.stopped && !current.paused,
                            ) { Text("Request sequence", fontSize = 10.sp) }
                        }
                        if (current.approvals.isEmpty()) {
                            Text(
                                "No approval requests yet. Agents cannot approve Pilot actions.",
                                color = WfMuted,
                                fontSize = 10.sp,
                            )
                        }
                        current.approvals.forEach { approval ->
                            Card(
                                colors = CardDefaults.cardColors(containerColor = WfPanel),
                                shape = RoundedCornerShape(10.dp),
                                modifier = Modifier.fillMaxWidth().padding(top = 6.dp),
                            ) {
                                Column(Modifier.padding(10.dp)) {
                                    Row(
                                        verticalAlignment = Alignment.CenterVertically,
                                        horizontalArrangement = Arrangement.spacedBy(6.dp),
                                        modifier = Modifier.horizontalScroll(rememberScrollState()),
                                    ) {
                                        Text(
                                            approval.id,
                                            color = WfText,
                                            fontSize = 10.sp,
                                            fontFamily = FontFamily.Monospace,
                                        )
                                        WfChip(
                                            approval.status,
                                            when (approval.status) {
                                                "requested" -> WfCyan
                                                "countdown", "approved" -> WfWarning
                                                "cancelled", "denied" -> WfDanger
                                                else -> WfMuted
                                            },
                                        )
                                        Text(
                                            "${approval.scope} · ${approval.actionIds.joinToString(", ")}",
                                            color = WfMuted,
                                            fontSize = 9.sp,
                                            fontFamily = FontFamily.Monospace,
                                        )
                                    }
                                    if (approval.status == "countdown") {
                                        val remaining = maxOf(
                                            0.0,
                                            approval.executeAfter - nowMs / 1000.0,
                                        )
                                        Text(
                                            if (remaining > 0.0) {
                                                "Cancel window: ${"%.1f".format(remaining)}s"
                                            } else {
                                                "Ready to run"
                                            },
                                            color = WfWarning,
                                            fontSize = 10.sp,
                                            fontFamily = FontFamily.Monospace,
                                        )
                                    }
                                    if (approval.notes.isNotBlank()) {
                                        Text(approval.notes, color = WfTextSoft, fontSize = 10.sp)
                                    }
                                    Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                                        if (approval.status == "requested") {
                                            Button(
                                                onClick = {
                                                    act(
                                                        "approve",
                                                        buildJsonObject {
                                                            put("action", "approve")
                                                            put("approval_id", approval.id)
                                                            put("approver", "user")
                                                            put("notes", notes.trim())
                                                        },
                                                    )
                                                },
                                                enabled = !busy,
                                                colors = ButtonDefaults.buttonColors(
                                                    containerColor = WfAccent,
                                                    contentColor = Color.White,
                                                ),
                                            ) { Text("Approve", fontSize = 10.sp) }
                                            OutlinedButton(
                                                onClick = {
                                                    act(
                                                        "deny",
                                                        buildJsonObject {
                                                            put("action", "deny")
                                                            put("approval_id", approval.id)
                                                            put("approver", "user")
                                                            put("notes", notes.trim())
                                                        },
                                                    )
                                                },
                                                enabled = !busy,
                                            ) { Text("Deny", color = WfDanger, fontSize = 10.sp) }
                                        }
                                        if (approval.status in listOf("requested", "approved", "countdown")) {
                                            OutlinedButton(
                                                onClick = {
                                                    act(
                                                        "cancel",
                                                        buildJsonObject {
                                                            put("action", "cancel")
                                                            put("approval_id", approval.id)
                                                            put("reason", "cancelled from desktop")
                                                        },
                                                    )
                                                },
                                                enabled = !busy,
                                            ) {
                                                Text(
                                                    if (approval.status == "countdown") "Cancel countdown" else "Cancel",
                                                    color = WfDanger,
                                                    fontSize = 10.sp,
                                                )
                                            }
                                        }
                                    }
                                }
                            }
                        }

                        WfSectionTitle("Actions (${current.actions.size})")
                        current.actions.forEach { action ->
                            Card(
                                colors = CardDefaults.cardColors(containerColor = WfPanel),
                                shape = RoundedCornerShape(10.dp),
                                modifier = Modifier.fillMaxWidth().padding(top = 6.dp),
                            ) {
                                Column(Modifier.padding(10.dp)) {
                                    Row(
                                        verticalAlignment = Alignment.CenterVertically,
                                        horizontalArrangement = Arrangement.spacedBy(6.dp),
                                        modifier = Modifier.horizontalScroll(rememberScrollState()),
                                    ) {
                                        Text(
                                            action.id,
                                            color = WfText,
                                            fontSize = 10.sp,
                                            fontFamily = FontFamily.Monospace,
                                        )
                                        Text(
                                            action.kind,
                                            color = WfCyan,
                                            fontSize = 10.sp,
                                            fontFamily = FontFamily.Monospace,
                                        )
                                        WfChip(
                                            action.risk,
                                            if (action.risk == "sensitive") WfDanger else WfWarning,
                                        )
                                        if (action.requiresCountdown) WfChip("3s cancel", WfWarning)
                                        WfChip("approval: ${action.approval.status}")
                                        WfChip("execution: ${action.execution.status}")
                                    }
                                    Text(action.description, color = WfTextSoft, fontSize = 11.sp)
                                    if (action.execution.undoAvailable) {
                                        Text("Undo available", color = WfMuted, fontSize = 9.sp)
                                    }
                                    val canRequest =
                                        !current.stopped && !current.paused &&
                                            action.approval.status !in listOf("requested", "approved", "countdown") &&
                                            action.execution.status !in listOf("executed", "dry_run", "undone")
                                    if (canRequest) {
                                        OutlinedButton(
                                            onClick = {
                                                act(
                                                    "request ${action.id}",
                                                    buildJsonObject {
                                                        put("action", "request")
                                                        put("action_id", action.id)
                                                        put("notes", notes.trim())
                                                    },
                                                )
                                            },
                                            enabled = !busy,
                                        ) { Text("Request approval", fontSize = 10.sp) }
                                    }
                                }
                            }
                        }

                        if (showAudit) {
                            WfSectionTitle("Audit (${audit.size})")
                            if (audit.isEmpty()) {
                                Text("No audit events yet.", color = WfMuted, fontSize = 10.sp)
                            }
                            audit.forEach { entry ->
                                Text(
                                    "${entry.time} ${entry.event} ${entry.actor} ${entry.detail}",
                                    color = WfMuted,
                                    fontSize = 9.sp,
                                    fontFamily = FontFamily.Monospace,
                                )
                            }
                        }
                    }
                }
            }
        }
    }
}

@Composable
internal fun ReviewsScreen(
    baseUrl: String,
    token: String,
    onClose: () -> Unit,
) {
    var tab by remember { mutableStateOf("design") }
    Column(Modifier.fillMaxSize().background(WfBg).padding(18.dp)) {
        WfHeader(
            title = "Reviews",
            subtitle = "Human review cards for Design Review variants and isolated coding-fleet worktrees",
            badge = "explicit approval",
            onClose = onClose,
        )
        Spacer(Modifier.height(8.dp))
        Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            Button(
                onClick = { tab = "design" },
                colors = ButtonDefaults.buttonColors(
                    containerColor = if (tab == "design") WfAccent else WfPanelRaised,
                    contentColor = if (tab == "design") Color.White else WfTextSoft,
                ),
            ) { Text("Design Review", fontSize = 11.sp) }
            Button(
                onClick = { tab = "fleet" },
                colors = ButtonDefaults.buttonColors(
                    containerColor = if (tab == "fleet") WfAccent else WfPanelRaised,
                    contentColor = if (tab == "fleet") Color.White else WfTextSoft,
                ),
            ) { Text("Coding Fleet", fontSize = 11.sp) }
        }
        Spacer(Modifier.height(8.dp))
        if (tab == "design") {
            WfDesignReviewTab(baseUrl, token, Modifier.weight(1f).fillMaxWidth())
        } else {
            WfFleetTab(baseUrl, token, Modifier.weight(1f).fillMaxWidth())
        }
    }
}

@Composable
private fun WfDesignReviewTab(baseUrl: String, token: String, modifier: Modifier = Modifier) {
    val scope = rememberCoroutineScope()
    var rows by remember { mutableStateOf<List<WfDesignSummary>>(emptyList()) }
    var selected by remember { mutableStateOf("") }
    var detail by remember { mutableStateOf<WfDesignReviewDetail?>(null) }
    var loading by remember { mutableStateOf(false) }
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf("") }
    var notice by remember { mutableStateOf("") }
    var showNew by remember { mutableStateOf(false) }
    var title by remember { mutableStateOf("") }
    var brief by remember { mutableStateOf("") }
    var variantsText by remember { mutableStateOf(WF_SAMPLE_VARIANTS) }
    var selectedVariantId by remember { mutableStateOf("") }
    var commentText by remember { mutableStateOf("") }
    var approvalNotes by remember { mutableStateOf("") }

    fun loadList() {
        if (loading) return
        loading = true
        scope.launch {
            val res = withContext(Dispatchers.IO) { wfFetchDesignReviews(baseUrl, token) }
            loading = false
            if (res.error.isNotBlank()) error = "Design reviews: ${res.error}"
            else {
                rows = res.data ?: emptyList()
                if (selected.isBlank() && rows.isNotEmpty()) selected = rows.first().id
            }
        }
    }

    fun loadDetail(id: String, resetSelection: Boolean = false) {
        if (id.isBlank()) {
            detail = null
            return
        }
        scope.launch {
            val res = withContext(Dispatchers.IO) { wfFetchDesignReview(baseUrl, token, id) }
            if (res.error.isNotBlank()) {
                error = "Design review: ${res.error}"
            } else if (res.data != null) {
                detail = res.data
                val session = res.data.session
                if (resetSelection || session.variants.none { it.id == selectedVariantId }) {
                    selectedVariantId = session.selectedVariant.ifBlank {
                        session.variants.firstOrNull()?.id.orEmpty()
                    }
                }
                commentText = ""
                approvalNotes = ""
            }
        }
    }

    fun act(label: String, body: JsonObject) {
        val current = detail?.session ?: return
        if (busy) return
        busy = true
        error = ""
        scope.launch {
            val res = withContext(Dispatchers.IO) {
                wfDesignReviewAction(baseUrl, token, current.id, body)
            }
            busy = false
            if (res.error.isNotBlank()) {
                error = "Design review $label failed: ${res.error}"
            } else {
                notice = "Design review updated."
                loadDetail(current.id)
                loadList()
            }
        }
    }

    fun createReview() {
        if (busy) return
        busy = true
        error = ""
        scope.launch {
            val res = withContext(Dispatchers.IO) {
                wfCreateDesignReview(baseUrl, token, title.trim(), brief.trim(), variantsText)
            }
            busy = false
            if (res.error.isNotBlank()) {
                error = "Create design review failed: ${res.error}"
            } else {
                val created = res.data
                showNew = false
                title = ""
                brief = ""
                variantsText = WF_SAMPLE_VARIANTS
                notice = "Design review created. Compare variants and approve one."
                if (created != null) {
                    selected = created.id
                    selectedVariantId = created.variants.firstOrNull()?.id.orEmpty()
                    loadDetail(created.id, resetSelection = true)
                }
                loadList()
            }
        }
    }

    LaunchedEffect(baseUrl, token) { loadList() }
    LaunchedEffect(selected) { if (selected.isNotBlank()) loadDetail(selected, resetSelection = true) }

    Column(modifier) {
        WfNotice(error, WfDanger)
        WfNotice(notice, WfSuccess)
        Spacer(Modifier.height(6.dp))
        Row(Modifier.weight(1f).fillMaxWidth()) {
            Column(Modifier.width(270.dp).fillMaxHeight()) {
                Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    Button(
                        onClick = {
                            showNew = true
                            error = ""
                        },
                        colors = ButtonDefaults.buttonColors(
                            containerColor = WfAccent,
                            contentColor = Color.White,
                        ),
                        modifier = Modifier.weight(1f),
                    ) { Text("New review", fontSize = 11.sp) }
                    OutlinedButton(
                        onClick = { loadList() },
                        enabled = !loading,
                        modifier = Modifier.weight(1f),
                    ) { Text("Refresh", fontSize = 11.sp) }
                }
                Spacer(Modifier.height(6.dp))
                LazyColumn(
                    modifier = Modifier.weight(1f).fillMaxWidth(),
                    verticalArrangement = Arrangement.spacedBy(5.dp),
                ) {
                    items(rows, key = { it.id }) { row ->
                        WfListItem(
                            title = row.title.ifBlank { "Untitled review" },
                            sub = "${row.status} · ${row.variants} variants · ${row.comments} comments",
                            active = selected == row.id,
                            onClick = {
                                selected = row.id
                                showNew = false
                                error = ""
                            },
                        )
                    }
                }
            }
            Spacer(Modifier.width(12.dp))
            Column(
                Modifier
                    .weight(1f)
                    .fillMaxHeight()
                    .verticalScroll(rememberScrollState())
            ) {
                if (showNew) {
                    Text("New Design Review", color = WfText, fontSize = 16.sp, fontWeight = FontWeight.SemiBold)
                    Spacer(Modifier.height(8.dp))
                    WfField("Title", title, { title = it }, Modifier.fillMaxWidth())
                    WfField("Brief", brief, { brief = it }, Modifier.fillMaxWidth())
                    WfField(
                        "Variants JSON",
                        variantsText,
                        { variantsText = it },
                        Modifier.fillMaxWidth().heightIn(min = 200.dp),
                        singleLine = false,
                        minLines = 8,
                        maxLines = 18,
                    )
                    Text(
                        "Previews are sandboxed previews: no scripts, network or same-origin access.",
                        color = WfMuted,
                        fontSize = 9.5.sp,
                    )
                    Spacer(Modifier.height(8.dp))
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        Button(
                            onClick = { createReview() },
                            enabled = !busy,
                            colors = ButtonDefaults.buttonColors(
                                containerColor = WfAccent,
                                contentColor = Color.White,
                            ),
                        ) { Text(if (busy) "Creating..." else "Create review", fontSize = 11.sp) }
                        OutlinedButton(onClick = { showNew = false }) { Text("Cancel", fontSize = 11.sp) }
                    }
                } else {
                    val detailData = detail
                    val session = detailData?.session
                    if (session == null) {
                        Text(
                            "Create a review with 2-6 HTML variants to compare and approve.",
                            color = WfMuted,
                            fontSize = 12.sp,
                        )
                    } else {
                        Text(session.title, color = WfText, fontSize = 18.sp, fontWeight = FontWeight.SemiBold)
                        Row(
                            horizontalArrangement = Arrangement.spacedBy(6.dp),
                            modifier = Modifier.horizontalScroll(rememberScrollState()),
                        ) {
                            WfChip(session.status, if (session.status == "approved") WfSuccess else WfCyan)
                            WfChip("${session.variants.size} variants")
                            WfChip("updated ${session.updatedAt.take(16).replace('T', ' ')}")
                        }
                        if (session.brief.isNotBlank()) {
                            Text(session.brief, color = WfTextSoft, fontSize = 11.5.sp)
                        }
                        val decision = detailData.decision
                        if (session.status == "approved" && decision != null) {
                            Card(
                                colors = CardDefaults.cardColors(containerColor = WfSuccess.copy(alpha = 0.12f)),
                                modifier = Modifier.fillMaxWidth().padding(top = 6.dp),
                            ) {
                                Column(Modifier.padding(10.dp)) {
                                    Text(
                                        "Approved: ${decision.selectedName}",
                                        color = WfText,
                                        fontSize = 11.5.sp,
                                        fontWeight = FontWeight.Medium,
                                    )
                                    Text(
                                        "by ${decision.approvedBy} at ${decision.approvedAt}" +
                                            if (decision.notes.isNotBlank()) " · ${decision.notes}" else "",
                                        color = WfTextSoft,
                                        fontSize = 10.sp,
                                    )
                                }
                            }
                        } else {
                            WfSectionTitle("Selected variant")
                            Text(
                                session.variants.firstOrNull { it.id == selectedVariantId }?.name
                                    ?: "Choose a variant below",
                                color = WfText,
                                fontSize = 12.sp,
                                fontWeight = FontWeight.Medium,
                            )
                            Row(verticalAlignment = Alignment.CenterVertically) {
                                OutlinedTextField(
                                    value = commentText,
                                    onValueChange = { commentText = it },
                                    placeholder = { Text("Comment on the selected variant...", fontSize = 10.sp) },
                                    singleLine = true,
                                    modifier = Modifier.weight(1f),
                                )
                                Spacer(Modifier.width(6.dp))
                                OutlinedButton(
                                    onClick = {
                                        act(
                                            "comment",
                                            buildJsonObject {
                                                put("action", "comment")
                                                put("variant_id", selectedVariantId)
                                                put("text", commentText.trim())
                                            },
                                        )
                                    },
                                    enabled = !busy && selectedVariantId.isNotBlank() && commentText.isNotBlank(),
                                ) { Text("Comment", fontSize = 10.sp) }
                            }
                            Row(verticalAlignment = Alignment.CenterVertically) {
                                OutlinedTextField(
                                    value = approvalNotes,
                                    onValueChange = { approvalNotes = it },
                                    placeholder = { Text("Optional approval notes", fontSize = 10.sp) },
                                    singleLine = true,
                                    modifier = Modifier.weight(1f),
                                )
                                Spacer(Modifier.width(6.dp))
                                Button(
                                    onClick = {
                                        act(
                                            "approve",
                                            buildJsonObject {
                                                put("action", "approve")
                                                put("variant_id", selectedVariantId)
                                                put("notes", approvalNotes.trim())
                                            },
                                        )
                                    },
                                    enabled = !busy && selectedVariantId.isNotBlank(),
                                    colors = ButtonDefaults.buttonColors(
                                        containerColor = WfAccent,
                                        contentColor = Color.White,
                                    ),
                                ) { Text("Approve selected", fontSize = 10.sp) }
                            }
                        }
                        session.variants.forEach { variant ->
                            val selectedNow = variant.id == selectedVariantId
                            Card(
                                colors = CardDefaults.cardColors(
                                    containerColor = if (selectedNow) WfAccent.copy(alpha = 0.12f) else WfPanel
                                ),
                                shape = RoundedCornerShape(10.dp),
                                modifier = Modifier.fillMaxWidth().padding(top = 8.dp),
                            ) {
                                Column(Modifier.padding(10.dp)) {
                                    Row(verticalAlignment = Alignment.CenterVertically) {
                                        Text(
                                            variant.name,
                                            color = WfText,
                                            fontSize = 12.sp,
                                            fontWeight = FontWeight.Medium,
                                            modifier = Modifier.weight(1f),
                                        )
                                        if (selectedNow) WfChip("selected", WfAccent)
                                        if (session.status == "open") {
                                            TextButton(
                                                onClick = {
                                                    selectedVariantId = variant.id
                                                    commentText = ""
                                                },
                                            ) {
                                                Text(
                                                    if (selectedNow) "Selected" else "Select",
                                                    color = WfCyan,
                                                    fontSize = 10.sp,
                                                )
                                            }
                                        }
                                    }
                                    Text(
                                        "${variant.id} · rev ${variant.revision}",
                                        color = WfMuted,
                                        fontSize = 8.5.sp,
                                        fontFamily = FontFamily.Monospace,
                                    )
                                    if (variant.description.isNotBlank()) {
                                        Text(variant.description, color = WfTextSoft, fontSize = 10.5.sp)
                                    }
                                    if (variant.notes.isNotBlank()) {
                                        Text(variant.notes, color = WfMuted, fontSize = 10.sp)
                                    }
                                    Spacer(Modifier.height(4.dp))
                                    Surface(
                                        color = WfBg,
                                        shape = RoundedCornerShape(8.dp),
                                        modifier = Modifier.fillMaxWidth().heightIn(max = 150.dp),
                                    ) {
                                        Text(
                                            variant.html.take(1600),
                                            color = WfTextSoft,
                                            fontSize = 8.5.sp,
                                            lineHeight = 12.sp,
                                            fontFamily = FontFamily.Monospace,
                                            modifier = Modifier.padding(8.dp),
                                        )
                                    }
                                    val comments = session.comments.filter { it.variantId == variant.id }
                                    if (comments.isNotEmpty()) {
                                        Spacer(Modifier.height(4.dp))
                                        comments.forEach { comment ->
                                            Text(
                                                "${comment.author}: ${comment.text}",
                                                color = WfTextSoft,
                                                fontSize = 10.sp,
                                            )
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun WfFleetTab(baseUrl: String, token: String, modifier: Modifier = Modifier) {
    val scope = rememberCoroutineScope()
    var rows by remember { mutableStateOf<List<WfFleetSummary>>(emptyList()) }
    var doctorOk by remember { mutableStateOf(true) }
    var repoRoot by remember { mutableStateOf("") }
    var selected by remember { mutableStateOf("") }
    var detail by remember { mutableStateOf<WfFleetSession?>(null) }
    var loading by remember { mutableStateOf(false) }
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf("") }
    var notice by remember { mutableStateOf("") }
    var showNew by remember { mutableStateOf(false) }
    var title by remember { mutableStateOf("") }
    var agent by remember { mutableStateOf("opencode") }
    var prompt by remember { mutableStateOf("") }
    var baseRef by remember { mutableStateOf("HEAD") }
    var testCommand by remember { mutableStateOf("") }
    var reviewNote by remember { mutableStateOf("") }
    var armedApply by remember { mutableStateOf(false) }
    var armedCleanup by remember { mutableStateOf(false) }

    fun loadList() {
        if (loading) return
        loading = true
        scope.launch {
            val res = withContext(Dispatchers.IO) { wfFetchFleetSessions(baseUrl, token) }
            loading = false
            if (res.error.isNotBlank()) error = "Fleet: ${res.error}"
            else if (res.data != null) {
                rows = res.data.sessions
                doctorOk = res.data.doctorOk
                repoRoot = res.data.repoRoot
                if (selected.isBlank() && rows.isNotEmpty()) selected = rows.first().id
            }
        }
    }

    fun loadDetail(id: String) {
        if (id.isBlank()) {
            detail = null
            return
        }
        scope.launch {
            val res = withContext(Dispatchers.IO) { wfFetchFleetSession(baseUrl, token, id) }
            if (res.error.isNotBlank()) error = "Fleet session: ${res.error}"
            else if (res.data != null) detail = res.data
        }
    }

    fun act(label: String, body: JsonObject) {
        val current = detail ?: return
        if (busy) return
        busy = true
        error = ""
        scope.launch {
            val res = withContext(Dispatchers.IO) {
                wfFleetAction(baseUrl, token, current.id, body)
            }
            busy = false
            if (res.error.isNotBlank()) {
                error = "Fleet $label failed: ${res.error}"
            } else {
                notice = res.data ?: "Fleet action completed."
                loadDetail(current.id)
                loadList()
            }
        }
    }

    fun createSession() {
        if (busy) return
        if (title.isBlank()) {
            error = "Title is required."
            return
        }
        busy = true
        error = ""
        scope.launch {
            val res = withContext(Dispatchers.IO) {
                wfCreateFleetSession(baseUrl, token, title.trim(), agent.trim(), prompt.trim(), baseRef.trim())
            }
            busy = false
            if (res.error.isNotBlank()) {
                error = "Create fleet session failed: ${res.error}"
            } else {
                val created = res.data
                showNew = false
                title = ""
                agent = "opencode"
                prompt = ""
                baseRef = "HEAD"
                notice = "Created worktree session. Work there with your coding agent, then capture a card."
                if (created != null) {
                    selected = created.id
                    detail = created
                }
                loadList()
            }
        }
    }

    LaunchedEffect(baseUrl, token) { loadList() }
    LaunchedEffect(selected) {
        if (selected.isNotBlank()) {
            loadDetail(selected)
        } else {
            detail = null
        }
        armedApply = false
        armedCleanup = false
        reviewNote = ""
    }

    Column(modifier) {
        WfNotice(error, WfDanger)
        WfNotice(notice, WfSuccess)
        Spacer(Modifier.height(6.dp))
        Row(Modifier.weight(1f).fillMaxWidth()) {
            Column(Modifier.width(280.dp).fillMaxHeight()) {
                Text(
                    "git: ${if (doctorOk) "ready" else "missing"} · ${repoRoot.ifBlank { "repository" }}",
                    color = WfMuted,
                    fontSize = 8.5.sp,
                    fontFamily = FontFamily.Monospace,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
                Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    Button(
                        onClick = {
                            showNew = true
                            error = ""
                        },
                        colors = ButtonDefaults.buttonColors(
                            containerColor = WfAccent,
                            contentColor = Color.White,
                        ),
                        modifier = Modifier.weight(1f),
                    ) { Text("New session", fontSize = 11.sp) }
                    OutlinedButton(
                        onClick = {
                            loadList()
                            if (selected.isNotBlank()) loadDetail(selected)
                        },
                        enabled = !loading,
                        modifier = Modifier.weight(1f),
                    ) { Text("Refresh", fontSize = 11.sp) }
                }
                Spacer(Modifier.height(6.dp))
                LazyColumn(
                    modifier = Modifier.weight(1f).fillMaxWidth(),
                    verticalArrangement = Arrangement.spacedBy(5.dp),
                ) {
                    items(rows, key = { it.id }) { row ->
                        WfListItem(
                            title = row.title.ifBlank { "Untitled session" },
                            sub = "${row.status} · approval ${row.approval} · files ${row.changedFiles} · tests ${
                                when (row.testsPassed) {
                                    true -> "pass"
                                    false -> "fail"
                                    null -> "none"
                                }
                            }",
                            active = selected == row.id,
                            onClick = {
                                selected = row.id
                                showNew = false
                                error = ""
                            },
                        )
                    }
                }
            }
            Spacer(Modifier.width(12.dp))
            Column(
                Modifier
                    .weight(1f)
                    .fillMaxHeight()
                    .verticalScroll(rememberScrollState())
            ) {
                if (showNew) {
                    Text("New coding-fleet session", color = WfText, fontSize = 16.sp, fontWeight = FontWeight.SemiBold)
                    Spacer(Modifier.height(8.dp))
                    WfField("Title", title, { title = it }, Modifier.fillMaxWidth())
                    WfField("Agent", agent, { agent = it }, Modifier.fillMaxWidth())
                    WfField("Base ref", baseRef, { baseRef = it }, Modifier.fillMaxWidth())
                    WfField(
                        "Handoff prompt",
                        prompt,
                        { prompt = it },
                        Modifier.fillMaxWidth().heightIn(min = 100.dp),
                        singleLine = false,
                        minLines = 3,
                        maxLines = 7,
                    )
                    Spacer(Modifier.height(8.dp))
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        Button(
                            onClick = { createSession() },
                            enabled = !busy,
                            colors = ButtonDefaults.buttonColors(
                                containerColor = WfAccent,
                                contentColor = Color.White,
                            ),
                        ) { Text(if (busy) "Creating..." else "Create worktree session", fontSize = 11.sp) }
                        OutlinedButton(onClick = { showNew = false }) { Text("Cancel", fontSize = 11.sp) }
                    }
                } else {
                    val current = detail
                    if (current == null) {
                        Text(
                            "Create a session to get a detached git worktree and a human-reviewable card.",
                            color = WfMuted,
                            fontSize = 12.sp,
                        )
                    } else {
                        Text(current.title, color = WfText, fontSize = 18.sp, fontWeight = FontWeight.SemiBold)
                        Row(
                            horizontalArrangement = Arrangement.spacedBy(6.dp),
                            modifier = Modifier.horizontalScroll(rememberScrollState()),
                        ) {
                            WfChip(current.status, if (current.status == "applied") WfSuccess else WfCyan)
                            WfChip("approval: ${current.approvalStatus}")
                            WfChip(current.agent)
                            WfChip("base ${current.baseCommit.take(12)}")
                            if (current.card != null) {
                                WfChip(
                                    "tests: ${if (current.card.testPassed) "pass" else "fail/none"}",
                                    if (current.card.testPassed) WfSuccess else WfDanger,
                                )
                            }
                        }
                        if (current.worktree.isNotBlank()) {
                            Text(
                                "worktree: ${current.worktree}",
                                color = WfMuted,
                                fontSize = 9.sp,
                                fontFamily = FontFamily.Monospace,
                            )
                        }
                        Spacer(Modifier.height(6.dp))
                        Row(
                            horizontalArrangement = Arrangement.spacedBy(6.dp),
                            modifier = Modifier.horizontalScroll(rememberScrollState()),
                        ) {
                            OutlinedButton(
                                onClick = {
                                    act("stop", buildJsonObject { put("action", "stop"); put("reason", "stopped from desktop") })
                                },
                                enabled = !busy && current.status != "stopped",
                            ) { Text("Stop", color = WfDanger, fontSize = 10.sp) }
                        }
                        if (current.status != "stopped") {
                            Row(verticalAlignment = Alignment.CenterVertically) {
                                OutlinedTextField(
                                    value = testCommand,
                                    onValueChange = { testCommand = it },
                                    placeholder = { Text("Test command (e.g. python -m unittest), optional", fontSize = 10.sp) },
                                    singleLine = true,
                                    modifier = Modifier.weight(1f),
                                )
                                Spacer(Modifier.width(6.dp))
                                OutlinedButton(
                                    onClick = {
                                        act(
                                            "card",
                                            buildJsonObject {
                                                put("action", "card")
                                                if (testCommand.isNotBlank()) put("test_command", testCommand.trim())
                                            },
                                        )
                                    },
                                    enabled = !busy,
                                ) { Text(if (busy) "Capturing..." else "Capture card", fontSize = 10.sp) }
                            }
                            Text(
                                "Capture refreshes changed files, bounded diff, tests and screenshots. New material resets approval.",
                                color = WfMuted,
                                fontSize = 9.sp,
                            )
                        }
                        val card = current.card
                        if (card != null) {
                            Card(
                                colors = CardDefaults.cardColors(containerColor = WfPanel),
                                shape = RoundedCornerShape(10.dp),
                                modifier = Modifier.fillMaxWidth().padding(top = 6.dp),
                            ) {
                                Column(Modifier.padding(10.dp)) {
                                    Text(
                                        "HUMAN DECISION",
                                        color = WfCyan,
                                        fontSize = 8.5.sp,
                                        fontFamily = FontFamily.Monospace,
                                    )
                                    Text(
                                        "${card.changedFiles.size} changed file(s) · tests ${if (card.testPassed) "passed" else "not passing"}",
                                        color = WfText,
                                        fontSize = 11.5.sp,
                                        fontWeight = FontWeight.Medium,
                                    )
                                    OutlinedTextField(
                                        value = reviewNote,
                                        onValueChange = { reviewNote = it },
                                        placeholder = { Text("Optional review note", fontSize = 10.sp) },
                                        singleLine = true,
                                        modifier = Modifier.fillMaxWidth(),
                                    )
                                    Row(
                                        horizontalArrangement = Arrangement.spacedBy(6.dp),
                                        modifier = Modifier.horizontalScroll(rememberScrollState()),
                                    ) {
                                        if (current.status != "stopped") {
                                            Button(
                                                onClick = {
                                                    act(
                                                        "approve",
                                                        buildJsonObject {
                                                            put("action", "approve")
                                                            put("approver", "user")
                                                            put("notes", reviewNote.trim())
                                                        },
                                                    )
                                                },
                                                enabled = !busy && card.testPassed &&
                                                    current.approvalStatus != "approved" &&
                                                    current.status != "applied",
                                                colors = ButtonDefaults.buttonColors(
                                                    containerColor = WfAccent,
                                                    contentColor = Color.White,
                                                ),
                                            ) { Text("Approve", fontSize = 10.sp) }
                                            OutlinedButton(
                                                onClick = {
                                                    act(
                                                        "deny",
                                                        buildJsonObject {
                                                            put("action", "deny")
                                                            put("approver", "user")
                                                            put("notes", reviewNote.trim())
                                                        },
                                                    )
                                                },
                                                enabled = !busy && current.status != "applied",
                                            ) { Text("Deny", fontSize = 10.sp) }
                                        }
                                        if (armedApply) {
                                            Button(
                                                onClick = {
                                                    armedApply = false
                                                    act(
                                                        "apply",
                                                        buildJsonObject {
                                                            put("action", "apply")
                                                            put("confirm", true)
                                                        },
                                                    )
                                                },
                                                enabled = !busy,
                                                colors = ButtonDefaults.buttonColors(
                                                    containerColor = WfDanger,
                                                    contentColor = Color.White,
                                                ),
                                            ) { Text("Confirm apply to main tree", fontSize = 10.sp) }
                                            OutlinedButton(onClick = { armedApply = false }) {
                                                Text("Cancel", fontSize = 10.sp)
                                            }
                                        } else {
                                            OutlinedButton(
                                                onClick = { armedApply = true },
                                                enabled = !busy &&
                                                    current.approvalStatus == "approved" &&
                                                    current.status != "applied",
                                            ) { Text("Apply approved diff", fontSize = 10.sp) }
                                        }
                                    }
                                }
                            }
                            if (current.status == "applied") {
                                WfNotice(
                                    "Applied to the main working tree at ${current.appliedAt}. Review and commit manually.",
                                    WfSuccess,
                                )
                            }
                            WfSectionTitle("Changed files (${card.changedFiles.size})")
                            card.changedFiles.forEach { path ->
                                Text(
                                    "• $path",
                                    color = WfTextSoft,
                                    fontSize = 10.sp,
                                    fontFamily = FontFamily.Monospace,
                                )
                            }
                            if (card.diffStat.isNotBlank()) {
                                Text(
                                    card.diffStat,
                                    color = WfMuted,
                                    fontSize = 9.sp,
                                    fontFamily = FontFamily.Monospace,
                                )
                            }
                            WfSectionTitle("Tests")
                            val tests = card.tests
                            if (tests != null) {
                                Text(
                                    "${tests.commandText} → exit ${tests.exitCode}",
                                    color = WfMuted,
                                    fontSize = 9.5.sp,
                                    fontFamily = FontFamily.Monospace,
                                )
                                Text(
                                    tests.output.take(4000),
                                    color = WfTextSoft,
                                    fontSize = 9.sp,
                                    lineHeight = 13.sp,
                                    fontFamily = FontFamily.Monospace,
                                )
                            } else {
                                Text(
                                    "No test command was run. Approval is refused until tests pass.",
                                    color = WfMuted,
                                    fontSize = 10.sp,
                                )
                            }
                            if (card.screenshots.isNotEmpty()) {
                                WfSectionTitle("Screenshots (${card.screenshots.size})")
                                card.screenshots.forEach { shot ->
                                    Text(
                                        "• ${shot.caption.ifBlank { shot.name }} (${shot.file})",
                                        color = WfTextSoft,
                                        fontSize = 10.sp,
                                    )
                                }
                            }
                            WfSectionTitle("Diff (bounded)")
                            Text(
                                card.diff.ifBlank { "(empty diff)" }.take(16000),
                                color = WfTextSoft,
                                fontSize = 8.5.sp,
                                lineHeight = 12.sp,
                                fontFamily = FontFamily.Monospace,
                            )
                        } else {
                            Text(
                                "No review card yet. Work in the worktree, then click Capture card.",
                                color = WfMuted,
                                fontSize = 11.sp,
                                modifier = Modifier.padding(top = 6.dp),
                            )
                        }
                        if (current.status != "applied") {
                            Spacer(Modifier.height(8.dp))
                            if (armedCleanup) {
                                Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                                    OutlinedButton(
                                        onClick = {
                                            armedCleanup = false
                                            act(
                                                "cleanup",
                                                buildJsonObject {
                                                    put("action", "cleanup")
                                                    put("confirm", true)
                                                },
                                            )
                                        },
                                        enabled = !busy,
                                    ) { Text("Confirm remove session + worktree", color = WfDanger, fontSize = 10.sp) }
                                    OutlinedButton(onClick = { armedCleanup = false }) {
                                        Text("Cancel", fontSize = 10.sp)
                                    }
                                }
                            } else {
                                OutlinedButton(
                                    onClick = { armedCleanup = true },
                                    enabled = !busy && current.status != "stopped",
                                ) { Text("Clean up session", fontSize = 10.sp) }
                            }
                        }
                    }
                }
            }
        }
    }
}
