package ai.grid.android

import ai.grid.shared.DiffLineKind
import ai.grid.shared.GridAgentClient
import ai.grid.shared.GridEvent
import ai.grid.shared.GridItem
import ai.grid.shared.GridUiNode
import ai.grid.shared.MessageBlock
import ai.grid.shared.buildSideChatContext
import ai.grid.shared.finishActivity
import ai.grid.shared.looksLikeUnifiedDiff
import ai.grid.shared.parseDiffLines
import ai.grid.shared.parseGridUi
import ai.grid.shared.reduceGridEvent
import ai.grid.shared.splitMessageBlocks
import ai.grid.shared.suggestNextPrompt
import android.Manifest
import android.content.Context
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.provider.OpenableColumns
import androidx.activity.ComponentActivity
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalClipboardManager
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalSoftwareKeyboardController
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.TextRange
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.TextFieldValue
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.core.content.ContextCompat
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.repeatOnLifecycle
import java.net.HttpURLConnection
import java.net.URL
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlin.time.Duration.Companion.milliseconds

private val Background = Color(0xFF0F0F11)
private val Panel = Color(0xFF18181A)
private val PanelRaised = Color(0xFF2C2C2E)
private val GridGreen = Color(0xFF0A84FF)
private val GridGreenDim = Color(0xFF64D2FF)
private val Muted = Color(0xFF98989D)
private val Danger = Color(0xFFFF453A)
private val Warning = Color(0xFFFF9F0A)
private val OnSurface = Color(0xFFF5F5F7)

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        val store = TokenStore(this)
        DnaAlertWorker.schedule(this)
        if (
            Build.VERSION.SDK_INT >= 33 &&
            ContextCompat.checkSelfPermission(
                this,
                Manifest.permission.POST_NOTIFICATIONS,
            ) != PackageManager.PERMISSION_GRANTED
        ) {
            requestPermissions(
                arrayOf(Manifest.permission.POST_NOTIFICATIONS),
                1001,
            )
        }
        setContent {
            MaterialTheme(
                colorScheme = darkColorScheme(
                    primary = GridGreen,
                    onPrimary = Color.White,
                    secondary = GridGreenDim,
                    background = Background,
                    onBackground = OnSurface,
                    surface = Panel,
                    onSurface = OnSurface,
                    surfaceVariant = PanelRaised,
                    onSurfaceVariant = Muted,
                    outline = Color(0xFF48484A),
                )
            ) {
                GridRoot(store)
            }
        }
    }
}

@Composable
private fun GridRoot(store: TokenStore) {
    var baseUrl by remember { mutableStateOf(normalizeBaseUrl(store.loadUrl())) }
    var token by remember { mutableStateOf(store.loadToken()) }
    var editing by remember { mutableStateOf(token.isBlank()) }
    var showLife by remember { mutableStateOf(false) }
    var showDna by remember { mutableStateOf(false) }
    var showMeetings by remember { mutableStateOf(false) }
    var showPilot by remember { mutableStateOf(false) }
    var showReviews by remember { mutableStateOf(false) }

    if (editing) {
        SetupScreen(
            canCancel = token.isNotBlank(),
            onCancel = { editing = false },
            onConnect = { url, newToken ->
                baseUrl = normalizeBaseUrl(url)
                token = normalizeToken(newToken)
                store.saveUrl(baseUrl)
                store.saveToken(token)
                editing = false
            },
        )
    } else if (showLife) {
        LifeScreen(
            baseUrl = baseUrl,
            token = token,
            onBack = { showLife = false },
        )
    } else if (showDna) {
        DnaScreen(
            baseUrl = baseUrl,
            token = token,
            onBack = { showDna = false },
        )
    } else if (showMeetings) {
        MeetingsScreen(
            baseUrl = baseUrl,
            token = token,
            onBack = { showMeetings = false },
        )
    } else if (showPilot) {
        PilotScreen(
            baseUrl = baseUrl,
            token = token,
            onBack = { showPilot = false },
        )
    } else if (showReviews) {
        ReviewsScreen(
            baseUrl = baseUrl,
            token = token,
            onBack = { showReviews = false },
        )
    } else {
        ChatScreen(
            baseUrl = baseUrl,
            token = token,
            onSettings = { editing = true },
            onLife = { showLife = true },
            onDna = { showDna = true },
            onMeetings = { showMeetings = true },
            onPilot = { showPilot = true },
            onReviews = { showReviews = true },
        )
    }
}

@Composable
private fun SetupScreen(
    canCancel: Boolean,
    onCancel: () -> Unit,
    onConnect: (String, String) -> Unit,
) {
    val scope = rememberCoroutineScope()
    val context = LocalContext.current
    var discovered by remember { mutableStateOf<List<DiscoveredHost>>(emptyList()) }
    var selectedHost by remember { mutableStateOf<DiscoveredHost?>(null) }
    var scanning by remember { mutableStateOf(false) }
    var scanError by remember { mutableStateOf<String?>(null) }
    var pairCode by remember { mutableStateOf("") }
    var pairing by remember { mutableStateOf(false) }
    var pairError by remember { mutableStateOf<String?>(null) }

    fun findHosts() {
        if (scanning) return
        scanning = true
        scanError = null
        scope.launch {
            val found = withContext(Dispatchers.IO) {
                runCatching { discoverHosts(context) }.getOrDefault(emptyList())
            }
            discovered = found
            scanning = false
            selectedHost = when {
                found.size == 1 -> found.first()
                selectedHost != null && found.any { it.url == selectedHost?.url } -> selectedHost
                else -> null
            }
            if (found.isEmpty()) {
                scanError =
                    "No GRID host found. Start the desktop app and keep both devices on the same Wi-Fi."
            }
        }
    }

    fun pair() {
        val host = selectedHost ?: return
        if (pairing) return
        pairing = true
        pairError = null
        scope.launch {
            try {
                val newToken = withContext(Dispatchers.IO) {
                    pairWithCode(host.url, pairCode, Build.MODEL)
                }
                onConnect(host.url, newToken)
            } catch (error: Exception) {
                pairError = error.message ?: "Pairing failed."
            } finally {
                pairing = false
            }
        }
    }

    LaunchedEffect(Unit) { findHosts() }

    Column(
        Modifier
            .fillMaxSize()
            .background(Background)
            .statusBarsPadding()
            .navigationBarsPadding()
            .imePadding()
            .verticalScroll(rememberScrollState())
            .padding(20.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        Text("GRID", color = OnSurface, fontSize = 20.sp, fontWeight = FontWeight.Bold)
        Text("Local agent", color = Muted, fontSize = 11.sp)
        Spacer(Modifier.height(12.dp))

        Text("Pair with your PC", color = GridGreen, fontSize = 12.sp, fontWeight = FontWeight.SemiBold)
        Text(
            "1. Open GRID on the PC and click Pair phone.",
            color = Muted,
            fontSize = 12.sp,
        )
        Text(
            "2. Keep this phone on the same Wi-Fi.",
            color = Muted,
            fontSize = 12.sp,
        )

        if (scanning) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                CircularProgressIndicator(
                    modifier = Modifier.size(14.dp),
                    color = GridGreen,
                    strokeWidth = 2.dp,
                )
                Spacer(Modifier.width(8.dp))
                Text("Looking for GRID on your Wi-Fi…", color = GridGreenDim, fontSize = 12.sp)
            }
        } else if (discovered.isEmpty()) {
            Text(
                scanError ?: "No GRID host found.",
                color = Warning,
                fontSize = 11.sp,
            )
            OutlinedButton(
                onClick = { findHosts() },
                modifier = Modifier.fillMaxWidth(),
            ) { Text("Search again") }
        } else {
            Text("3. Choose your host", color = Muted, fontSize = 11.sp)
            discovered.forEach { host ->
                val selected = selectedHost?.url == host.url
                Surface(
                    color = if (selected) Color(0xFF102A47) else PanelRaised,
                    shape = RoundedCornerShape(10.dp),
                    modifier = Modifier.fillMaxWidth().clickable { selectedHost = host },
                ) {
                    Row(
                        Modifier.padding(horizontal = 10.dp, vertical = 9.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Text(host.name, color = Color.White, fontSize = 13.sp, modifier = Modifier.weight(1f))
                        Text(
                            if (selected) "Selected" else "Select",
                            color = if (selected) GridGreen else Muted,
                            fontSize = 10.sp,
                        )
                    }
                }
            }
        }

        if (discovered.isNotEmpty()) {
            HorizontalDivider(color = PanelRaised, modifier = Modifier.padding(vertical = 4.dp))
            Text("4. Enter the 6-digit code", color = Muted, fontSize = 11.sp)
            Row(verticalAlignment = Alignment.CenterVertically) {
                OutlinedTextField(
                    value = pairCode,
                    onValueChange = { pairCode = normalizePairingCode(it) },
                    modifier = Modifier.weight(1f),
                    singleLine = true,
                    placeholder = { Text("000000", color = Muted) },
                    keyboardOptions = KeyboardOptions(
                        keyboardType = KeyboardType.Number,
                        imeAction = ImeAction.Done,
                    ),
                    keyboardActions = KeyboardActions(onDone = { pair() }),
                )
                Spacer(Modifier.width(8.dp))
                Button(
                    onClick = { pair() },
                    enabled = !pairing && selectedHost != null && pairCode.length == 6,
                    colors = ButtonDefaults.buttonColors(containerColor = GridGreen, contentColor = Color.White),
                    shape = RoundedCornerShape(12.dp),
                    modifier = Modifier.height(56.dp),
                ) {
                    if (pairing) {
                        CircularProgressIndicator(
                            modifier = Modifier.size(18.dp),
                            color = Color.White,
                            strokeWidth = 2.dp,
                        )
                    } else {
                        Text("Pair")
                    }
                }
            }
            pairError?.let {
                Text(it, color = Danger, fontSize = 11.sp)
            }
        }

        Text(
            "The code is in the desktop Pair phone dialog. It expires after 15 minutes.",
            color = Muted,
            fontSize = 11.sp,
        )
        if (canCancel) {
            TextButton(
                onClick = onCancel,
                modifier = Modifier.fillMaxWidth(),
            ) { Text("Cancel", color = Muted) }
        }
        Text(
            "Host not listed? Make sure the desktop is running and both devices are on the same network.",
            color = GridGreenDim,
            fontSize = 11.sp,
        )
    }
}

@Composable
private fun DnaScreen(
    baseUrl: String,
    token: String,
    onBack: () -> Unit,
) {
    BackHandler { onBack() }
    val scope = rememberCoroutineScope()
    var rooms by remember { mutableStateOf<List<DnaRoom>>(emptyList()) }
    var room by remember { mutableStateOf<DnaRoom?>(null) }
    val messages = remember { mutableStateListOf<DnaMessage>() }
    var input by remember { mutableStateOf(TextFieldValue("")) }
    var busy by remember { mutableStateOf(false) }
    var loading by remember { mutableStateOf(true) }
    var error by remember { mutableStateOf("") }
    var showRooms by remember { mutableStateOf(false) }
    var copiedAll by remember { mutableStateOf(false) }
    var showArchived by remember { mutableStateOf(false) }
    var generations by remember { mutableStateOf<List<DnaGeneration>>(emptyList()) }
    var changesProposal by remember { mutableStateOf("") }
    var changesNotes by remember { mutableStateOf("") }
    var deleteTarget by remember { mutableStateOf<DnaRoom?>(null) }
    var diffs by remember { mutableStateOf<Map<String, List<DnaDiffFile>>>(emptyMap()) }
    var diffLoading by remember { mutableStateOf("") }
    val listState = rememberLazyListState()
    val lifecycleOwner = LocalLifecycleOwner.current
    val clipboard = LocalClipboardManager.current

    fun ingestMessage(message: DnaMessage) {
        if (messages.none { it.id == message.id }) {
            messages.add(message)
        }
    }

    fun ingest(payload: DnaRoomPayload) {
        room = payload.room
        payload.messages.forEach { ingestMessage(it) }
    }

    suspend fun runAction(block: () -> Unit): Throwable? =
        withContext(Dispatchers.IO) {
            try {
                block()
                null
            } catch (cancelled: CancellationException) {
                throw cancelled
            } catch (failure: Exception) {
                failure
            }
        }

    suspend fun loadDelta(id: String) {
        val after = messages.lastOrNull()?.id ?: 0
        val payload = withContext(Dispatchers.IO) {
            try {
                fetchDnaRoom(baseUrl, token, id, after)
            } catch (cancelled: CancellationException) {
                throw cancelled
            } catch (_: Exception) {
                null
            }
        }
        if (payload != null) ingest(payload)
    }

    fun openRoom(selected: DnaRoom) {
        room = selected
        messages.clear()
        loading = true
        error = ""
        scope.launch {
            val payload = withContext(Dispatchers.IO) {
                try {
                    fetchDnaRoom(baseUrl, token, selected.id, 0)
                } catch (cancelled: CancellationException) {
                    throw cancelled
                } catch (_: Exception) {
                    null
                }
            }
            if (payload != null) {
                ingest(payload)
                loading = false
            } else {
                error = "Could not open ${selected.title}."
                loading = false
            }
        }
    }

    fun sendUserMessage() {
        val id = room?.id ?: return
        val text = input.text.trim()
        if (text.isEmpty() || busy || room?.status == "thinking") return
        input = TextFieldValue("")
        busy = true
        error = ""
        scope.launch {
            val failure = runAction {
                postDnaMessage(baseUrl, token, id, "user", "chat", text)
            }
            if (failure != null) {
                error = "Could not send: ${failure.message ?: failure.javaClass.simpleName}"
            } else {
                loadDelta(id)
            }
            busy = false
        }
    }

    fun askGrid() {
        val id = room?.id ?: return
        val text = input.text.trim()
        if (text.isEmpty() || busy || room?.status == "thinking") return
        input = TextFieldValue("")
        busy = true
        error = ""
        scope.launch {
            val failure = runAction {
                postDnaAsk(baseUrl, token, id, text)
            }
            if (failure != null) {
                error = "GRID could not start replying: ${failure.message ?: failure.javaClass.simpleName}"
            } else {
                loadDelta(id)
            }
            busy = false
        }
    }

    fun askGap(message: DnaMessage) {
        val id = room?.id ?: return
        if (busy || !message.gapComplete || message.gapCorrelation.isBlank()) return
        busy = true
        error = ""
        scope.launch {
            val failure = runAction {
                postDnaGap(
                    baseUrl = baseUrl,
                    token = token,
                    roomId = id,
                    task = message.gapTask,
                    expected = message.gapExpected,
                    actual = message.gapActual,
                    tool = message.gapTool,
                    attempts = message.gapAttempts,
                    evidence = message.gapActual,
                    suggestedHelp = message.gapSuggested,
                )
            }
            if (failure != null) {
                error = "Could not ask OpenCode: ${failure.message ?: failure.javaClass.simpleName}"
            } else {
                loadDelta(id)
            }
            busy = false
        }
    }

    fun decideProposal(proposalId: String, approve: Boolean) {
        val id = room?.id ?: return
        if (proposalId.isBlank() || busy) return
        busy = true
        error = ""
        scope.launch {
            val failure = runAction {
                postDnaDecision(baseUrl, token, proposalId, approve)
            }
            if (failure != null) {
                error = "Could not submit the decision: ${failure.message ?: failure.javaClass.simpleName}"
            } else {
                loadDelta(id)
            }
            busy = false
        }
    }

    fun stopRoom() {
        val id = room?.id ?: return
        if (busy) return
        busy = true
        error = ""
        scope.launch {
            val failure = runAction { postDnaStop(baseUrl, token, id) }
            if (failure != null) {
                error = "Could not stop: ${failure.message ?: failure.javaClass.simpleName}"
            }
            loadDelta(id)
            busy = false
        }
    }

    fun submitChanges() {
        val proposalId = changesProposal
        if (proposalId.isBlank() || busy) return
        busy = true
        error = ""
        scope.launch {
            val failure = runAction {
                postDnaChanges(baseUrl, token, proposalId, changesNotes)
            }
            if (failure != null) {
                error = "Could not request changes: ${failure.message ?: failure.javaClass.simpleName}"
            } else {
                room?.id?.let { loadDelta(it) }
            }
            changesProposal = ""
            changesNotes = ""
            busy = false
        }
    }

    fun loadDiff(proposalId: String) {
        if (proposalId.isBlank() || diffLoading == proposalId) return
        diffLoading = proposalId
        error = ""
        scope.launch {
            val files = withContext(Dispatchers.IO) {
                try {
                    fetchDnaDiff(baseUrl, token, proposalId)
                } catch (cancelled: CancellationException) {
                    throw cancelled
                } catch (_: Exception) {
                    null
                }
            }
            if (files == null) {
                error = "Could not load the proposal diff."
            } else {
                diffs = diffs + (proposalId to files)
            }
            diffLoading = ""
        }
    }

    fun refreshRooms() {
        scope.launch {
            val found = withContext(Dispatchers.IO) {
                try {
                    fetchDnaRooms(baseUrl, token, showArchived)
                } catch (cancelled: CancellationException) {
                    throw cancelled
                } catch (_: Exception) {
                    null
                }
            }
            if (found != null) rooms = found
        }
    }

    fun setArchived(target: DnaRoom, archived: Boolean) {
        if (busy) return
        busy = true
        error = ""
        scope.launch {
            val failure = runAction {
                postDnaArchive(baseUrl, token, target.id, archived)
            }
            if (failure != null) {
                error = "Could not archive: ${failure.message ?: failure.javaClass.simpleName}"
            }
            refreshRooms()
            if (!archived && target.id == room?.id) loadDelta(target.id)
            busy = false
        }
    }

    fun deleteRoom(target: DnaRoom) {
        if (busy) return
        busy = true
        error = ""
        scope.launch {
            val failure = runAction { postDnaDelete(baseUrl, token, target.id) }
            if (failure != null) {
                error = "Could not delete: ${failure.message ?: failure.javaClass.simpleName}"
            } else {
                rooms = rooms.filterNot { it.id == target.id }
                if (room?.id == target.id) {
                    val next = rooms.firstOrNull()
                    if (next != null) {
                        openRoom(next)
                    } else {
                        room = null
                        messages.clear()
                    }
                }
            }
            deleteTarget = null
            busy = false
        }
    }

    fun openManage() {
        showRooms = true
        refreshRooms()
        scope.launch {
            generations = withContext(Dispatchers.IO) {
                try {
                    fetchDnaGenerations(baseUrl, token)
                } catch (cancelled: CancellationException) {
                    throw cancelled
                } catch (_: Exception) {
                    emptyList()
                }
            }
        }
    }

    fun createAndOpen() {
        busy = true
        error = ""
        scope.launch {
            val created = withContext(Dispatchers.IO) {
                try {
                    createDnaRoom(baseUrl, token, "GRID x OpenCode")
                } catch (cancelled: CancellationException) {
                    throw cancelled
                } catch (_: Exception) {
                    null
                }
            }
            if (created != null) {
                rooms = rooms + created
                showRooms = false
                openRoom(created)
            } else {
                error = "Could not create a DNA room."
            }
            busy = false
        }
    }

    LaunchedEffect(baseUrl, token) {
        val found = withContext(Dispatchers.IO) {
            try {
                fetchDnaRooms(baseUrl, token)
            } catch (cancelled: CancellationException) {
                throw cancelled
            } catch (_: Exception) {
                null
            }
        }
        if (found == null) {
            error = "Could not load DNA rooms. Is the host running?"
            loading = false
            return@LaunchedEffect
        }
        rooms = found
        val active = found.firstOrNull()
        if (active != null) {
            openRoom(active)
        } else {
            val created = withContext(Dispatchers.IO) {
                try {
                    createDnaRoom(baseUrl, token, "GRID x OpenCode")
                } catch (cancelled: CancellationException) {
                    throw cancelled
                } catch (_: Exception) {
                    null
                }
            }
            if (created == null) {
                error = "Could not create a DNA room."
                loading = false
            } else {
                rooms = listOf(created)
                openRoom(created)
            }
        }
    }

    LaunchedEffect(room?.id, lifecycleOwner) {
        val id = room?.id ?: return@LaunchedEffect
        lifecycleOwner.lifecycle.repeatOnLifecycle(Lifecycle.State.RESUMED) {
            val stream = Channel<DnaStreamEvent>(Channel.UNLIMITED)
            val producer = launch(Dispatchers.IO) {
                streamDnaRoom(
                    baseUrl,
                    token,
                    id,
                    messages.lastOrNull()?.id ?: 0,
                ) { event -> stream.trySend(event) }
            }
            try {
                for (event in stream) {
                    when (event.kind) {
                        "room" -> dnaRoomFromEvent(event.data)?.let { room = it }
                        "message" -> dnaMessageFromEvent(event.data)?.let {
                            ingestMessage(it)
                        }
                    }
                }
            } finally {
                producer.cancel()
                stream.close()
            }
        }
    }

    LaunchedEffect(messages.size) {
        if (messages.isNotEmpty()) {
            listState.animateScrollToItem(messages.lastIndex)
        }
    }

    LaunchedEffect(copiedAll) {
        if (copiedAll) {
            delay(1500)
            copiedAll = false
        }
    }

    if (showRooms) {
        DnaRoomsDialog(
            rooms = rooms,
            activeId = room?.id.orEmpty(),
            generations = generations,
            showArchived = showArchived,
            onToggleArchived = {
                showArchived = !showArchived
                refreshRooms()
            },
            onSelect = { selected ->
                showRooms = false
                if (selected.id != room?.id) openRoom(selected)
            },
            onCreate = { createAndOpen() },
            onArchive = { target, archived -> setArchived(target, archived) },
            onDelete = { target -> deleteTarget = target },
            onRefreshGenerations = { openManage() },
            onDismiss = { showRooms = false },
        )
    }
    if (changesProposal.isNotBlank()) {
        DnaChangesDialog(
            proposalId = changesProposal,
            notes = changesNotes,
            onNotesChange = { changesNotes = it },
            onSubmit = { submitChanges() },
            onDismiss = {
                changesProposal = ""
                changesNotes = ""
            },
        )
    }
    deleteTarget?.let { target ->
        AlertDialog(
            onDismissRequest = { deleteTarget = null },
            title = { Text("Delete DNA room?", color = Danger) },
            text = {
                Text(
                    "${target.title} and all of its messages will be removed. " +
                        "This cannot be undone.",
                    color = Muted,
                    fontSize = 12.sp,
                )
            },
            confirmButton = {
                TextButton(onClick = { deleteRoom(target) }) {
                    Text("Delete", color = Danger)
                }
            },
            dismissButton = {
                TextButton(onClick = { deleteTarget = null }) {
                    Text("Cancel", color = Muted)
                }
            },
        )
    }

    Column(
        Modifier
            .fillMaxSize()
            .background(Background)
            .statusBarsPadding()
            .navigationBarsPadding()
            .imePadding()
            .padding(horizontal = 14.dp, vertical = 8.dp),
    ) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text("DNA", color = GridGreen, fontSize = 24.sp, fontWeight = FontWeight.Bold)
            Spacer(Modifier.width(8.dp))
            Text(
                (room?.status ?: "idle").uppercase(),
                color = if (room?.status == "review") Warning else GridGreenDim,
                fontSize = 10.sp,
                fontFamily = FontFamily.Monospace,
            )
            if (room?.status in listOf("thinking", "proposing", "stopping")) {
                TextButton(
                    onClick = { stopRoom() },
                    enabled = !busy,
                    contentPadding = PaddingValues(horizontal = 4.dp),
                ) {
                    Text(
                        if (room?.status == "stopping") "Stopping" else "Stop",
                        color = Danger,
                        fontSize = 10.sp,
                    )
                }
            }
            Spacer(Modifier.weight(1f))
            TextButton(
                onClick = {
                    clipboard.setText(
                        AnnotatedString(dnaTranscript(room, messages))
                    )
                    copiedAll = true
                },
                contentPadding = PaddingValues(horizontal = 4.dp),
            ) {
                Text(
                    if (copiedAll) "Copied" else "Copy",
                    color = if (copiedAll) GridGreen else Muted,
                    fontSize = 10.sp,
                )
            }
            TextButton(
                onClick = onBack,
                contentPadding = PaddingValues(horizontal = 6.dp),
            ) { Text("Back", fontSize = 11.sp) }
        }
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text(
                room?.let { "${it.title} · ${it.id}" } ?: "Opening room…",
                color = Muted,
                fontSize = 9.sp,
                fontFamily = FontFamily.Monospace,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
                modifier = Modifier.weight(1f),
            )
            Text(
                "gen ${room?.generation ?: 0}",
                color = GridGreenDim,
                fontSize = 9.sp,
                fontFamily = FontFamily.Monospace,
            )
            Text(
                budgetText(room),
                color = Muted,
                fontSize = 9.sp,
                fontFamily = FontFamily.Monospace,
            )
            TextButton(
                onClick = { openManage() },
                contentPadding = PaddingValues(horizontal = 6.dp),
            ) { Text("Rooms", fontSize = 10.sp) }
        }
        Spacer(Modifier.height(6.dp))
        Box(
            modifier = Modifier.weight(1f).fillMaxWidth(),
            contentAlignment = Alignment.Center,
        ) {
            if (loading) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    CircularProgressIndicator(
                        modifier = Modifier.size(16.dp),
                        color = GridGreen,
                        strokeWidth = 2.dp,
                    )
                    Spacer(Modifier.width(10.dp))
                    Text("Opening the DNA room…", color = Muted, fontSize = 12.sp)
                }
            } else {
                LazyColumn(
                    state = listState,
                    modifier = Modifier.fillMaxSize(),
                    verticalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    if (messages.isEmpty()) {
                        item {
                            Text(
                                "No messages yet. Send one or ask GRID.",
                                color = Muted,
                                fontSize = 11.sp,
                            )
                        }
                    }
                    itemsIndexed(messages) { _, message ->
                        DnaMessageCard(
                            message = message,
                            canDecide = room?.status == "review",
                            diff = diffs[message.proposalId],
                            loadingDiff = diffLoading == message.proposalId,
                            onLoadDiff = { proposalId -> loadDiff(proposalId) },
                            onDecision = { proposalId, approve ->
                                decideProposal(proposalId, approve)
                            },
                            onRequestChanges = { proposalId ->
                                changesProposal = proposalId
                                changesNotes = ""
                            },
                            onGapAsk = { gap -> askGap(gap) },
                        )
                    }
                }
            }
        }
        if (error.isNotBlank()) {
            Text(
                error,
                color = Danger,
                fontSize = 10.sp,
                modifier = Modifier.padding(top = 4.dp),
            )
        }
        if (room?.status == "thinking") {
            Row(
                Modifier.padding(top = 4.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                CircularProgressIndicator(
                    modifier = Modifier.size(12.dp),
                    color = GridGreen,
                    strokeWidth = 2.dp,
                )
                Spacer(Modifier.width(8.dp))
                Text("GRID is replying into the room…", color = GridGreenDim, fontSize = 10.sp)
            }
        }
        Spacer(Modifier.height(6.dp))
        OutlinedTextField(
            value = input,
            onValueChange = { input = it },
            modifier = Modifier.fillMaxWidth(),
            placeholder = { Text("Message the room…", color = Muted, fontSize = 12.sp) },
            maxLines = 3,
        )
        Spacer(Modifier.height(6.dp))
        Row(
            Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.spacedBy(6.dp),
        ) {
            Button(
                onClick = { sendUserMessage() },
                enabled = !busy && room?.status != "thinking" && input.text.isNotBlank(),
                modifier = Modifier.weight(1f),
                colors = ButtonDefaults.buttonColors(
                    containerColor = PanelRaised,
                    contentColor = GridGreen,
                ),
            ) { Text("Send", fontSize = 11.sp) }
            Button(
                onClick = { askGrid() },
                enabled = !busy && room?.status != "thinking" && input.text.isNotBlank(),
                modifier = Modifier.weight(1f),
                colors = ButtonDefaults.buttonColors(
                    containerColor = GridGreen,
                    contentColor = Color.White,
                ),
            ) { Text("Ask GRID", fontSize = 11.sp) }
        }
    }
}

@Composable
private fun DnaMessageCard(
    message: DnaMessage,
    canDecide: Boolean,
    diff: List<DnaDiffFile>?,
    loadingDiff: Boolean,
    onLoadDiff: (String) -> Unit,
    onDecision: (String, Boolean) -> Unit,
    onRequestChanges: (String) -> Unit,
    onGapAsk: (DnaMessage) -> Unit,
) {
    var expanded by remember { mutableStateOf(false) }
    val senderColor = when (message.sender) {
        "user" -> GridGreen
        "grid" -> GridGreenDim
        "opencode" -> Warning
        else -> Muted
    }
    Row(
        Modifier.fillMaxWidth(),
        horizontalArrangement = if (message.sender == "user") {
            Arrangement.End
        } else {
            Arrangement.Start
        },
    ) {
        Surface(
            color = if (message.sender == "user") Color(0xFF12325A) else PanelRaised,
            shape = RoundedCornerShape(10.dp),
            modifier = Modifier.fillMaxWidth(0.92f),
        ) {
            Column(Modifier.padding(start = 10.dp, end = 5.dp, top = 6.dp, bottom = 8.dp)) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text(
                        message.sender.uppercase(),
                        color = senderColor,
                        fontSize = 9.sp,
                        letterSpacing = 1.sp,
                        fontFamily = FontFamily.Monospace,
                    )
                    if (message.kind != "chat") {
                        Spacer(Modifier.width(6.dp))
                        Text(
                            message.kind.uppercase(),
                            color = Warning,
                            fontSize = 8.sp,
                            fontFamily = FontFamily.Monospace,
                        )
                    }
                    Spacer(Modifier.weight(1f))
                    Text(
                        message.timestamp.takeLast(8),
                        color = Muted,
                        fontSize = 8.sp,
                        fontFamily = FontFamily.Monospace,
                    )
                    CopyButton(message.content)
                }
                Text(
                    message.content,
                    color = Color.White,
                    fontSize = 11.sp,
                    lineHeight = 16.sp,
                )
                if (message.kind == "gap") {
                    HorizontalDivider(
                        color = Panel,
                        modifier = Modifier.padding(vertical = 7.dp),
                    )
                    Row(
                        Modifier.fillMaxWidth(),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Text(
                            "gap ${message.gapCorrelation} · " +
                                (if (message.gapComplete) "complete" else "incomplete") +
                                (if (message.gapAuto) " · auto" else ""),
                            color = if (message.gapComplete) Muted else Warning,
                            fontSize = 9.sp,
                            fontFamily = FontFamily.Monospace,
                            modifier = Modifier.weight(1f),
                        )
                        if (message.gapComplete && message.gapCorrelation.isNotBlank()) {
                            TextButton(
                                onClick = { onGapAsk(message) },
                                contentPadding = PaddingValues(horizontal = 4.dp),
                            ) {
                                Text(
                                    "Ask OpenCode",
                                    color = Warning,
                                    fontSize = 10.sp,
                                )
                            }
                        }
                    }
                }
                if (message.kind == "proposal" && message.proposalId.isNotBlank()) {
                    HorizontalDivider(
                        color = Panel,
                        modifier = Modifier.padding(vertical = 7.dp),
                    )
                    Row(
                        Modifier.fillMaxWidth(),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Text(
                            "${message.proposalKind.ifBlank { "skill" }} · " +
                                "${message.proposalFiles} files · " +
                                "tests ${message.proposalTests}",
                            color = Muted,
                            fontSize = 9.sp,
                            fontFamily = FontFamily.Monospace,
                            modifier = Modifier.weight(1f),
                        )
                        TextButton(
                            onClick = { expanded = !expanded },
                            contentPadding = PaddingValues(horizontal = 4.dp),
                        ) {
                            Text(
                                if (expanded) "Hide" else "Details",
                                color = GridGreenDim,
                                fontSize = 9.sp,
                            )
                        }
                    }
                    Row(
                        Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.End,
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        if (canDecide) {
                            TextButton(
                                onClick = { onRequestChanges(message.proposalId) },
                                contentPadding = PaddingValues(horizontal = 4.dp),
                            ) { Text("Changes", color = Warning, fontSize = 10.sp) }
                            TextButton(
                                onClick = {
                                    onDecision(message.proposalId, true)
                                },
                                contentPadding = PaddingValues(horizontal = 4.dp),
                            ) { Text("Approve", color = GridGreen, fontSize = 10.sp) }
                            TextButton(
                                onClick = {
                                    onDecision(message.proposalId, false)
                                },
                                contentPadding = PaddingValues(horizontal = 4.dp),
                            ) { Text("Reject", color = Danger, fontSize = 10.sp) }
                        } else {
                            Text("Reviewed", color = Muted, fontSize = 9.sp)
                        }
                    }
                    if (expanded) {
                        Column(Modifier.padding(top = 6.dp)) {
                            if (message.proposalFileList.isNotEmpty()) {
                                Text(
                                    "Files",
                                    color = GridGreenDim,
                                    fontSize = 9.sp,
                                    fontFamily = FontFamily.Monospace,
                                )
                                message.proposalFileList.forEach { file ->
                                    Text(
                                        "  $file",
                                        color = Muted,
                                        fontSize = 9.sp,
                                        fontFamily = FontFamily.Monospace,
                                    )
                                }
                            }
                            if (message.proposalPreview.isNotBlank()) {
                                Text(
                                    "SKILL.md",
                                    color = GridGreenDim,
                                    fontSize = 9.sp,
                                    fontFamily = FontFamily.Monospace,
                                    modifier = Modifier.padding(top = 4.dp),
                                )
                                Text(
                                    message.proposalPreview.take(1400),
                                    color = Color.White,
                                    fontSize = 9.sp,
                                    lineHeight = 13.sp,
                                    fontFamily = FontFamily.Monospace,
                                )
                            }
                            if (message.proposalTestsOutput.isNotBlank()) {
                                Text(
                                    "Test output",
                                    color = GridGreenDim,
                                    fontSize = 9.sp,
                                    fontFamily = FontFamily.Monospace,
                                    modifier = Modifier.padding(top = 4.dp),
                                )
                                Text(
                                    message.proposalTestsOutput.take(1800),
                                    color = Muted,
                                    fontSize = 9.sp,
                                    lineHeight = 13.sp,
                                    fontFamily = FontFamily.Monospace,
                                )
                            }
                            if (message.proposalRepaired) {
                                Text(
                                    "Repaired after validation",
                                    color = Warning,
                                    fontSize = 9.sp,
                                    modifier = Modifier.padding(top = 4.dp),
                                )
                            }
                            Text(
                                "Diff",
                                color = GridGreenDim,
                                fontSize = 9.sp,
                                fontFamily = FontFamily.Monospace,
                                modifier = Modifier.padding(top = 6.dp),
                            )
                            if (diff == null) {
                                TextButton(
                                    onClick = { onLoadDiff(message.proposalId) },
                                    contentPadding = PaddingValues(horizontal = 0.dp),
                                ) {
                                    Text(
                                        if (loadingDiff) {
                                            "Loading diff…"
                                        } else {
                                            "Load file diff"
                                        },
                                        color = Muted,
                                        fontSize = 9.sp,
                                    )
                                }
                            } else {
                                diff.forEach { file ->
                                    Text(
                                        (if (file.isNew) "new · " else "modified · ") +
                                            file.path,
                                        color = Muted,
                                        fontSize = 9.sp,
                                        fontFamily = FontFamily.Monospace,
                                        modifier = Modifier.padding(top = 3.dp),
                                    )
                                    Text(
                                        file.diff.take(4000),
                                        color = Color.White,
                                        fontSize = 9.sp,
                                        lineHeight = 13.sp,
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
}

@Composable
private fun budgetText(room: DnaRoom?): String {
    room ?: return ""
    val turns = if (room.turnBudget > 0) {
        "${room.turns}/${room.turnBudget}"
    } else {
        "${room.turns}/∞"
    }
    val tokens = if (room.tokenBudget > 0) {
        "~${room.tokens}/${room.tokenBudget}"
    } else {
        "~${room.tokens}/∞"
    }
    return "turns $turns · tokens $tokens"
}

@Composable
private fun DnaRoomsDialog(
    rooms: List<DnaRoom>,
    activeId: String,
    generations: List<DnaGeneration>,
    showArchived: Boolean,
    onToggleArchived: () -> Unit,
    onSelect: (DnaRoom) -> Unit,
    onCreate: () -> Unit,
    onArchive: (DnaRoom, Boolean) -> Unit,
    onDelete: (DnaRoom) -> Unit,
    onRefreshGenerations: () -> Unit,
    onDismiss: () -> Unit,
) {
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text("DNA rooms & history", color = GridGreen) },
        text = {
            Column(
                Modifier
                    .heightIn(max = 460.dp)
                    .verticalScroll(rememberScrollState()),
            ) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text(
                        "ROOMS",
                        color = GridGreenDim,
                        fontSize = 10.sp,
                        fontFamily = FontFamily.Monospace,
                        modifier = Modifier.weight(1f),
                    )
                    TextButton(onClick = onToggleArchived) {
                        Text(
                            if (showArchived) "Hide archived" else "Show archived",
                            color = Muted,
                            fontSize = 9.sp,
                        )
                    }
                }
                if (rooms.isEmpty()) {
                    Text("No rooms yet.", color = Muted, fontSize = 12.sp)
                }
                rooms.forEach { item ->
                    Surface(
                        color = if (item.id == activeId) Color(0xFF102A47) else PanelRaised,
                        shape = RoundedCornerShape(8.dp),
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(vertical = 3.dp)
                            .clickable { onSelect(item) },
                    ) {
                        Column(Modifier.padding(horizontal = 10.dp, vertical = 8.dp)) {
                            Text(
                                item.title + if (item.archived) " (archived)" else "",
                                color = Color.White,
                                fontSize = 12.sp,
                            )
                            Text(
                                "${item.status} · gen ${item.generation} · " +
                                    "${item.messageCount} msg · ${budgetText(item)}",
                                color = Muted,
                                fontSize = 9.sp,
                                fontFamily = FontFamily.Monospace,
                            )
                            Row(horizontalArrangement = Arrangement.End) {
                                TextButton(
                                    onClick = { onArchive(item, !item.archived) },
                                    contentPadding = PaddingValues(horizontal = 4.dp),
                                ) {
                                    Text(
                                        if (item.archived) "Restore" else "Archive",
                                        color = Warning,
                                        fontSize = 9.sp,
                                    )
                                }
                                TextButton(
                                    onClick = { onDelete(item) },
                                    contentPadding = PaddingValues(horizontal = 4.dp),
                                ) { Text("Delete", color = Danger, fontSize = 9.sp) }
                            }
                        }
                    }
                }
                Spacer(Modifier.height(6.dp))
                OutlinedButton(
                    onClick = onCreate,
                    modifier = Modifier.fillMaxWidth(),
                ) { Text("New room", fontSize = 11.sp) }
                HorizontalDivider(
                    color = Panel,
                    modifier = Modifier.padding(vertical = 8.dp),
                )
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text(
                        "GENERATIONS",
                        color = GridGreenDim,
                        fontSize = 10.sp,
                        fontFamily = FontFamily.Monospace,
                        modifier = Modifier.weight(1f),
                    )
                    TextButton(onClick = onRefreshGenerations) {
                        Text("Refresh", color = Muted, fontSize = 9.sp)
                    }
                }
                if (generations.isEmpty()) {
                    Text("No generations yet.", color = Muted, fontSize = 11.sp)
                }
                generations.forEach { row ->
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Text(
                            "gen ${row.generation}",
                            color = if (row.rolledBack) Muted else GridGreen,
                            fontSize = 10.sp,
                            fontFamily = FontFamily.Monospace,
                            modifier = Modifier.width(52.dp),
                        )
                        Column(Modifier.weight(1f)) {
                            Text(
                                "${row.name} · ${row.kind}",
                                color = Color.White,
                                fontSize = 11.sp,
                            )
                            Text(
                                (if (row.rolledBack) "rolled back" else "active") +
                                    " · tests ${if (row.testsOk) "pass" else "fail"}" +
                                    " · ${row.proposalId}",
                                color = Muted,
                                fontSize = 9.sp,
                                fontFamily = FontFamily.Monospace,
                            )
                        }
                    }
                }
            }
        },
        confirmButton = {
            TextButton(onClick = onDismiss) { Text("Close", color = Muted) }
        },
    )
}

@Composable
private fun DnaChangesDialog(
    proposalId: String,
    notes: String,
    onNotesChange: (String) -> Unit,
    onSubmit: () -> Unit,
    onDismiss: () -> Unit,
) {
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text("Request changes", color = Warning) },
        text = {
            Column {
                Text(
                    proposalId,
                    color = Muted,
                    fontSize = 10.sp,
                    fontFamily = FontFamily.Monospace,
                )
                Spacer(Modifier.height(8.dp))
                OutlinedTextField(
                    value = notes,
                    onValueChange = onNotesChange,
                    placeholder = {
                        Text("What should OpenCode change?", color = Muted)
                    },
                    minLines = 3,
                    maxLines = 6,
                    modifier = Modifier.fillMaxWidth(),
                )
            }
        },
        confirmButton = {
            TextButton(
                onClick = onSubmit,
                enabled = notes.trim().isNotEmpty(),
            ) { Text("Send", color = GridGreen) }
        },
        dismissButton = {
            TextButton(onClick = onDismiss) { Text("Cancel", color = Muted) }
        },
    )
}

private fun dnaTranscript(room: DnaRoom?, messages: List<DnaMessage>): String =
    buildString {
        appendLine("DNA room: ${room?.title ?: "?"} (${room?.id ?: "?"})")
        appendLine("Status: ${room?.status ?: "idle"} · generation ${room?.generation ?: 0}")
        appendLine()
        messages.forEach { message ->
            appendLine("[${message.sender}] ${message.content}")
            appendLine()
        }
    }

@Composable
private fun LifeScreen(
    baseUrl: String,
    token: String,
    onBack: () -> Unit,
) {
    BackHandler { onBack() }
    val scope = rememberCoroutineScope()
    var life by remember { mutableStateOf<LifeStatus?>(null) }
    var focus by remember { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf("") }
    var tab by remember { mutableStateOf("Feed") }
    val feedState = rememberLazyListState()
    val infoScroll = rememberScrollState()
    val lifecycleOwner = LocalLifecycleOwner.current

    LaunchedEffect(baseUrl, token, lifecycleOwner) {
        lifecycleOwner.lifecycle.repeatOnLifecycle(Lifecycle.State.RESUMED) {
            while (true) {
                val result = withContext(Dispatchers.IO) {
                    try {
                        Result.success(fetchLifeStatus(baseUrl, token))
                    } catch (cancelled: CancellationException) {
                        throw cancelled
                    } catch (failure: Exception) {
                        Result.failure(failure)
                    }
                }
                result.onSuccess {
                    life = it
                    error = ""
                }.onFailure {
                    if (life == null) {
                        error = "Life: ${it.message ?: it.javaClass.simpleName}"
                    }
                }
                delay(2000)
            }
        }
    }

    LaunchedEffect(life?.events?.size) {
        val events = life?.events
        if (!events.isNullOrEmpty()) {
            feedState.animateScrollToItem(events.lastIndex)
        }
    }

    LaunchedEffect(tab) {
        infoScroll.scrollTo(0)
    }

    fun act(action: String) {
        if (busy) return
        busy = true
        error = ""
        scope.launch {
            val failure = withContext(Dispatchers.IO) {
                try {
                    postLifeAction(baseUrl, token, action, focus.trim())
                    null
                } catch (cancelled: CancellationException) {
                    throw cancelled
                } catch (failure: Exception) {
                    failure
                }
            }
            if (failure != null) {
                error = "Life $action failed: ${failure.message ?: failure.javaClass.simpleName}"
            } else {
                val refreshed = withContext(Dispatchers.IO) {
                    try {
                        fetchLifeStatus(baseUrl, token)
                    } catch (cancelled: CancellationException) {
                        throw cancelled
                    } catch (_: Exception) {
                        null
                    }
                }
                if (refreshed != null) {
                    life = refreshed
                    error = ""
                }
            }
            busy = false
        }
    }

    Column(
        Modifier
            .fillMaxSize()
            .background(Background)
            .statusBarsPadding()
            .navigationBarsPadding()
            .imePadding()
            .padding(horizontal = 14.dp, vertical = 8.dp),
    ) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text("GRID Life", color = GridGreen, fontSize = 22.sp, fontWeight = FontWeight.Bold)
            Spacer(Modifier.width(8.dp))
            val state = life?.status ?: "idle"
            Text(
                state.uppercase(),
                color = when (state) {
                    "running" -> GridGreen
                    "paused", "stopping" -> Warning
                    else -> Muted
                },
                fontSize = 10.sp,
                fontFamily = FontFamily.Monospace,
            )
            Spacer(Modifier.weight(1f))
            TextButton(
                onClick = onBack,
                contentPadding = PaddingValues(horizontal = 6.dp),
            ) { Text("Back", fontSize = 11.sp) }
        }
        Text(
            life?.goal?.takeIf { it.isNotBlank() }?.let { "Goal: $it" }
                ?: "The life loop runs on the host.",
            color = Muted,
            fontSize = 10.sp,
            maxLines = 2,
            overflow = TextOverflow.Ellipsis,
        )
        Spacer(Modifier.height(8.dp))
        OutlinedTextField(
            value = focus,
            onValueChange = { focus = it },
            label = { Text("Focus (optional)", fontSize = 10.sp) },
            singleLine = true,
            modifier = Modifier.fillMaxWidth(),
        )
        Spacer(Modifier.height(8.dp))
        Row(
            Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.spacedBy(6.dp),
        ) {
            Button(
                onClick = { act("start") },
                enabled = !busy && life?.running != true,
                modifier = Modifier.weight(1f),
                colors = ButtonDefaults.buttonColors(
                    containerColor = GridGreen,
                    contentColor = Color.White,
                ),
            ) { Text("Start", fontSize = 11.sp) }
            OutlinedButton(
                onClick = { act(if (life?.paused == true) "resume" else "pause") },
                enabled = !busy && life?.running == true,
                modifier = Modifier.weight(1f),
            ) {
                Text(
                    if (life?.paused == true) "Resume" else "Pause",
                    fontSize = 11.sp,
                )
            }
            OutlinedButton(
                onClick = { act("stop") },
                enabled = !busy && life?.running == true,
                modifier = Modifier.weight(1f),
            ) { Text("Stop", color = Danger, fontSize = 11.sp) }
        }
        if (error.isNotBlank()) {
            Text(
                error,
                color = Danger,
                fontSize = 10.sp,
                modifier = Modifier.padding(top = 4.dp),
            )
        }
        if (life?.error?.isNotBlank() == true) {
            Text(life?.error ?: "", color = Danger, fontSize = 10.sp)
        }
        if (life?.status == "stopping") {
            Text(
                "Waiting for the current model call to finish…",
                color = Warning,
                fontSize = 10.sp,
            )
        }
        Spacer(Modifier.height(8.dp))
        Row(Modifier.fillMaxWidth()) {
            listOf("Feed", "Status", "Goals", "Diary").forEach { name ->
                TextButton(
                    onClick = { tab = name },
                    contentPadding = PaddingValues(horizontal = 4.dp, vertical = 0.dp),
                    modifier = Modifier.weight(1f),
                ) {
                    Text(
                        name.uppercase(),
                        color = if (tab == name) GridGreen else Muted,
                        fontSize = 9.sp,
                        fontFamily = FontFamily.Monospace,
                    )
                }
            }
        }
        when (tab) {
            "Feed" -> {
                LazyColumn(
                    state = feedState,
                    modifier = Modifier.weight(1f).fillMaxWidth(),
                    verticalArrangement = Arrangement.spacedBy(2.dp),
                ) {
                    val events = life?.events ?: emptyList()
                    if (events.isEmpty()) {
                        item {
                            Text(
                                "Start Life to see cycles and tools.",
                                color = Muted,
                                fontSize = 11.sp,
                            )
                        }
                    }
                    itemsIndexed(events) { _, line ->
                        Text(
                            line,
                            color = lifeEventColor(line),
                            fontSize = 10.sp,
                            lineHeight = 14.sp,
                            fontFamily = FontFamily.Monospace,
                        )
                    }
                }
            }
            else -> {
                val body = when (tab) {
                    "Goals" -> life?.goalsText ?: ""
                    "Diary" -> life?.diaryText ?: ""
                    else -> life?.statusText ?: ""
                }
                Text(
                    body.ifBlank { "No data yet." },
                    color = if (tab == "Status") GridGreenDim else Color.White,
                    fontSize = 10.sp,
                    lineHeight = 14.sp,
                    fontFamily = FontFamily.Monospace,
                    modifier = Modifier
                        .weight(1f)
                        .fillMaxWidth()
                        .verticalScroll(infoScroll),
                )
            }
        }
    }
}

private fun lifeEventColor(line: String): Color = when {
    line.startsWith("[life error]") -> Danger
    line.startsWith("Cycle") -> GridGreen
    line.startsWith("Goal") -> GridGreenDim
    line.startsWith("Running tool") || line.startsWith("Tool") -> Warning
    line.startsWith("Stop requested") -> Warning
    line.startsWith("Thinking") || line.startsWith("Resting") -> Muted
    else -> Color.White
}

@Composable
private fun ChatScreen(
    baseUrl: String,
    token: String,
    onSettings: () -> Unit,
    onLife: () -> Unit,
    onDna: () -> Unit,
    onMeetings: () -> Unit,
    onPilot: () -> Unit,
    onReviews: () -> Unit,
) {
    val scope = rememberCoroutineScope()
    val items = remember { mutableStateListOf<GridItem>() }
    val listState = rememberLazyListState()
    var input by remember { mutableStateOf(TextFieldValue("")) }
    var busy by remember { mutableStateOf(false) }
    var status by remember { mutableStateOf("Connecting") }
    var threadId by remember { mutableStateOf(GridAgentClient.newThreadId()) }
    var toolCommands by remember { mutableStateOf<List<SlashCommand>>(emptyList()) }
    var threads by remember { mutableStateOf<List<ThreadSummary>>(emptyList()) }
    var model by remember { mutableStateOf("") }
    var provider by remember { mutableStateOf("") }
    var providerOptions by remember { mutableStateOf<List<ProviderOption>>(emptyList()) }
    var models by remember { mutableStateOf<List<String>>(emptyList()) }
    var showHistory by remember { mutableStateOf(false) }
    var showModels by remember { mutableStateOf(false) }
    var showSecurity by remember { mutableStateOf(false) }
    var showPlugins by remember { mutableStateOf(false) }
    var showSideChat by remember { mutableStateOf(false) }
    var totalTokens by remember { mutableStateOf(0) }
    var lastTokens by remember { mutableStateOf(0) }
    var lastLatency by remember { mutableStateOf(0L) }
    var runCount by remember { mutableStateOf(0) }
    var currentAssistantId by remember { mutableStateOf<String?>(null) }
    var attachmentName by remember { mutableStateOf("") }
    var attachmentPayload by remember { mutableStateOf("") }
    val seenRunIds = remember { mutableSetOf<String>() }
    val context = LocalContext.current
    val attachmentPicker = rememberLauncherForActivityResult(
        ActivityResultContracts.OpenDocument()
    ) { uri ->
        if (uri != null) {
            val loaded = readAttachment(context, uri)
            if (loaded != null) {
                attachmentName = loaded.first
                attachmentPayload = loaded.second
            }
        }
    }
    val client = remember(baseUrl, token) { GridAgentClient(baseUrl, token) }
    val focusRequester = remember { FocusRequester() }
    val keyboard = LocalSoftwareKeyboardController.current
    val clipboard = LocalClipboardManager.current
    var chatCopied by remember { mutableStateOf(false) }
    LaunchedEffect(chatCopied) {
        if (chatCopied) {
            delay(1500)
            chatCopied = false
        }
    }

    LaunchedEffect(baseUrl, token) {
        status = "Connecting"
        val failure = withContext(Dispatchers.IO) { healthFailure(baseUrl, token) }
        if (failure == null) {
            status = "Ready"
            val loaded = withContext(Dispatchers.IO) {
                val info = runCatching { fetchProviderInfo(baseUrl, token) }.getOrNull()
                val currentModels = runCatching { fetchCurrentModels(baseUrl, token) }
                    .getOrDefault(emptyList())
                val list = runCatching { fetchThreads(baseUrl, token) }
                    .getOrDefault(emptyList())
                Triple(info, currentModels, list)
            }
            toolCommands = withContext(Dispatchers.IO) { fetchToolCommands(baseUrl, token) }
            loaded.first?.let { info ->
                provider = info.provider
                model = info.model
                providerOptions = info.providers
            }
            models = loaded.second
            threads = loaded.third
        } else {
            status = if (failure.startsWith("Authentication")) "Auth failed" else "API offline"
            items.add(GridItem.Error(failure))
        }
    }

    LaunchedEffect(items.size) {
        if (items.isNotEmpty()) listState.animateScrollToItem(items.lastIndex)
    }

    val lifecycleOwner = LocalLifecycleOwner.current
    DisposableEffect(lifecycleOwner) {
        val observer = LifecycleEventObserver { _, event ->
            if (event == Lifecycle.Event.ON_RESUME && !busy) {
                scope.launch {
                    val failure = withContext(Dispatchers.IO) { healthFailure(baseUrl, token) }
                    if (failure == null) {
                        val refreshed = withContext(Dispatchers.IO) {
                            val info = runCatching { fetchProviderInfo(baseUrl, token) }.getOrNull()
                            val list = runCatching { fetchThreads(baseUrl, token) }
                                .getOrDefault(emptyList())
                            info to list
                        }
                        refreshed.first?.let { info ->
                            provider = info.provider
                            model = info.model
                            providerOptions = info.providers
                        }
                        threads = refreshed.second
                        if (status == "API offline" || status == "Connecting") {
                            status = "Ready"
                        }
                    } else if (status == "Connecting") {
                        status = "API offline"
                    }
                }
            }
        }
        lifecycleOwner.lifecycle.addObserver(observer)
        onDispose { lifecycleOwner.lifecycle.removeObserver(observer) }
    }

    fun handle(event: GridEvent) {
        val effects = reduceGridEvent(items, event, currentAssistantId)
        effects.threadId?.let { threadId = it }
        effects.status?.let { status = it }
        if (effects.clearAssistant) {
            currentAssistantId = null
        } else {
            effects.assistantId?.let { currentAssistantId = it }
        }
        effects.model?.let { model = it }
        if (effects.totalTokensDelta != 0) totalTokens += effects.totalTokensDelta
        effects.lastLatency?.let { lastLatency = it }
        effects.lastTokens?.let { lastTokens = it }
        if (effects.runCountDelta != 0) runCount += effects.runCountDelta
        if (effects.finished || effects.error) busy = false
        if (event is GridEvent.RunFinished) {
            HostNotifications.markRunFinishedSeen(context, event.runId)
        }
        if (lifecycleOwner.lifecycle.currentState != Lifecycle.State.RESUMED) {
            when (event) {
                is GridEvent.ApprovalRequired -> {
                    HostNotifications.markApprovalSeen(context, event.approvalId)
                    HostNotifications.notifyApproval(
                        context,
                        event.approvalId,
                        event.tool,
                        event.risk,
                    )
                }
                is GridEvent.RunFinished -> {
                    val preview = items
                        .filterIsInstance<GridItem.Assistant>()
                        .lastOrNull()
                        ?.text
                        ?.trim()
                        .orEmpty()
                    HostNotifications.notifyRunFinished(
                        context,
                        event.runId,
                        preview.ifBlank { "Run completed." },
                    )
                }
                is GridEvent.Error -> HostNotifications.notifyRunError(
                    context,
                    "error-${System.currentTimeMillis()}",
                    event.message,
                )
                else -> Unit
            }
        }
    }

    fun runPrompt(prompt: String, modelPrompt: String = prompt) {
        val runId = GridAgentClient.newId("run")
        seenRunIds.add(runId)
        items.add(GridItem.User(prompt))
        items.add(GridItem.Activity())
        busy = true
        status = "Sending"
        scope.launch {
            var completed = false
            var attempts = 0
            fun resetTransientItems() {
                val lastUser = items.indexOfLast { it is GridItem.User }
                if (lastUser >= 0) {
                    while (items.lastIndex > lastUser) items.removeAt(items.lastIndex)
                }
                items.add(GridItem.Activity())
            }
            try {
                while (!completed && attempts <= 6) {
                    try {
                        val flow = if (attempts == 0) {
                            client.run(modelPrompt, threadId, runId)
                        } else {
                            status = if (attempts == 1) {
                                "Reconnecting…"
                            } else {
                                "Reconnecting… (attempt ${attempts + 1})"
                            }
                            delay(500L * attempts)
                            resetTransientItems()
                            client.resume(threadId, runId, 0)
                        }
                        flow.collect { event ->
                            handle(event)
                            if (event is GridEvent.RunFinished || event is GridEvent.Error) {
                                completed = true
                            }
                        }
                        if (!completed) attempts += 1
                    } catch (cancelled: CancellationException) {
                        throw cancelled
                    } catch (error: Exception) {
                        attempts += 1
                        if (attempts > 6) {
                            val message = connectionAwareMessage(error, baseUrl)
                            items.add(GridItem.Error(message))
                            status = if (message.startsWith("GRID API is offline")) "API offline" else "Error"
                            break
                        }
                    }
                }
            } finally {
                busy = false
                finishActivity(items)
            }
            threads = runCatching {
                withContext(Dispatchers.IO) { fetchThreads(baseUrl, token) }
            }.getOrDefault(threads)
        }
    }

    fun refreshThreads() {
        scope.launch {
            threads = runCatching {
                withContext(Dispatchers.IO) { fetchThreads(baseUrl, token) }
            }.getOrDefault(threads)
        }
    }

    fun openThread(id: String) {
        if (busy) {
            items.add(GridItem.System("Wait for the current response to finish before opening a thread."))
            return
        }
        if (id == threadId) return
        scope.launch {
            status = "Loading thread..."
            try {
                val messages = withContext(Dispatchers.IO) {
                    fetchThreadMessages(baseUrl, token, id)
                }
                threadId = id
                items.clear()
                messages.forEach { message ->
                    when (message.role) {
                        "user" -> items.add(GridItem.User(message.content))
                        "assistant" -> if (message.content.isNotBlank()) {
                            items.add(
                                GridItem.Assistant(
                                    id = message.id.ifBlank { GridAgentClient.newId("msg") },
                                    text = message.content,
                                )
                            )
                        }
                        "tool" -> if (message.name.isNotBlank()) {
                            items.add(
                                GridItem.Tool(
                                    callId = message.id,
                                    name = message.name,
                                    args = message.args,
                                    result = message.content.ifBlank { "(no output)" },
                                    uiRoot = message.ui.ifBlank { null },
                                    surfaceId = message.surfaceId,
                                )
                            )
                        }
                    }
                }
                status = "Ready"
            } catch (error: Exception) {
                items.add(GridItem.Error(error.message ?: "Could not load that thread."))
                status = "Error"
            }
        }
    }

    fun runServerCommand(command: String) {
        if (busy) return
        busy = true
        status = "Running command"
        scope.launch {
            try {
                val output = withContext(Dispatchers.IO) {
                    postServerCommand(baseUrl, token, command)
                }
                items.add(GridItem.System(output))
            } catch (cancelled: CancellationException) {
                throw cancelled
            } catch (error: Exception) {
                items.add(GridItem.Error(error.message ?: "Command failed"))
            } finally {
                busy = false
                status = "Ready"
            }
        }
    }

    fun helpText(): String = buildString {
        val catalog = mergeSlashCommands(APP_COMMANDS, toolCommands)
        appendLine("GRID commands (${catalog.size}):")
        catalog.forEach { appendLine("  ${it.name.padEnd(16)} = ${it.description}") }
        appendLine()
        append("Type / to autocomplete; tap a suggestion to insert it.")
    }

    fun handleSlash(raw: String): Boolean {
        val command = raw.trim()
        if (!command.startsWith("/")) return false
        val name = command.substringBefore(" ").lowercase()
        val args = command.substringAfter(" ", "").trim()
        val toolName = name.removePrefix("/")
        when {
            name == "/help" -> items.add(GridItem.System(helpText()))
            name == "/new" -> {
                threadId = GridAgentClient.newThreadId()
                items.clear()
                status = "Ready"
            }
            name == "/clear" -> {
                items.clear()
                status = "Ready"
            }
            name == "/settings" -> onSettings()
            name == "/tool" -> {
                if (args.isBlank()) {
                    items.add(GridItem.System("Usage: /tool <name> <input>"))
                } else {
                    runPrompt(args)
                }
            }
            name == "/rea" -> {
                when {
                    args.isBlank() -> items.add(
                        GridItem.System("Usage: /rea authorized <url> | authorize|revoke|list|status")
                    )
                    args == "list" ||
                        args == "status" ||
                        args == "help" ||
                        args.startsWith("authorize ") ||
                        args.startsWith("revoke ") -> runServerCommand("/rea $args")
                    args.startsWith("authorized ") -> runPrompt("rea $args")
                    else -> runPrompt("rea authorized $args")
                }
            }
            name in SERVER_COMMANDS -> runServerCommand(command)
            toolCommands.any { it.name.equals("/$toolName", ignoreCase = true) } ->
                runPrompt(if (args.isEmpty()) toolName else "$toolName $args")
            else -> items.add(
                GridItem.System("Unknown command: $name\nType /help for available commands.")
            )
        }
        return true
    }

    fun send() {
        val prompt = input.text.trim()
        if (prompt.isEmpty()) return
        if (busy) {
            val runId = client.activeRunId
            if (prompt.startsWith("/") || runId.isBlank()) return
            input = TextFieldValue("")
            scope.launch {
                try {
                    withContext(Dispatchers.IO) {
                        postAgentSteer(baseUrl, token, runId, prompt)
                    }
                } catch (cancelled: CancellationException) {
                    throw cancelled
                } catch (error: Exception) {
                    items.add(
                        GridItem.Error(
                            "Could not queue steering: ${error.message ?: "request failed"}"
                        )
                    )
                }
            }
            return
        }
        input = TextFieldValue("")
        if (prompt.startsWith("/") && handleSlash(prompt)) return
        val attached = attachmentPayload
        val visiblePrompt = prompt
        val modelPrompt = if (attached.isNotBlank()) {
            "[Attached file: $attachmentName]\n---\n$attached\n---\n\n$prompt"
        } else {
            visiblePrompt
        }
        attachmentName = ""
        attachmentPayload = ""
        runPrompt(visiblePrompt, modelPrompt)
    }

    fun stopActiveRun() {
        if (!busy) return
        val runId = client.activeRunId
        status = "Stopping…"
        if (runId.isBlank()) {
            busy = false
            finishActivity(items)
            status = "Stopped"
            return
        }
        scope.launch {
            withContext(Dispatchers.IO) {
                runCatching { postAgentCancel(baseUrl, token, runId) }
            }
        }
    }

    fun attachActiveRun(run: ActiveAgentRun) {
        if (busy || run.runId.isBlank() || run.runId in seenRunIds) return
        seenRunIds.add(run.runId)
        if (run.threadId.isNotBlank()) threadId = run.threadId
        items.clear()
        items.add(
            GridItem.User(
                run.displayPrompt.ifBlank {
                    run.prompt.ifBlank { "Resumed run" }
                }
            )
        )
        items.add(GridItem.Activity())
        busy = true
        status = "Reconnecting…"
        scope.launch {
            var completed = false
            var attempts = 0
            fun resetTransientItems() {
                val lastUser = items.indexOfLast { it is GridItem.User }
                if (lastUser >= 0) {
                    while (items.lastIndex > lastUser) items.removeAt(items.lastIndex)
                }
                items.add(GridItem.Activity())
            }
            try {
                while (!completed && attempts <= 6) {
                    try {
                        if (attempts > 0) {
                            status = "Reconnecting… (attempt ${attempts + 1})"
                            delay(500L * attempts)
                            resetTransientItems()
                        }
                        client.resume(threadId, run.runId, 0).collect { event ->
                            handle(event)
                            if (event is GridEvent.RunFinished || event is GridEvent.Error) {
                                completed = true
                            }
                        }
                        if (!completed) attempts += 1
                    } catch (cancelled: CancellationException) {
                        throw cancelled
                    } catch (error: Exception) {
                        attempts += 1
                        if (attempts > 6) {
                            val message = connectionAwareMessage(error, baseUrl)
                            items.add(GridItem.Error(message))
                            status = if (message.startsWith("GRID API is offline")) "API offline" else "Error"
                            break
                        }
                    }
                }
            } finally {
                busy = false
                finishActivity(items)
            }
            threads = runCatching {
                withContext(Dispatchers.IO) { fetchThreads(baseUrl, token) }
            }.getOrDefault(threads)
        }
    }

    LaunchedEffect(baseUrl, token, busy) {
        if (busy || token.isBlank()) return@LaunchedEffect
        val active = withContext(Dispatchers.IO) {
            runCatching { fetchActiveAgentRun(baseUrl, token) }.getOrNull()
        }
        if (active != null) attachActiveRun(active)
    }

    val allCommands = remember(toolCommands) {
        mergeSlashCommands(APP_COMMANDS, toolCommands)
    }
    val palette = remember(input.text, allCommands) {
        buildSlashPalette(input.text, allCommands)
    }
    val ghostSuggestion = suggestNextPrompt(
        items = items,
        input = input.text,
        running = busy,
        hasAttachments = attachmentName.isNotBlank() || attachmentPayload.isNotBlank(),
        paletteOpen = palette != null,
    )

    fun resolveApproval(index: Int, approval: GridItem.Approval, decision: String) {
        if (approval.resolved) return
        items[index] = approval.copy(resolved = true)
        scope.launch {
            val ok = withContext(Dispatchers.IO) {
                postApproval(baseUrl, token, approval.id, decision)
            }
            if (!ok) {
                items[index] = approval.copy(resolved = false)
                items.add(GridItem.Error("Approval request failed. Is the host still running?"))
            }
        }
    }

    Column(
        Modifier
            .fillMaxSize()
            .background(Background)
            .statusBarsPadding()
            .navigationBarsPadding()
            .imePadding()
    ) {
        Column(
            Modifier
                .fillMaxWidth()
                .padding(horizontal = 16.dp)
                .padding(top = 6.dp, bottom = 4.dp),
        ) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(
                    "GRID",
                    color = OnSurface,
                    fontSize = 20.sp,
                    fontWeight = FontWeight.Bold,
                    letterSpacing = (-0.2).sp,
                )
                Spacer(Modifier.width(8.dp))
                Box(
                    Modifier
                        .size(7.dp)
                        .background(if (status == "API offline") Danger else GridGreen, RoundedCornerShape(50))
                )
                Spacer(Modifier.width(6.dp))
                Text(
                    status,
                    color = if (status == "API offline") Danger else Muted,
                    fontSize = 11.sp,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                    modifier = Modifier.weight(1f),
                )
                TextButton(
                    onClick = { showSideChat = true },
                    contentPadding = PaddingValues(horizontal = 4.dp),
                    modifier = Modifier.semantics {
                        contentDescription = "Side chat about this thread"
                    },
                ) {
                    Text("Side", color = GridGreenDim, fontSize = 11.sp)
                }
                TextButton(
                    onClick = {
                        clipboard.setText(
                            AnnotatedString(fullChatText(threadId, model, provider, items))
                        )
                        chatCopied = true
                    },
                    contentPadding = PaddingValues(horizontal = 7.dp),
                    modifier = Modifier.semantics {
                        contentDescription = "Copy full chat"
                    },
                ) {
                    Text(
                        if (chatCopied) "Copied" else "Copy",
                        color = Muted,
                        fontSize = 11.sp,
                    )
                }
                TextButton(
                    onClick = {
                        threadId = GridAgentClient.newThreadId()
                        items.clear()
                        status = "Ready"
                    },
                    contentPadding = PaddingValues(horizontal = 7.dp),
                ) { Text("New", color = GridGreen, fontSize = 12.sp, fontWeight = FontWeight.SemiBold) }
                TextButton(
                    onClick = onSettings,
                    contentPadding = PaddingValues(horizontal = 7.dp),
                ) { Text("Settings", color = Muted, fontSize = 11.sp) }
            }
            Row(
                Modifier.fillMaxWidth().padding(top = 2.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Surface(
                    color = Panel,
                    shape = RoundedCornerShape(10.dp),
                    modifier = Modifier.weight(1f).clickable { showModels = true },
                ) {
                    Column(Modifier.padding(horizontal = 10.dp, vertical = 6.dp)) {
                        Text(
                            model.ifBlank { "Choose model" },
                            color = OnSurface,
                            fontSize = 12.sp,
                            fontWeight = FontWeight.Medium,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis,
                        )
                        Text(
                            provider.ifBlank { "Provider" } + " \u00b7 tap to change",
                            color = Muted,
                            fontSize = 10.sp,
                            maxLines = 1,
                        )
                    }
                }
            }
            Row(
                Modifier.fillMaxWidth().padding(top = 2.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Text(
                    threadId,
                    color = Muted,
                    fontSize = 9.sp,
                    fontFamily = FontFamily.Monospace,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                    modifier = Modifier.weight(1f),
                )
                Row(
                    Modifier.horizontalScroll(rememberScrollState()),
                    horizontalArrangement = Arrangement.spacedBy(0.dp),
                ) {
                    TextButton(
                        onClick = onLife,
                        contentPadding = PaddingValues(horizontal = 6.dp),
                    ) { Text("Life", color = Muted, fontSize = 11.sp) }
                    TextButton(
                        onClick = onDna,
                        contentPadding = PaddingValues(horizontal = 6.dp),
                    ) { Text("DNA", color = Muted, fontSize = 11.sp) }
                    TextButton(
                        onClick = onMeetings,
                        contentPadding = PaddingValues(horizontal = 6.dp),
                    ) { Text("Meetings", color = Muted, fontSize = 11.sp) }
                    TextButton(
                        onClick = onPilot,
                        contentPadding = PaddingValues(horizontal = 6.dp),
                    ) { Text("Pilot", color = Muted, fontSize = 11.sp) }
                    TextButton(
                        onClick = onReviews,
                        contentPadding = PaddingValues(horizontal = 6.dp),
                    ) { Text("Reviews", color = Muted, fontSize = 11.sp) }
                    TextButton(
                        onClick = {
                            showHistory = true
                            refreshThreads()
                        },
                        contentPadding = PaddingValues(horizontal = 6.dp),
                    ) { Text("History", color = Muted, fontSize = 11.sp) }
                    TextButton(
                        onClick = { showSecurity = true },
                        contentPadding = PaddingValues(horizontal = 6.dp),
                    ) { Text("Security", color = Muted, fontSize = 11.sp) }
                    TextButton(
                        onClick = { showPlugins = true },
                        contentPadding = PaddingValues(horizontal = 4.dp),
                    ) { Text("Plugins", color = Muted, fontSize = 11.sp) }
                }
            }
            Row(
                Modifier.fillMaxWidth().padding(top = 1.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Text(
                    "${formatTokens(totalTokens)} tok \u00b7 $runCount runs",
                    color = Muted,
                    fontSize = 9.sp,
                    modifier = Modifier.weight(1f),
                )
                Text(
                    "last ${formatDuration(lastLatency)} \u00b7 ${formatTokens(lastTokens)} tok",
                    color = Muted,
                    fontSize = 9.sp,
                )
            }
            HorizontalDivider(
                color = OnSurface.copy(alpha = 0.08f),
                modifier = Modifier.padding(top = 6.dp),
            )
        }

        LazyColumn(
            state = listState,
            modifier = Modifier.weight(1f).fillMaxWidth(),
            contentPadding = PaddingValues(horizontal = 14.dp, vertical = 10.dp),
            verticalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            if (items.isEmpty()) {
                item {
                    Column(
                        Modifier.fillMaxWidth().padding(top = 64.dp),
                        horizontalAlignment = Alignment.CenterHorizontally,
                    ) {
                        Text(
                            "What can I help with?",
                            color = OnSurface,
                            fontSize = 23.sp,
                            fontWeight = FontWeight.Bold,
                            letterSpacing = (-0.3).sp,
                        )
                        Spacer(Modifier.height(4.dp))
                        Text(
                            "Ask a question or type / for commands.",
                            color = Muted,
                            fontSize = 12.sp,
                        )
                    }
                }
            }
            itemsIndexed(items) { index, item ->
                when (item) {
                    is GridItem.User -> UserBubble(item.text)
                    is GridItem.Assistant -> AssistantBubble(
                        text = item.text,
                        durationMs = item.durationMs,
                        tokens = item.tokens,
                        estimated = item.estimated,
                    )
                    is GridItem.Tool -> ToolCard(item)
                    is GridItem.Ui -> GridUiCard(
                        surfaceId = item.surfaceId,
                        root = item.root,
                        fallback = item.fallback,
                    )
                    is GridItem.Activity -> ActivityCard(item)
                    is GridItem.Artifact -> ArtifactCard(item.path)
                    is GridItem.Approval -> ApprovalCard(
                        approval = item,
                        onApprove = { resolveApproval(index, item, "approve") },
                        onDeny = { resolveApproval(index, item, "deny") },
                    )
                    is GridItem.Error -> MessageCard(item.message, Danger)
                    is GridItem.System -> MessageCard(item.message, GridGreenDim)
                    is GridItem.Note -> MessageCard(item.text, Muted)
                }
            }
        }

        Column(Modifier.fillMaxWidth().padding(horizontal = 12.dp, vertical = 8.dp)) {
            palette?.let { panel ->
                Surface(
                    color = PanelRaised,
                    shape = RoundedCornerShape(10.dp),
                    modifier = Modifier.fillMaxWidth().padding(bottom = 6.dp),
                ) {
                    Column(Modifier.padding(6.dp)) {
                        Row(
                            Modifier.fillMaxWidth().padding(horizontal = 8.dp, vertical = 3.dp),
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Text(
                                panel.header,
                                color = GridGreen,
                                fontSize = 9.sp,
                                letterSpacing = 1.2.sp,
                            )
                            Spacer(Modifier.weight(1f))
                            Text("Tap to insert", color = Muted, fontSize = 9.sp)
                        }
                        LazyColumn(Modifier.fillMaxWidth().heightIn(max = 220.dp)) {
                            itemsIndexed(panel.suggestions) { _, suggestion ->
                                Row(
                                    Modifier
                                        .fillMaxWidth()
                                        .clickable {
                                            input = TextFieldValue(
                                                suggestion.applyText,
                                                TextRange(suggestion.applyText.length),
                                            )
                                            focusRequester.requestFocus()
                                            keyboard?.show()
                                        }
                                        .padding(horizontal = 8.dp, vertical = 7.dp),
                                    verticalAlignment = Alignment.CenterVertically,
                                ) {
                                    Text(
                                        suggestion.label,
                                        color = GridGreen,
                                        fontSize = 12.sp,
                                        fontFamily = FontFamily.Monospace,
                                        modifier = Modifier.width(130.dp),
                                    )
                                    Text(
                                        "= ${suggestion.description}",
                                        color = Muted,
                                        fontSize = 11.sp,
                                        maxLines = 2,
                                    )
                                }
                            }
                        }
                    }
                }
            }
            if (attachmentName.isNotBlank()) {
                Row(
                    Modifier.fillMaxWidth().padding(bottom = 5.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Text(
                        "Attached: $attachmentName",
                        color = GridGreenDim,
                        fontSize = 10.sp,
                        fontFamily = FontFamily.Monospace,
                        modifier = Modifier.weight(1f),
                    )
                    TextButton(onClick = {
                        attachmentName = ""
                        attachmentPayload = ""
                    }) {
                        Text("Remove", color = Danger, fontSize = 10.sp)
                    }
                }
            }
            if (ghostSuggestion.isNotBlank() && palette == null) {
                Surface(
                    color = Panel,
                    shape = RoundedCornerShape(10.dp),
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(bottom = 5.dp)
                        .clickable {
                            input = TextFieldValue(
                                ghostSuggestion,
                                TextRange(ghostSuggestion.length),
                            )
                            focusRequester.requestFocus()
                            keyboard?.show()
                        },
                ) {
                    Row(
                        Modifier.padding(horizontal = 10.dp, vertical = 6.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Text("Next prompt:", color = Muted, fontSize = 10.sp)
                        Spacer(Modifier.width(6.dp))
                        Text(
                            ghostSuggestion,
                            color = GridGreenDim,
                            fontSize = 11.sp,
                            fontWeight = FontWeight.Medium,
                            maxLines = 2,
                            overflow = TextOverflow.Ellipsis,
                            modifier = Modifier.weight(1f),
                        )
                        Spacer(Modifier.width(6.dp))
                        Text("Tap", color = Muted, fontSize = 9.sp)
                    }
                }
            }
            Row(
                Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.Bottom,
            ) {
                OutlinedTextField(
                    value = input,
                    onValueChange = { input = it },
                    modifier = Modifier.weight(1f).focusRequester(focusRequester),
                    placeholder = {
                        Text(
                            if (busy) "Steer the run\u2026" else "Message GRID\u2026",
                            color = Muted,
                            fontSize = 14.sp,
                        )
                    },
                    shape = RoundedCornerShape(22.dp),
                    maxLines = 4,
                    colors = OutlinedTextFieldDefaults.colors(
                        focusedBorderColor = GridGreen,
                        unfocusedBorderColor = OnSurface.copy(alpha = 0.14f),
                        focusedContainerColor = Panel,
                        unfocusedContainerColor = Panel,
                        cursorColor = GridGreen,
                        focusedTextColor = OnSurface,
                        unfocusedTextColor = OnSurface,
                    ),
                    keyboardOptions = KeyboardOptions(imeAction = ImeAction.Send),
                    keyboardActions = KeyboardActions(onSend = { send() }),
                )
                Spacer(Modifier.width(6.dp))
                OutlinedButton(
                    onClick = { attachmentPicker.launch(arrayOf("*/*")) },
                    enabled = !busy,
                    shape = CircleShape,
                    contentPadding = PaddingValues(0.dp),
                    modifier = Modifier.size(44.dp).semantics {
                        contentDescription = "Attach file"
                    },
                ) {
                    Text("+", color = if (busy) Muted else OnSurface, fontSize = 20.sp)
                }
                Spacer(Modifier.width(6.dp))
                Button(
                    onClick = {
                        if (busy) {
                            stopActiveRun()
                        } else {
                            send()
                        }
                    },
                    enabled = if (busy) {
                        client.activeRunId.isNotBlank()
                    } else {
                        input.text.isNotBlank()
                    },
                    shape = CircleShape,
                    contentPadding = PaddingValues(0.dp),
                    colors = ButtonDefaults.buttonColors(
                        containerColor = GridGreen,
                        contentColor = Color.White,
                        disabledContainerColor = PanelRaised,
                        disabledContentColor = Muted,
                    ),
                    modifier = Modifier.size(44.dp),
                ) {
                    if (busy) {
                        Box(
                            Modifier
                                .size(12.dp)
                                .background(Color.White, RoundedCornerShape(2.dp))
                        )
                    } else {
                        Text("\u2191", fontSize = 18.sp, fontWeight = FontWeight.Bold)
                    }
                }
            }
        }
    }

    if (showHistory) {
        HistoryDialog(
            threads = threads,
            activeThreadId = threadId,
            onOpen = { id ->
                showHistory = false
                openThread(id)
            },
            onRefresh = { refreshThreads() },
            onClear = {
                scope.launch {
                    try {
                        val cleared = withContext(Dispatchers.IO) {
                            clearThreads(baseUrl, token)
                        }
                        threads = withContext(Dispatchers.IO) {
                            fetchThreads(baseUrl, token)
                        }
                        items.add(
                            GridItem.System(
                                "Cleared $cleared saved thread(s). Memory and profile were not changed."
                            )
                        )
                    } catch (error: Exception) {
                        items.add(GridItem.Error(error.message ?: "Could not clear history."))
                    }
                }
            },
            onDelete = { id ->
                if (id == threadId && busy) {
                    items.add(
                        GridItem.System(
                            "Stop the current response before deleting this chat."
                        )
                    )
                } else {
                    scope.launch {
                        try {
                            val message = withContext(Dispatchers.IO) {
                                deleteThread(baseUrl, token, id)
                            }
                            threads = withContext(Dispatchers.IO) {
                                fetchThreads(baseUrl, token)
                            }
                            if (id == threadId) {
                                threadId = GridAgentClient.newThreadId()
                                items.clear()
                            }
                            items.add(GridItem.System(message))
                        } catch (error: Exception) {
                            items.add(
                                GridItem.Error(error.message ?: "Could not delete chat.")
                            )
                        }
                    }
                }
            },
            onDismiss = { showHistory = false },
        )
    }

    if (showSecurity) {
        SecurityDialog(
            baseUrl = baseUrl,
            token = token,
            onDismiss = { showSecurity = false },
        )
    }
    if (showPlugins) {
        PluginsDialog(
            baseUrl = baseUrl,
            token = token,
            onDismiss = { showPlugins = false },
        )
    }
    if (showSideChat) {
        SideChatDialog(
            baseUrl = baseUrl,
            token = token,
            items = items,
            threadId = threadId,
            running = busy,
            onDismiss = { showSideChat = false },
        )
    }
    if (showModels) {
        ModelProviderDialog(
            baseUrl = baseUrl,
            token = token,
            currentProvider = provider,
            currentModel = model,
            providers = providerOptions,
            currentModels = models,
            onApplied = { providerId, modelName, message ->
                provider = providerId
                model = modelName
                showModels = false
                items.add(GridItem.System(message))
                scope.launch {
                    models = runCatching {
                        withContext(Dispatchers.IO) { fetchCurrentModels(baseUrl, token) }
                    }.getOrDefault(models)
                }
            },
            onDismiss = { showModels = false },
        )
    }
}

private data class SideChatMessage(val role: String, val text: String)

@Composable
private fun SideChatDialog(
    baseUrl: String,
    token: String,
    items: List<GridItem>,
    threadId: String,
    running: Boolean,
    onDismiss: () -> Unit,
) {
    val scope = rememberCoroutineScope()
    val messages = remember { mutableStateListOf<SideChatMessage>() }
    var question by remember { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf("") }
    val listState = rememberLazyListState()

    LaunchedEffect(messages.size, busy) {
        if (messages.isNotEmpty()) {
            listState.animateScrollToItem(messages.lastIndex)
        }
    }

    fun submit() {
        val text = question.trim()
        if (text.isEmpty() || busy) return
        busy = true
        error = ""
        question = ""
        messages.add(SideChatMessage("user", text))
        val context = buildSideChatContext(items)
        scope.launch {
            try {
                val answer = withContext(Dispatchers.IO) {
                    askSideChat(baseUrl, token, text, context)
                }
                messages.add(
                    SideChatMessage("assistant", answer.ifBlank { "(no answer)" })
                )
            } catch (cancelled: CancellationException) {
                throw cancelled
            } catch (failure: Exception) {
                error = failure.message ?: "Side chat failed."
            } finally {
                busy = false
            }
        }
    }

    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text("Side chat", color = GridGreen) },
        text = {
            Column(Modifier.heightIn(max = 500.dp)) {
                Text(
                    "Ephemeral side chat about this thread" +
                        (if (threadId.isNotBlank()) " ($threadId)" else "") +
                        ". Context only \u2014 no tools, files or memory are changed.",
                    color = Muted,
                    fontSize = 10.sp,
                    lineHeight = 14.sp,
                )
                Spacer(Modifier.height(6.dp))
                LazyColumn(
                    state = listState,
                    modifier = Modifier.fillMaxWidth().heightIn(max = 260.dp),
                    verticalArrangement = Arrangement.spacedBy(6.dp),
                ) {
                    if (messages.isEmpty() && !busy) {
                        item {
                            Text(
                                "Try \"What changed so far?\" or \"What is still open?\"",
                                color = Muted,
                                fontSize = 11.sp,
                                lineHeight = 16.sp,
                            )
                        }
                    }
                    itemsIndexed(messages) { _, message ->
                        val isUser = message.role == "user"
                        Surface(
                            color = if (isUser) Color(0xFF12325A) else PanelRaised,
                            shape = RoundedCornerShape(10.dp),
                            modifier = Modifier.fillMaxWidth(),
                        ) {
                            Column(Modifier.padding(8.dp)) {
                                Text(
                                    if (isUser) "YOU" else "GRID // SIDE",
                                    color = if (isUser) GridGreen else GridGreenDim,
                                    fontSize = 9.sp,
                                    fontFamily = FontFamily.Monospace,
                                )
                                Text(
                                    message.text,
                                    color = OnSurface,
                                    fontSize = 11.sp,
                                    lineHeight = 16.sp,
                                )
                            }
                        }
                    }
                    if (busy) {
                        item {
                            Text(
                                "Thinking about the thread\u2026",
                                color = Muted,
                                fontSize = 10.sp,
                            )
                        }
                    }
                }
                if (error.isNotBlank()) {
                    Spacer(Modifier.height(4.dp))
                    Text(error, color = Danger, fontSize = 10.sp)
                }
                Spacer(Modifier.height(6.dp))
                Row(verticalAlignment = Alignment.Bottom) {
                    OutlinedTextField(
                        value = question,
                        onValueChange = { question = it },
                        modifier = Modifier.weight(1f),
                        placeholder = {
                            Text("Ask about this thread\u2026", color = Muted, fontSize = 11.sp)
                        },
                        maxLines = 3,
                        textStyle = androidx.compose.ui.text.TextStyle(
                            color = OnSurface,
                            fontSize = 12.sp,
                        ),
                        keyboardOptions = KeyboardOptions(imeAction = ImeAction.Send),
                        keyboardActions = KeyboardActions(onSend = { submit() }),
                    )
                    Spacer(Modifier.width(5.dp))
                    Button(
                        onClick = { submit() },
                        enabled = !busy && question.isNotBlank(),
                        shape = RoundedCornerShape(10.dp),
                        colors = ButtonDefaults.buttonColors(
                            containerColor = GridGreen,
                            contentColor = Color.White,
                        ),
                    ) { Text("Send", fontSize = 11.sp) }
                }
            }
        },
        confirmButton = {
            TextButton(onClick = onDismiss) { Text("Close", color = Muted) }
        },
    )
}

@Composable
private fun PluginsDialog(
    baseUrl: String,
    token: String,
    onDismiss: () -> Unit,
) {
    val scope = rememberCoroutineScope()
    var plugins by remember { mutableStateOf<List<PluginStatus>?>(null) }
    var error by remember { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }

    fun load() {
        scope.launch {
            busy = true
            error = ""
            try {
                plugins = withContext(Dispatchers.IO) {
                    fetchPlugins(baseUrl, token)
                }
            } catch (cancelled: CancellationException) {
                throw cancelled
            } catch (failure: Exception) {
                error = failure.message ?: "Could not load plugins."
            } finally {
                busy = false
            }
        }
    }

    LaunchedEffect(Unit) { load() }

    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text("Plugins", color = GridGreen) },
        text = {
            Column(
                Modifier
                    .heightIn(max = 460.dp)
                    .verticalScroll(rememberScrollState()),
                verticalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                Text(
                    "Read-only view of plugins installed on the host. Install, enable/disable " +
                        "and run plugins on the host or Web Settings.",
                    color = Muted,
                    fontSize = 10.sp,
                    lineHeight = 14.sp,
                )
                if (error.isNotBlank()) {
                    Text(error, color = Danger, fontSize = 10.sp)
                }
                val current = plugins
                when {
                    current == null && busy -> {
                        Row(
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(8.dp),
                        ) {
                            CircularProgressIndicator(
                                modifier = Modifier.size(16.dp),
                                color = GridGreen,
                                strokeWidth = 2.dp,
                            )
                            Text("Loading plugins\u2026", color = Muted, fontSize = 11.sp)
                        }
                    }
                    current.isNullOrEmpty() -> {
                        Text("No plugins installed on host.", color = Muted, fontSize = 11.sp)
                    }
                    else -> {
                        current.forEach { plugin ->
                            Surface(
                                color = Panel,
                                shape = RoundedCornerShape(10.dp),
                                modifier = Modifier.fillMaxWidth(),
                            ) {
                                Column(
                                    Modifier.padding(10.dp),
                                    verticalArrangement = Arrangement.spacedBy(4.dp),
                                ) {
                                    Row(verticalAlignment = Alignment.CenterVertically) {
                                        Text(
                                            plugin.name,
                                            color = OnSurface,
                                            fontSize = 12.sp,
                                            fontWeight = FontWeight.Medium,
                                            maxLines = 1,
                                            overflow = TextOverflow.Ellipsis,
                                            modifier = Modifier.weight(1f),
                                        )
                                        Text(
                                            if (plugin.enabled) "ENABLED" else "DISABLED",
                                            color = if (plugin.enabled) GridGreen else Muted,
                                            fontSize = 9.sp,
                                            fontFamily = FontFamily.Monospace,
                                        )
                                        Spacer(Modifier.width(6.dp))
                                        Text(
                                            if (plugin.integrityOk) "VERIFIED" else "TAMPERED",
                                            color = if (plugin.integrityOk) GridGreenDim else Danger,
                                            fontSize = 9.sp,
                                            fontFamily = FontFamily.Monospace,
                                        )
                                    }
                                    Text(
                                        "${plugin.id} \u00b7 v${plugin.version.ifBlank { "?" }} \u00b7 ${plugin.kind}" +
                                            if (plugin.toolName.isNotBlank()) " \u00b7 tool ${plugin.toolName}" else "",
                                        color = Muted,
                                        fontSize = 9.sp,
                                        fontFamily = FontFamily.Monospace,
                                    )
                                    if (plugin.description.isNotBlank()) {
                                        Text(
                                            plugin.description,
                                            color = OnSurface,
                                            fontSize = 10.sp,
                                            lineHeight = 14.sp,
                                        )
                                    }
                                    val meta = buildList {
                                        add("license ${plugin.license.ifBlank { "?" }}")
                                        if (plugin.permissions.isNotEmpty()) {
                                            add("permissions: ${plugin.permissions.joinToString(", ")}")
                                        }
                                    }.joinToString(" \u00b7 ")
                                    Text(meta, color = Muted, fontSize = 9.sp)
                                }
                            }
                        }
                    }
                }
            }
        },
        confirmButton = {
            TextButton(onClick = { load() }, enabled = !busy) {
                Text("Refresh", color = GridGreen)
            }
        },
        dismissButton = {
            TextButton(onClick = onDismiss) { Text("Close", color = Muted) }
        },
    )
}

@Composable
private fun SecurityDialog(
    baseUrl: String,
    token: String,
    onDismiss: () -> Unit,
) {
    val scope = rememberCoroutineScope()
    var status by remember { mutableStateOf<SecurityStatus?>(null) }
    var error by remember { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }

    fun load() {
        scope.launch {
            busy = true
            error = ""
            try {
                status = withContext(Dispatchers.IO) {
                    fetchSecurityStatus(baseUrl, token)
                }
            } catch (failure: Exception) {
                error = failure.message ?: "Could not load security status."
            } finally {
                busy = false
            }
        }
    }

    fun switchTo(preset: String) {
        scope.launch {
            busy = true
            error = ""
            try {
                status = withContext(Dispatchers.IO) {
                    postSecurityPreset(baseUrl, token, preset)
                }
            } catch (failure: Exception) {
                error = failure.message ?: "Could not apply security preset."
            } finally {
                busy = false
            }
        }
    }

    LaunchedEffect(Unit) { load() }

    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text("Security policy", color = GridGreen) },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                val current = status
                if (current == null) {
                    Text("Loading security status…", color = Muted, fontSize = 12.sp)
                } else {
                    Text(
                        "Network: ${current.networkMode}",
                        color = GridGreenDim,
                        fontSize = 12.sp,
                        fontFamily = FontFamily.Monospace,
                    )
                    Text(
                        "Sandbox: ${current.effectiveSandbox}" +
                            " (Docker ${if (current.dockerAvailable) "available" else "unavailable"})",
                        color = GridGreenDim,
                        fontSize = 12.sp,
                        fontFamily = FontFamily.Monospace,
                    )
                    Text(
                        if (current.trustedLocal) {
                            "Trusted local is ON: host shell + open network."
                        } else {
                            "Safe preset is ON: allowlisted network + container shell."
                        },
                        color = if (current.trustedLocal) Warning else Muted,
                        fontSize = 11.sp,
                    )
                }
                if (error.isNotBlank()) {
                    Text(error, color = Danger, fontSize = 11.sp)
                }
                Text(
                    "Trusted local is an explicit override for machines without Docker " +
                        "or for trusted local use. It disables the network allowlist and runs " +
                        "shell commands on the host.",
                    color = Muted,
                    fontSize = 10.sp,
                )
            }
        },
        confirmButton = {
            val current = status
            if (current != null) {
                TextButton(
                    onClick = {
                        switchTo(if (current.trustedLocal) "safe" else "trusted_local")
                    },
                    enabled = !busy,
                ) {
                    Text(
                        if (current.trustedLocal) "Use safe mode" else "Trusted local",
                        color = if (current.trustedLocal) GridGreenDim else Warning,
                    )
                }
            }
        },
        dismissButton = {
            TextButton(onClick = onDismiss) { Text("Close", color = Muted) }
        },
        containerColor = PanelRaised,
        titleContentColor = GridGreen,
        textContentColor = Muted,
    )
}

@Composable
private fun UserBubble(text: String) {
    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.End) {
        Surface(
            color = GridGreen,
            shape = RoundedCornerShape(
                topStart = 20.dp,
                topEnd = 20.dp,
                bottomEnd = 6.dp,
                bottomStart = 20.dp,
            ),
            modifier = Modifier.fillMaxWidth(0.86f),
        ) {
            Column(Modifier.padding(start = 12.dp, end = 6.dp, top = 4.dp, bottom = 8.dp)) {
                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.End) {
                    CopyButton(text, tint = Color.White.copy(alpha = 0.78f))
                }
                Text(
                    text,
                    color = Color.White,
                    modifier = Modifier.padding(end = 6.dp),
                    fontSize = 14.sp,
                    lineHeight = 20.sp,
                )
            }
        }
    }
}

@Composable
private fun MessageContent(text: String) {
    val blocks = remember(text) { splitMessageBlocks(text) }
    if (blocks.size == 1 && blocks[0] is MessageBlock.Text) {
        Text(
            (blocks[0] as MessageBlock.Text).text,
            color = OnSurface,
            modifier = Modifier.padding(end = 7.dp, top = 2.dp),
            fontSize = 14.5.sp,
            lineHeight = 21.sp,
        )
    } else {
        Column(
            Modifier.padding(end = 7.dp, top = 2.dp),
            verticalArrangement = Arrangement.spacedBy(6.dp),
        ) {
            blocks.forEach { block ->
                when (block) {
                    is MessageBlock.Text -> Text(
                        block.text,
                        color = OnSurface,
                        fontSize = 14.5.sp,
                        lineHeight = 21.sp,
                    )
                    is MessageBlock.Diff -> DiffBlockView(block.text)
                }
            }
        }
    }
}

@Composable
private fun DiffBlockView(text: String) {
    val lines = remember(text) { parseDiffLines(text) }
    val scroll = rememberScrollState()
    Surface(
        color = Color(0xFF0B0B0D),
        shape = RoundedCornerShape(10.dp),
        modifier = Modifier.fillMaxWidth().padding(top = 4.dp),
    ) {
        Column(
            Modifier
                .fillMaxWidth()
                .horizontalScroll(scroll)
                .padding(vertical = 4.dp)
        ) {
            lines.forEach { line ->
                val background = when (line.kind) {
                    DiffLineKind.Add -> GridGreen.copy(alpha = 0.12f)
                    DiffLineKind.Del -> Danger.copy(alpha = 0.13f)
                    DiffLineKind.Hunk -> GridGreenDim.copy(alpha = 0.10f)
                    else -> Color.Transparent
                }
                val foreground = when (line.kind) {
                    DiffLineKind.Add -> OnSurface
                    DiffLineKind.Del -> Danger
                    DiffLineKind.Hunk -> GridGreenDim
                    DiffLineKind.Meta -> Muted
                    DiffLineKind.Context -> OnSurface.copy(alpha = 0.88f)
                    DiffLineKind.Empty -> Muted
                }
                Row(
                    Modifier
                        .fillMaxWidth()
                        .background(background)
                        .padding(horizontal = 8.dp, vertical = 1.dp),
                ) {
                    Text(
                        line.sign,
                        color = foreground.copy(alpha = 0.72f),
                        fontSize = 9.sp,
                        fontFamily = FontFamily.Monospace,
                        modifier = Modifier.width(16.dp),
                    )
                    Text(
                        line.body.ifEmpty { " " },
                        color = foreground,
                        fontSize = 10.sp,
                        fontFamily = FontFamily.Monospace,
                        softWrap = false,
                    )
                }
            }
        }
    }
}

@Composable
private fun AssistantBubble(
    text: String,
    durationMs: Long = 0,
    tokens: Int = 0,
    estimated: Boolean = false,
) {
    Surface(
        color = Panel,
        shape = RoundedCornerShape(16.dp),
        modifier = Modifier.fillMaxWidth(0.94f),
    ) {
        Column(Modifier.padding(start = 13.dp, end = 7.dp, top = 8.dp, bottom = 10.dp)) {
            Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                Text("GRID", color = GridGreen, fontSize = 10.sp, fontWeight = FontWeight.SemiBold)
                Spacer(Modifier.weight(1f))
                CopyButton(text)
            }
            MessageContent(text.ifBlank { "\u2026" })
            if (durationMs > 0 || tokens > 0) {
                Text(
                    "${formatDuration(durationMs)} · ${formatTokens(tokens)}" +
                        (if (estimated) " est." else "") + " tok",
                    color = Muted,
                    fontSize = 9.sp,
                    modifier = Modifier.padding(top = 5.dp),
                )
            }
        }
    }
}

@Composable
private fun ToolCard(item: GridItem.Tool) {
    val result = item.result
    val uiRoot = item.uiRoot
    Card(
        colors = CardDefaults.cardColors(containerColor = Panel),
        shape = RoundedCornerShape(14.dp),
        modifier = Modifier.fillMaxWidth(),
    ) {
        Column(Modifier.padding(12.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text("Tool", color = Muted, fontSize = 11.sp, fontWeight = FontWeight.SemiBold)
                Spacer(Modifier.width(6.dp))
                Text(item.name, color = OnSurface, fontWeight = FontWeight.SemiBold, fontSize = 13.sp)
                Spacer(Modifier.weight(1f))
                if (result != null) {
                    CopyButton(result)
                } else {
                    CircularProgressIndicator(
                        modifier = Modifier.size(13.dp),
                        color = GridGreen,
                        strokeWidth = 2.dp,
                    )
                }
            }
            if (item.args.isNotBlank()) {
                Text(
                    item.args,
                    color = Muted,
                    fontSize = 10.sp,
                    fontFamily = FontFamily.Monospace,
                    modifier = Modifier.padding(top = 5.dp),
                )
            }
            result?.let {
                HorizontalDivider(
                    color = OnSurface.copy(alpha = 0.08f),
                    modifier = Modifier.padding(vertical = 7.dp),
                )
                val ui = uiRoot?.takeIf { root -> root.isNotBlank() }
                if (ui != null) {
                    val node = remember(ui) { parseGridUi(ui) }
                    if (node != null) {
                        GridUiNodeView(node, it)
                    } else {
                        Text(
                            it.take(1200),
                            color = OnSurface.copy(alpha = 0.84f),
                            fontSize = 11.sp,
                            fontFamily = FontFamily.Monospace,
                        )
                    }
                } else if (looksLikeUnifiedDiff(it)) {
                    DiffBlockView(it)
                } else {
                    Text(
                        it.take(1200),
                        color = OnSurface.copy(alpha = 0.84f),
                        fontSize = 11.sp,
                        fontFamily = FontFamily.Monospace,
                    )
                }
            }
        }
    }
}

@Composable
private fun GridUiCard(
    surfaceId: String,
    root: String,
    fallback: String,
) {
    val node = remember(root, surfaceId) { parseGridUi(root) }
    Card(
        colors = CardDefaults.cardColors(containerColor = Panel),
        shape = RoundedCornerShape(14.dp),
        modifier = Modifier.fillMaxWidth(),
    ) {
        Column(Modifier.padding(12.dp)) {
            if (node == null) {
                Text(
                    fallback.ifBlank { "Unsupported UI surface." },
                    color = GridGreenDim,
                    fontSize = 10.sp,
                    fontFamily = FontFamily.Monospace,
                )
            } else {
                GridUiNodeView(node, fallback)
            }
        }
    }
}

@Composable
private fun GridUiNodeView(
    node: GridUiNode,
    fallback: String,
) {
    when (node) {
        is GridUiNode.Card -> {
            val tone = when (node.tone) {
                "success" -> Color(0xFF142A19)
                "warning" -> Color(0xFF33260F)
                "danger" -> Color(0xFF351B18)
                else -> Panel
            }
            Surface(
                color = tone,
                shape = RoundedCornerShape(8.dp),
                modifier = Modifier.fillMaxWidth(),
            ) {
                Column(Modifier.padding(10.dp)) {
                    if (node.title.isNotBlank()) {
                        Text(
                            node.title,
                            color = Color.White,
                            fontSize = 13.sp,
                            fontWeight = FontWeight.SemiBold,
                        )
                    }
                    if (node.subtitle.isNotBlank()) {
                        Text(node.subtitle, color = Muted, fontSize = 10.sp)
                    }
                    if (node.children.isNotEmpty()) {
                        Spacer(Modifier.height(7.dp))
                        Column(verticalArrangement = Arrangement.spacedBy(7.dp)) {
                            node.children.forEach { child ->
                                GridUiNodeView(child, fallback)
                            }
                        }
                    }
                }
            }
        }
        is GridUiNode.Markdown -> {
            if (node.text.isNotBlank()) {
                Text(
                    node.text,
                    color = GridGreenDim,
                    fontSize = 11.sp,
                    lineHeight = 17.sp,
                )
            }
        }
        is GridUiNode.KeyValue -> {
            Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                node.items.forEach { item ->
                    Row(Modifier.fillMaxWidth()) {
                        Text(
                            item.label,
                            color = Muted,
                            fontSize = 10.sp,
                            modifier = Modifier.width(110.dp),
                        )
                        Text(
                            item.value.ifBlank { "—" },
                            color = GridGreenDim,
                            fontSize = 10.sp,
                            fontFamily = FontFamily.Monospace,
                            modifier = Modifier.weight(1f),
                        )
                    }
                }
            }
        }
        is GridUiNode.Table -> {
            if (node.columns.isNotEmpty() || node.rows.isNotEmpty()) {
                val scroll = rememberScrollState()
                Column(Modifier.fillMaxWidth().horizontalScroll(scroll)) {
                    Row(
                        Modifier
                            .background(PanelRaised, RoundedCornerShape(4.dp))
                            .padding(horizontal = 6.dp, vertical = 5.dp)
                    ) {
                        node.columns.forEach { column ->
                            Text(
                                column,
                                color = GridGreen,
                                fontSize = 10.sp,
                                fontWeight = FontWeight.SemiBold,
                                modifier = Modifier.width(130.dp),
                            )
                        }
                    }
                    node.rows.forEach { row ->
                        Row(Modifier.padding(horizontal = 6.dp, vertical = 4.dp)) {
                            row.forEach { cell ->
                                Text(
                                    cell,
                                    color = GridGreenDim,
                                    fontSize = 10.sp,
                                    fontFamily = FontFamily.Monospace,
                                    modifier = Modifier.width(130.dp),
                                )
                            }
                        }
                        HorizontalDivider(color = PanelRaised)
                    }
                }
            }
        }
        is GridUiNode.Artifact -> {
            Text(
                "Artifact: ${node.path}",
                color = GridGreen,
                fontSize = 10.sp,
                fontFamily = FontFamily.Monospace,
            )
        }
        is GridUiNode.Unknown -> {
            Text(
                fallback.ifBlank { "Unsupported component: ${node.type}" },
                color = Muted,
                fontSize = 10.sp,
            )
        }
    }
}

@Composable
private fun ArtifactCard(path: String) {
    Card(
        colors = CardDefaults.cardColors(containerColor = Panel),
        shape = RoundedCornerShape(14.dp),
        modifier = Modifier.fillMaxWidth(),
    ) {
        Column(Modifier.padding(12.dp)) {
            Text("Artifact", color = Muted, fontSize = 11.sp, fontWeight = FontWeight.SemiBold)
            Text(
                path,
                color = OnSurface.copy(alpha = 0.86f),
                fontSize = 11.sp,
                fontFamily = FontFamily.Monospace,
                modifier = Modifier.padding(top = 4.dp),
            )
            Text("Open it on the desktop host.", color = Muted, fontSize = 11.sp)
        }
    }
}

@Composable
private fun ApprovalCard(
    approval: GridItem.Approval,
    onApprove: () -> Unit,
    onDeny: () -> Unit,
) {
    var armed by remember(approval.id) { mutableStateOf(false) }
    LaunchedEffect(approval.id) {
        delay(600.milliseconds)
        armed = true
    }
    Card(
        colors = CardDefaults.cardColors(containerColor = Color(0xFF2A2110)),
        shape = RoundedCornerShape(14.dp),
        modifier = Modifier.fillMaxWidth(),
    ) {
        Column(Modifier.padding(13.dp)) {
            Text("Approval needed", color = Warning, fontSize = 11.sp, fontWeight = FontWeight.SemiBold)
            Text(
                approval.tool,
                color = OnSurface,
                fontSize = 15.sp,
                fontWeight = FontWeight.SemiBold,
                modifier = Modifier.padding(top = 3.dp),
            )
            Text("risk: ${approval.risk}", color = Muted, fontSize = 10.sp)
            Text(
                approval.input,
                color = OnSurface.copy(alpha = 0.86f),
                fontSize = 11.sp,
                fontFamily = FontFamily.Monospace,
                modifier = Modifier.padding(top = 5.dp),
            )
            if (approval.resolved) {
                Text("Answered", color = Muted, fontSize = 12.sp, modifier = Modifier.padding(top = 8.dp))
            } else {
                Row(Modifier.padding(top = 9.dp)) {
                    Button(
                        onClick = onApprove,
                        enabled = armed,
                        shape = RoundedCornerShape(10.dp),
                        colors = ButtonDefaults.buttonColors(
                            containerColor = GridGreen,
                            contentColor = Color.White,
                        ),
                    ) { Text("Approve") }
                    Spacer(Modifier.width(8.dp))
                    OutlinedButton(
                        onClick = onDeny,
                        enabled = armed,
                        shape = RoundedCornerShape(10.dp),
                    ) { Text("Deny", color = OnSurface) }
                }
            }
        }
    }
}

@Composable
private fun MessageCard(message: String, color: Color) {
    Card(
        colors = CardDefaults.cardColors(containerColor = Panel),
        shape = RoundedCornerShape(14.dp),
        modifier = Modifier.fillMaxWidth(),
    ) {
        Row(
            Modifier.padding(start = 12.dp, end = 4.dp, top = 6.dp, bottom = 10.dp),
            verticalAlignment = Alignment.Top,
        ) {
            Text(
                message,
                color = color,
                modifier = Modifier.weight(1f),
                fontSize = 12.sp,
                lineHeight = 18.sp,
            )
            CopyButton(message)
        }
    }
}

@Composable
private fun CopyButton(text: String, tint: Color = Muted) {
    val clipboard = LocalClipboardManager.current
    var copied by remember { mutableStateOf(false) }
    LaunchedEffect(copied) {
        if (copied) {
            delay(1500)
            copied = false
        }
    }
    TextButton(
        onClick = {
            clipboard.setText(AnnotatedString(text))
            copied = true
        },
        contentPadding = PaddingValues(horizontal = 5.dp, vertical = 0.dp),
    ) {
        Text(
            if (copied) "Copied" else "Copy",
            color = if (copied) GridGreen else tint,
            fontSize = 10.sp,
        )
    }
}

@Composable
private fun HistoryDialog(
    threads: List<ThreadSummary>,
    activeThreadId: String,
    onOpen: (String) -> Unit,
    onRefresh: () -> Unit,
    onClear: () -> Unit,
    onDelete: (String) -> Unit,
    onDismiss: () -> Unit,
) {
    var confirmClear by remember { mutableStateOf(false) }
    var pendingDelete by remember { mutableStateOf<ThreadSummary?>(null) }
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text("History") },
        text = {
            if (confirmClear) {
                Text(
                    "Delete all saved threads? Memory, profile and persona are untouched.",
                    color = Color.White,
                    fontSize = 13.sp,
                )
            } else if (pendingDelete != null) {
                val target = pendingDelete
                Text(
                    "Delete this chat? \"${target?.title?.ifBlank { "(untitled)" } ?: "untitled"}\"\n\n" +
                        "Memory, profile and persona are untouched.",
                    color = Color.White,
                    fontSize = 13.sp,
                )
            } else {
                Column {
                    Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                        Text(
                            "${threads.size} saved thread(s)",
                            color = Muted,
                            fontSize = 10.sp,
                        )
                        Spacer(Modifier.weight(1f))
                        Text("Tap to open", color = Muted, fontSize = 10.sp)
                    }
                    if (threads.isEmpty()) {
                        Text(
                            "No saved threads yet. New runs appear here automatically.",
                            color = Muted,
                            fontSize = 12.sp,
                            modifier = Modifier.padding(vertical = 12.dp),
                        )
                    }
                    LazyColumn(Modifier.fillMaxWidth().heightIn(max = 380.dp)) {
                        itemsIndexed(threads) { _, thread ->
                            Row(
                                Modifier
                                    .fillMaxWidth()
                                    .background(
                                        if (thread.id == activeThreadId) Color(0xFF102A47) else Color.Transparent,
                                        RoundedCornerShape(6.dp),
                                    )
                                    .padding(horizontal = 8.dp, vertical = 7.dp),
                                verticalAlignment = Alignment.CenterVertically,
                            ) {
                                Column(
                                    Modifier
                                        .weight(1f)
                                        .clickable { onOpen(thread.id) },
                                ) {
                                    Text(
                                        thread.title.ifBlank { "(untitled)" },
                                        color = Color.White,
                                        fontSize = 13.sp,
                                        maxLines = 1,
                                        overflow = TextOverflow.Ellipsis,
                                    )
                                    Text(
                                        "${formatWhen(thread.updatedAt)} · ${thread.messageCount} messages" +
                                            (if (thread.id == activeThreadId) " · active" else ""),
                                        color = Muted,
                                        fontSize = 9.sp,
                                        fontFamily = FontFamily.Monospace,
                                    )
                                }
                                Text(
                                    "Delete",
                                    color = Danger,
                                    fontSize = 10.sp,
                                    modifier = Modifier
                                        .clickable { pendingDelete = thread }
                                        .padding(start = 8.dp, top = 6.dp, bottom = 6.dp),
                                )
                            }
                        }
                    }
                }
            }
        },
        confirmButton = {
            if (confirmClear) {
                TextButton(onClick = {
                    confirmClear = false
                    onClear()
                }) { Text("Delete", color = Danger) }
            } else if (pendingDelete != null) {
                TextButton(onClick = {
                    val target = pendingDelete
                    pendingDelete = null
                    if (target != null) onDelete(target.id)
                }) { Text("Delete", color = Danger) }
            } else {
                TextButton(onClick = onDismiss) { Text("Close") }
            }
        },
        dismissButton = {
            if (confirmClear) {
                TextButton(onClick = { confirmClear = false }) { Text("Cancel") }
            } else if (pendingDelete != null) {
                TextButton(onClick = { pendingDelete = null }) { Text("Cancel") }
            } else {
                Row {
                    TextButton(onClick = { confirmClear = true }) { Text("Clear", color = Danger) }
                    TextButton(onClick = onRefresh) { Text("Refresh") }
                }
            }
        },
    )
}

@Composable
private fun ModelProviderDialog(
    baseUrl: String,
    token: String,
    currentProvider: String,
    currentModel: String,
    providers: List<ProviderOption>,
    currentModels: List<String>,
    onApplied: (String, String, String) -> Unit,
    onDismiss: () -> Unit,
) {
    val scope = rememberCoroutineScope()
    var selectedProvider by remember {
        mutableStateOf(providers.firstOrNull { it.id == currentProvider } ?: providers.firstOrNull())
    }
    var models by remember {
        mutableStateOf(
            if (selectedProvider?.id == currentProvider) currentModels else emptyList()
        )
    }
    var loading by remember { mutableStateOf(false) }
    var applying by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<String?>(null) }

    fun loadProvider(option: ProviderOption) {
        selectedProvider = option
        error = null
        loading = true
        models = emptyList()
        scope.launch {
            try {
                models = withContext(Dispatchers.IO) {
                    fetchProviderModels(baseUrl, token, option.id, option.defaultUrl)
                }
            } catch (cancelled: CancellationException) {
                throw cancelled
            } catch (failure: Exception) {
                error = failure.message ?: "Could not load models."
            } finally {
                loading = false
            }
        }
    }

    fun apply(candidate: String) {
        if (applying) return
        applying = true
        error = null
        val option = selectedProvider
        scope.launch {
            try {
                val message = withContext(Dispatchers.IO) {
                    if (option != null && option.id != currentProvider) {
                        postProvider(
                            baseUrl,
                            token,
                            option.id,
                            option.defaultUrl,
                            candidate,
                        )
                    } else {
                        postModel(baseUrl, token, candidate)
                    }
                }
                onApplied(option?.id ?: currentProvider, candidate, message)
            } catch (cancelled: CancellationException) {
                throw cancelled
            } catch (failure: Exception) {
                error = failure.message ?: "Could not switch model."
            } finally {
                applying = false
            }
        }
    }

    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text("Model & provider") },
        text = {
            Column {
                Text("PROVIDER", color = Muted, fontSize = 9.sp, letterSpacing = 1.2.sp)
                providers.forEach { option ->
                    val active = option.id == currentProvider
                    Row(
                        Modifier
                            .fillMaxWidth()
                            .background(
                                if (selectedProvider?.id == option.id) Color(0xFF102A47) else Color.Transparent,
                                RoundedCornerShape(6.dp),
                            )
                            .clickable(enabled = option.available && !applying) {
                                loadProvider(option)
                            }
                            .padding(horizontal = 8.dp, vertical = 6.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Text(
                            option.name,
                            color = if (option.available) Color.White else Muted,
                            fontSize = 12.sp,
                        )
                        Spacer(Modifier.weight(1f))
                        Text(
                            when {
                                !option.available -> "unavailable"
                                active -> "active"
                                option.needsKey && !option.keySet -> "key missing"
                                else -> ""
                            },
                            color = when {
                                !option.available || (option.needsKey && !option.keySet) -> Warning
                                active -> GridGreenDim
                                else -> Muted
                            },
                            fontSize = 9.sp,
                        )
                    }
                }
                HorizontalDivider(color = PanelRaised, modifier = Modifier.padding(vertical = 6.dp))
                Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                    Text("MODEL", color = Muted, fontSize = 9.sp, letterSpacing = 1.2.sp)
                    Spacer(Modifier.weight(1f))
                    if (loading || applying) {
                        CircularProgressIndicator(
                            modifier = Modifier.size(12.dp),
                            color = GridGreen,
                            strokeWidth = 2.dp,
                        )
                    }
                }
                error?.let {
                    Text(it, color = Danger, fontSize = 10.sp, modifier = Modifier.padding(top = 3.dp))
                }
                LazyColumn(Modifier.fillMaxWidth().heightIn(max = 300.dp)) {
                    itemsIndexed(models) { _, candidate ->
                        val active = candidate == currentModel &&
                            (selectedProvider?.id ?: currentProvider) == currentProvider
                        Row(
                            Modifier
                                .fillMaxWidth()
                                .background(
                                    if (active) Color(0xFF102A47) else Color.Transparent,
                                    RoundedCornerShape(6.dp),
                                )
                                .clickable(enabled = !applying) { apply(candidate) }
                                .padding(horizontal = 8.dp, vertical = 7.dp),
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Text(
                                candidate,
                                color = GridGreenDim,
                                fontSize = 11.sp,
                                fontFamily = FontFamily.Monospace,
                                maxLines = 1,
                                overflow = TextOverflow.Ellipsis,
                                modifier = Modifier.weight(1f),
                            )
                            if (active) {
                                Text("active", color = GridGreenDim, fontSize = 9.sp)
                            }
                        }
                    }
                    if (models.isEmpty() && !loading) {
                        item {
                            Text(
                                "No models listed for this provider.",
                                color = Muted,
                                fontSize = 11.sp,
                                modifier = Modifier.padding(vertical = 8.dp),
                            )
                        }
                    }
                }
            }
        },
        confirmButton = {
            TextButton(onClick = onDismiss) { Text("Close") }
        },
    )
}

@Composable
private fun ActivityCard(activity: GridItem.Activity) {
    var dots by remember(activity.running) { mutableStateOf(1) }
    var seconds by remember(activity.running) { mutableStateOf(0) }
    LaunchedEffect(activity.running) {
        if (!activity.running) return@LaunchedEffect
        while (true) {
            delay(450)
            dots = (dots % 3) + 1
        }
    }
    LaunchedEffect(activity.running) {
        if (!activity.running) return@LaunchedEffect
        while (true) {
            delay(1000)
            seconds += 1
        }
    }
    val summary = activityText(activity)
    val label = if (activity.total == 0) "Thinking" + ".".repeat(dots) else "+$summary"
    Surface(
        color = Color(0xFF1C1C1E),
        shape = RoundedCornerShape(8.dp),
        modifier = Modifier.fillMaxWidth(),
    ) {
        Row(
            Modifier.padding(horizontal = 12.dp, vertical = 8.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            if (activity.running) {
                CircularProgressIndicator(
                    modifier = Modifier.size(13.dp),
                    color = GridGreen,
                    strokeWidth = 2.dp,
                )
            } else {
                Text("✓", color = GridGreenDim, fontSize = 11.sp)
            }
            Spacer(Modifier.width(9.dp))
            Text(
                label,
                color = if (activity.running) GridGreenDim else Muted,
                fontSize = 11.sp,
                fontFamily = FontFamily.Monospace,
            )
            if (activity.running && seconds > 0) {
                Spacer(Modifier.width(8.dp))
                Text("${seconds}s", color = Muted, fontSize = 10.sp)
            }
        }
    }
}

private fun activityText(activity: GridItem.Activity): String {
    val parts = mutableListOf<String>()
    fun add(count: Int, singular: String, plural: String) {
        if (count > 0) parts.add("$count ${if (count == 1) singular else plural}")
    }
    add(activity.commands, "command", "commands")
    add(activity.edits, "edit", "edits")
    add(activity.thoughts, "thought", "thoughts")
    add(activity.reads, "read", "reads")
    add(activity.tools, "tool", "tools")
    return parts.joinToString(" · ")
}

private fun fullChatText(
    threadId: String,
    model: String,
    provider: String,
    items: List<GridItem>,
): String {
    val text = StringBuilder()
    text.appendLine("GRID conversation")
    text.appendLine("Thread: $threadId")
    if (model.isNotBlank() || provider.isNotBlank()) {
        text.appendLine(
            "Model: ${model.ifBlank { "(unknown)" }} · " +
                provider.ifBlank { "(unknown)" }
        )
    }
    text.appendLine()
    items.forEach { item ->
        when (item) {
            is GridItem.User -> {
                text.appendLine("USER:")
                text.appendLine(item.text)
                text.appendLine()
            }
            is GridItem.Assistant -> {
                text.appendLine("GRID:")
                text.appendLine(item.text.ifBlank { "(no text)" })
                if (item.durationMs > 0 || item.tokens > 0) {
                    text.appendLine(
                        "(${formatDuration(item.durationMs)} · " +
                            "${formatTokens(item.tokens)}" +
                            (if (item.estimated) " est." else "") + " tok)"
                    )
                }
                text.appendLine()
            }
            is GridItem.Tool -> {
                text.appendLine("TOOL: ${item.name}")
                if (item.args.isNotBlank()) {
                    text.appendLine("Input: ${item.args}")
                }
                text.appendLine(
                    "Output: " + (item.result?.ifBlank { "(no output)" } ?: "(pending)")
                )
                text.appendLine()
            }
            is GridItem.Artifact -> {
                text.appendLine("ARTIFACT: ${item.path}")
                text.appendLine()
            }
            is GridItem.Ui -> {
                text.appendLine("UI:")
                text.appendLine(item.fallback)
                text.appendLine()
            }
            is GridItem.Approval -> {
                text.appendLine("APPROVAL: ${item.tool} (risk: ${item.risk})")
                text.appendLine("Input: ${item.input}")
                text.appendLine(
                    "Status: " + if (item.resolved) "answered" else "pending"
                )
                text.appendLine()
            }
            is GridItem.Error -> {
                text.appendLine("ERROR:")
                text.appendLine(item.message)
                text.appendLine()
            }
            is GridItem.System -> {
                text.appendLine("SYSTEM:")
                text.appendLine(item.message)
                text.appendLine()
            }
            is GridItem.Note -> {
                text.appendLine("NOTE:")
                text.appendLine(item.text)
                text.appendLine()
            }
            is GridItem.Activity -> {
                if (item.total > 0) {
                    text.appendLine("[${activityText(item)}]")
                    text.appendLine()
                }
            }
        }
    }
    return text.toString().trimEnd() + "\n"
}

private fun readAttachment(context: Context, uri: Uri): Pair<String, String>? {
    return try {
        val name = context.contentResolver.query(
            uri,
            arrayOf(OpenableColumns.DISPLAY_NAME),
            null,
            null,
            null,
        )?.use { cursor ->
            if (cursor.moveToFirst()) cursor.getString(0) else null
        }?.takeIf { it.isNotBlank() } ?: "attachment"
        val text = context.contentResolver.openInputStream(uri)?.use { stream ->
            stream.bufferedReader().readText()
        } ?: return null
        val clipped = if (text.length > 60_000) {
            text.take(60_000) + "\n[attachment truncated]"
        } else {
            text
        }
        name to clipped
    } catch (_: Exception) {
        null
    }
}

private fun formatDuration(ms: Long): String =
    if (ms <= 0) "0.0s" else "%.1fs".format(ms / 1000.0)

private fun formatTokens(tokens: Int): String =
    if (tokens >= 1000) "%.1fk".format(tokens / 1000.0) else tokens.toString()

private fun formatWhen(timestamp: String): String =
    timestamp.replace("T", " ").take(16).ifBlank { "unknown" }

private fun postApproval(
    baseUrl: String,
    token: String,
    approvalId: String,
    decision: String,
): Boolean {
    return try {
        val connection = URL("$baseUrl/api/v1/approvals/$approvalId").openConnection() as HttpURLConnection
        connection.requestMethod = "POST"
        connection.doOutput = true
        connection.setRequestProperty("Authorization", "Bearer $token")
        connection.setRequestProperty("Content-Type", "application/json")
        connection.connectTimeout = 5000
        connection.readTimeout = 5000
        try {
            connection.outputStream.use {
                it.write("{\"decision\":\"$decision\"}".toByteArray())
            }
            connection.responseCode in 200..299
        } finally {
            connection.disconnect()
        }
    } catch (_: Exception) {
        false
    }
}

private fun connectionAwareMessage(error: Throwable, baseUrl: String): String {
    var current: Throwable? = error
    while (current != null) {
        val text = current.message.orEmpty()
        if (
            current is java.net.ConnectException ||
            text.contains("Connection refused", ignoreCase = true) ||
            text.contains("Failed to connect", ignoreCase = true)
        ) {
            return "GRID API is offline at $baseUrl.\n" +
                "Start it with: python grid_agent.py --api --no-input"
        }
        current = current.cause
    }
    return error.message ?: error.toString()
}
