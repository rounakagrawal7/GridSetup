// Compose UI functions use PascalCase by convention.
@file:Suppress("FunctionName")

package ai.grid.desktop

import ai.grid.shared.DiffLineKind
import ai.grid.shared.GridAgentClient
import ai.grid.shared.GridEvent
import ai.grid.shared.GridItem
import ai.grid.shared.MessageBlock
import ai.grid.shared.SideChatContextItem
import ai.grid.shared.buildSideChatContext
import ai.grid.shared.finishActivity
import ai.grid.shared.looksLikeUnifiedDiff
import ai.grid.shared.parseDiffLines
import ai.grid.shared.reduceGridEvent
import ai.grid.shared.splitMessageBlocks
import ai.grid.shared.suggestNextPrompt
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.VerticalScrollbar
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.rememberScrollbarAdapter
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Shapes
import androidx.compose.material3.Surface
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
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
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.shadow
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.input.key.Key
import androidx.compose.ui.input.key.KeyEventType
import androidx.compose.ui.input.key.isShiftPressed
import androidx.compose.ui.input.key.key
import androidx.compose.ui.input.key.onPreviewKeyEvent
import androidx.compose.ui.input.key.type
import androidx.compose.ui.text.TextRange
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.input.TextFieldValue
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.TextUnit
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.window.Window
import androidx.compose.ui.window.application
import androidx.compose.ui.window.rememberWindowState
import java.awt.Desktop
import java.awt.FileDialog
import java.awt.Font
import java.awt.Frame
import java.awt.RenderingHints
import java.awt.SystemTray
import java.awt.Toolkit
import java.awt.TrayIcon
import java.awt.datatransfer.StringSelection
import java.awt.event.WindowAdapter
import java.awt.event.WindowEvent
import java.awt.image.BufferedImage
import java.io.File
import java.net.HttpURLConnection
import java.net.SocketTimeoutException
import java.net.URI
import java.net.http.HttpClient
import java.net.http.HttpRequest
import java.net.http.HttpResponse
import java.nio.file.Files
import java.nio.file.Path
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeoutOrNull
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.doubleOrNull
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import kotlin.time.Duration.Companion.milliseconds

private data class GridPalette(
    val background: Color,
    val panel: Color,
    val panelRaised: Color,
    val green: Color,
    val greenDim: Color,
    val muted: Color,
    val danger: Color,
    val warning: Color,
    val onSurface: Color,
    val onAccent: Color,
    val selected: Color,
    val userBubble: Color,
    val toolSurface: Color,
    val artifactSurface: Color,
    val warningSurface: Color,
    val dangerSurface: Color,
    val composerSurface: Color,
    val toneSuccess: Color,
    val toneWarning: Color,
    val toneDanger: Color,
    val toneDefault: Color,
)

private val DarkPalette = GridPalette(
    background = Color(0xFF0F0F11),
    panel = Color(0xFF18181A),
    panelRaised = Color(0xFF2C2C2E),
    green = Color(0xFF0A84FF),
    greenDim = Color(0xFF64D2FF),
    muted = Color(0xFF98989D),
    danger = Color(0xFFFF453A),
    warning = Color(0xFFFF9F0A),
    onSurface = Color(0xFFF5F5F7),
    onAccent = Color(0xFFFFFFFF),
    selected = Color(0xFF102A47),
    userBubble = Color(0xFF0A84FF),
    toolSurface = Color(0xFF1C1C1E),
    artifactSurface = Color(0xFF1C1C1E),
    warningSurface = Color(0xFF352711),
    dangerSurface = Color(0xFF351B18),
    composerSurface = Color(0xFF1D1D1F),
    toneSuccess = Color(0xFF142A19),
    toneWarning = Color(0xFF33260F),
    toneDanger = Color(0xFF351B18),
    toneDefault = Color(0xFF1C1C1E),
)

private val LightPalette = GridPalette(
    background = Color(0xFFF2F2F7),
    panel = Color(0xFFFFFFFF),
    panelRaised = Color(0xFFF2F2F7),
    green = Color(0xFF007AFF),
    greenDim = Color(0xFF0062CC),
    muted = Color(0xFF6E6E73),
    danger = Color(0xFFFF3B30),
    warning = Color(0xFFFF9500),
    onSurface = Color(0xFF1C1C1E),
    onAccent = Color(0xFFFFFFFF),
    selected = Color(0xFFE3F0FF),
    userBubble = Color(0xFF007AFF),
    toolSurface = Color(0xFFFFFFFF),
    artifactSurface = Color(0xFFFFFFFF),
    warningSurface = Color(0xFFFFF4E0),
    dangerSurface = Color(0xFFFFE9E7),
    composerSurface = Color(0xFFFFFFFF),
    toneSuccess = Color(0xFFE5F7EA),
    toneWarning = Color(0xFFFFF4E0),
    toneDanger = Color(0xFFFFE9E7),
    toneDefault = Color(0xFFF2F2F7),
)

private var ActivePalette by mutableStateOf(DarkPalette)
private var DarkMode by mutableStateOf(true)
private var NotificationsEnabled by mutableStateOf(true)
private var ThemeRoot: File? = null

private val GridShapes = Shapes(
    extraSmall = RoundedCornerShape(8.dp),
    small = RoundedCornerShape(12.dp),
    medium = RoundedCornerShape(16.dp),
    large = RoundedCornerShape(20.dp),
    extraLarge = RoundedCornerShape(26.dp),
)

internal val Background: Color get() = ActivePalette.background
internal val Panel: Color get() = ActivePalette.panel
internal val PanelRaised: Color get() = ActivePalette.panelRaised
internal val GridGreen: Color get() = ActivePalette.green
internal val GridGreenDim: Color get() = ActivePalette.greenDim
internal val Muted: Color get() = ActivePalette.muted
internal val Danger: Color get() = ActivePalette.danger
internal val Warning: Color get() = ActivePalette.warning
internal val OnSurface: Color get() = ActivePalette.onSurface
internal val OnAccent: Color get() = ActivePalette.onAccent
internal val SelectedSurface: Color get() = ActivePalette.selected
internal val UserBubbleColor: Color get() = ActivePalette.userBubble
internal val ToolSurface: Color get() = ActivePalette.toolSurface
internal val ArtifactSurface: Color get() = ActivePalette.artifactSurface
internal val WarningSurface: Color get() = ActivePalette.warningSurface
internal val DangerSurface: Color get() = ActivePalette.dangerSurface
internal val ComposerSurface: Color get() = ActivePalette.composerSurface
internal val ToneSuccess: Color get() = ActivePalette.toneSuccess
internal val ToneWarning: Color get() = ActivePalette.toneWarning
internal val ToneDanger: Color get() = ActivePalette.toneDanger
internal val ToneDefault: Color get() = ActivePalette.toneDefault

private fun applyDarkMode(enabled: Boolean) {
    DarkMode = enabled
    ActivePalette = if (enabled) DarkPalette else LightPalette
    ThemeRoot?.let { root ->
        try {
            File(root, "run").mkdirs()
            File(root, "run/desktop_theme.txt").writeText(if (enabled) "dark" else "light")
        } catch (_: Exception) {
            // The theme still applies for this session.
        }
    }
}

private fun loadDarkMode(root: File): Boolean {
    return try {
        val file = File(root, "run/desktop_theme.txt")
        if (!file.isFile) true else file.readText().trim().lowercase() != "light"
    } catch (_: Exception) {
        true
    }
}

private fun loadNotificationsEnabled(root: File): Boolean {
    return try {
        val file = File(root, "run/desktop_notifications.txt")
        if (!file.isFile) true else file.readText().trim() != "0"
    } catch (_: Exception) {
        true
    }
}

private fun applyNotificationsEnabled(enabled: Boolean, root: File? = ThemeRoot) {
    NotificationsEnabled = enabled
    root?.let { dir ->
        try {
            File(dir, "run").mkdirs()
            File(dir, "run/desktop_notifications.txt").writeText(if (enabled) "1" else "0")
        } catch (_: Exception) {
            // Preference still applies for this session.
        }
    }
}

private object DesktopNotifier {
    private var trayIcon: TrayIcon? = null
    private var trayAttempted = false

    private fun ensureTray(): TrayIcon? {
        trayIcon?.let { return it }
        if (trayAttempted) return null
        trayAttempted = true
        try {
            if (!SystemTray.isSupported()) return null
            val image = BufferedImage(16, 16, BufferedImage.TYPE_INT_ARGB)
            val g = image.createGraphics()
            try {
                g.setRenderingHint(
                    RenderingHints.KEY_ANTIALIASING,
                    RenderingHints.VALUE_ANTIALIAS_ON,
                )
                g.color = java.awt.Color(0x0A, 0x84, 0xFF)
                g.fillOval(1, 1, 14, 14)
                g.color = java.awt.Color.WHITE
                g.font = Font("SansSerif", Font.BOLD, 10)
                g.drawString("G", 4, 12)
            } finally {
                g.dispose()
            }
            val icon = TrayIcon(image, "GRID")
            icon.isImageAutoSize = true
            SystemTray.getSystemTray().add(icon)
            trayIcon = icon
        } catch (_: Exception) {
            trayIcon = null
        }
        return trayIcon
    }

    fun notify(title: String, body: String) {
        val clean = body.trim().replace(Regex("\\s+"), " ").take(180).ifBlank { "GRID" }
        val icon = ensureTray()
        if (icon != null) {
            try {
                icon.displayMessage(title, clean, TrayIcon.MessageType.INFO)
            } catch (_: Exception) {
                // Tray notifications can be disabled by the OS.
            }
        } else {
            try {
                Toolkit.getDefaultToolkit().beep()
            } catch (_: Exception) {
                // No notification surface available.
            }
        }
    }
}

private data class SlashSubcommand(
    val name: String,
    val description: String,
    val template: String? = null,
    val subcommands: List<SlashSubcommand> = emptyList(),
)

private data class SlashCommand(
    val name: String,
    val description: String,
    val template: String? = null,
    val subcommands: List<SlashSubcommand> = emptyList(),
    val source: String = "client",
)

private val SLASH_COMMANDS = listOf(
    SlashCommand("/help", "Show available commands and tools"),
    SlashCommand("/new", "Start a new thread"),
    SlashCommand("/clear", "Clear the current conversation"),
    SlashCommand("/exit", "Save memory and close GRID"),
    SlashCommand("/shutdown", "Save and stop the GRID host"),
    SlashCommand("/model", "Show the active model and how to switch"),
    SlashCommand("/provider", "Switch LLM provider"),
    SlashCommand("/tokens", "Show session token and timing stats"),
    SlashCommand(
        "/rea",
        "Authorized passive teardown: /rea authorized <url>",
        template = "/rea authorized ",
    ),
    SlashCommand("/tools", "List every GRID tool"),
    SlashCommand("/pair", "Show the phone pairing code and LAN URL"),
    SlashCommand("/dna", "Open the DNA evolution room"),
    SlashCommand("/tool", "Run a tool: /tool <name> <input>", template = "/tool "),
    SlashCommand(
        "/memory",
        "Recall, edit or forget layered memory",
        subcommands = listOf(
            SlashSubcommand("status", "Show memory status"),
            SlashSubcommand("list", "Stored memory with provenance"),
            SlashSubcommand("search", "Hybrid keyword + semantic search: <query>", "search "),
            SlashSubcommand("profile", "Show the user profile"),
            SlashSubcommand("add", "Teach a fact: <fact>", "add "),
            SlashSubcommand("forget", "Remove a profile fact: <text>", "forget "),
            SlashSubcommand("forget-item", "Forget a memory item: <layer> <id>", "forget-item "),
            SlashSubcommand("edit", "Edit an atom: <atom_id> <new text>", "edit "),
            SlashSubcommand("tombstones", "Show recent deletion tombstones"),
            SlashSubcommand("build-profile", "Rebuild from previous chats"),
            SlashSubcommand("clear-profile", "Clear the profile"),
            SlashSubcommand("clear", "Clear layered technical memory"),
        ),
    ),
    SlashCommand(
        "/security",
        "Network and sandbox policy preset",
        subcommands = listOf(
            SlashSubcommand("status", "Show network and sandbox policy"),
            SlashSubcommand("safe", "Allowlist network + Docker shell when available"),
            SlashSubcommand("trusted_local", "Open network + host shell override"),
            SlashSubcommand("allow", "Allow a host pattern: <host>", "allow "),
            SlashSubcommand("deny", "Deny a host pattern: <host>", "deny "),
            SlashSubcommand("remove", "Remove a host rule: <host>", "remove "),
        ),
    ),
    SlashCommand(
        "/subagents",
        "Isolated subagents: status, roles, history, run",
        subcommands = listOf(
            SlashSubcommand("status", "Show limits and run counts"),
            SlashSubcommand("roles", "List subagent roles and tools"),
            SlashSubcommand("history", "Recent subagent runs"),
            SlashSubcommand("run", "Run a subagent: <role> | <task>", "run "),
        ),
    ),
    SlashCommand(
        "/browser",
        "Headless browser: open, text, click, fill, screenshot",
        subcommands = listOf(
            SlashSubcommand("status", "Check Playwright, browser and session state"),
            SlashSubcommand("install", "Show install instructions"),
            SlashSubcommand("open", "Open a URL: <url>", "open "),
            SlashSubcommand("newtab", "Open a new tab: [url]", "newtab "),
            SlashSubcommand("tabs", "List open tabs"),
            SlashSubcommand("tab", "Switch to tab number: <n>", "tab "),
            SlashSubcommand("closetab", "Close a tab: [n]", "closetab "),
            SlashSubcommand("close", "Close the browser session"),
            SlashSubcommand("back", "Go back in history"),
            SlashSubcommand("forward", "Go forward in history"),
            SlashSubcommand("reload", "Reload the current page"),
            SlashSubcommand("info", "Show URL, title and tab count"),
            SlashSubcommand("text", "Extract visible text: [selector]", "text "),
            SlashSubcommand("html", "Extract HTML: [selector]", "html "),
            SlashSubcommand("links", "List links: [selector]", "links "),
            SlashSubcommand("click", "Click an element: <selector>", "click "),
            SlashSubcommand("fill", "Fill an input: <selector> | <value>", "fill "),
            SlashSubcommand("select", "Select an option: <selector> | <value>", "select "),
            SlashSubcommand("press", "Press a key: <key>", "press "),
            SlashSubcommand("wait", "Wait ms or visible selector: <ms|selector>", "wait "),
            SlashSubcommand("screenshot", "Capture a screenshot: [path]", "screenshot "),
            SlashSubcommand("pdf", "Save the page as PDF: [path]", "pdf "),
        ),
    ),
    SlashCommand(
        "/voice",
        "Local voice/TTS: speak, save audio, voices, auto",
        subcommands = listOf(
            SlashSubcommand("status", "Show TTS engine, voice and playback state"),
            SlashSubcommand("voices", "List installed local voices with gender"),
            SlashSubcommand("speak", "Speak text on the host: <text>", "speak "),
            SlashSubcommand("save", "Save speech audio: [path] | <text>", "save "),
            SlashSubcommand("stop", "Stop current speech playback"),
            SlashSubcommand("auto", "Speak chat replies automatically: on|off", "auto "),
            SlashSubcommand("gender", "Select voice gender: male|female|any", "gender "),
            SlashSubcommand("set", "Choose a specific installed voice: <name>", "set "),
            SlashSubcommand("help", "Show voice commands"),
        ),
    ),
    SlashCommand(
        "/life",
        "Status, goals, commitments, tick",
        subcommands = listOf(
            SlashSubcommand("status", "Current autopilot state"),
            SlashSubcommand("log", "Recent activity: [n]", "log "),
            SlashSubcommand("goals", "Active goals"),
            SlashSubcommand("goal", "add <title> | done <id>", "goal "),
            SlashSubcommand("commitments", "Open commitments"),
            SlashSubcommand("commitment", "add/done", "commitment "),
            SlashSubcommand("pause", "Pause autonomous work"),
            SlashSubcommand("resume", "Resume autonomous work"),
            SlashSubcommand("identity", "Show persona and identity"),
            SlashSubcommand("diary", "GRID's diary entries: [n]", "diary "),
        ),
    ),
    SlashCommand("/plan", "Toggle planner mode"),
    SlashCommand("/ref", "Read an offloaded tool output", template = "/ref "),
    SlashCommand(
        "/jobs",
        "List/show/toggle dynamic skills",
        subcommands = listOf(
            SlashSubcommand("list", "List dynamic skills"),
            SlashSubcommand("show", "Show a skill: <name>", "show "),
            SlashSubcommand("toggle", "Enable/disable: <name>", "toggle "),
            SlashSubcommand("new", "Create a skill (terminal)"),
            SlashSubcommand("edit", "Edit a skill (terminal): <name>", "edit "),
            SlashSubcommand("delete", "Delete a skill (terminal): <name>", "delete "),
        ),
    ),
    SlashCommand(
        "/persona",
        "View or set GRID persona",
        subcommands = listOf(
            SlashSubcommand("set", "Set persona: <name>", "set "),
            SlashSubcommand("clear", "Clear the persona"),
            SlashSubcommand("status", "Show the current persona"),
        ),
    ),
    SlashCommand("/social", "Moltbook social platform"),
    SlashCommand(
        "/pb",
        "PocketBase status/start/stop/sync",
        subcommands = listOf(
            SlashSubcommand("status", "PocketBase status"),
            SlashSubcommand("start", "Start PocketBase"),
            SlashSubcommand("stop", "Stop PocketBase"),
            SlashSubcommand("install", "Download the binary"),
            SlashSubcommand("sync", "Sync memory to PocketBase"),
        ),
    ),
    SlashCommand("/export", "Export server chat (json/txt/html)"),
    SlashCommand("/save", "Save server conversation memory"),
    SlashCommand("/comms", "Communication tools reference"),
    SlashCommand("/ctf", "Local CTF sandbox"),
    SlashCommand("/game", "Game worlds"),
    SlashCommand("/gcal", "Google Calendar"),
    SlashCommand("/gsheet", "Google Sheets + Excel"),
)

private val SERVER_COMMANDS = setOf(
    "/help", "/memory", "/security", "/subagents", "/browser", "/voice", "/life",
    "/schedule", "/gateway", "/rea", "/plan", "/compact", "/prompt", "/ref",
    "/jobs", "/pb", "/persona", "/social", "/comms", "/ctf", "/game", "/video",
    "/last30days", "/cli_harness", "/machines", "/catalog", "/plugins", "/ops", "/gcal",
    "/gsheet", "/save", "/export", "/model", "/tools", "/pair",
)

private fun mergeSlashCommands(
    app: List<SlashCommand>,
    host: List<SlashCommand>,
): List<SlashCommand> {
    val merged = LinkedHashMap<String, SlashCommand>()
    app.forEach { command -> merged[command.name.lowercase()] = command }
    host.forEach { entry ->
        val key = entry.name.lowercase()
        val base = merged[key]
        merged[key] = if (base == null) {
            entry
        } else {
            base.copy(
                template = base.template ?: entry.template,
                subcommands = if (entry.subcommands.isNotEmpty()) {
                    entry.subcommands
                } else {
                    base.subcommands
                },
                source = entry.source,
            )
        }
    }
    return merged.values.sortedBy { it.name }
}

private data class SlashPaletteData(
    val header: String,
    val entries: List<PaletteEntry>,
)

private fun slashSubEntry(
    commandName: String,
    parentParts: List<String>,
    sub: SlashSubcommand,
): PaletteEntry {
    val base = (listOf(commandName) + parentParts + sub.name).joinToString(" ")
    if (sub.subcommands.isNotEmpty()) {
        return PaletteEntry(
            label = sub.name,
            description = sub.description,
            applyText = "$base ",
        )
    }
    if (sub.template != null) {
        return PaletteEntry(
            label = sub.name,
            description = sub.description,
            applyText = "$commandName ${sub.template}",
        )
    }
    return PaletteEntry(
        label = sub.name,
        description = sub.description,
        applyText = "$base ",
        executeText = base,
    )
}

private fun buildSlashSuggestions(
    input: String,
    commands: List<SlashCommand>,
): SlashPaletteData? {
    val text = input.trimStart()
    if (!text.startsWith("/") || Regex("\\s{2,}").containsMatchIn(text)) return null
    if (!text.contains(" ")) {
        val prefix = text.lowercase()
        val matches = commands.filter { it.name.lowercase().startsWith(prefix) }
        if (matches.isEmpty()) return null
        return SlashPaletteData(
            header = "Commands · ${matches.size} of ${commands.size}",
            entries = matches.map { command ->
                PaletteEntry(
                    label = command.name,
                    description = command.description,
                    applyText = if (command.subcommands.isNotEmpty()) {
                        "${command.name} "
                    } else {
                        command.template ?: "${command.name} "
                    },
                    executeText = if (command.subcommands.isEmpty()) command.name else null,
                )
            },
        )
    }
    val tokens = text.split(Regex("\\s+")).filter { it.isNotEmpty() }
    if (tokens.isEmpty()) return null
    val command = commands.firstOrNull {
        it.name.equals(tokens[0], ignoreCase = true)
    } ?: return null
    val subs = command.subcommands
    if (subs.isEmpty()) return null
    val trailingSpace = text.endsWith(" ")
    if (tokens.size == 1 || (tokens.size == 2 && !trailingSpace)) {
        val prefix = if (tokens.size == 2) tokens[1] else ""
        val filtered = subs.filter { it.name.startsWith(prefix, ignoreCase = true) }
        if (filtered.isEmpty()) return null
        return SlashPaletteData(
            header = "Subcommands · ${command.name} · ${filtered.size}",
            entries = filtered.map { sub -> slashSubEntry(command.name, emptyList(), sub) },
        )
    }
    if (tokens.size == 2 || (tokens.size == 3 && !trailingSpace)) {
        val parent = subs.firstOrNull {
            it.name.equals(tokens[1], ignoreCase = true)
        } ?: return null
        if (parent.subcommands.isEmpty()) return null
        val prefix = if (tokens.size == 3) tokens[2] else ""
        val filtered = parent.subcommands.filter {
            it.name.startsWith(prefix, ignoreCase = true)
        }
        if (filtered.isEmpty()) return null
        return SlashPaletteData(
            header = "Subcommands · ${command.name} ${parent.name} · ${filtered.size}",
            entries = filtered.map { sub ->
                slashSubEntry(command.name, listOf(parent.name), sub)
            },
        )
    }
    return null
}

fun main(args: Array<String>) {
    application {
        val baseUrl = argument(args, "--url") ?: "http://127.0.0.1:8771"
        val token = loadToken(args)
        val projectRoot = argument(args, "--root")?.let { File(it) } ?: findProjectRoot()
        val startInDeck = args.contains("--deck")
        ThemeRoot = projectRoot
        if (projectRoot != null) applyDarkMode(loadDarkMode(projectRoot))
        // GRID is launch-on-demand: closing the desktop app stops the local host
        // only when this window started it. A host that was already running
        // externally (or was started from a terminal) is left alone.
        var hostOwnedByDesktop by remember { mutableStateOf(false) }
        var closeRequested by remember { mutableStateOf(false) }
        var windowFocused by remember { mutableStateOf(true) }
        Window(
            onCloseRequest = {
                if (hostOwnedByDesktop) {
                    closeRequested = true
                } else {
                    exitApplication()
                }
            },
            title = "GRID",
            state = rememberWindowState(width = 1180.dp, height = 820.dp),
        ) {
            DisposableEffect(window) {
                val listener = object : WindowAdapter() {
                    override fun windowGainedFocus(e: WindowEvent?) {
                        windowFocused = true
                    }

                    override fun windowLostFocus(e: WindowEvent?) {
                        windowFocused = false
                    }
                }
                window.addWindowFocusListener(listener)
                onDispose { window.removeWindowFocusListener(listener) }
            }
            val dark = DarkMode
            MaterialTheme(
                colorScheme = if (dark) {
                    darkColorScheme(
                        primary = GridGreen,
                        onPrimary = OnAccent,
                        background = Background,
                        onBackground = OnSurface,
                        surface = Panel,
                        onSurface = OnSurface,
                    )
                } else {
                    lightColorScheme(
                        primary = GridGreen,
                        onPrimary = OnAccent,
                        background = Background,
                        onBackground = OnSurface,
                        surface = Panel,
                        onSurface = OnSurface,
                    )
                },
                shapes = GridShapes,
            ) {
                App(
                    baseUrl.trimEnd('/'),
                    token,
                    projectRoot,
                    initialDeck = startInDeck,
                    closeRequested = closeRequested,
                    windowFocused = windowFocused,
                    onHostOwnedChanged = { hostOwnedByDesktop = it },
                    onExit = ::exitApplication,
                )
            }
        }
    }
}

@Composable
private fun App(
    baseUrl: String,
    initialToken: String,
    projectRoot: File?,
    initialDeck: Boolean = false,
    closeRequested: Boolean = false,
    windowFocused: Boolean = true,
    onHostOwnedChanged: (Boolean) -> Unit = {},
    onExit: () -> Unit,
) {
    val scope = rememberCoroutineScope()
    val items = remember { mutableStateListOf<GridItem>() }
    val listState = rememberLazyListState()
    val inputFocus = remember { FocusRequester() }
    var token by remember { mutableStateOf(initialToken) }
    var apiOnline by remember { mutableStateOf<Boolean?>(null) }
    var refreshTick by remember { mutableStateOf(0) }
    var input by remember { mutableStateOf(TextFieldValue("")) }
    var busy by remember { mutableStateOf(false) }
    var runJob by remember { mutableStateOf<Job?>(null) }
    var commandBusy by remember { mutableStateOf(false) }
    var confirmShutdown by remember { mutableStateOf(false) }
    var confirmClearHistory by remember { mutableStateOf(false) }
    var pendingDeleteThread by remember { mutableStateOf<ThreadSummary?>(null) }
    var status by remember { mutableStateOf("Ready") }
    var threadId by remember { mutableStateOf(GridAgentClient.newThreadId()) }
    var model by remember { mutableStateOf("") }
    var models by remember { mutableStateOf(emptyList<String>()) }
    var provider by remember { mutableStateOf("") }
    var providerInfo by remember { mutableStateOf<ProviderInfo?>(null) }
    var showProviderDialog by remember { mutableStateOf(false) }
    var showPairDialog by remember { mutableStateOf(false) }
    var showAndroidDialog by remember { mutableStateOf(false) }
    var launcherError by remember { mutableStateOf("") }
    var showDna by remember { mutableStateOf(false) }
    var showLife by remember { mutableStateOf(false) }
    var showTools by remember { mutableStateOf(false) }
    var showMeetings by remember { mutableStateOf(false) }
    var showPilot by remember { mutableStateOf(false) }
    var showReviews by remember { mutableStateOf(false) }
    var showSideChat by remember { mutableStateOf(false) }
    var showDeck by remember { mutableStateOf(initialDeck) }
    var cefReady by remember { mutableStateOf(false) }
    var cefStarting by remember { mutableStateOf(false) }
    var cefInitKey by remember { mutableStateOf(0) }
    var cefStatus by remember { mutableStateOf("Embedded browser starts on first open") }
    var cefProgress by remember { mutableStateOf<Float?>(null) }
    var cefError by remember { mutableStateOf<String?>(null) }
    var hostOwnedByDesktop by remember { mutableStateOf(false) }

    fun updateHostOwned(value: Boolean) {
        hostOwnedByDesktop = value
        onHostOwnedChanged(value)
    }

    LaunchedEffect(projectRoot) {
        val root = projectRoot ?: return@LaunchedEffect
        applyNotificationsEnabled(loadNotificationsEnabled(root), null)
    }

    LaunchedEffect(projectRoot) {
        val root = projectRoot ?: return@LaunchedEffect
        while (true) {
            delay(400)
            if (!pendingUpdateRequest(root)) continue
            if (busy) {
                runJob?.cancel()
                runJob = null
                busy = false
                finishActivity(items)
            }
            status = "Installing update..."
            updateHostOwned(false)
            delay(250)
            onExit()
            return@LaunchedEffect
        }
    }

    LaunchedEffect(closeRequested) {
        if (!closeRequested) return@LaunchedEffect
        if (hostOwnedByDesktop) {
            if (busy) {
                runJob?.cancel()
                runJob = null
                busy = false
                finishActivity(items)
            }
            withTimeoutOrNull(4000) {
                withContext(Dispatchers.IO) {
                    runCatching { postShutdown(baseUrl, token) }
                }
            }
            updateHostOwned(false)
        }
        onExit()
    }
    var threads by remember { mutableStateOf(emptyList<ThreadSummary>()) }
    var tools by remember { mutableStateOf(emptyList<ToolInfo>()) }
    var hostCommands by remember { mutableStateOf(emptyList<SlashCommand>()) }
    var totalTokens by remember { mutableStateOf(0) }
    var lastLatency by remember { mutableStateOf(0L) }
    var lastTokens by remember { mutableStateOf(0) }
    var runCount by remember { mutableStateOf(0) }
    var currentAssistantId by remember { mutableStateOf<String?>(null) }
    var attachmentPath by remember { mutableStateOf("") }
    var setupProvider by remember { mutableStateOf("ollama") }
    var setupUrl by remember { mutableStateOf(providerDefaultUrl("ollama")) }
    var setupKey by remember { mutableStateOf("") }
    var setupModel by remember { mutableStateOf("") }
    var setupModels by remember { mutableStateOf(emptyList<String>()) }
    var setupKeySet by remember { mutableStateOf(false) }
    var setupBusy by remember { mutableStateOf(false) }
    var setupMessage by remember { mutableStateOf("") }
    val client = remember(baseUrl, token) { GridAgentClient(baseUrl, token) }
    val seenRunIds = remember { mutableSetOf<String>() }

    LaunchedEffect(baseUrl, token, refreshTick) {
        var candidate = token
        if (candidate.isBlank()) {
            candidate = withContext(Dispatchers.IO) { loadToken(emptyArray()) }
            if (candidate.isNotBlank()) {
                token = candidate
                return@LaunchedEffect
            }
        }
        if (candidate.isBlank()) {
            apiOnline = false
            status = "Setup required"
            return@LaunchedEffect
        }
        val online = withContext(Dispatchers.IO) { apiHealthy(baseUrl, candidate) }
        if (!online) {
            apiOnline = false
            status = "Host offline"
            return@LaunchedEffect
        }
        apiOnline = true
        status = "Ready"
        val pInfo = withContext(Dispatchers.IO) { fetchProviderInfo(baseUrl, candidate) }
        if (pInfo != null) {
            provider = pInfo.provider
            providerInfo = pInfo
        }
        val info = withContext(Dispatchers.IO) { fetchModelInfo(baseUrl, candidate) }
        if (info != null) {
            model = info.model
            models = info.models
        }
        val toolList = withContext(Dispatchers.IO) { fetchTools(baseUrl, candidate) }
        if (toolList != null) tools = toolList
        val commandList = withContext(Dispatchers.IO) { fetchCommands(baseUrl, candidate) }
        if (commandList != null) hostCommands = commandList
        val threadList = withContext(Dispatchers.IO) { fetchThreads(baseUrl, candidate) }
        if (threadList != null) threads = threadList
    }

    LaunchedEffect(showDeck, cefInitKey) {
        if (!showDeck || cefReady || cefStarting) return@LaunchedEffect
        cefStarting = true
        cefError = null
        try {
            withContext(Dispatchers.IO) {
                initEmbeddedBrowser(
                    onStatus = { cefStatus = it },
                    onProgress = { cefProgress = it },
                    onError = { cefError = it },
                )
            }
            if (cefError == null) {
                cefReady = true
                cefStatus = "Embedded browser ready"
            }
        } catch (error: Exception) {
            cefError = error.message ?: "Embedded browser failed to start"
        } finally {
            cefProgress = null
            cefStarting = false
        }
    }

    DisposableEffect(Unit) {
        onDispose {
            shutdownEmbeddedBrowser()
        }
    }

    LaunchedEffect(projectRoot, apiOnline) {
        if (apiOnline != false) return@LaunchedEffect
        val root = projectRoot ?: return@LaunchedEffect
        val cfg = readConfig(root)
        val savedProvider = cfg["backend_type"]?.jsonPrimitive?.contentOrNull ?: "ollama"
        setupProvider = savedProvider
        setupUrl = cfg["base_url"]?.jsonPrimitive?.contentOrNull
            ?: providerDefaultUrl(savedProvider)
        setupModel = cfg["model"]?.jsonPrimitive?.contentOrNull ?: ""
        setupKeySet = when (savedProvider) {
            "openrouter" -> !cfg["openrouter_api_key"]?.jsonPrimitive?.contentOrNull.isNullOrBlank()
            "openai" -> !cfg["openai_api_key"]?.jsonPrimitive?.contentOrNull.isNullOrBlank()
            "magnitude" -> !cfg["magnitude_api_key"]?.jsonPrimitive?.contentOrNull.isNullOrBlank()
            "gemini" -> !cfg["gemini_api_key"]?.jsonPrimitive?.contentOrNull.isNullOrBlank()
            "groq" -> !cfg["groq_api_key"]?.jsonPrimitive?.contentOrNull.isNullOrBlank()
            "deepseek" -> !cfg["deepseek_api_key"]?.jsonPrimitive?.contentOrNull.isNullOrBlank()
            "xai" -> !cfg["xai_api_key"]?.jsonPrimitive?.contentOrNull.isNullOrBlank()
            "mistral" -> !cfg["mistral_api_key"]?.jsonPrimitive?.contentOrNull.isNullOrBlank()
            else -> true
        }
    }

    LaunchedEffect(apiOnline, showDeck) {
        if (apiOnline == true && !showDeck) inputFocus.requestFocus()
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
        if (!windowFocused && NotificationsEnabled) {
            when (event) {
                is GridEvent.ApprovalRequired -> DesktopNotifier.notify(
                    "GRID needs approval",
                    "${event.tool} \u00b7 ${event.risk}",
                )
                is GridEvent.RunFinished -> {
                    val preview = items
                        .filterIsInstance<GridItem.Assistant>()
                        .lastOrNull()
                        ?.text
                        ?.trim()
                        .orEmpty()
                    DesktopNotifier.notify(
                        "GRID finished",
                        preview.ifBlank { "Run completed." },
                    )
                }
                is GridEvent.Error -> DesktopNotifier.notify(
                    "GRID run failed",
                    event.message,
                )
                else -> Unit
            }
        }
        if (effects.finished) {
            scope.launch {
                val list = withContext(Dispatchers.IO) {
                    fetchThreads(baseUrl, token)
                }
                if (list != null) threads = list
            }
        }
    }

    fun send(promptOverride: String? = null) {
        val visiblePrompt = (promptOverride ?: input.text).trim()
        if (visiblePrompt.isEmpty() || commandBusy) return
        if (busy) {
            val runId = client.activeRunId
            if (runId.isBlank() || visiblePrompt.startsWith("/")) return
            if (promptOverride == null) input = TextFieldValue("")
            scope.launch {
                try {
                    withContext(Dispatchers.IO) {
                        postAgentSteer(baseUrl, token, runId, visiblePrompt)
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
        val attached = attachmentPath
        val prompt = if (attached.isNotBlank()) {
            promptWithAttachment(attached, visiblePrompt)
        } else {
            visiblePrompt
        }
        if (promptOverride == null) input = TextFieldValue("")
        attachmentPath = ""
        val runId = GridAgentClient.newId("run")
        seenRunIds.add(runId)
        items.add(GridItem.User(visiblePrompt))
        items.add(GridItem.Activity())
        busy = true
        status = "Sending"
        runJob = scope.launch {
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
                            client.run(prompt, threadId, runId)
                        } else {
                            status = if (attempts == 1) {
                                "Reconnecting\u2026"
                            } else {
                                "Reconnecting\u2026 (attempt ${attempts + 1})"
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
                            finishActivity(items)
                            val message = connectionAwareMessage(error, baseUrl)
                            items.add(GridItem.Error(message))
                            status = if (message.startsWith("GRID API is offline")) "API offline" else "Error"
                            break
                        }
                    }
                }
            } finally {
                finishActivity(items)
                busy = false
                runJob = null
            }
        }
    }

    fun runServerCommand(raw: String) {
        val command = raw.trim()
        if (command.isEmpty() || commandBusy) return
        commandBusy = true
        status = "Running ${command.substringBefore(" ")}"
        scope.launch {
            try {
                val output = withContext(Dispatchers.IO) {
                    postCommand(baseUrl, token, command)
                }
                items.add(GridItem.Note(output))
                status = "Ready"
            } catch (cancelled: CancellationException) {
                throw cancelled
            } catch (error: Exception) {
                items.add(GridItem.Error(connectionAwareMessage(error, baseUrl)))
                status = "Error"
            } finally {
                commandBusy = false
            }
        }
    }

    fun saveAndExit() {
        if (busy) {
            items.add(GridItem.Note("Wait for the current response to finish before /exit."))
            return
        }
        if (commandBusy) return
        commandBusy = true
        status = "Saving memory..."
        scope.launch {
            try {
                val output = withContext(Dispatchers.IO) {
                    postCommand(baseUrl, token, "/save")
                }
                var stoppedOwnedHost = false
                if (hostOwnedByDesktop) {
                    withTimeoutOrNull(4000) {
                        withContext(Dispatchers.IO) {
                            runCatching { postShutdown(baseUrl, token) }
                        }
                    }
                    updateHostOwned(false)
                    stoppedOwnedHost = true
                }
                items.add(
                    GridItem.Note(
                        "$output\nClosing GRID." +
                            if (stoppedOwnedHost) " Local host stopped." else ""
                    )
                )
                status = "Saved"
                delay(900)
                onExit()
            } catch (cancelled: CancellationException) {
                throw cancelled
            } catch (error: Exception) {
                items.add(
                    GridItem.Error(
                        "Could not save before exit: ${connectionAwareMessage(error, baseUrl)}"
                    )
                )
                status = "Exit cancelled"
                commandBusy = false
            }
        }
    }

    fun shutdownHost() {
        if (busy) {
            items.add(GridItem.Note("Wait for the current response to finish before /shutdown."))
            return
        }
        if (commandBusy) return
        commandBusy = true
        status = "Stopping GRID host..."
        scope.launch {
            try {
                val output = withContext(Dispatchers.IO) {
                    postShutdown(baseUrl, token)
                }
                updateHostOwned(false)
                items.add(GridItem.Note("$output\nDesktop closing."))
                status = "Host stopped"
                delay(900)
                onExit()
            } catch (cancelled: CancellationException) {
                throw cancelled
            } catch (error: Exception) {
                items.add(
                    GridItem.Error(
                        "Shutdown failed: ${connectionAwareMessage(error, baseUrl)}"
                    )
                )
                status = "Shutdown failed"
                commandBusy = false
            }
        }
    }

    fun openProviderDialog() {
        if (busy || commandBusy) {
            items.add(GridItem.Note("Wait for the current response to finish before switching providers."))
            return
        }
        showProviderDialog = true
    }

    fun selectSetupProvider(id: String) {
        val changed = setupProvider != id
        setupProvider = id
        if (changed) setupModel = ""
        if (setupUrl.isBlank() || DEFAULT_PROVIDERS.any { it.defaultUrl == setupUrl }) {
            setupUrl = providerDefaultUrl(id)
        }
        setupModels = emptyList()
        setupKey = ""
        setupKeySet = projectRoot?.let { hasProviderKey(it, id) } ?: false
    }

    fun loadSetupModels() {
        if (setupBusy) return
        if (setupProvider == "ollama" && setupUrl.isBlank()) {
            setupMessage = "Enter the Ollama URL first."
            return
        }
        setupBusy = true
        setupMessage = "Loading models..."
        scope.launch {
            try {
                val list = withContext(Dispatchers.IO) {
                    fetchModelsDirect(setupProvider, setupUrl, setupKey)
                }
                setupModels = list
                if (setupModel.isBlank() && list.isNotEmpty()) setupModel = list.first()
                setupMessage = if (list.isEmpty()) {
                    "No models found. Check the URL, server and API key."
                } else {
                    "${list.size} models loaded."
                }
            } catch (cancelled: CancellationException) {
                throw cancelled
            } catch (error: Exception) {
                setupMessage = "Could not load models: ${error.message}"
            } finally {
                setupBusy = false
            }
        }
    }

    fun startLocalHost() {
        if (setupBusy) return
        val root = projectRoot
        if (root == null) {
            setupMessage = "Project root not found. Start the desktop from the GRID folder or pass --root."
            return
        }
        if (setupUrl.isBlank() || setupModel.isBlank()) {
            setupMessage = "Provider URL and model are required."
            return
        }
        if (providerNeedsKey(setupProvider) && setupKey.isBlank() && !setupKeySet) {
            setupMessage = "${providerLabel(setupProvider)} API key is required."
            return
        }
        setupBusy = true
        setupMessage = "Writing config..."
        scope.launch {
            try {
                var spawnedHost = false
                withContext(Dispatchers.IO) {
                    writeConfig(root, setupProvider, setupUrl, setupModel, setupKey)
                    val existing = readToken(root).ifBlank { token }
                    if (!apiHealthy(baseUrl, existing)) {
                        startHost(root)
                        spawnedHost = true
                    }
                }
                if (spawnedHost) updateHostOwned(true)
                setupMessage = "Starting GRID host..."
                val found = withContext(Dispatchers.IO) {
                    repeat(90) {
                        val candidate = readToken(root).ifBlank { loadToken(emptyArray()) }
                        if (candidate.isNotBlank() && apiHealthy(baseUrl, candidate)) {
                            return@withContext candidate
                        }
                        delay(500)
                    }
                    ""
                }
                if (found.isBlank()) {
                    setupMessage = "Host did not start. Check run/desktop_host.log."
                    setupBusy = false
                } else {
                    token = found
                    setupMessage = "Connected."
                    setupBusy = false
                    refreshTick += 1
                }
            } catch (cancelled: CancellationException) {
                throw cancelled
            } catch (error: Exception) {
                setupMessage = "Could not start host: ${error.message}"
                setupBusy = false
            }
        }
    }

    fun retryHost() {
        if (setupBusy) return
        setupBusy = true
        setupMessage = "Checking host..."
        scope.launch {
            try {
                val candidate = withContext(Dispatchers.IO) {
                    projectRoot?.let { readToken(it) }.orEmpty()
                        .ifBlank { loadToken(emptyArray()) }
                }
                if (candidate.isBlank()) {
                    setupMessage = "No API token found. Start the host first."
                } else {
                    val online = withContext(Dispatchers.IO) {
                        apiHealthy(baseUrl, candidate)
                    }
                    if (online) {
                        token = candidate
                        setupMessage = "Connected."
                        refreshTick += 1
                    } else {
                        setupMessage = "Host is still offline at $baseUrl."
                    }
                }
            } finally {
                setupBusy = false
            }
        }
    }

    fun handleSlashCommand(raw: String): Boolean {
        val command = raw.trim()
        if (!command.startsWith("/")) return false
        val name = command.substringBefore(" ").lowercase()
        val args = command.substringAfter(" ", "").trim()
        val toolName = name.removePrefix("/")
        when {
            name == "/help" -> {
                val catalog = mergeSlashCommands(SLASH_COMMANDS, hostCommands)
                items.add(
                    GridItem.Note(
                        "Slash commands (${catalog.size}):\n" +
                            catalog.joinToString("\n") {
                                "  ${it.name.padEnd(16)} = ${it.description}"
                            } +
                            "\n\nType / to autocomplete; arrows select, Tab complete."
                    )
                )
            }
            name == "/new" -> {
                threadId = GridAgentClient.newThreadId()
                items.clear()
                status = "Ready"
            }
            name == "/clear" -> {
                items.clear()
                status = "Ready"
            }
            name == "/exit" || name == "/quit" -> saveAndExit()
            name == "/shutdown" -> {
                if (busy) {
                    items.add(
                        GridItem.Note("Wait for the current response to finish before /shutdown.")
                    )
                } else if (!commandBusy) {
                    confirmShutdown = true
                }
            }
            name == "/model" -> items.add(
                GridItem.Note(
                    "Active model: ${model.ifBlank { "(unknown)" }}\n" +
                        "Available: ${models.joinToString(", ").ifBlank { "(none detected)" }}\n" +
                        "Use Change model in the sidebar to switch."
                )
            )
            name == "/provider" -> openProviderDialog()
            name == "/deck" || name == "/canvas" -> {
                showDeck = true
                showLife = false
                showDna = false
                showTools = false
                showMeetings = false
                showPilot = false
                showReviews = false
            }
            command == "/life" -> {
                showLife = true
                showDna = false
                showTools = false
                showMeetings = false
                showPilot = false
                showReviews = false
            }
            name == "/dna" -> {
                showDna = true
                showLife = false
                showTools = false
                showMeetings = false
                showPilot = false
                showReviews = false
            }
            name == "/meetings" -> {
                showDeck = false
                showMeetings = true
                showLife = false
                showDna = false
                showTools = false
                showPilot = false
                showReviews = false
            }
            name == "/pilot" -> {
                showDeck = false
                showPilot = true
                showLife = false
                showDna = false
                showTools = false
                showMeetings = false
                showReviews = false
            }
            name == "/reviews" -> {
                showDeck = false
                showReviews = true
                showLife = false
                showDna = false
                showTools = false
                showMeetings = false
                showPilot = false
            }
            name == "/tokens" -> items.add(
                GridItem.Note(
                    "Session: $runCount runs · ${formatTokens(totalTokens)} tokens\n" +
                        "Last: ${formatDuration(lastLatency)} · ${formatTokens(lastTokens)} tokens"
                )
            )
            name == "/tools" -> {
                showTools = true
                showLife = false
                showDna = false
                showMeetings = false
                showPilot = false
                showReviews = false
            }
            name == "/tool" -> {
                val parts = args.split(Regex("\\s+"), limit = 2)
                if (parts.isEmpty() || parts[0].isBlank()) {
                    items.add(GridItem.Note("Usage: /tool <name> <input>"))
                } else {
                    val rest = parts.getOrNull(1).orEmpty()
                    send(("${parts[0]} $rest").trim())
                }
            }
            name == "/rea" -> {
                when {
                    args.isBlank() -> items.add(
                        GridItem.Note("Usage: /rea authorized <url> | authorize|revoke|list|status")
                    )
                    args == "list" ||
                        args == "status" ||
                        args == "help" ||
                        args.startsWith("authorize ") ||
                        args.startsWith("revoke ") -> runServerCommand("/rea $args")
                    args.startsWith("authorized ") -> send("rea $args")
                    else -> send("rea authorized $args")
                }
            }
            name in SERVER_COMMANDS -> runServerCommand(command)
            tools.any { it.name == toolName } -> {
                send(("$toolName $args").trim())
            }
            else -> items.add(
                GridItem.Note("Unknown command: $name\nType /help for available commands.")
            )
        }
        return true
    }

    fun resolveApproval(index: Int, approval: GridItem.Approval, decision: String) {
        if (approval.resolved) return
        items[index] = approval.copy(resolved = true)
        scope.launch {
            val ok = withContext(Dispatchers.IO) {
                postApproval(baseUrl, token, approval.id, decision)
            }
            if (!ok) {
                items[index] = approval.copy(resolved = false)
                items.add(GridItem.Error("Approval request failed. Is GRID --api still running?"))
            }
        }
    }

    fun stopRun() {
        if (!busy) return
        val runId = client.activeRunId
        runJob?.cancel()
        runJob = null
        busy = false
        finishActivity(items)
        status = "Stopped"
        if (runId.isNotBlank()) {
            scope.launch {
                withContext(Dispatchers.IO) {
                    runCatching { postAgentCancel(baseUrl, token, runId) }
                }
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
        status = "Reconnecting\u2026"
        runJob = scope.launch {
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
                            status = "Reconnecting\u2026 (attempt ${attempts + 1})"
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
                            finishActivity(items)
                            val message = connectionAwareMessage(error, baseUrl)
                            items.add(GridItem.Error(message))
                            status = if (message.startsWith("GRID API is offline")) "API offline" else "Error"
                            break
                        }
                    }
                }
            } finally {
                finishActivity(items)
                busy = false
                runJob = null
            }
        }
    }

    LaunchedEffect(baseUrl, token, apiOnline, busy) {
        if (apiOnline != true || busy || token.isBlank()) return@LaunchedEffect
        val active = withContext(Dispatchers.IO) {
            runCatching { fetchActiveAgentRun(baseUrl, token) }.getOrNull()
        }
        if (active != null) attachActiveRun(active)
    }

    fun openThread(id: String) {
        showLife = false
        showDna = false
        showTools = false
        showMeetings = false
        showPilot = false
        showReviews = false
        if (busy) {
            stopRun()
        }
        if (commandBusy) {
            items.add(GridItem.Note("Wait for the current command to finish before opening a thread."))
            return
        }
        if (id == threadId) return
        scope.launch {
            status = "Loading thread..."
            val messages = withContext(Dispatchers.IO) {
                fetchThreadMessages(baseUrl, token, id)
            }
            if (messages == null) {
                items.add(GridItem.Error("Could not load that thread."))
                status = "Error"
                return@launch
            }
            threadId = id
            items.clear()
            messages.forEach { message ->
                when (message.role) {
                    "user" -> items.add(GridItem.User(message.content))
                    "assistant" -> if (message.content.isNotBlank()) {
                        items.add(GridItem.Assistant(message.id, message.content))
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
        }
    }

    fun refreshThreads() {
        scope.launch {
            val list = withContext(Dispatchers.IO) {
                fetchThreads(baseUrl, token)
            }
            if (list != null) threads = list
        }
    }

    fun clearHistory() {
        if (busy) {
            items.add(GridItem.Note("Stop the current response before clearing history."))
            return
        }
        if (commandBusy) return
        scope.launch {
            commandBusy = true
            status = "Clearing history..."
            try {
                val result = withContext(Dispatchers.IO) {
                    clearThreadHistory(baseUrl, token)
                }
                threads = emptyList()
                threadId = GridAgentClient.newThreadId()
                items.clear()
                items.add(GridItem.Note(result.message))
                status = "Ready"
            } catch (cancelled: CancellationException) {
                throw cancelled
            } catch (error: Exception) {
                items.add(
                    GridItem.Error(
                        "Could not clear history: ${connectionAwareMessage(error, baseUrl)}"
                    )
                )
                status = "Error"
            } finally {
                commandBusy = false
            }
        }
    }

    fun removeThread(id: String) {
        if (id == threadId && busy) {
            items.add(GridItem.Note("Stop the current response before deleting this chat."))
            return
        }
        if (commandBusy) return
        scope.launch {
            commandBusy = true
            status = "Deleting chat..."
            try {
                val message = withContext(Dispatchers.IO) {
                    deleteThreadHistory(baseUrl, token, id)
                }
                threads = threads.filterNot { it.id == id }
                if (id == threadId) {
                    threadId = GridAgentClient.newThreadId()
                    items.clear()
                }
                items.add(GridItem.Note(message))
                status = "Ready"
            } catch (cancelled: CancellationException) {
                throw cancelled
            } catch (error: Exception) {
                items.add(
                    GridItem.Error(
                        "Could not delete chat: ${connectionAwareMessage(error, baseUrl)}"
                    )
                )
                status = "Error"
            } finally {
                commandBusy = false
            }
        }
    }

    fun sendUiAction(surfaceId: String, action: String, payload: String) {
        scope.launch {
            try {
                val message = withContext(Dispatchers.IO) {
                    postUiAction(baseUrl, token, surfaceId, action, payload)
                }
                items.add(GridItem.Note(message))
            } catch (cancelled: CancellationException) {
                throw cancelled
            } catch (error: Exception) {
                items.add(
                    GridItem.Error(
                        "UI action failed: ${connectionAwareMessage(error, baseUrl)}"
                    )
                )
            }
        }
    }

    fun resolveUiApproval(approvalId: String, decision: String) {
        scope.launch {
            val ok = withContext(Dispatchers.IO) {
                postApproval(baseUrl, token, approvalId, decision)
            }
            items.add(
                if (ok) {
                    GridItem.Note("Approval sent: $decision")
                } else {
                    GridItem.Error("Approval request failed.")
                }
            )
        }
    }

    fun changeModel(requested: String) {
        if (busy || commandBusy) {
            items.add(GridItem.Note("Wait for the current response to finish before switching models."))
            return
        }
        scope.launch {
            val ok = withContext(Dispatchers.IO) {
                postModel(baseUrl, token, requested)
            }
            if (ok) {
                model = requested
                status = "Model: $requested"
            } else {
                items.add(GridItem.Error("Could not switch model. Check that GRID --api is running."))
            }
        }
    }

    when (apiOnline) {
        null -> HostLoadingScreen()
        false -> SetupScreen(
            baseUrl = baseUrl,
            projectRoot = projectRoot,
            provider = setupProvider,
            url = setupUrl,
            apiKey = setupKey,
            model = setupModel,
            models = setupModels,
            keySet = setupKeySet,
            busy = setupBusy,
            message = setupMessage,
            onProvider = { selectSetupProvider(it) },
            onUrl = { setupUrl = it },
            onApiKey = { setupKey = it },
            onModel = { setupModel = it },
            onLoadModels = { loadSetupModels() },
            onStart = { startLocalHost() },
            onRetry = { retryHost() },
        )
        true -> if (showDeck) {
            EmbeddedCommandDeckScreen(
                baseUrl = baseUrl,
                token = token,
                cefReady = cefReady,
                cefStatus = cefStatus,
                cefProgress = cefProgress,
                cefError = cefError,
                onRetryCef = {
                    cefError = null
                    cefReady = false
                    cefInitKey += 1
                },
                onClose = { showDeck = false },
            )
        } else Row(Modifier.fillMaxSize().background(Background)) {
        Sidebar(
            status = status,
            threadId = threadId,
            baseUrl = baseUrl,
            tokenReady = token.isNotBlank(),
            model = model,
            models = models,
            provider = provider,
            threads = threads,
            activeThreadId = threadId,
            totalTokens = totalTokens,
            lastLatency = lastLatency,
            lastTokens = lastTokens,
            runCount = runCount,
            onModelChange = { changeModel(it) },
            onProviderChange = { openProviderDialog() },
            onPairPhone = { showPairDialog = true },
            onAndroidApp = { showAndroidDialog = true },
            onLaunchTui = {
                val root = projectRoot
                if (root == null) {
                    launcherError = "GRID folder not found."
                } else {
                    launchTuiWindow(root, baseUrl)?.let { launcherError = it }
                }
            },
            onLaunchCli = {
                val root = projectRoot
                if (root == null) {
                    launcherError = "GRID folder not found."
                } else {
                    launchCliWindow(root, baseUrl)?.let { launcherError = it }
                }
            },
            onOpenWeb = {
                scope.launch {
                    try {
                        val info = withContext(Dispatchers.IO) {
                            fetchPairingInfo(baseUrl, token, false)
                        }
                        withContext(Dispatchers.IO) {
                            openExternalUrl("${baseUrl.trimEnd('/')}/?pair=${info.code}")
                        }
                    } catch (cancelled: CancellationException) {
                        throw cancelled
                    } catch (error: Exception) {
                        launcherError = error.message ?: "Could not open the web app."
                    }
                }
            },
            onCommandDeck = {
                showDeck = true
                showLife = false
                showDna = false
                showTools = false
                showMeetings = false
                showPilot = false
                showReviews = false
            },
            onDnaRoom = {
                showDeck = false
                showDna = true
                showLife = false
                showTools = false
                showMeetings = false
                showPilot = false
                showReviews = false
            },
            onLifeRoom = {
                showDeck = false
                showLife = true
                showDna = false
                showTools = false
                showMeetings = false
                showPilot = false
                showReviews = false
            },
            onToolsRoom = {
                showDeck = false
                showTools = true
                showLife = false
                showDna = false
                showMeetings = false
                showPilot = false
                showReviews = false
            },
            onMeetingsRoom = {
                showDeck = false
                showMeetings = true
                showLife = false
                showDna = false
                showTools = false
                showPilot = false
                showReviews = false
            },
            onPilotRoom = {
                showDeck = false
                showPilot = true
                showLife = false
                showDna = false
                showTools = false
                showMeetings = false
                showReviews = false
            },
            onReviewsRoom = {
                showDeck = false
                showReviews = true
                showLife = false
                showDna = false
                showTools = false
                showMeetings = false
                showPilot = false
            },
            onThreadOpen = { openThread(it) },
            onThreadDelete = { id -> pendingDeleteThread = threads.firstOrNull { it.id == id } },
            onRefreshThreads = { refreshThreads() },
            onClearHistory = {
                if (busy || commandBusy) {
                    items.add(
                        GridItem.Note("Stop the current response before clearing history.")
                    )
                } else {
                    confirmClearHistory = true
                }
            },
            onNewThread = {
                threadId = GridAgentClient.newThreadId()
                items.clear()
                status = "Ready"
                showLife = false
                showDna = false
                showTools = false
                showMeetings = false
                showPilot = false
                showReviews = false
            },
            onQuickPrompt = {
                input = TextFieldValue("")
                send(it)
            },
            darkMode = DarkMode,
            onToggleTheme = { applyDarkMode(!DarkMode) },
            notificationsEnabled = NotificationsEnabled,
            onToggleNotifications = { applyNotificationsEnabled(!NotificationsEnabled) },
        )
        if (showLife) {
            Box(Modifier.weight(1f).fillMaxHeight()) {
                LifeScreen(
                    baseUrl = baseUrl,
                    token = token,
                    onClose = { showLife = false },
                )
            }
        } else if (showDna) {
            Box(Modifier.weight(1f).fillMaxHeight()) {
                DnaRoomScreen(
                    baseUrl = baseUrl,
                    token = token,
                    onClose = { showDna = false },
                )
            }
        } else if (showTools) {
            Box(Modifier.weight(1f).fillMaxHeight()) {
                ToolsScreen(
                    baseUrl = baseUrl,
                    token = token,
                    onClose = { showTools = false },
                )
            }
        } else if (showMeetings) {
            Box(Modifier.weight(1f).fillMaxHeight()) {
                MeetingsScreen(
                    baseUrl = baseUrl,
                    token = token,
                    onClose = { showMeetings = false },
                )
            }
        } else if (showPilot) {
            Box(Modifier.weight(1f).fillMaxHeight()) {
                PilotScreen(
                    baseUrl = baseUrl,
                    token = token,
                    onClose = { showPilot = false },
                )
            }
        } else if (showReviews) {
            Box(Modifier.weight(1f).fillMaxHeight()) {
                ReviewsScreen(
                    baseUrl = baseUrl,
                    token = token,
                    onClose = { showReviews = false },
                )
            }
        } else {
            Row(Modifier.weight(1f).fillMaxHeight()) {
            Column(
                Modifier
                    .weight(1f)
                    .fillMaxHeight()
                    .background(Background)
                    .padding(horizontal = 22.dp, vertical = 14.dp)
            ) {
            Header(
                status = status,
                threadId = threadId,
                sideChatOpen = showSideChat,
                onToggleSideChat = { showSideChat = !showSideChat },
                onOpenDeck = { showDeck = true },
            )
            Spacer(Modifier.height(12.dp))
            LaunchedEffect(items.size) {
                if (items.isNotEmpty()) {
                    listState.animateScrollToItem(items.lastIndex)
                }
            }
            Box(
                Modifier
                    .weight(1f)
                    .fillMaxWidth()
            ) {
                LazyColumn(
                    state = listState,
                    modifier = Modifier
                        .fillMaxSize()
                        .padding(start = 4.dp, end = 8.dp, top = 8.dp, bottom = 6.dp),
                    verticalArrangement = Arrangement.spacedBy(14.dp),
                ) {
                    itemsIndexed(items) { index, item ->
                        when (item) {
                            is GridItem.User -> UserBubble(item.text)
                            is GridItem.Assistant -> AssistantBubble(item)
                            is GridItem.Tool -> ToolCard(
                                item = item,
                                onAction = { action, payload ->
                                    sendUiAction(
                                        item.surfaceId.ifBlank { "tool:${item.callId}" },
                                        action,
                                        payload,
                                    )
                                },
                                onApproval = { id, decision ->
                                    resolveUiApproval(id, decision)
                                },
                                onOpenArtifact = { openPath(it) },
                            )
                            is GridItem.Artifact -> ArtifactCard(item.path)
                            is GridItem.Ui -> UiSurfaceCard(
                                item = item,
                                onAction = { action, payload ->
                                    sendUiAction(item.surfaceId, action, payload)
                                },
                                onApproval = { id, decision ->
                                    resolveUiApproval(id, decision)
                                },
                                onOpenArtifact = { openPath(it) },
                            )
                            is GridItem.Activity -> ActivityCard(item)
                            is GridItem.Approval -> ApprovalCard(
                                approval = item,
                                onApprove = { resolveApproval(index, item, "approve") },
                                onDeny = { resolveApproval(index, item, "deny") },
                            )
                            is GridItem.Error -> ErrorCard(item.message)
                            is GridItem.Note -> NoteCard(item.text)
                            is GridItem.System -> NoteCard(item.message)
                        }
                    }
                }
                if (items.isEmpty()) {
                    Column(
                        Modifier
                            .align(Alignment.Center)
                            .padding(28.dp)
                            .widthIn(max = 460.dp),
                        horizontalAlignment = Alignment.CenterHorizontally,
                        verticalArrangement = Arrangement.spacedBy(10.dp),
                    ) {
                        GridMark(sizeDp = 44)
                        Text(
                            "What can I help with?",
                            color = OnSurface,
                            fontSize = 24.sp,
                            fontWeight = FontWeight.Bold,
                            letterSpacing = (-0.4).sp,
                            textAlign = TextAlign.Center,
                        )
                        Text(
                            "Ask a question, attach a file, or open the visual workspace " +
                                "for the avatar, canvas, Life, DNA, meetings, Pilot and reviews.",
                            color = Muted,
                            fontSize = 12.sp,
                            lineHeight = 18.sp,
                            textAlign = TextAlign.Center,
                        )
                        Spacer(Modifier.height(2.dp))
                        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            GridPillButton(
                                label = "Status briefing",
                                accent = true,
                                onClick = { send("system info") },
                            )
                            GridPillButton(
                                label = "Open workspace",
                                filled = true,
                                onClick = { showDeck = true },
                            )
                        }
                    }
                }
                VerticalScrollbar(
                    adapter = rememberScrollbarAdapter(listState),
                    modifier = Modifier
                        .align(Alignment.CenterEnd)
                        .padding(vertical = 10.dp, horizontal = 0.dp)
                        .fillMaxHeight(),
                )
            }
            Spacer(Modifier.height(10.dp))
            val ghostSuggestion = suggestNextPrompt(
                items = items,
                input = input.text,
                running = busy || commandBusy,
                hasAttachments = attachmentPath.isNotBlank(),
                paletteOpen = input.text.trimStart().startsWith("/"),
            )
            Composer(
                input = input,
                busy = busy || commandBusy,
                runActive = busy,
                enabled = token.isNotBlank(),
                focusRequester = inputFocus,
                hostCommands = hostCommands,
                attachmentName = File(attachmentPath).name.takeIf { attachmentPath.isNotBlank() },
                ghostSuggestion = ghostSuggestion,
                onAcceptGhostSuggestion = {
                    if (ghostSuggestion.isNotBlank()) {
                        input = TextFieldValue(ghostSuggestion, TextRange(ghostSuggestion.length))
                        inputFocus.requestFocus()
                    }
                },
                onInput = { input = it },
                onCommand = { handleSlashCommand(it) },
                onSend = { send() },
                onStop = { stopRun() },
                onAttach = {
                    chooseAttachmentFile()?.let { attachmentPath = it }
                },
                onClearAttachment = { attachmentPath = "" },
            )
            }
            if (showSideChat) {
                SideChatPanel(
                    baseUrl = baseUrl,
                    token = token,
                    items = items,
                    threadId = threadId,
                    running = busy,
                    onClose = { showSideChat = false },
                )
            }
        }
        }
    }
    }
    if (confirmShutdown) {
        AlertDialog(
            onDismissRequest = { confirmShutdown = false },
            title = { Text("Stop GRID host?") },
            text = {
                Text(
                    "This saves memory, then stops the API host, autopilot and " +
                        "Android connectivity. The desktop will close."
                )
            },
            confirmButton = {
                TextButton(
                    onClick = {
                        confirmShutdown = false
                        shutdownHost()
                    }
                ) {
                    Text("Shut down", color = Danger)
                }
            },
            dismissButton = {
                TextButton(onClick = { confirmShutdown = false }) {
                    Text("Cancel", color = Muted)
                }
            },
            containerColor = PanelRaised,
            titleContentColor = OnSurface,
            textContentColor = Muted,
        )
    }
    if (showProviderDialog) {
        ProviderDialog(
            baseUrl = baseUrl,
            token = token,
            currentProvider = provider,
            currentModel = model,
            currentBaseUrl = providerInfo?.baseUrl ?: providerDefaultUrl(provider),
            serverProviders = providerInfo?.providers ?: DEFAULT_PROVIDERS,
            onDismiss = { showProviderDialog = false },
            onSwitched = { newProvider, newModel, newModels ->
                provider = newProvider
                model = newModel
                models = newModels
                showProviderDialog = false
                status = "Provider: ${providerLabel(newProvider)}"
                items.add(
                    GridItem.Note("Switched to ${providerLabel(newProvider)} · $newModel")
                )
                scope.launch {
                    providerInfo = withContext(Dispatchers.IO) {
                        fetchProviderInfo(baseUrl, token)
                    }
                }
            },
        )
    }
    if (showPairDialog) {
        PairPhoneDialog(
            baseUrl = baseUrl,
            token = token,
            onDismiss = { showPairDialog = false },
        )
    }
    if (showAndroidDialog) {
        AndroidAppDialog(
            projectRoot = projectRoot,
            onPairPhone = {
                showAndroidDialog = false
                showPairDialog = true
            },
            onDismiss = { showAndroidDialog = false },
        )
    }
    if (launcherError.isNotBlank()) {
        AlertDialog(
            onDismissRequest = { launcherError = "" },
            title = { Text("Could not open client") },
            text = { Text(launcherError, color = Muted, fontSize = 12.sp) },
            confirmButton = {
                TextButton(onClick = { launcherError = "" }) { Text("Close") }
            },
            containerColor = PanelRaised,
            titleContentColor = OnSurface,
            textContentColor = Muted,
        )
    }
    if (confirmClearHistory) {
        AlertDialog(
            onDismissRequest = { confirmClearHistory = false },
            title = { Text("Clear thread history?") },
            text = {
                Text(
                    "This deletes saved conversations only. Memory, user profile, " +
                        "persona, goals and config are not touched."
                )
            },
            confirmButton = {
                TextButton(
                    onClick = {
                        confirmClearHistory = false
                        clearHistory()
                    }
                ) {
                    Text("Clear", color = Danger)
                }
            },
            dismissButton = {
                TextButton(onClick = { confirmClearHistory = false }) {
                    Text("Cancel", color = Muted)
                }
            },
            containerColor = PanelRaised,
            titleContentColor = OnSurface,
            textContentColor = Muted,
        )
    }
    pendingDeleteThread?.let { target ->
        AlertDialog(
            onDismissRequest = { pendingDeleteThread = null },
            title = { Text("Delete this chat?") },
            text = {
                Text(
                    "Delete \"${target.title.ifBlank { "Untitled" }}\"? " +
                        "Memory, user profile, persona and goals are not touched."
                )
            },
            confirmButton = {
                TextButton(
                    onClick = {
                        pendingDeleteThread = null
                        removeThread(target.id)
                    }
                ) {
                    Text("Delete", color = Danger)
                }
            },
            dismissButton = {
                TextButton(onClick = { pendingDeleteThread = null }) {
                    Text("Cancel", color = Muted)
                }
            },
            containerColor = PanelRaised,
            titleContentColor = OnSurface,
            textContentColor = Muted,
        )
    }
}

@Composable
private fun HostLoadingScreen() {
    Box(Modifier.fillMaxSize().background(Background), contentAlignment = Alignment.Center) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            CircularProgressIndicator(
                modifier = Modifier.size(18.dp),
                color = GridGreen,
                strokeWidth = 2.dp,
            )
            Spacer(Modifier.width(10.dp))
            Text("Connecting to GRID host…", color = Muted, fontSize = 13.sp)
        }
    }
}

@Composable
private fun SetupScreen(
    baseUrl: String,
    projectRoot: File?,
    provider: String,
    url: String,
    apiKey: String,
    model: String,
    models: List<String>,
    keySet: Boolean,
    busy: Boolean,
    message: String,
    onProvider: (String) -> Unit,
    onUrl: (String) -> Unit,
    onApiKey: (String) -> Unit,
    onModel: (String) -> Unit,
    onLoadModels: () -> Unit,
    onStart: () -> Unit,
    onRetry: () -> Unit,
) {
    Box(
        Modifier.fillMaxSize().background(Background).padding(24.dp),
        contentAlignment = Alignment.Center,
    ) {
        Surface(
            color = Panel,
            shape = RoundedCornerShape(16.dp),
            modifier = Modifier.widthIn(max = 620.dp).fillMaxWidth(0.86f),
        ) {
            Column(Modifier.padding(24.dp)) {
                Text("Start GRID", color = OnSurface, fontSize = 26.sp, fontWeight = FontWeight.SemiBold)
                Spacer(Modifier.height(4.dp))
                Text(
                    "Choose a provider. GRID writes config.json and starts the local host for you.",
                    color = Muted,
                    fontSize = 12.sp,
                )
                Spacer(Modifier.height(18.dp))
                ProviderForm(
                    providers = DEFAULT_PROVIDERS,
                    provider = provider,
                    url = url,
                    apiKey = apiKey,
                    keySet = keySet,
                    model = model,
                    models = models,
                    busy = busy,
                    onProvider = onProvider,
                    onUrl = onUrl,
                    onApiKey = onApiKey,
                    onModel = onModel,
                    onLoadModels = onLoadModels,
                )
                Spacer(Modifier.height(16.dp))
                Button(
                    onClick = onStart,
                    enabled = !busy,
                    colors = ButtonDefaults.buttonColors(
                        containerColor = GridGreen,
                        contentColor = OnAccent,
                    ),
                    modifier = Modifier.fillMaxWidth().height(44.dp),
                ) {
                    Text(if (busy) "Working…" else "Start GRID host")
                }
                Spacer(Modifier.height(8.dp))
                OutlinedButton(
                    onClick = onRetry,
                    enabled = !busy,
                    modifier = Modifier.fillMaxWidth(),
                ) { Text("Connect to a running host") }
                if (message.isNotBlank()) {
                    Spacer(Modifier.height(10.dp))
                    Text(
                        message,
                        color = GridGreenDim,
                        fontSize = 11.sp,
                        fontFamily = FontFamily.Monospace,
                    )
                }
                Spacer(Modifier.height(10.dp))
                Text(
                    "Endpoint: $baseUrl",
                    color = Muted,
                    fontSize = 10.sp,
                    fontFamily = FontFamily.Monospace,
                )
                if (projectRoot == null) {
                    Spacer(Modifier.height(6.dp))
                    Text(
                        "Project root not found. Start the desktop from the GRID folder or pass --root.",
                        color = Danger,
                        fontSize = 11.sp,
                    )
                }
            }
        }
    }
}

@Composable
private fun ProviderForm(
    providers: List<ProviderOption>,
    provider: String,
    url: String,
    apiKey: String,
    keySet: Boolean,
    model: String,
    models: List<String>,
    busy: Boolean,
    onProvider: (String) -> Unit,
    onUrl: (String) -> Unit,
    onApiKey: (String) -> Unit,
    onModel: (String) -> Unit,
    onLoadModels: () -> Unit,
) {
    var providerMenu by remember { mutableStateOf(false) }
    var modelMenu by remember { mutableStateOf(false) }
    val selected = providers.firstOrNull { it.id == provider }
        ?: providers.firstOrNull()
        ?: DEFAULT_PROVIDERS.first()

    Text("PROVIDER", color = Muted, fontSize = 10.sp, letterSpacing = 1.5.sp)
    Spacer(Modifier.height(4.dp))
    Box {
        OutlinedButton(
            onClick = { providerMenu = true },
            modifier = Modifier.fillMaxWidth(),
        ) {
            Text(
                selected.name,
                fontSize = 12.sp,
                color = if (selected.available) OnSurface else Muted,
            )
            Spacer(Modifier.weight(1f))
            Text("▾", color = Muted, fontSize = 12.sp)
        }
        DropdownMenu(
            expanded = providerMenu,
            onDismissRequest = { providerMenu = false },
        ) {
            providers.forEach { option ->
                DropdownMenuItem(
                    text = {
                        Column {
                            Text(
                                option.name,
                                fontSize = 12.sp,
                                color = if (option.available) OnSurface else Muted,
                            )
                            Text(
                                if (option.available) option.description else "Not installed",
                                fontSize = 10.sp,
                                color = Muted,
                            )
                        }
                    },
                    enabled = option.available,
                    onClick = {
                        providerMenu = false
                        onProvider(option.id)
                    },
                )
            }
        }
    }
    Spacer(Modifier.height(10.dp))
    OutlinedTextField(
        value = url,
        onValueChange = onUrl,
        label = { Text("Base URL") },
        singleLine = true,
        modifier = Modifier.fillMaxWidth(),
    )
    if (selected.needsKey || selected.keyOptional) {
        Spacer(Modifier.height(10.dp))
        OutlinedTextField(
            value = apiKey,
            onValueChange = onApiKey,
            label = { Text("API key") },
            placeholder = {
                Text(
                    when {
                        keySet -> "Saved — leave blank to keep"
                        selected.needsKey -> "Required"
                        else -> "Optional (remote)"
                    },
                    color = Muted,
                )
            },
            singleLine = true,
            visualTransformation = PasswordVisualTransformation(),
            modifier = Modifier.fillMaxWidth(),
        )
    }
    Spacer(Modifier.height(10.dp))
    Row(verticalAlignment = Alignment.CenterVertically) {
        Box(Modifier.weight(1f)) {
            OutlinedTextField(
                value = model,
                onValueChange = onModel,
                label = { Text("Model") },
                singleLine = true,
                modifier = Modifier.fillMaxWidth(),
                trailingIcon = {
                    Text(
                        "▾",
                        color = Muted,
                        fontSize = 12.sp,
                        modifier = Modifier
                            .clickable {
                                if (models.isEmpty()) onLoadModels() else modelMenu = true
                            }
                            .padding(horizontal = 8.dp, vertical = 4.dp),
                    )
                },
            )
            DropdownMenu(
                expanded = modelMenu,
                onDismissRequest = { modelMenu = false },
            ) {
                models.take(120).forEach { candidate ->
                    DropdownMenuItem(
                        text = { Text(candidate, fontSize = 11.sp) },
                        onClick = {
                            onModel(candidate)
                            modelMenu = false
                        },
                    )
                }
            }
        }
        Spacer(Modifier.width(8.dp))
        OutlinedButton(onClick = onLoadModels, enabled = !busy) {
            Text(if (busy) "…" else "Refresh", fontSize = 11.sp)
        }
    }
    if (models.isNotEmpty()) {
        Spacer(Modifier.height(4.dp))
        Text(
            "${models.size} models available",
            color = Muted,
            fontSize = 9.sp,
            fontFamily = FontFamily.Monospace,
        )
    }
}

@Composable
private fun ProviderDialog(
    baseUrl: String,
    token: String,
    currentProvider: String,
    currentModel: String,
    currentBaseUrl: String,
    serverProviders: List<ProviderOption>,
    onDismiss: () -> Unit,
    onSwitched: (String, String, List<String>) -> Unit,
) {
    val scope = rememberCoroutineScope()
    var provider by remember {
        mutableStateOf(currentProvider.ifBlank { "ollama" })
    }
    var url by remember {
        mutableStateOf(currentBaseUrl.ifBlank { providerDefaultUrl(provider) })
    }
    var apiKey by remember { mutableStateOf("") }
    var keySet by remember {
        mutableStateOf(serverProviders.firstOrNull { it.id == provider }?.keySet ?: false)
    }
    var model by remember { mutableStateOf(currentModel) }
    var models by remember { mutableStateOf(emptyList<String>()) }
    var busy by remember { mutableStateOf(false) }
    var message by remember { mutableStateOf("") }
    var reloadKey by remember { mutableStateOf(0) }

    fun selectProvider(id: String) {
        if (provider != id) model = ""
        provider = id
        if (url.isBlank() || DEFAULT_PROVIDERS.any { it.defaultUrl == url }) {
            url = providerDefaultUrl(id)
        }
        apiKey = ""
        keySet = serverProviders.firstOrNull { it.id == id }?.keySet ?: false
        models = emptyList()
        reloadKey += 1
    }

    fun loadModels() {
        if (busy) return
        busy = true
        message = "Loading models..."
        scope.launch {
            try {
                val list = withContext(Dispatchers.IO) {
                    postProviderModels(baseUrl, token, provider, url, apiKey)
                }
                models = list
                if (model.isBlank() && list.isNotEmpty()) model = list.first()
                message = if (list.isEmpty()) {
                    "No models found. Check the URL and API key."
                } else {
                    "${list.size} models loaded."
                }
            } catch (cancelled: CancellationException) {
                throw cancelled
            } catch (error: Exception) {
                message = error.message ?: "Could not load models."
            } finally {
                busy = false
            }
        }
    }

    fun switchProvider() {
        if (busy) return
        if (model.isBlank()) {
            message = "Model is required."
            return
        }
        busy = true
        message = "Switching provider..."
        scope.launch {
            try {
                withContext(Dispatchers.IO) {
                    postProvider(baseUrl, token, provider, url, model, apiKey)
                }
                val list = models.ifEmpty { listOf(model) }
                onSwitched(provider, model, list)
            } catch (cancelled: CancellationException) {
                throw cancelled
            } catch (error: Exception) {
                message = error.message ?: "Provider switch failed."
                busy = false
            }
        }
    }

    LaunchedEffect(reloadKey) {
        loadModels()
    }

    AlertDialog(
        onDismissRequest = { if (!busy) onDismiss() },
        title = { Text("Change provider") },
        text = {
            Column {
                ProviderForm(
                    providers = serverProviders,
                    provider = provider,
                    url = url,
                    apiKey = apiKey,
                    keySet = keySet,
                    model = model,
                    models = models,
                    busy = busy,
                    onProvider = { selectProvider(it) },
                    onUrl = { url = it },
                    onApiKey = { apiKey = it },
                    onModel = { model = it },
                    onLoadModels = { loadModels() },
                )
                if (message.isNotBlank()) {
                    Spacer(Modifier.height(8.dp))
                    Text(message, color = Muted, fontSize = 10.sp, fontFamily = FontFamily.Monospace)
                }
            }
        },
        confirmButton = {
            TextButton(onClick = { switchProvider() }, enabled = !busy) {
                Text("Switch", color = GridGreen)
            }
        },
        dismissButton = {
            TextButton(onClick = onDismiss, enabled = !busy) {
                Text("Cancel", color = Muted)
            }
        },
        containerColor = PanelRaised,
        titleContentColor = OnSurface,
        textContentColor = Muted,
    )
}

@Composable
private fun PairPhoneDialog(
    baseUrl: String,
    token: String,
    onDismiss: () -> Unit,
) {
    val scope = rememberCoroutineScope()
    var info by remember { mutableStateOf<PairingInfo?>(null) }
    var busy by remember { mutableStateOf(false) }
    var message by remember { mutableStateOf("Loading pairing code…") }
    var remaining by remember { mutableStateOf(0) }
    var copied by remember { mutableStateOf("") }

    fun load(rotate: Boolean) {
        if (busy) return
        busy = true
        message = if (rotate) "Generating a new code…" else "Loading pairing code…"
        scope.launch {
            try {
                info = withContext(Dispatchers.IO) {
                    fetchPairingInfo(baseUrl, token, rotate)
                }
                message = ""
            } catch (cancelled: CancellationException) {
                throw cancelled
            } catch (error: Exception) {
                message = error.message ?: "Could not load a pairing code."
            } finally {
                busy = false
            }
        }
    }

    fun copy(label: String, value: String) {
        if (value.isBlank()) return
        copyToClipboard(value)
        copied = label
    }

    LaunchedEffect(Unit) { load(false) }
    LaunchedEffect(info) {
        var left = info?.expiresIn ?: 0
        remaining = left
        while (left > 0) {
            delay(1000)
            left -= 1
            remaining = left
        }
    }
    LaunchedEffect(copied) {
        if (copied.isNotBlank()) {
            delay(1500)
            copied = ""
        }
    }

    AlertDialog(
        onDismissRequest = { if (!busy) onDismiss() },
        title = { Text("Pair Android phone") },
        text = {
            Column {
                Text(
                    "1. Open GRID on the phone and tap Find GRID on Wi-Fi.",
                    color = Muted,
                    fontSize = 11.sp,
                )
                Spacer(Modifier.height(10.dp))
                Text("2. Or enter this host URL:", color = Muted, fontSize = 10.sp)
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text(
                        info?.url ?: "…",
                        color = GridGreenDim,
                        fontSize = 11.sp,
                        fontFamily = FontFamily.Monospace,
                        modifier = Modifier.weight(1f),
                    )
                    TextButton(
                        onClick = { info?.let { copy("url", it.url) } },
                        enabled = info != null,
                    ) {
                        Text(
                            if (copied == "url") "Copied" else "Copy",
                            color = if (copied == "url") GridGreen else Muted,
                            fontSize = 9.sp,
                        )
                    }
                }
                if (info?.url?.contains("127.0.0.1") == true ||
                    info?.url?.contains("localhost") == true
                ) {
                    Text(
                        "Host is loopback-only. Set api.host to 0.0.0.0 and restart.",
                        color = Warning,
                        fontSize = 10.sp,
                    )
                }
                Spacer(Modifier.height(12.dp))
                Text("3. Enter this one-time code:", color = Muted, fontSize = 10.sp)
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text(
                        info?.code ?: "------",
                        color = GridGreen,
                        fontSize = 32.sp,
                        fontWeight = FontWeight.Bold,
                        fontFamily = FontFamily.Monospace,
                        letterSpacing = 6.sp,
                        modifier = Modifier.weight(1f),
                    )
                    TextButton(
                        onClick = { info?.let { copy("code", it.code) } },
                        enabled = info != null,
                    ) {
                        Text(
                            if (copied == "code") "Copied" else "Copy",
                            color = if (copied == "code") GridGreen else Muted,
                            fontSize = 9.sp,
                        )
                    }
                }
                Text(
                    when {
                        info == null -> message
                        remaining > 0 ->
                            "Valid ${remaining / 60}m ${remaining % 60}s · one-time"
                        else -> "Code expired — generate a new one."
                    },
                    color = if (info != null && remaining == 0) Warning else Muted,
                    fontSize = 10.sp,
                    fontFamily = FontFamily.Monospace,
                )
                if (info != null && message.isNotBlank()) {
                    Text(message, color = Danger, fontSize = 10.sp)
                }
                Spacer(Modifier.height(10.dp))
                Text(
                    "The phone stores the host token in the Android Keystore. " +
                        "The code cannot be reused.",
                    color = Muted,
                    fontSize = 9.sp,
                )
            }
        },
        confirmButton = {
            TextButton(onClick = onDismiss) { Text("Close") }
        },
        dismissButton = {
            TextButton(onClick = { load(true) }, enabled = !busy) {
                Text("New code", color = GridGreen)
            }
        },
        containerColor = PanelRaised,
        titleContentColor = OnSurface,
        textContentColor = Muted,
    )
}

@Composable
private fun AndroidAppDialog(
    projectRoot: File?,
    onPairPhone: () -> Unit,
    onDismiss: () -> Unit,
) {
    val scope = rememberCoroutineScope()
    val apk = remember(projectRoot) { findBundledAndroidApk(projectRoot) }
    var savedPath by remember { mutableStateOf("") }
    var savedFolder by remember { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }
    var message by remember { mutableStateOf("") }

    fun saveApk() {
        val source = apk ?: return
        if (busy) return
        busy = true
        message = ""
        scope.launch {
            try {
                val saved = withContext(Dispatchers.IO) {
                    saveAndroidApkToDownloads(source)
                }
                savedPath = saved.absolutePath
                savedFolder = saved.parentFile?.absolutePath ?: ""
                message = "APK saved."
            } catch (cancelled: CancellationException) {
                throw cancelled
            } catch (error: Exception) {
                message = error.message ?: "Could not save the APK."
            } finally {
                busy = false
            }
        }
    }

    AlertDialog(
        onDismissRequest = { if (!busy) onDismiss() },
        title = { Text("GRID for Android") },
        text = {
            Column {
                Text(
                    "The Android companion app is bundled with this GRID installer. " +
                        "Save the APK, install it on the phone, then pair it with GRID.",
                    color = Muted,
                    fontSize = 11.sp,
                )
                Spacer(Modifier.height(10.dp))
                if (apk == null) {
                    Text(
                        "Android APK is not bundled in this build. Reinstall the latest " +
                            "GRID installer to get the Android app.",
                        color = Warning,
                        fontSize = 11.sp,
                    )
                } else {
                    Text(
                        "Bundled APK: ${apk.name} (${apk.length() / (1024 * 1024)} MB)",
                        color = GridGreenDim,
                        fontSize = 11.sp,
                        fontFamily = FontFamily.Monospace,
                    )
                    Spacer(Modifier.height(8.dp))
                    Button(
                        onClick = { saveApk() },
                        enabled = !busy,
                        colors = ButtonDefaults.buttonColors(
                            containerColor = GridGreen,
                            contentColor = OnAccent,
                        ),
                        modifier = Modifier.fillMaxWidth(),
                    ) {
                        Text(
                            if (busy) "Saving..." else "Save APK to Downloads",
                            fontSize = 12.sp,
                        )
                    }
                    if (savedPath.isNotBlank()) {
                        Spacer(Modifier.height(6.dp))
                        Text(
                            "Saved: $savedPath",
                            color = GridGreenDim,
                            fontSize = 10.sp,
                            fontFamily = FontFamily.Monospace,
                        )
                        TextButton(onClick = { openFolder(savedFolder) }) {
                            Text(
                                "Open Downloads folder",
                                color = GridGreen,
                                fontSize = 10.sp,
                            )
                        }
                    }
                    if (message.isNotBlank()) {
                        Spacer(Modifier.height(4.dp))
                        Text(message, color = Muted, fontSize = 10.sp)
                    }
                    Spacer(Modifier.height(12.dp))
                    Text(
                        "1. Save the APK and send it to your Android phone.",
                        color = Muted,
                        fontSize = 10.sp,
                    )
                    Text(
                        "2. Open it on the phone and allow Install unknown apps.",
                        color = Muted,
                        fontSize = 10.sp,
                    )
                    Text(
                        "3. Tap Pair phone here to show the URL and 6-digit code.",
                        color = Muted,
                        fontSize = 10.sp,
                    )
                    Text(
                        "4. Open GRID on the phone, enter the URL and code.",
                        color = Muted,
                        fontSize = 10.sp,
                    )
                    Text(
                        "Wi-Fi pairing needs api.host set to 0.0.0.0 in config.json.",
                        color = Muted,
                        fontSize = 10.sp,
                    )
                    Spacer(Modifier.height(8.dp))
                    Text(
                        "Android 8.0+ required. The bundled APK is the local sideload build.",
                        color = Muted,
                        fontSize = 9.sp,
                    )
                }
            }
        },
        confirmButton = {
            TextButton(onClick = onDismiss) { Text("Close") }
        },
        dismissButton = {
            TextButton(onClick = onPairPhone) {
                Text("Pair phone", color = GridGreen)
            }
        },
        containerColor = PanelRaised,
        titleContentColor = OnSurface,
        textContentColor = Muted,
    )
}

private fun dnaTranscript(room: DnaRoom?, messages: List<DnaMessage>): String {
    val text = StringBuilder()
    text.appendLine(
        room?.let { "DNA room: ${it.title} (${it.id})" } ?: "DNA room"
    )
    if (room != null) {
        text.appendLine("Status: ${room.status} · generation ${room.generation}")
    }
    text.appendLine()
    messages.forEach { message ->
        text.appendLine(
            "[${message.timestamp}] ${message.sender.uppercase()} / ${message.kind}"
        )
        text.appendLine(message.content)
        text.appendLine()
    }
    return text.toString().trimEnd() + "\n"
}

@Composable
private fun LifeScreen(
    baseUrl: String,
    token: String,
    onClose: () -> Unit,
) {
    val scope = rememberCoroutineScope()
    var life by remember { mutableStateOf<LifeStatus?>(null) }
    var focus by remember { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf("") }
    var tab by remember { mutableStateOf("Status") }
    val feedState = rememberLazyListState()

    fun refresh() {
        scope.launch {
            val status = withContext(Dispatchers.IO) {
                fetchLifeStatus(baseUrl, token)
            }
            if (status != null) {
                life = status
                error = ""
            } else {
                error = "Could not load Life. Is the host running?"
            }
        }
    }

    fun act(action: String) {
        if (busy) return
        busy = true
        error = ""
        scope.launch {
            val ok = withContext(Dispatchers.IO) {
                postLifeAction(baseUrl, token, action, focus.trim())
            }
            if (!ok) {
                error = "Life action '$action' failed."
            } else {
                refresh()
            }
            busy = false
        }
    }

    LaunchedEffect(Unit) {
        while (true) {
            val status = withContext(Dispatchers.IO) {
                fetchLifeStatus(baseUrl, token)
            }
            if (status != null) {
                life = status
                error = ""
            }
            delay(1500)
        }
    }

    LaunchedEffect(life?.events?.size) {
        val events = life?.events
        if (!events.isNullOrEmpty()) {
            feedState.animateScrollToItem(events.lastIndex)
        }
    }

    Column(Modifier.fillMaxSize().padding(18.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text("GRID Life", color = GridGreen, fontSize = 22.sp, fontWeight = FontWeight.Bold)
            Spacer(Modifier.width(12.dp))
            val status = life?.status ?: "idle"
            Text(
                status.uppercase(),
                color = when (status) {
                    "running" -> GridGreen
                    "paused", "stopping" -> Warning
                    else -> Muted
                },
                fontSize = 10.sp,
                fontFamily = FontFamily.Monospace,
            )
            Spacer(Modifier.weight(1f))
            TextButton(onClick = onClose) {
                Text("Back", color = GridGreenDim, fontSize = 11.sp)
            }
        }
        Text(
            life?.goal?.takeIf { it.isNotBlank() }?.let { "Goal: $it" }
                ?: "The desktop life loop runs on the host.",
            color = Muted,
            fontSize = 10.sp,
        )
        Spacer(Modifier.height(10.dp))
        Row(verticalAlignment = Alignment.CenterVertically) {
            OutlinedTextField(
                value = focus,
                onValueChange = { focus = it },
                label = { Text("Focus (optional)", fontSize = 10.sp) },
                singleLine = true,
                modifier = Modifier.weight(1f),
            )
            Spacer(Modifier.width(8.dp))
            Button(
                onClick = { act("start") },
                enabled = !busy && life?.running != true,
                colors = ButtonDefaults.buttonColors(
                    containerColor = GridGreen,
                    contentColor = OnAccent,
                ),
            ) { Text("Start", fontSize = 11.sp) }
            Spacer(Modifier.width(6.dp))
            OutlinedButton(
                onClick = { act(if (life?.paused == true) "resume" else "pause") },
                enabled = !busy && life?.running == true,
            ) {
                Text(if (life?.paused == true) "Resume" else "Pause", fontSize = 11.sp)
            }
            Spacer(Modifier.width(6.dp))
            OutlinedButton(
                onClick = { act("stop") },
                enabled = !busy && life?.running == true,
            ) { Text("Stop", color = Danger, fontSize = 11.sp) }
        }
        if (error.isNotBlank()) {
            Text(error, color = Danger, fontSize = 10.sp, modifier = Modifier.padding(top = 6.dp))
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
        Row(
            Modifier.weight(1f).fillMaxWidth().padding(top = 10.dp)
        ) {
            Column(Modifier.weight(1.7f).fillMaxHeight()) {
                Text("ACTIVITY", color = Muted, fontSize = 10.sp, letterSpacing = 1.5.sp)
                Spacer(Modifier.height(4.dp))
                LazyColumn(
                    state = feedState,
                    modifier = Modifier.weight(1f).fillMaxWidth(),
                    verticalArrangement = Arrangement.spacedBy(2.dp),
                ) {
                    val events = life?.events ?: emptyList()
                    if (events.isEmpty()) {
                        item { Text("Start Life to see cycles and tools.", color = Muted, fontSize = 11.sp) }
                    }
                    itemsIndexed(events) { _, line ->
                        val color = when {
                            line.startsWith("[life error]") -> Danger
                            line.startsWith("Cycle") -> GridGreen
                            line.startsWith("Goal") -> GridGreenDim
                            line.startsWith("Running tool") || line.startsWith("Tool") -> Warning
                            line.startsWith("Stop requested") -> Warning
                            line.startsWith("Thinking") || line.startsWith("Resting") -> Muted
                            else -> OnSurface
                        }
                        Text(
                            line,
                            color = color,
                            fontSize = 10.sp,
                            lineHeight = 14.sp,
                            fontFamily = FontFamily.Monospace,
                        )
                    }
                }
            }
            Spacer(Modifier.width(12.dp))
            Column(Modifier.weight(1f).fillMaxHeight()) {
                Row {
                    listOf("Status", "Goals", "Diary").forEach { name ->
                        TextButton(
                            onClick = { tab = name },
                            contentPadding = PaddingValues(horizontal = 6.dp, vertical = 0.dp),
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
                val body = when (tab) {
                    "Goals" -> life?.goalsText ?: ""
                    "Diary" -> life?.diaryText ?: ""
                    else -> life?.statusText ?: ""
                }
                Text(
                    body,
                    color = if (tab == "Status") GridGreenDim else OnSurface,
                    fontSize = 10.sp,
                    lineHeight = 14.sp,
                    fontFamily = FontFamily.Monospace,
                    modifier = Modifier
                        .weight(1f)
                        .fillMaxWidth()
                        .verticalScroll(rememberScrollState()),
                )
            }
        }
    }
}

@Composable
private fun DnaRoomScreen(
    baseUrl: String,
    token: String,
    onClose: () -> Unit,
) {
    val scope = rememberCoroutineScope()
    var room by remember { mutableStateOf<DnaRoom?>(null) }
    var rooms by remember { mutableStateOf<List<DnaRoom>>(emptyList()) }
    var generations by remember { mutableStateOf<List<DnaGeneration>>(emptyList()) }
    val messages = remember { mutableStateListOf<DnaMessage>() }
    var input by remember { mutableStateOf(TextFieldValue("")) }
    var busy by remember { mutableStateOf(false) }
    var loading by remember { mutableStateOf(true) }
    var error by remember { mutableStateOf("") }
    var copiedAll by remember { mutableStateOf(false) }
    var showManage by remember { mutableStateOf(false) }
    var showArchived by remember { mutableStateOf(false) }
    var changesProposal by remember { mutableStateOf("") }
    var changesNotes by remember { mutableStateOf("") }
    var deleteTarget by remember { mutableStateOf<DnaRoom?>(null) }
    var diffs by remember { mutableStateOf<Map<String, List<DnaDiffFile>>>(emptyMap()) }
    var diffLoading by remember { mutableStateOf("") }
    val listState = rememberLazyListState()

    fun ingestMessage(message: DnaMessage) {
        if (messages.none { it.id == message.id }) {
            messages.add(message)
        }
    }

    fun ingest(payload: DnaRoomPayload) {
        room = payload.room
        payload.messages.forEach { ingestMessage(it) }
    }

    fun openRoom(selected: DnaRoom) {
        room = selected
        messages.clear()
        loading = true
        error = ""
        scope.launch {
            val payload = withContext(Dispatchers.IO) {
                fetchDnaRoom(baseUrl, token, selected.id, 0)
            }
            if (payload != null) {
                ingest(payload)
            } else {
                error = "Could not open ${selected.title}."
            }
            loading = false
        }
    }

    fun refreshRooms() {
        scope.launch {
            val found = withContext(Dispatchers.IO) {
                fetchDnaRooms(baseUrl, token, showArchived)
            }
            if (found != null) rooms = found
        }
    }

    LaunchedEffect(Unit) {
        loading = true
        val found = withContext(Dispatchers.IO) { fetchDnaRooms(baseUrl, token) }
        if (found == null) {
            error = "Could not load DNA rooms. Is the host running?"
            loading = false
            return@LaunchedEffect
        }
        rooms = found
        val active = found.firstOrNull() ?: withContext(Dispatchers.IO) {
            createDnaRoom(baseUrl, token, "GRID x OpenCode")
        }
        if (active == null) {
            error = "Could not create a DNA room."
            loading = false
            return@LaunchedEffect
        }
        openRoom(active)
    }

    LaunchedEffect(room?.id) {
        val id = room?.id ?: return@LaunchedEffect
        val stream = Channel<DnaStreamEvent>(Channel.UNLIMITED)
        val producer = launch(Dispatchers.IO) {
            streamDnaRoom(baseUrl, token, id, messages.lastOrNull()?.id ?: 0) {
                stream.trySend(it)
            }
        }
        try {
            for (event in stream) {
                val element = runCatching {
                    Json.parseToJsonElement(event.data)
                }.getOrNull()
                when (event.kind) {
                    "room" -> dnaRoomFrom(
                        element?.jsonObject?.get("room")
                    )?.let { room = it }
                    "message" -> dnaMessageFrom(element)?.let {
                        ingestMessage(it)
                    }
                }
            }
        } finally {
            producer.cancel()
            stream.close()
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

    fun sendUserMessage() {
        val id = room?.id ?: return
        val text = input.text.trim()
        if (text.isEmpty() || busy || room?.status == "thinking") return
        input = TextFieldValue("")
        busy = true
        error = ""
        scope.launch {
            val ok = withContext(Dispatchers.IO) {
                postDnaMessage(baseUrl, token, id, "user", "chat", text)
            }
            if (ok) {
                val payload = withContext(Dispatchers.IO) {
                    fetchDnaRoom(baseUrl, token, id, messages.lastOrNull()?.id ?: 0)
                }
                if (payload != null) ingest(payload)
            } else {
                error = "Could not send the message."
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
            val ok = withContext(Dispatchers.IO) {
                postDnaAsk(baseUrl, token, id, text)
            }
            if (ok) {
                val payload = withContext(Dispatchers.IO) {
                    fetchDnaRoom(baseUrl, token, id, messages.lastOrNull()?.id ?: 0)
                }
                if (payload != null) ingest(payload)
            } else {
                error = "GRID could not start replying. Is the host online?"
            }
            busy = false
        }
    }

    fun sendDnaMessage() {
        val text = input.text.trim()
        if (text.isEmpty() || busy || room?.status == "thinking") return
        if (text.contains("@grid", ignoreCase = true)) {
            askGrid()
        } else {
            sendUserMessage()
        }
    }

    fun askGap(message: DnaMessage) {
        val id = room?.id ?: return
        if (busy || message.gapCorrelation.isBlank()) return
        busy = true
        error = ""
        scope.launch {
            val ok = withContext(Dispatchers.IO) {
                postDnaGap(
                    baseUrl,
                    token,
                    id,
                    message.gapTask,
                    message.gapExpected,
                    message.gapActual,
                    message.gapTool,
                    message.gapAttempts,
                    message.gapActual,
                    message.gapSuggested,
                    true,
                )
            }
            if (ok) {
                val payload = withContext(Dispatchers.IO) {
                    fetchDnaRoom(baseUrl, token, id, messages.lastOrNull()?.id ?: 0)
                }
                if (payload != null) ingest(payload)
            } else {
                error = "Could not ask OpenCode about this gap."
            }
            busy = false
        }
    }

    fun decideProposal(proposalId: String, approve: Boolean) {
        if (proposalId.isBlank() || busy) return
        busy = true
        error = ""
        scope.launch {
            val ok = withContext(Dispatchers.IO) {
                postDnaDecision(baseUrl, token, proposalId, approve)
            }
            if (!ok) {
                error = "Could not submit the proposal decision."
            }
            val id = room?.id
            if (id != null) {
                val payload = withContext(Dispatchers.IO) {
                    fetchDnaRoom(baseUrl, token, id, messages.lastOrNull()?.id ?: 0)
                }
                if (payload != null) ingest(payload)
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
            val ok = withContext(Dispatchers.IO) {
                postDnaStop(baseUrl, token, id)
            }
            if (!ok) error = "Could not stop the room turn."
            val payload = withContext(Dispatchers.IO) {
                fetchDnaRoom(baseUrl, token, id, 0)
            }
            if (payload != null) ingest(payload)
            busy = false
        }
    }

    fun submitChanges() {
        val proposalId = changesProposal
        if (proposalId.isBlank() || busy) return
        busy = true
        error = ""
        scope.launch {
            val ok = withContext(Dispatchers.IO) {
                postDnaChanges(baseUrl, token, proposalId, changesNotes)
            }
            if (!ok) error = "Could not request changes."
            val id = room?.id
            if (id != null) {
                val payload = withContext(Dispatchers.IO) {
                    fetchDnaRoom(baseUrl, token, id, messages.lastOrNull()?.id ?: 0)
                }
                if (payload != null) ingest(payload)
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
                fetchDnaDiff(baseUrl, token, proposalId)
            }
            if (files == null) {
                error = "Could not load the proposal diff."
            } else {
                diffs = diffs + (proposalId to files)
            }
            diffLoading = ""
        }
    }

    fun setArchived(target: DnaRoom, archived: Boolean) {
        if (busy) return
        busy = true
        error = ""
        scope.launch {
            val ok = withContext(Dispatchers.IO) {
                postDnaArchive(baseUrl, token, target.id, archived)
            }
            if (!ok) error = "Could not archive the room."
            refreshRooms()
            if (!archived && target.id == room?.id) {
                val payload = withContext(Dispatchers.IO) {
                    fetchDnaRoom(baseUrl, token, target.id, 0)
                }
                if (payload != null) ingest(payload)
            }
            busy = false
        }
    }

    fun deleteRoom(target: DnaRoom) {
        if (busy) return
        busy = true
        error = ""
        scope.launch {
            val ok = withContext(Dispatchers.IO) {
                postDnaDelete(baseUrl, token, target.id)
            }
            if (!ok) {
                error = "Could not delete the room."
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
        showManage = true
        refreshRooms()
        scope.launch {
            generations = withContext(Dispatchers.IO) {
                fetchDnaGenerations(baseUrl, token)
            }
        }
    }

    Column(Modifier.fillMaxSize().padding(18.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f)) {
                Text("DNA", color = GridGreen, fontSize = 26.sp, fontWeight = FontWeight.Bold)
                Text(
                    "SUPERVISED EVOLUTION · LEVEL 1",
                    color = Muted,
                    fontSize = 10.sp,
                    letterSpacing = 1.5.sp,
                )
            }
            Column(horizontalAlignment = Alignment.End) {
                Text(
                    room?.status?.uppercase() ?: if (loading) "CONNECTING" else "IDLE",
                    color = Warning,
                    fontSize = 10.sp,
                    fontFamily = FontFamily.Monospace,
                )
                Text(
                    "generation ${room?.generation ?: 0}",
                    color = Muted,
                    fontSize = 10.sp,
                    fontFamily = FontFamily.Monospace,
                )
                Text(
                    budgetText(room),
                    color = Muted,
                    fontSize = 9.sp,
                    fontFamily = FontFamily.Monospace,
                )
            }
            if (room?.status in listOf("thinking", "proposing", "stopping")) {
                Spacer(Modifier.width(4.dp))
                TextButton(
                    onClick = { stopRoom() },
                    enabled = !busy,
                ) {
                    Text(
                        if (room?.status == "stopping") "Stopping" else "Stop",
                        color = Danger,
                        fontSize = 10.sp,
                    )
                }
            }
            Spacer(Modifier.width(8.dp))
            TextButton(onClick = { openManage() }) {
                Text("Rooms", color = GridGreenDim, fontSize = 10.sp)
            }
            Spacer(Modifier.width(4.dp))
            TextButton(
                onClick = {
                    copyToClipboard(dnaTranscript(room, messages))
                    copiedAll = true
                },
            ) {
                Text(
                    if (copiedAll) "✓" else "⧉",
                    color = if (copiedAll) GridGreen else Muted,
                    fontSize = 16.sp,
                )
            }
            Spacer(Modifier.width(8.dp))
            OutlinedButton(onClick = onClose) { Text("Back to chat", fontSize = 10.sp) }
        }

        Spacer(Modifier.height(10.dp))
        Surface(
            color = PanelRaised,
            shape = RoundedCornerShape(8.dp),
            modifier = Modifier.fillMaxWidth(),
        ) {
            Row(
                Modifier.padding(horizontal = 10.dp, vertical = 7.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Text(
                    room?.let { "${it.title} · ${it.id}" } ?: "Opening room…",
                    color = GridGreenDim,
                    fontSize = 10.sp,
                    fontFamily = FontFamily.Monospace,
                    modifier = Modifier.weight(1f),
                )
                Text(
                    "OpenCode: dna_cli.py",
                    color = Muted,
                    fontSize = 9.sp,
                    fontFamily = FontFamily.Monospace,
                )
            }
        }

        Spacer(Modifier.height(10.dp))
        Box(Modifier.weight(1f).fillMaxWidth()) {
            if (loading) {
                Row(
                    Modifier.align(Alignment.Center),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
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
                    modifier = Modifier.fillMaxSize().padding(end = 12.dp),
                    verticalArrangement = Arrangement.spacedBy(8.dp),
                ) {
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
                VerticalScrollbar(
                    adapter = rememberScrollbarAdapter(listState),
                    modifier = Modifier.align(Alignment.CenterEnd).fillMaxHeight(),
                )
            }
        }

        if (error.isNotBlank()) {
            Text(error, color = Danger, fontSize = 10.sp, modifier = Modifier.padding(top = 6.dp))
        }
        if (room?.status == "thinking") {
            Row(
                Modifier.padding(top = 6.dp),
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

        Spacer(Modifier.height(8.dp))
        Row(verticalAlignment = Alignment.Bottom) {
            OutlinedTextField(
                value = input,
                onValueChange = { input = it },
                modifier = Modifier.weight(1f),
                placeholder = {
                    Text("Message the room… @grid asks GRID · @opencode wakes OpenCode", color = Muted)
                },
                maxLines = 3,
            )
            Spacer(Modifier.width(8.dp))
            Button(
                onClick = { sendDnaMessage() },
                enabled = !busy && room?.status != "thinking" && input.text.isNotBlank(),
                colors = ButtonDefaults.buttonColors(
                    containerColor = PanelRaised,
                    contentColor = GridGreen,
                ),
            ) { Text("Send") }
            Spacer(Modifier.width(6.dp))
            Button(
                onClick = { askGrid() },
                enabled = !busy && room?.status != "thinking" && input.text.isNotBlank(),
                colors = ButtonDefaults.buttonColors(
                    containerColor = GridGreen,
                    contentColor = OnAccent,
                ),
            ) { Text("Ask GRID") }
        }
    }

    if (showManage) {
        DnaManageDialog(
            rooms = rooms,
            activeId = room?.id.orEmpty(),
            generations = generations,
            showArchived = showArchived,
            onToggleArchived = {
                showArchived = !showArchived
                refreshRooms()
            },
            onSelect = { selected ->
                showManage = false
                if (selected.id != room?.id) openRoom(selected)
            },
            onArchive = { target, archived ->
                setArchived(target, archived)
            },
            onDelete = { target -> deleteTarget = target },
            onRefreshGenerations = { openManage() },
            onDismiss = { showManage = false },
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
}

@Composable
private fun ToolsScreen(
    baseUrl: String,
    token: String,
    onClose: () -> Unit,
) {
    val scope = rememberCoroutineScope()
    var allTools by remember { mutableStateOf(emptyList<ToolInfo>()) }
    var query by remember { mutableStateOf("") }
    var selectedName by remember { mutableStateOf("") }
    var toolInput by remember { mutableStateOf("") }
    var result by remember { mutableStateOf("") }
    var error by remember { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }
    var reloadKey by remember { mutableStateOf(0) }
    var pendingApproval by remember { mutableStateOf<ToolRunResult?>(null) }
    var securityInfo by remember { mutableStateOf<SecurityInfo?>(null) }
    var confirmTrusted by remember { mutableStateOf(false) }

    val filtered = remember(allTools, query) {
        val needle = query.trim().lowercase()
        if (needle.isEmpty()) {
            allTools
        } else {
            allTools.filter { tool ->
                tool.name.lowercase().contains(needle) ||
                    tool.description.lowercase().contains(needle)
            }
        }
    }
    val current = allTools.firstOrNull { it.name == selectedName }
        ?: filtered.firstOrNull()

    LaunchedEffect(reloadKey) {
        error = ""
        val loaded = withContext(Dispatchers.IO) { fetchTools(baseUrl, token) }
        val security = withContext(Dispatchers.IO) { fetchSecurity(baseUrl, token) }
        if (security != null) securityInfo = security
        if (loaded == null) {
            error = "Could not load the tool registry."
        } else {
            allTools = loaded
            if (loaded.none { it.name == selectedName }) {
                selectedName = loaded.firstOrNull()?.name.orEmpty()
            }
        }
    }

    fun applyPreset(preset: String) {
        scope.launch {
            val updated = withContext(Dispatchers.IO) {
                postSecurityPreset(baseUrl, token, preset)
            }
            if (updated != null) securityInfo = updated
        }
    }

    fun runTool(tool: ToolInfo, approve: Boolean) {
        if (busy) return
        busy = true
        error = ""
        result = ""
        scope.launch {
            val outcome = withContext(Dispatchers.IO) {
                postToolRun(baseUrl, token, tool.name, toolInput, approve)
            }
            busy = false
            when {
                outcome.approvalRequired -> pendingApproval = outcome.copy(tool = tool.name)
                outcome.ok -> result = outcome.result
                else -> error = outcome.error.ifBlank { "Tool run failed." }
            }
        }
    }

    Column(Modifier.fillMaxSize().padding(18.dp)) {
        Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f)) {
                Text(
                    "Tool Registry",
                    color = OnSurface,
                    fontSize = 22.sp,
                    fontWeight = FontWeight.SemiBold,
                )
                Text(
                    "${allTools.size} tools · host-side execution · approvals enforced",
                    color = Muted,
                    fontSize = 11.sp,
                )
                if (securityInfo != null) {
                    val info = securityInfo!!
                    val trustLabel = if (info.trustedLocal) " · trusted local" else ""
                    Text(
                        "Network: ${info.networkMode} · Sandbox: ${info.effectiveSandbox}$trustLabel",
                        color = GridGreenDim,
                        fontSize = 10.sp,
                    )
                }
            }
            TextButton(
                onClick = {
                    if (securityInfo?.trustedLocal == true) {
                        applyPreset("safe")
                    } else {
                        confirmTrusted = true
                    }
                },
            ) {
                Text(
                    if (securityInfo?.trustedLocal == true) "Safe mode" else "Trusted local",
                    color = if (securityInfo?.trustedLocal == true) GridGreenDim else Warning,
                    fontSize = 11.sp,
                )
            }
            TextButton(onClick = { reloadKey += 1 }, enabled = !busy) {
                Text("Refresh", color = GridGreenDim, fontSize = 11.sp)
            }
            TextButton(onClick = onClose) {
                Text("Close", color = Muted, fontSize = 11.sp)
            }
        }
        Spacer(Modifier.height(10.dp))
        OutlinedTextField(
            value = query,
            onValueChange = { query = it },
            singleLine = true,
            label = { Text("Filter tools", fontSize = 11.sp) },
            modifier = Modifier.fillMaxWidth(),
        )
        Spacer(Modifier.height(12.dp))
        Row(Modifier.weight(1f).fillMaxWidth()) {
            Card(
                colors = CardDefaults.cardColors(containerColor = Panel),
                modifier = Modifier.width(330.dp).fillMaxHeight(),
            ) {
                if (filtered.isEmpty()) {
                    Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
                        Text("No matching tools", color = Muted, fontSize = 12.sp)
                    }
                } else {
                    LazyColumn(Modifier.fillMaxSize().padding(8.dp)) {
                        itemsIndexed(filtered) { _, tool ->
                            val active = tool.name == current?.name
                            Column(
                                Modifier
                                    .fillMaxWidth()
                                    .clip(RoundedCornerShape(6.dp))
                                    .background(if (active) PanelRaised else Color.Transparent)
                                    .clickable {
                                        selectedName = tool.name
                                        toolInput = ""
                                        result = ""
                                        error = ""
                                    }
                                    .padding(horizontal = 9.dp, vertical = 7.dp)
                            ) {
                                Text(
                                    tool.name,
                                    color = if (active) GridGreen else OnSurface,
                                    fontSize = 12.sp,
                                    fontWeight = FontWeight.SemiBold,
                                )
                                Text(
                                    tool.description.ifBlank { "(no description)" },
                                    color = Muted,
                                    fontSize = 10.sp,
                                    maxLines = 2,
                                )
                            }
                        }
                    }
                }
            }
            Spacer(Modifier.width(14.dp))
            Card(
                colors = CardDefaults.cardColors(containerColor = Panel),
                modifier = Modifier.weight(1f).fillMaxHeight(),
            ) {
                if (current == null) {
                    Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
                        Text("Select a tool to inspect it", color = Muted, fontSize = 12.sp)
                    }
                } else {
                    Column(Modifier.fillMaxSize().padding(14.dp)) {
                        Text(
                            current.name,
                            color = GridGreen,
                            fontSize = 16.sp,
                            fontWeight = FontWeight.SemiBold,
                        )
                        Spacer(Modifier.height(4.dp))
                        Text(
                            current.description.ifBlank { "(no description)" },
                            color = GridGreenDim,
                            fontSize = 12.sp,
                            lineHeight = 18.sp,
                        )
                        Spacer(Modifier.height(8.dp))
                        Text(
                            "Input: ${current.inputDesc.ifBlank { "free text" }}",
                            color = Muted,
                            fontSize = 10.sp,
                            fontFamily = FontFamily.Monospace,
                        )
                        Spacer(Modifier.height(10.dp))
                        OutlinedTextField(
                            value = toolInput,
                            onValueChange = { toolInput = it },
                            label = { Text("Tool input", fontSize = 11.sp) },
                            minLines = 2,
                            maxLines = 5,
                            modifier = Modifier.fillMaxWidth(),
                        )
                        Spacer(Modifier.height(10.dp))
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Button(
                                onClick = { runTool(current, approve = false) },
                                enabled = !busy,
                                colors = ButtonDefaults.buttonColors(
                                    containerColor = GridGreen,
                                    contentColor = OnAccent,
                                ),
                            ) {
                                if (busy) {
                                    CircularProgressIndicator(
                                        modifier = Modifier.size(14.dp),
                                        color = OnAccent,
                                        strokeWidth = 2.dp,
                                    )
                                } else {
                                    Text("Run tool", fontSize = 12.sp)
                                }
                            }
                            Spacer(Modifier.width(10.dp))
                            Text(
                                "Non-read tools ask for approval.",
                                color = Muted,
                                fontSize = 10.sp,
                            )
                        }
                        if (error.isNotBlank()) {
                            Spacer(Modifier.height(8.dp))
                            Text(error, color = Danger, fontSize = 11.sp)
                        }
                        if (result.isNotBlank()) {
                            Spacer(Modifier.height(10.dp))
                            HorizontalDivider(color = PanelRaised)
                            Spacer(Modifier.height(8.dp))
                            Box(Modifier.weight(1f).fillMaxWidth()) {
                                SelectionContainer {
                                    Text(
                                        result,
                                        color = GridGreenDim,
                                        fontSize = 11.sp,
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

    pendingApproval?.let { pending ->
        AlertDialog(
            onDismissRequest = { pendingApproval = null },
            title = { Text("Run ${pending.tool}?") },
            text = {
                Text(
                    "This tool is classified as '${pending.risk.ifBlank { "confirm" }}' " +
                        "and needs explicit approval.\n\nInput: " +
                        toolInput.take(500).ifBlank { "(none)" },
                    color = Muted,
                )
            },
            confirmButton = {
                TextButton(
                    onClick = {
                        pendingApproval = null
                        val tool = allTools.firstOrNull { it.name == pending.tool }
                        if (tool != null) runTool(tool, approve = true)
                    }
                ) {
                    Text("Approve and run", color = Danger)
                }
            },
            dismissButton = {
                TextButton(onClick = { pendingApproval = null }) {
                    Text("Cancel", color = Muted)
                }
            },
            containerColor = PanelRaised,
            titleContentColor = OnSurface,
            textContentColor = Muted,
        )
    }
    if (confirmTrusted) {
        AlertDialog(
            onDismissRequest = { confirmTrusted = false },
            title = { Text("Enable Trusted local mode?") },
            text = {
                Text(
                    "This turns off the network allowlist and runs shell commands " +
                        "directly on the host. Only use it when you trust every tool " +
                        "and every conversation that can reach GRID.",
                    color = Muted,
                )
            },
            confirmButton = {
                TextButton(
                    onClick = {
                        confirmTrusted = false
                        applyPreset("trusted_local")
                    }
                ) {
                    Text("Enable trusted local", color = Warning)
                }
            },
            dismissButton = {
                TextButton(onClick = { confirmTrusted = false }) {
                    Text("Cancel", color = Muted)
                }
            },
            containerColor = PanelRaised,
            titleContentColor = OnSurface,
            textContentColor = Muted,
        )
    }
}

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
private fun DnaManageDialog(
    rooms: List<DnaRoom>,
    activeId: String,
    generations: List<DnaGeneration>,
    showArchived: Boolean,
    onToggleArchived: () -> Unit,
    onSelect: (DnaRoom) -> Unit,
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
                    .heightIn(max = 520.dp)
                    .verticalScroll(rememberScrollState()),
            ) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text(
                        "ROOMS",
                        color = GridGreenDim,
                        fontSize = 10.sp,
                        letterSpacing = 1.sp,
                        modifier = Modifier.weight(1f),
                    )
                    TextButton(onClick = onToggleArchived) {
                        Text(
                            if (showArchived) "Hide archived" else "Show archived",
                            color = Muted,
                            fontSize = 10.sp,
                        )
                    }
                }
                if (rooms.isEmpty()) {
                    Text("No rooms.", color = Muted, fontSize = 11.sp)
                }
                rooms.forEach { item ->
                    Surface(
                        color = if (item.id == activeId) {
                            SelectedSurface
                        } else {
                            PanelRaised
                        },
                        shape = RoundedCornerShape(8.dp),
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(vertical = 3.dp)
                            .clickable { onSelect(item) },
                    ) {
                        Column(Modifier.padding(horizontal = 10.dp, vertical = 7.dp)) {
                            Text(
                                item.title + if (item.archived) " (archived)" else "",
                                color = OnSurface,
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
                                ) {
                                    Text(
                                        if (item.archived) "Restore" else "Archive",
                                        color = Warning,
                                        fontSize = 9.sp,
                                    )
                                }
                                TextButton(onClick = { onDelete(item) }) {
                                    Text("Delete", color = Danger, fontSize = 9.sp)
                                }
                            }
                        }
                    }
                }
                HorizontalDivider(
                    color = Panel,
                    modifier = Modifier.padding(vertical = 8.dp),
                )
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text(
                        "GENERATIONS",
                        color = GridGreenDim,
                        fontSize = 10.sp,
                        letterSpacing = 1.sp,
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
                            modifier = Modifier.width(50.dp),
                        )
                        Column(Modifier.weight(1f)) {
                            Text(
                                "${row.name} · ${row.kind}",
                                color = OnSurface,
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
        horizontalArrangement = if (message.sender == "user") Arrangement.End else Arrangement.Start,
    ) {
        Surface(
            color = if (message.sender == "user") UserBubbleColor else PanelRaised,
            shape = RoundedCornerShape(10.dp),
            modifier = Modifier.fillMaxWidth(0.86f),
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
                    color = OnSurface,
                    fontSize = 12.sp,
                    lineHeight = 17.sp,
                    modifier = Modifier.padding(end = 6.dp),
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
                        val gapLabel = "gap ${message.gapCorrelation} · " +
                            (if (message.gapComplete) "complete" else "incomplete") +
                            (if (message.gapAuto) " · auto" else "")
                        Text(
                            gapLabel,
                            color = if (message.gapComplete) Muted else Warning,
                            fontSize = 9.sp,
                            fontFamily = FontFamily.Monospace,
                        )
                        Spacer(Modifier.weight(1f))
                        TextButton(
                            onClick = { onGapAsk(message) },
                        ) {
                            Text("Ask OpenCode", color = Warning, fontSize = 10.sp)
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
                        )
                        TextButton(
                            onClick = { expanded = !expanded },
                        ) {
                            Text(
                                if (expanded) "Hide details" else "Details",
                                color = GridGreenDim,
                                fontSize = 9.sp,
                            )
                        }
                        Spacer(Modifier.weight(1f))
                        if (canDecide) {
                            TextButton(
                                onClick = {
                                    onRequestChanges(message.proposalId)
                                },
                            ) { Text("Changes", color = Warning, fontSize = 10.sp) }
                            TextButton(
                                onClick = {
                                    onDecision(message.proposalId, true)
                                },
                            ) { Text("Approve", color = GridGreen, fontSize = 10.sp) }
                            TextButton(
                                onClick = {
                                    onDecision(message.proposalId, false)
                                },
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
                                    color = OnSurface,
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
                                        color = OnSurface,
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
private fun Sidebar(
    status: String,
    threadId: String,
    baseUrl: String,
    tokenReady: Boolean,
    model: String,
    models: List<String>,
    provider: String,
    threads: List<ThreadSummary>,
    activeThreadId: String,
    totalTokens: Int,
    lastLatency: Long,
    lastTokens: Int,
    runCount: Int,
    onModelChange: (String) -> Unit,
    onProviderChange: () -> Unit,
    onPairPhone: () -> Unit,
    onAndroidApp: () -> Unit,
    onLaunchTui: () -> Unit,
    onOpenWeb: () -> Unit,
    onLaunchCli: () -> Unit,
    onCommandDeck: () -> Unit,
    onDnaRoom: () -> Unit,
    onLifeRoom: () -> Unit,
    onToolsRoom: () -> Unit,
    onMeetingsRoom: () -> Unit,
    onPilotRoom: () -> Unit,
    onReviewsRoom: () -> Unit,
    onThreadOpen: (String) -> Unit,
    onThreadDelete: (String) -> Unit,
    onRefreshThreads: () -> Unit,
    onClearHistory: () -> Unit,
    onNewThread: () -> Unit,
    onQuickPrompt: (String) -> Unit,
    darkMode: Boolean,
    onToggleTheme: () -> Unit,
    notificationsEnabled: Boolean,
    onToggleNotifications: () -> Unit,
) {
    var modelMenu by remember { mutableStateOf(false) }
    Column(
        Modifier
            .width(264.dp)
            .fillMaxHeight()
            .background(Panel)
            .verticalScroll(rememberScrollState())
            .padding(horizontal = 14.dp, vertical = 16.dp)
    ) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            GridMark(sizeDp = 32)
            Spacer(Modifier.width(10.dp))
            Column {
                Text(
                    "GRID",
                    color = OnSurface,
                    fontSize = 19.sp,
                    fontWeight = FontWeight.Bold,
                    letterSpacing = (-0.3).sp,
                )
                Text(
                    "Local agent",
                    color = Muted,
                    fontSize = 11.sp,
                    fontWeight = FontWeight.Medium,
                )
            }
        }
        Spacer(Modifier.height(14.dp))

        Surface(
            color = OnSurface.copy(alpha = 0.045f),
            shape = RoundedCornerShape(12.dp),
            border = null,
            modifier = Modifier.fillMaxWidth(),
        ) {
            Column(Modifier.padding(horizontal = 12.dp, vertical = 10.dp)) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Box(
                        Modifier
                            .size(7.dp)
                            .background(if (tokenReady) GridGreen else Danger, CircleShape)
                    )
                    Spacer(Modifier.width(8.dp))
                    Text(
                        status,
                        color = OnSurface,
                        fontSize = 12.sp,
                        fontWeight = FontWeight.Medium,
                        maxLines = 1,
                        modifier = Modifier.weight(1f),
                    )
                    Text(
                        if (tokenReady) "ONLINE" else "OFFLINE",
                        color = if (tokenReady) GridGreen else Danger,
                        fontSize = 9.sp,
                        fontWeight = FontWeight.SemiBold,
                    )
                }
                Spacer(Modifier.height(4.dp))
                Text(
                    baseUrl,
                    color = Muted,
                    fontSize = 10.sp,
                    fontFamily = FontFamily.Monospace,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
            }
        }
        Spacer(Modifier.height(10.dp))

        Button(
            onClick = onNewThread,
            colors = ButtonDefaults.buttonColors(
                containerColor = GridGreen,
                contentColor = OnAccent,
            ),
            shape = RoundedCornerShape(10.dp),
            contentPadding = PaddingValues(horizontal = 14.dp, vertical = 10.dp),
            modifier = Modifier.fillMaxWidth(),
        ) {
            Text("New chat", fontSize = 13.sp, fontWeight = FontWeight.SemiBold)
        }
        Spacer(Modifier.height(6.dp))
        Surface(
            color = OnSurface.copy(alpha = 0.04f),
            shape = RoundedCornerShape(12.dp),
            border = null,
            modifier = Modifier
                .fillMaxWidth()
                .clip(RoundedCornerShape(12.dp))
                .clickable { onCommandDeck() },
        ) {
            Row(
                Modifier.padding(horizontal = 12.dp, vertical = 9.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Column(Modifier.weight(1f)) {
                    Text(
                        "Workspace",
                        color = OnSurface,
                        fontSize = 12.sp,
                        fontWeight = FontWeight.SemiBold,
                    )
                    Text(
                        "Avatar  ·  Canvas  ·  Life  ·  DNA  ·  Meetings  ·  Pilot  ·  Reviews",
                        color = Muted,
                        fontSize = 10.sp,
                    )
                }
                Text("\u2726", color = GridGreen, fontSize = 14.sp)
            }
        }
        Spacer(Modifier.height(6.dp))
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(4.dp)) {
            SidebarMiniTile("Life", Modifier.weight(1f), onClick = onLifeRoom)
            SidebarMiniTile("DNA", Modifier.weight(1f), onClick = onDnaRoom)
            SidebarMiniTile("Tools", Modifier.weight(1f), onClick = onToolsRoom)
        }
        Spacer(Modifier.height(4.dp))
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(4.dp)) {
            SidebarMiniTile("Meetings", Modifier.weight(1f), onClick = onMeetingsRoom)
            SidebarMiniTile("Pilot", Modifier.weight(1f), onClick = onPilotRoom)
            SidebarMiniTile("Reviews", Modifier.weight(1f), onClick = onReviewsRoom)
        }
        Spacer(Modifier.height(12.dp))

        Surface(
            color = OnSurface.copy(alpha = 0.04f),
            shape = RoundedCornerShape(12.dp),
            border = null,
            modifier = Modifier.fillMaxWidth(),
        ) {
            Column(Modifier.padding(12.dp)) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text(
                        "Model",
                        color = Muted,
                        fontSize = 11.sp,
                        fontWeight = FontWeight.SemiBold,
                        modifier = Modifier.weight(1f),
                    )
                    Text(
                        "ON-DEVICE",
                        color = GridGreen,
                        fontSize = 9.sp,
                        fontWeight = FontWeight.SemiBold,
                    )
                }
                Spacer(Modifier.height(5.dp))
                Text(
                    providerLabel(provider),
                    color = OnSurface,
                    fontSize = 13.sp,
                    fontWeight = FontWeight.SemiBold,
                    maxLines = 1,
                )
                Text(
                    model.ifBlank { "(unknown)" },
                    color = Muted,
                    fontSize = 11.sp,
                    fontFamily = FontFamily.Monospace,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
                Spacer(Modifier.height(8.dp))
                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    GridPillButton(
                        label = "Provider",
                        onClick = onProviderChange,
                        modifier = Modifier.weight(1f),
                        fillWidth = true,
                    )
                    Box(Modifier.weight(1f)) {
                        GridPillButton(
                            label = "Model \u25be",
                            onClick = { modelMenu = true },
                            modifier = Modifier.fillMaxWidth(),
                            fillWidth = true,
                        )
                        DropdownMenu(
                            expanded = modelMenu,
                            onDismissRequest = { modelMenu = false },
                        ) {
                            if (models.isEmpty()) {
                                DropdownMenuItem(
                                    text = { Text("No models found", fontSize = 12.sp) },
                                    onClick = { modelMenu = false },
                                )
                            }
                            models.forEach { candidate ->
                                DropdownMenuItem(
                                    text = { Text(candidate, fontSize = 12.sp) },
                                    onClick = {
                                        modelMenu = false
                                        onModelChange(candidate)
                                    },
                                )
                            }
                        }
                    }
                }
                Spacer(Modifier.height(8.dp))
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text(
                        "${formatTokens(totalTokens)} tokens",
                        color = Muted,
                        fontSize = 10.sp,
                    )
                    Spacer(Modifier.weight(1f))
                    Text(
                        "$runCount runs \u00b7 ${formatDuration(lastLatency)}",
                        color = Muted,
                        fontSize = 10.sp,
                    )
                }
            }
        }
        Spacer(Modifier.height(6.dp))
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            GridPillButton(
                label = "GRID TUI",
                onClick = onLaunchTui,
                modifier = Modifier.weight(1f),
                fillWidth = true,
            )
            GridPillButton(
                label = "GRID Web",
                onClick = onOpenWeb,
                modifier = Modifier.weight(1f),
                fillWidth = true,
            )
        }
        Spacer(Modifier.height(6.dp))
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            GridPillButton(
                label = "GRID CLI",
                onClick = onLaunchCli,
                modifier = Modifier.weight(1f),
                fillWidth = true,
            )
            GridPillButton(
                label = "Android app",
                onClick = onAndroidApp,
                modifier = Modifier.weight(1f),
                fillWidth = true,
            )
        }
        Spacer(Modifier.height(6.dp))
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            GridPillButton(
                label = "Pair phone",
                onClick = onPairPhone,
                modifier = Modifier.weight(1f),
                fillWidth = true,
            )
            GridPillButton(
                label = if (darkMode) "Light theme" else "Dark theme",
                onClick = onToggleTheme,
                modifier = Modifier.weight(1f),
                fillWidth = true,
            )
        }
        Spacer(Modifier.height(6.dp))
        GridPillButton(
            label = if (notificationsEnabled) "Notifications on" else "Notifications off",
            onClick = onToggleNotifications,
            modifier = Modifier.fillMaxWidth(),
            fillWidth = true,
        )
        Spacer(Modifier.height(14.dp))

        Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
            Text(
                "Chats",
                color = Muted,
                fontSize = 11.sp,
                fontWeight = FontWeight.SemiBold,
            )
            Spacer(Modifier.weight(1f))
            Text(
                "Refresh",
                color = Muted,
                fontSize = 10.sp,
                modifier = Modifier
                    .clip(RoundedCornerShape(50))
                    .clickable { onRefreshThreads() }
                    .padding(horizontal = 6.dp, vertical = 2.dp),
            )
            Text(
                "Clear",
                color = Danger,
                fontSize = 10.sp,
                modifier = Modifier
                    .clip(RoundedCornerShape(50))
                    .clickable { onClearHistory() }
                    .padding(horizontal = 6.dp, vertical = 2.dp),
            )
        }
        Spacer(Modifier.height(4.dp))
        if (threads.isEmpty()) {
            Text("No conversations yet", color = Muted, fontSize = 11.sp)
        } else {
            threads.take(10).forEach { thread ->
                val active = thread.id == activeThreadId
                Row(
                    Modifier
                        .fillMaxWidth()
                        .padding(vertical = 1.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Surface(
                        color = if (active) SelectedSurface else Color.Transparent,
                        shape = RoundedCornerShape(9.dp),
                        border = null,
                        modifier = Modifier
                            .weight(1f)
                            .clip(RoundedCornerShape(9.dp))
                            .clickable { onThreadOpen(thread.id) },
                    ) {
                        Column(Modifier.padding(horizontal = 10.dp, vertical = 7.dp)) {
                            Text(
                                thread.title.ifBlank { "Untitled" },
                                color = if (active) OnSurface else OnSurface.copy(alpha = 0.86f),
                                fontSize = 12.sp,
                                fontWeight = if (active) FontWeight.SemiBold else FontWeight.Normal,
                                maxLines = 1,
                                overflow = TextOverflow.Ellipsis,
                            )
                            Text("${thread.messageCount} messages", color = Muted, fontSize = 10.sp)
                        }
                    }
                    Text(
                        "Delete",
                        color = Muted,
                        fontSize = 9.sp,
                        modifier = Modifier
                            .clip(RoundedCornerShape(50))
                            .clickable { onThreadDelete(thread.id) }
                            .padding(horizontal = 5.dp, vertical = 4.dp),
                    )
                }
            }
        }
        Spacer(Modifier.height(14.dp))

        Text(
            "Suggestions",
            color = Muted,
            fontSize = 11.sp,
            fontWeight = FontWeight.SemiBold,
        )
        Spacer(Modifier.height(5.dp))
        listOf(
            "system info",
            "ping 127.0.0.1",
            "rea authorized http://127.0.0.1:8765/",
        ).forEach { prompt ->
            Surface(
                color = OnSurface.copy(alpha = 0.035f),
                shape = RoundedCornerShape(9.dp),
                border = null,
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(vertical = 2.dp)
                    .clip(RoundedCornerShape(9.dp))
                    .clickable { onQuickPrompt(prompt) },
            ) {
                Text(
                    prompt,
                    color = OnSurface.copy(alpha = 0.82f),
                    fontSize = 11.sp,
                    fontFamily = FontFamily.Monospace,
                    maxLines = 2,
                    modifier = Modifier.padding(horizontal = 10.dp, vertical = 7.dp),
                )
            }
        }
        Spacer(Modifier.height(14.dp))
        if (!tokenReady) {
            Surface(
                color = DangerSurface,
                shape = RoundedCornerShape(10.dp),
                modifier = Modifier.fillMaxWidth(),
            ) {
                Text(
                    "Missing run/api_token.\nStart: python grid_agent.py --api --no-input",
                    color = Danger,
                    fontSize = 11.sp,
                    modifier = Modifier.padding(10.dp),
                )
            }
        } else {
            Text(
                "AG-UI 1.0  \u00b7  local only",
                color = Muted,
                fontSize = 10.sp,
            )
        }
    }
}

@Composable
private fun SidebarMiniTile(
    label: String,
    modifier: Modifier = Modifier,
    onClick: () -> Unit,
) {
    val shape = RoundedCornerShape(10.dp)
    Surface(
        color = OnSurface.copy(alpha = 0.04f),
        shape = shape,
        border = null,
        modifier = modifier
            .clip(shape)
            .clickable(onClick = onClick),
    ) {
        Text(
            label,
            color = OnSurface.copy(alpha = 0.85f),
            fontSize = 11.sp,
            fontWeight = FontWeight.Medium,
            textAlign = TextAlign.Center,
            modifier = Modifier
                .fillMaxWidth()
                .padding(vertical = 7.dp),
        )
    }
}

@Composable
private fun GridMark(sizeDp: Int = 36) {
    val shape = RoundedCornerShape((sizeDp * 0.28).dp)
    Box(
        Modifier
            .size(sizeDp.dp)
            .clip(shape)
            .background(
                Brush.linearGradient(
                    listOf(
                        GridGreen,
                        GridGreen.copy(alpha = 0.72f),
                    )
                )
            ),
        contentAlignment = Alignment.Center,
    ) {
        Text(
            "G",
            color = OnAccent,
            fontSize = (sizeDp * 0.46f).sp,
            fontWeight = FontWeight.Bold,
        )
    }
}

@Composable
private fun GridPillButton(
    label: String,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    accent: Boolean = false,
    filled: Boolean = false,
    danger: Boolean = false,
    enabled: Boolean = true,
    fillWidth: Boolean = false,
) {
    val shape = RoundedCornerShape(50)
    val background = when {
        filled -> GridGreen
        accent -> GridGreen.copy(alpha = 0.16f)
        danger -> DangerSurface
        else -> OnSurface.copy(alpha = 0.055f)
    }
    val foreground = when {
        filled -> OnAccent
        accent -> GridGreen
        danger -> Danger
        else -> OnSurface
    }
    val border = when {
        filled -> Color.Transparent
        accent -> Color.Transparent
        danger -> Color.Transparent
        else -> Color.Transparent
    }
    Surface(
        color = background,
        shape = shape,
        border = if (border == Color.Transparent) null else BorderStroke(1.dp, border),
        modifier = modifier
            .clip(shape)
            .clickable(enabled = enabled, onClick = onClick),
    ) {
        Text(
            label,
            color = if (!enabled) Muted.copy(alpha = 0.55f) else foreground,
            fontSize = 12.sp,
            fontWeight = if (filled || accent) FontWeight.SemiBold else FontWeight.Medium,
            maxLines = 1,
            textAlign = if (fillWidth) TextAlign.Center else TextAlign.Start,
            modifier = Modifier
                .padding(horizontal = 12.dp, vertical = 7.dp)
                .then(if (fillWidth) Modifier.fillMaxWidth() else Modifier),
        )
    }
}

private data class SideChatMessage(
    val id: String,
    val role: String,
    val text: String,
)

@Composable
private fun SideChatPanel(
    baseUrl: String,
    token: String,
    items: List<GridItem>,
    threadId: String,
    running: Boolean,
    onClose: () -> Unit,
) {
    val scope = rememberCoroutineScope()
    val messages = remember { mutableStateListOf<SideChatMessage>() }
    var question by remember { mutableStateOf(TextFieldValue("")) }
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf("") }
    val listState = rememberLazyListState()
    val focusRequester = remember { FocusRequester() }

    LaunchedEffect(messages.size, busy) {
        if (messages.isNotEmpty()) {
            listState.animateScrollToItem(messages.lastIndex)
        }
    }
    LaunchedEffect(Unit) { focusRequester.requestFocus() }

    fun submit() {
        val text = question.text.trim()
        if (text.isEmpty() || busy) return
        busy = true
        error = ""
        question = TextFieldValue("")
        messages.add(
            SideChatMessage("side-u-${System.currentTimeMillis()}", "user", text)
        )
        val context = buildSideChatContext(items)
        scope.launch {
            try {
                val answer = withContext(Dispatchers.IO) {
                    askSideChat(baseUrl, token, text, context)
                }
                messages.add(
                    SideChatMessage(
                        "side-a-${System.currentTimeMillis()}",
                        "assistant",
                        answer.ifBlank { "(no answer)" },
                    )
                )
            } catch (cancelled: CancellationException) {
                throw cancelled
            } catch (failure: Exception) {
                error = connectionAwareMessage(failure, baseUrl)
            } finally {
                busy = false
            }
        }
    }

    Column(
        Modifier
            .width(350.dp)
            .fillMaxHeight()
            .background(Panel)
            .padding(14.dp)
    ) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f)) {
                Text(
                    "SIDE CHAT // EPHEMERAL",
                    color = GridGreen,
                    fontSize = 10.sp,
                    fontWeight = FontWeight.SemiBold,
                    letterSpacing = 1.2.sp,
                )
                Text(
                    if (threadId.isBlank()) "Current thread" else threadId,
                    color = OnSurface,
                    fontSize = 12.sp,
                    fontWeight = FontWeight.Medium,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
            }
            GridPillButton(label = "Close", onClick = onClose)
        }
        Spacer(Modifier.height(8.dp))
        Text(
            "Ask about this thread without interrupting " +
                "${if (running) "the active run" else "the conversation"}. " +
                "Context only \u2014 no tools, files or memory are changed.",
            color = Muted,
            fontSize = 10.sp,
            lineHeight = 15.sp,
        )
        Spacer(Modifier.height(8.dp))
        HorizontalDivider(color = PanelRaised)
        Spacer(Modifier.height(8.dp))
        LazyColumn(
            state = listState,
            modifier = Modifier.weight(1f).fillMaxWidth(),
            verticalArrangement = Arrangement.spacedBy(8.dp),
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
                    color = if (isUser) SelectedSurface else PanelRaised,
                    shape = RoundedCornerShape(10.dp),
                    modifier = Modifier.fillMaxWidth(),
                ) {
                    Column(Modifier.padding(horizontal = 10.dp, vertical = 8.dp)) {
                        Text(
                            if (isUser) "YOU" else "GRID // SIDE",
                            color = if (isUser) GridGreen else GridGreenDim,
                            fontSize = 9.sp,
                            fontWeight = FontWeight.SemiBold,
                        )
                        Spacer(Modifier.height(2.dp))
                        SelectionContainer {
                            Text(
                                message.text,
                                color = OnSurface,
                                fontSize = 12.sp,
                                lineHeight = 18.sp,
                            )
                        }
                    }
                }
            }
            if (busy) {
                item {
                    Surface(
                        color = PanelRaised,
                        shape = RoundedCornerShape(10.dp),
                        modifier = Modifier.fillMaxWidth(),
                    ) {
                        Text(
                            "Thinking about the thread\u2026",
                            color = Muted,
                            fontSize = 11.sp,
                            modifier = Modifier.padding(horizontal = 10.dp, vertical = 8.dp),
                        )
                    }
                }
            }
        }
        if (error.isNotBlank()) {
            Spacer(Modifier.height(4.dp))
            Text(error, color = Danger, fontSize = 10.sp)
        }
        Spacer(Modifier.height(8.dp))
        Surface(
            color = ComposerSurface,
            shape = RoundedCornerShape(16.dp),
            border = BorderStroke(1.dp, OnSurface.copy(alpha = 0.12f)),
            modifier = Modifier.fillMaxWidth(),
        ) {
            Row(
                Modifier.padding(6.dp),
                verticalAlignment = Alignment.Bottom,
            ) {
                Box(Modifier.weight(1f)) {
                    if (question.text.isEmpty()) {
                        Text(
                            "Ask about this thread\u2026",
                            color = Muted.copy(alpha = 0.78f),
                            fontSize = 12.sp,
                            modifier = Modifier.padding(horizontal = 4.dp, vertical = 8.dp),
                        )
                    }
                    BasicTextField(
                        value = question,
                        onValueChange = { question = it },
                        enabled = !busy,
                        textStyle = TextStyle(
                            color = OnSurface,
                            fontSize = 12.sp,
                            lineHeight = 18.sp,
                        ),
                        cursorBrush = SolidColor(GridGreen),
                        maxLines = 4,
                        modifier = Modifier
                            .fillMaxWidth()
                            .heightIn(min = 36.dp, max = 110.dp)
                            .focusRequester(focusRequester)
                            .onPreviewKeyEvent { event ->
                                if (
                                    event.type == KeyEventType.KeyDown &&
                                    event.key == Key.Enter &&
                                    !event.isShiftPressed
                                ) {
                                    submit()
                                    true
                                } else {
                                    false
                                }
                            },
                        decorationBox = { innerTextField ->
                            Box(Modifier.padding(horizontal = 4.dp, vertical = 8.dp)) {
                                innerTextField()
                            }
                        },
                    )
                }
                Spacer(Modifier.width(6.dp))
                Button(
                    onClick = { submit() },
                    enabled = !busy && question.text.isNotBlank(),
                    shape = RoundedCornerShape(50),
                    colors = ButtonDefaults.buttonColors(
                        containerColor = GridGreen,
                        contentColor = OnAccent,
                    ),
                    contentPadding = PaddingValues(horizontal = 12.dp, vertical = 6.dp),
                ) { Text("Send", fontSize = 10.sp) }
            }
        }
    }
}

@Composable
private fun Header(
    status: String,
    threadId: String,
    sideChatOpen: Boolean,
    onToggleSideChat: () -> Unit,
    onOpenDeck: () -> Unit,
) {
    val statusIsError = status.startsWith("Error") ||
        status.contains("offline", ignoreCase = true) ||
        status.contains("failed", ignoreCase = true)
    Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
        Column(Modifier.weight(1f)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(
                    "Chat",
                    color = OnSurface,
                    fontSize = 18.sp,
                    fontWeight = FontWeight.SemiBold,
                    letterSpacing = (-0.2).sp,
                )
                Spacer(Modifier.width(10.dp))
                Row(
                    Modifier
                        .clip(RoundedCornerShape(50))
                        .background(OnSurface.copy(alpha = 0.055f))
                        .padding(horizontal = 9.dp, vertical = 4.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Box(
                        Modifier
                            .size(6.dp)
                            .background(if (statusIsError) Danger else GridGreen, CircleShape)
                    )
                    Spacer(Modifier.width(6.dp))
                    Text(
                        status,
                        color = if (statusIsError) Danger else OnSurface.copy(alpha = 0.78f),
                        fontSize = 11.sp,
                        fontWeight = FontWeight.Medium,
                        maxLines = 1,
                    )
                }
            }
            Text(
                threadId,
                color = Muted,
                fontSize = 10.sp,
                fontFamily = FontFamily.Monospace,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
        }
        GridPillButton(
            label = if (sideChatOpen) "Close side chat" else "Side chat",
            accent = sideChatOpen,
            onClick = onToggleSideChat,
        )
        Spacer(Modifier.width(8.dp))
        GridPillButton(
            label = "Open workspace",
            onClick = onOpenDeck,
        )
    }
}

@Composable
private fun UserBubble(text: String) {
    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.End) {
        Surface(
            color = UserBubbleColor,
            shape = RoundedCornerShape(
                topStart = 20.dp,
                topEnd = 20.dp,
                bottomEnd = 6.dp,
                bottomStart = 20.dp,
            ),
            border = null,
            modifier = Modifier.widthIn(max = 560.dp),
        ) {
            Row(
                Modifier.padding(start = 15.dp, top = 10.dp, end = 8.dp, bottom = 10.dp),
                verticalAlignment = Alignment.Top,
            ) {
                SelectionContainer(Modifier.weight(1f, fill = false)) {
                    Text(
                        text,
                        color = OnAccent,
                        fontSize = 14.sp,
                        lineHeight = 21.sp,
                    )
                }
                Spacer(Modifier.width(6.dp))
                CopyButton(
                    text = text,
                    tint = OnAccent.copy(alpha = 0.72f),
                )
            }
        }
    }
}

@Composable
private fun MessageContent(
    text: String,
    color: Color = OnSurface,
    fontSize: TextUnit = 14.5.sp,
    lineHeight: TextUnit = 22.sp,
) {
    val blocks = remember(text) { splitMessageBlocks(text) }
    if (blocks.size == 1 && blocks[0] is MessageBlock.Text) {
        Text(
            (blocks[0] as MessageBlock.Text).text,
            color = color,
            fontSize = fontSize,
            lineHeight = lineHeight,
        )
    } else {
        Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
            blocks.forEach { block ->
                when (block) {
                    is MessageBlock.Text -> Text(
                        block.text,
                        color = color,
                        fontSize = fontSize,
                        lineHeight = lineHeight,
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
        color = ComposerSurface,
        shape = RoundedCornerShape(10.dp),
        border = BorderStroke(1.dp, GridGreen.copy(alpha = 0.18f)),
        modifier = Modifier.fillMaxWidth().padding(vertical = 4.dp),
    ) {
        SelectionContainer {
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
                            .padding(horizontal = 8.dp, vertical = 1.dp)
                    ) {
                        Text(
                            line.sign,
                            color = foreground.copy(alpha = 0.72f),
                            fontSize = 10.sp,
                            fontFamily = FontFamily.Monospace,
                            modifier = Modifier.width(16.dp),
                        )
                        Text(
                            line.body.ifEmpty { " " },
                            color = foreground,
                            fontSize = 11.sp,
                            fontFamily = FontFamily.Monospace,
                            softWrap = false,
                        )
                    }
                }
            }
        }
    }
}

@Composable
private fun AssistantBubble(item: GridItem.Assistant) {
    Row(
        Modifier.fillMaxWidth(),
        horizontalArrangement = Arrangement.Start,
        verticalAlignment = Alignment.Top,
    ) {
        Box(
            Modifier
                .padding(top = 2.dp)
                .size(24.dp)
                .clip(CircleShape)
                .background(GridGreen.copy(alpha = 0.18f)),
            contentAlignment = Alignment.Center,
        ) {
            Text("G", color = GridGreen, fontSize = 11.sp, fontWeight = FontWeight.Bold)
        }
        Spacer(Modifier.width(10.dp))
        Column(
            Modifier.weight(1f).padding(top = 2.dp),
        ) {
            Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.Top) {
                SelectionContainer(Modifier.weight(1f)) {
                    MessageContent(item.text.ifBlank { "\u2026" })
                }
                Spacer(Modifier.width(8.dp))
                CopyButton(text = item.text)
            }
            if (item.durationMs > 0 || item.tokens > 0) {
                Spacer(Modifier.height(4.dp))
                Text(
                    "${formatDuration(item.durationMs)}  \u00b7  " +
                        "${formatTokens(item.tokens)}${if (item.estimated) " est." else ""} tokens",
                    color = Muted,
                    fontSize = 10.sp,
                )
            }
        }
    }
}

@Composable
private fun CopyButton(
    text: String,
    modifier: Modifier = Modifier,
    tint: Color = Muted,
) {
    var copied by remember { mutableStateOf(false) }
    LaunchedEffect(copied) {
        if (copied) {
            delay(1_400)
            copied = false
        }
    }
    Row(
        modifier = modifier
            .clip(RoundedCornerShape(6.dp))
            .clickable {
                copyToClipboard(text)
                copied = true
            }
            .padding(4.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        if (copied) {
            Box(Modifier.size(14.dp), contentAlignment = Alignment.Center) {
                Text("✓", color = GridGreen, fontSize = 12.sp)
            }
        } else {
            CopyIcon(tint)
        }
    }
}

@Composable
private fun CopyIcon(tint: Color) {
    Canvas(Modifier.size(14.dp)) {
        val stroke = 1.4.dp.toPx()
        val radius = CornerRadius(2.dp.toPx(), 2.dp.toPx())
        drawRoundRect(
            color = tint,
            topLeft = Offset(size.width * 0.30f, size.height * 0.08f),
            size = Size(size.width * 0.58f, size.height * 0.64f),
            cornerRadius = radius,
            style = Stroke(width = stroke),
        )
        drawRoundRect(
            color = tint,
            topLeft = Offset(size.width * 0.12f, size.height * 0.28f),
            size = Size(size.width * 0.58f, size.height * 0.64f),
            cornerRadius = radius,
            style = Stroke(width = stroke),
        )
    }
}

private fun copyToClipboard(text: String) {
    try {
        Toolkit.getDefaultToolkit().systemClipboard.setContents(StringSelection(text), null)
    } catch (_: Exception) {
    }
}

@Composable
private fun ToolCard(
    item: GridItem.Tool,
    onAction: (String, String) -> Unit,
    onApproval: (String, String) -> Unit,
    onOpenArtifact: (String) -> Unit,
) {
    val result = item.result
    val uiRoot = item.uiRoot
    Card(
        colors = CardDefaults.cardColors(
            containerColor = ToolSurface,
            contentColor = OnSurface,
        ),
        shape = RoundedCornerShape(14.dp),
        border = BorderStroke(1.dp, OnSurface.copy(alpha = 0.08f)),
        modifier = Modifier.fillMaxWidth(),
    ) {
        Column(Modifier.padding(12.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text("Tool", color = Muted, fontSize = 11.sp, fontWeight = FontWeight.SemiBold)
                Spacer(Modifier.width(8.dp))
                Text(item.name, color = OnSurface, fontSize = 13.sp, fontWeight = FontWeight.SemiBold)
                Spacer(Modifier.weight(1f))
                if (result == null) {
                    CircularProgressIndicator(
                        modifier = Modifier.size(14.dp),
                        color = GridGreen,
                        strokeWidth = 2.dp,
                    )
                } else {
                    CopyButton(result)
                }
            }
            if (!uiRoot.isNullOrBlank()) {
                Spacer(Modifier.height(8.dp))
                GridUiRenderer(
                    surfaceId = item.surfaceId.ifBlank { "tool:${item.callId}" },
                    root = uiRoot,
                    fallback = result.orEmpty(),
                    onAction = onAction,
                    onApproval = onApproval,
                    onOpenArtifact = onOpenArtifact,
                )
            } else {
                if (item.args.isNotBlank()) {
                    Spacer(Modifier.height(7.dp))
                    Text(item.args, color = Muted, fontSize = 11.sp, fontFamily = FontFamily.Monospace)
                }
                result?.let { result ->
                    Spacer(Modifier.height(9.dp))
                    HorizontalDivider(color = PanelRaised)
                    Spacer(Modifier.height(8.dp))
                    // Unified diffs render with line-level add/del styling.
                    if (looksLikeUnifiedDiff(result)) {
                        DiffBlockView(result)
                    } else {
                        SelectionContainer {
                            Text(
                                result.take(1600),
                                color = OnSurface.copy(alpha = 0.86f),
                                fontSize = 12.sp,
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
private fun UiSurfaceCard(
    item: GridItem.Ui,
    onAction: (String, String) -> Unit,
    onApproval: (String, String) -> Unit,
    onOpenArtifact: (String) -> Unit,
) {
    GridUiRenderer(
        surfaceId = item.surfaceId,
        root = item.root,
        fallback = item.fallback,
        onAction = onAction,
        onApproval = onApproval,
        onOpenArtifact = onOpenArtifact,
    )
}

@Composable
private fun GridUiRenderer(
    surfaceId: String,
    root: String,
    fallback: String,
    onAction: (String, String) -> Unit,
    onApproval: (String, String) -> Unit,
    onOpenArtifact: (String) -> Unit,
) {
    val node = remember(root) {
        runCatching { Json.parseToJsonElement(root).jsonObject }.getOrNull()
    }
    if (node == null) {
        UiFallback(fallback)
    } else {
        GridUiNode(
            node = node,
            surfaceId = surfaceId,
            fallback = fallback,
            onAction = onAction,
            onApproval = onApproval,
            onOpenArtifact = onOpenArtifact,
        )
    }
}

@Composable
private fun UiFallback(text: String) {
    SelectionContainer {
        Text(
            text.ifBlank { "Unsupported UI surface." },
            color = GridGreenDim,
            fontSize = 11.sp,
            fontFamily = FontFamily.Monospace,
        )
    }
}

private fun JsonObject.uiString(key: String): String =
    this[key]?.jsonPrimitive?.contentOrNull ?: ""

private fun JsonObject.uiArray(key: String): List<JsonObject> =
    (this[key] as? kotlinx.serialization.json.JsonArray)
        ?.mapNotNull { it as? JsonObject }
        ?: emptyList()

private fun uiToneColor(tone: String): Color = when (tone) {
    "success" -> ToneSuccess
    "warning" -> ToneWarning
    "danger" -> DangerSurface
    else -> ToneDefault
}

@Composable
private fun GridUiNode(
    node: JsonObject,
    surfaceId: String,
    fallback: String,
    onAction: (String, String) -> Unit,
    onApproval: (String, String) -> Unit,
    onOpenArtifact: (String) -> Unit,
) {
    when (node.uiString("type")) {
        "card" -> UiCard(node, surfaceId, fallback, onAction, onApproval, onOpenArtifact)
        "markdown" -> UiMarkdown(node.uiString("text"))
        "keyValue" -> UiKeyValue(node)
        "table" -> UiTable(node)
        "button" -> UiButton(node, onAction)
        "form" -> UiForm(node, onAction)
        "approval" -> UiApproval(node, onApproval)
        "artifact" -> UiArtifact(node, onOpenArtifact)
        "chart" -> UiChart(node)
        else -> UiFallback(fallback)
    }
}

@Composable
private fun UiCard(
    node: JsonObject,
    surfaceId: String,
    fallback: String,
    onAction: (String, String) -> Unit,
    onApproval: (String, String) -> Unit,
    onOpenArtifact: (String) -> Unit,
) {
    val title = node.uiString("title")
    val subtitle = node.uiString("subtitle")
    val tone = node.uiString("tone")
    Surface(
        color = uiToneColor(tone),
        shape = RoundedCornerShape(10.dp),
        modifier = Modifier.fillMaxWidth(),
    ) {
        Column(Modifier.padding(12.dp)) {
            if (title.isNotBlank()) {
                Text(
                    title,
                    color = OnSurface,
                    fontSize = 13.sp,
                    fontWeight = FontWeight.SemiBold,
                )
            }
            if (subtitle.isNotBlank()) {
                Spacer(Modifier.height(2.dp))
                Text(subtitle, color = Muted, fontSize = 10.sp)
            }
            val children = node.uiArray("children")
            if (children.isNotEmpty()) {
                Spacer(Modifier.height(8.dp))
                Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    children.forEach { child ->
                        GridUiNode(
                            node = child,
                            surfaceId = surfaceId,
                            fallback = fallback,
                            onAction = onAction,
                            onApproval = onApproval,
                            onOpenArtifact = onOpenArtifact,
                        )
                    }
                }
            }
        }
    }
}

@Composable
private fun UiMarkdown(text: String) {
    if (text.isBlank()) return
    Column(verticalArrangement = Arrangement.spacedBy(2.dp)) {
        var inCode = false
        text.lines().forEach { raw ->
            val line = raw.trimEnd()
            if (line.trimStart().startsWith("```")) {
                inCode = !inCode
                return@forEach
            }
            when {
                inCode -> Text(
                    line,
                    color = GridGreenDim,
                    fontSize = 11.sp,
                    fontFamily = FontFamily.Monospace,
                )
                line.startsWith("### ") -> Text(
                    line.removePrefix("### "),
                    color = OnSurface,
                    fontSize = 12.sp,
                    fontWeight = FontWeight.SemiBold,
                )
                line.startsWith("## ") || line.startsWith("# ") -> Text(
                    line.removePrefix("## ").removePrefix("# "),
                    color = OnSurface,
                    fontSize = 13.sp,
                    fontWeight = FontWeight.SemiBold,
                )
                line.startsWith("- ") || line.startsWith("* ") -> Row {
                    Text("• ", color = GridGreen, fontSize = 11.sp)
                    SelectionContainer {
                        Text(line.drop(2), color = GridGreenDim, fontSize = 11.sp)
                    }
                }
                line.isBlank() -> Spacer(Modifier.height(3.dp))
                else -> SelectionContainer {
                    Text(line, color = GridGreenDim, fontSize = 11.sp, lineHeight = 17.sp)
                }
            }
        }
    }
}

@Composable
private fun UiKeyValue(node: JsonObject) {
    val items = node.uiArray("items")
    if (items.isEmpty()) return
    Column(verticalArrangement = Arrangement.spacedBy(3.dp)) {
        items.forEach { item ->
            val label = item.uiString("label")
            val value = item.uiString("value")
            Row(Modifier.fillMaxWidth()) {
                Text(
                    label,
                    color = Muted,
                    fontSize = 10.sp,
                    modifier = Modifier.width(145.dp),
                )
                SelectionContainer(Modifier.weight(1f)) {
                    Text(
                        value.ifBlank { "—" },
                        color = GridGreenDim,
                        fontSize = 11.sp,
                        fontFamily = FontFamily.Monospace,
                    )
                }
            }
        }
    }
}

@Composable
private fun UiTable(node: JsonObject) {
    val columns = (node["columns"] as? kotlinx.serialization.json.JsonArray)
        ?.mapNotNull { it.jsonPrimitive.contentOrNull }
        ?: emptyList()
    val rows = (node["rows"] as? kotlinx.serialization.json.JsonArray)
        ?.map { row ->
            (row as? kotlinx.serialization.json.JsonArray)
                ?.mapNotNull { it.jsonPrimitive.contentOrNull }
                ?: emptyList()
        }
        ?: emptyList()
    if (columns.isEmpty() && rows.isEmpty()) return
    val scroll = rememberScrollState()
    Column(Modifier.fillMaxWidth().horizontalScroll(scroll)) {
        Row(
            Modifier
                .background(PanelRaised, RoundedCornerShape(4.dp))
                .padding(horizontal = 6.dp, vertical = 5.dp)
        ) {
            columns.forEach { column ->
                Text(
                    column,
                    color = GridGreen,
                    fontSize = 10.sp,
                    fontWeight = FontWeight.SemiBold,
                    modifier = Modifier.width(150.dp),
                )
            }
        }
        rows.forEach { row ->
            Row(Modifier.padding(horizontal = 6.dp, vertical = 4.dp)) {
                row.forEach { cell ->
                    Text(
                        cell,
                        color = GridGreenDim,
                        fontSize = 10.sp,
                        fontFamily = FontFamily.Monospace,
                        modifier = Modifier.width(150.dp),
                    )
                }
            }
            HorizontalDivider(color = PanelRaised)
        }
    }
}

@Composable
private fun UiButton(node: JsonObject, onAction: (String, String) -> Unit) {
    val label = node.uiString("label").ifBlank { "Action" }
    val action = node.uiString("action").ifBlank { "noop" }
    val payload = node["payload"]?.toString() ?: "{}"
    val style = node.uiString("style")
    val onClick = { onAction(action, payload) }
    when (style) {
        "primary" -> Button(
            onClick = onClick,
            colors = ButtonDefaults.buttonColors(containerColor = GridGreen, contentColor = OnAccent),
        ) { Text(label, fontSize = 11.sp) }
        "danger" -> OutlinedButton(onClick = onClick) {
            Text(label, color = Danger, fontSize = 11.sp)
        }
        else -> OutlinedButton(onClick = onClick) {
            Text(label, fontSize = 11.sp)
        }
    }
}

@Composable
private fun UiForm(node: JsonObject, onAction: (String, String) -> Unit) {
    val fields = node.uiArray("fields")
    val initial = remember(node) {
        buildMap {
            fields.forEach { field ->
                val name = field.uiString("name")
                if (name.isNotBlank()) {
                    val value = field.uiString("value")
                    val options = (field["options"] as? kotlinx.serialization.json.JsonArray)
                        ?.mapNotNull { it.jsonPrimitive.contentOrNull }
                        ?: emptyList()
                    put(name, value.ifBlank { options.firstOrNull() ?: "" })
                }
            }
        }
    }
    var values by remember(node) { mutableStateOf(initial) }
    var openSelect by remember(node) { mutableStateOf("") }
    val title = node.uiString("title")
    val action = node.uiString("action").ifBlank { "form.submit" }
    val submitLabel = node.uiString("submitLabel").ifBlank { "Submit" }
    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
        if (title.isNotBlank()) {
            Text(title, color = OnSurface, fontSize = 12.sp, fontWeight = FontWeight.SemiBold)
        }
        fields.forEach { field ->
            val name = field.uiString("name")
            val label = field.uiString("label").ifBlank { name }
            val type = field.uiString("type")
            val value = values[name].orEmpty()
            when (type) {
                "toggle" -> Row(verticalAlignment = Alignment.CenterVertically) {
                    Text(label, color = GridGreenDim, fontSize = 11.sp, modifier = Modifier.weight(1f))
                    Switch(
                        checked = value == "true",
                        onCheckedChange = { values = values + (name to if (it) "true" else "false") },
                    )
                }
                "select" -> {
                    val options = (field["options"] as? kotlinx.serialization.json.JsonArray)
                        ?.mapNotNull { it.jsonPrimitive.contentOrNull }
                        ?: emptyList()
                    Box {
                        OutlinedButton(
                            onClick = { openSelect = name },
                            modifier = Modifier.fillMaxWidth(),
                        ) {
                            Text(value.ifBlank { label }, fontSize = 11.sp)
                            Spacer(Modifier.weight(1f))
                            Text("▾", color = Muted, fontSize = 11.sp)
                        }
                        DropdownMenu(
                            expanded = openSelect == name,
                            onDismissRequest = { openSelect = "" },
                        ) {
                            options.forEach { option ->
                                DropdownMenuItem(
                                    text = { Text(option, fontSize = 11.sp) },
                                    onClick = {
                                        values = values + (name to option)
                                        openSelect = ""
                                    },
                                )
                            }
                        }
                    }
                }
                else -> OutlinedTextField(
                    value = value,
                    onValueChange = { values = values + (name to it) },
                    label = { Text(label, fontSize = 11.sp) },
                    singleLine = true,
                    visualTransformation = if (type == "password") {
                        PasswordVisualTransformation()
                    } else {
                        androidx.compose.ui.text.input.VisualTransformation.None
                    },
                    modifier = Modifier.fillMaxWidth(),
                )
            }
        }
        Button(
            onClick = {
                val payload = buildJsonObject {
                    values.forEach { (key, value) -> put(key, value) }
                }.toString()
                onAction(action, payload)
            },
            colors = ButtonDefaults.buttonColors(containerColor = GridGreen, contentColor = OnAccent),
        ) {
            Text(submitLabel, fontSize = 11.sp)
        }
    }
}

@Composable
private fun UiApproval(node: JsonObject, onApproval: (String, String) -> Unit) {
    var resolved by remember(node) { mutableStateOf("") }
    val approvalId = node.uiString("approvalId")
    val tool = node.uiString("tool")
    val risk = node.uiString("risk")
    val input = node.uiString("input")
    Surface(
        color = WarningSurface,
        shape = RoundedCornerShape(10.dp),
        modifier = Modifier.fillMaxWidth(),
    ) {
        Column(Modifier.padding(12.dp)) {
            Text("APPROVAL REQUIRED", color = Warning, fontSize = 10.sp, letterSpacing = 1.5.sp)
            Spacer(Modifier.height(5.dp))
            Text(tool, color = OnSurface, fontSize = 13.sp, fontWeight = FontWeight.SemiBold)
            Text("risk: $risk", color = Muted, fontSize = 10.sp)
            if (input.isNotBlank()) {
                Spacer(Modifier.height(6.dp))
                SelectionContainer {
                    Text(
                        input.take(1200),
                        color = GridGreenDim,
                        fontSize = 10.sp,
                        fontFamily = FontFamily.Monospace,
                    )
                }
            }
            Spacer(Modifier.height(9.dp))
            if (resolved.isNotBlank()) {
                Text("Answered: $resolved", color = GridGreenDim, fontSize = 11.sp)
            } else {
                Row {
                    Button(
                        onClick = {
                            resolved = "approve"
                            onApproval(approvalId, "approve")
                        },
                        colors = ButtonDefaults.buttonColors(
                            containerColor = GridGreen,
                            contentColor = OnAccent,
                        ),
                    ) { Text("Approve", fontSize = 11.sp) }
                    Spacer(Modifier.width(8.dp))
                    OutlinedButton(onClick = {
                        resolved = "deny"
                        onApproval(approvalId, "deny")
                    }) { Text("Deny", fontSize = 11.sp) }
                }
            }
        }
    }
}

@Composable
private fun UiArtifact(node: JsonObject, onOpenArtifact: (String) -> Unit) {
    val path = node.uiString("path")
    val label = node.uiString("label").ifBlank { "Open" }
    val kind = node.uiString("kind")
    Card(
        colors = CardDefaults.cardColors(containerColor = ArtifactSurface),
        modifier = Modifier.fillMaxWidth(),
    ) {
        Row(Modifier.padding(12.dp), verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f)) {
                Text(
                    kind.ifBlank { "ARTIFACT" }.uppercase(),
                    color = GridGreen,
                    fontSize = 9.sp,
                    letterSpacing = 1.2.sp,
                )
                Spacer(Modifier.height(3.dp))
                SelectionContainer {
                    Text(
                        path,
                        color = GridGreenDim,
                        fontSize = 10.sp,
                        fontFamily = FontFamily.Monospace,
                    )
                }
            }
            Spacer(Modifier.width(8.dp))
            OutlinedButton(onClick = { onOpenArtifact(path) }) {
                Text(label, fontSize = 10.sp)
            }
        }
    }
}

@Composable
private fun UiChart(node: JsonObject) {
    val labels = (node["labels"] as? kotlinx.serialization.json.JsonArray)
        ?.mapNotNull { it.jsonPrimitive.contentOrNull }
        ?: emptyList()
    val values = (node["values"] as? kotlinx.serialization.json.JsonArray)
        ?.mapNotNull { it.jsonPrimitive.doubleOrNull }
        ?: emptyList()
    if (values.isEmpty()) return
    val max = values.maxOrNull()?.coerceAtLeast(1.0) ?: 1.0
    val title = node.uiString("title")
    Column(verticalArrangement = Arrangement.spacedBy(5.dp)) {
        if (title.isNotBlank()) {
            Text(title, color = OnSurface, fontSize = 11.sp, fontWeight = FontWeight.SemiBold)
        }
        Row(
            modifier = Modifier.fillMaxWidth().height(96.dp),
            verticalAlignment = Alignment.Bottom,
            horizontalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            values.forEachIndexed { index, value ->
                Column(
                    modifier = Modifier.weight(1f),
                    horizontalAlignment = Alignment.CenterHorizontally,
                ) {
                    Box(
                        Modifier
                            .fillMaxWidth(0.55f)
                            .height((value / max * 72.0).toFloat().dp)
                            .background(GridGreen, RoundedCornerShape(2.dp))
                    )
                    Spacer(Modifier.height(3.dp))
                    Text(
                        labels.getOrNull(index).orEmpty(),
                        color = Muted,
                        fontSize = 8.sp,
                        maxLines = 1,
                    )
                }
            }
        }
    }
}

@Composable
private fun ArtifactCard(path: String) {
    Card(
        colors = CardDefaults.cardColors(containerColor = ArtifactSurface),
        modifier = Modifier.fillMaxWidth(),
    ) {
        Row(Modifier.padding(14.dp), verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f)) {
                Text("REA REPORT", color = GridGreen, fontSize = 10.sp, letterSpacing = 1.5.sp)
                Spacer(Modifier.height(4.dp))
                SelectionContainer {
                    Text(path, color = GridGreenDim, fontSize = 11.sp, fontFamily = FontFamily.Monospace)
                }
            }
            Spacer(Modifier.width(12.dp))
            OutlinedButton(onClick = { openPath(path) }) { Text("Open") }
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
        colors = CardDefaults.cardColors(containerColor = WarningSurface),
        modifier = Modifier.fillMaxWidth(),
    ) {
        Column(Modifier.padding(14.dp)) {
            Text("APPROVAL REQUIRED", color = Warning, fontSize = 10.sp, letterSpacing = 1.5.sp)
            Spacer(Modifier.height(6.dp))
            Text(approval.tool, color = OnSurface, fontSize = 15.sp, fontWeight = FontWeight.SemiBold)
            Text("risk: ${approval.risk}", color = Muted, fontSize = 11.sp)
            Spacer(Modifier.height(7.dp))
            SelectionContainer {
                Text(
                    approval.input,
                    color = GridGreenDim,
                    fontSize = 11.sp,
                    fontFamily = FontFamily.Monospace,
                )
            }
            Spacer(Modifier.height(11.dp))
            if (approval.resolved) {
                Text("Answered", color = GridGreenDim, fontSize = 12.sp)
            } else {
                Row {
                    Button(
                        onClick = onApprove,
                        enabled = armed,
                        colors = ButtonDefaults.buttonColors(containerColor = GridGreen, contentColor = OnAccent),
                    ) { Text("Approve") }
                    Spacer(Modifier.width(8.dp))
                    OutlinedButton(onClick = onDeny, enabled = armed) { Text("Deny") }
                }
            }
        }
    }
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
            delay(1_000)
            seconds += 1
        }
    }
    val summary = activityText(activity)
    val label = when {
        activity.total == 0 -> "Thinking" + ".".repeat(dots)
        else -> "+$summary"
    }
    Surface(
        color = ComposerSurface,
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

@Composable
private fun ErrorCard(message: String) {
    Card(
        colors = CardDefaults.cardColors(containerColor = DangerSurface),
        modifier = Modifier.fillMaxWidth(),
    ) {
        Text(message, color = Danger, modifier = Modifier.padding(13.dp), fontSize = 12.sp)
    }
}

@Composable
private fun NoteCard(message: String) {
    Card(
        colors = CardDefaults.cardColors(containerColor = ArtifactSurface),
        modifier = Modifier.fillMaxWidth(),
    ) {
        Box(Modifier.padding(start = 13.dp, top = 10.dp, end = 10.dp, bottom = 13.dp)) {
            SelectionContainer(Modifier.padding(end = 26.dp)) {
                Text(
                    message,
                    color = GridGreenDim,
                    fontSize = 12.sp,
                    fontFamily = FontFamily.Monospace,
                )
            }
            CopyButton(
                text = message,
                modifier = Modifier.align(Alignment.TopEnd),
            )
        }
    }
}

private data class PaletteEntry(
    val label: String,
    val description: String,
    val applyText: String,
    val executeText: String? = null,
)

@Composable
private fun Composer(
    input: TextFieldValue,
    busy: Boolean,
    runActive: Boolean,
    enabled: Boolean,
    focusRequester: FocusRequester,
    hostCommands: List<SlashCommand>,
    attachmentName: String?,
    ghostSuggestion: String = "",
    onAcceptGhostSuggestion: () -> Unit = {},
    onInput: (TextFieldValue) -> Unit,
    onCommand: (String) -> Boolean,
    onSend: () -> Unit,
    onStop: () -> Unit,
    onAttach: () -> Unit,
    onClearAttachment: () -> Unit,
) {
    val text = input.text
    val allCommands = mergeSlashCommands(SLASH_COMMANDS, hostCommands)
    val paletteData = buildSlashSuggestions(text, allCommands)
    var dismissed by remember { mutableStateOf(false) }
    var selected by remember { mutableStateOf(0) }
    var focused by remember { mutableStateOf(false) }
    val suggestionState = rememberLazyListState()
    val suggestions: List<PaletteEntry> = paletteData?.entries ?: emptyList()
    val paletteHeader = paletteData?.header ?: ""
    val showSuggestions = !dismissed && suggestions.isNotEmpty()

    LaunchedEffect(text) {
        selected = 0
        dismissed = false
        if (suggestions.isNotEmpty()) suggestionState.scrollToItem(0)
    }

    LaunchedEffect(selected, suggestions.size) {
        if (suggestions.isNotEmpty()) {
            suggestionState.animateScrollToItem(selected.coerceIn(0, suggestions.lastIndex))
        }
    }

    fun apply(entry: PaletteEntry) {
        onInput(TextFieldValue(entry.applyText, TextRange(entry.applyText.length)))
        selected = 0
        dismissed = false
    }

    Column(Modifier.fillMaxWidth()) {
        if (paletteData == null && ghostSuggestion.isNotBlank()) {
            Surface(
                color = Panel,
                shape = RoundedCornerShape(10.dp),
                border = BorderStroke(1.dp, GridGreen.copy(alpha = 0.24f)),
                modifier = Modifier.fillMaxWidth().padding(bottom = 8.dp),
            ) {
                Row(
                    Modifier.padding(horizontal = 10.dp, vertical = 7.dp),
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
                        modifier = Modifier
                            .weight(1f)
                            .clickable { onAcceptGhostSuggestion() },
                    )
                    Spacer(Modifier.width(6.dp))
                    Text("Tab", color = Muted, fontSize = 9.sp, fontFamily = FontFamily.Monospace)
                }
            }
        }
        if (showSuggestions) {
            Surface(
                color = Panel,
                shape = RoundedCornerShape(20.dp),
                border = BorderStroke(1.dp, PanelRaised),
                shadowElevation = 12.dp,
                modifier = Modifier.fillMaxWidth().padding(bottom = 8.dp),
            ) {
                Column(Modifier.padding(8.dp)) {
                    Row(
                        Modifier.fillMaxWidth().padding(horizontal = 8.dp, vertical = 4.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Text(
                            paletteHeader,
                            color = Muted,
                            fontSize = 11.sp,
                            fontWeight = FontWeight.SemiBold,
                        )
                        Spacer(Modifier.weight(1f))
                        Text(
                            "Arrows select \u00b7 Tab complete \u00b7 Esc close",
                            color = Muted,
                            fontSize = 9.sp,
                        )
                    }
                    LazyColumn(
                        state = suggestionState,
                        modifier = Modifier.fillMaxWidth().heightIn(max = 280.dp),
                    ) {
                        itemsIndexed(suggestions) { index, entry ->
                            Row(
                                Modifier
                                    .fillMaxWidth()
                                    .padding(vertical = 1.dp)
                                    .background(
                                        if (index == selected) SelectedSurface else Color.Transparent,
                                        RoundedCornerShape(10.dp),
                                    )
                                    .clickable { apply(entry) }
                                    .padding(horizontal = 10.dp, vertical = 8.dp),
                                verticalAlignment = Alignment.CenterVertically,
                            ) {
                                Text(
                                    entry.label,
                                    color = GridGreen,
                                    fontSize = 12.sp,
                                    fontWeight = FontWeight.Medium,
                                    fontFamily = FontFamily.Monospace,
                                    modifier = Modifier.width(140.dp),
                                )
                                Text(entry.description, color = Muted, fontSize = 11.sp)
                            }
                        }
                    }
                }
            }
        }

        val composerShape = RoundedCornerShape(24.dp)
        Surface(
            color = ComposerSurface,
            shape = composerShape,
            border = BorderStroke(
                1.dp,
                if (focused) GridGreen.copy(alpha = 0.60f)
                else OnSurface.copy(alpha = 0.12f),
            ),
            shadowElevation = 2.dp,
            modifier = Modifier.fillMaxWidth(),
        ) {
            Column(
                Modifier.padding(start = 8.dp, end = 8.dp, top = 7.dp, bottom = 6.dp)
            ) {
                if (!attachmentName.isNullOrBlank()) {
                    Surface(
                        color = GridGreen.copy(alpha = 0.10f),
                        shape = RoundedCornerShape(50),
                        border = BorderStroke(1.dp, GridGreen.copy(alpha = 0.28f)),
                        modifier = Modifier.padding(start = 4.dp, bottom = 8.dp),
                    ) {
                        Row(
                            Modifier.padding(start = 10.dp, end = 4.dp, top = 3.dp, bottom = 3.dp),
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Text(
                                "ATTACHED",
                                color = GridGreen,
                                fontSize = 9.sp,
                                fontWeight = FontWeight.Bold,
                                letterSpacing = 1.2.sp,
                            )
                            Spacer(Modifier.width(7.dp))
                            Text(
                                attachmentName,
                                color = OnSurface,
                                fontSize = 11.sp,
                                maxLines = 1,
                                overflow = TextOverflow.Ellipsis,
                                modifier = Modifier.widthIn(max = 260.dp),
                            )
                            Spacer(Modifier.width(4.dp))
                            Box(
                                Modifier
                                    .size(20.dp)
                                    .clip(CircleShape)
                                    .clickable { onClearAttachment() },
                                contentAlignment = Alignment.Center,
                            ) {
                                Text("\u00d7", color = Muted, fontSize = 14.sp)
                            }
                        }
                    }
                }
                Row(
                    Modifier.fillMaxWidth(),
                    verticalAlignment = Alignment.Bottom,
                ) {
                    ComposerToolButton(
                        onClick = onAttach,
                        enabled = enabled && !busy,
                        active = !attachmentName.isNullOrBlank(),
                    )
                    Spacer(Modifier.width(6.dp))
                    Box(Modifier.weight(1f)) {
                        if (text.isEmpty()) {
                            Text(
                                "Message GRID...",
                                color = Muted.copy(alpha = 0.78f),
                                fontSize = 14.sp,
                                modifier = Modifier.padding(horizontal = 4.dp, vertical = 10.dp),
                            )
                        }
                        BasicTextField(
                            value = input,
                            onValueChange = onInput,
                            enabled = enabled,
                            textStyle = TextStyle(
                                color = OnSurface,
                                fontSize = 14.sp,
                                lineHeight = 21.sp,
                            ),
                            cursorBrush = SolidColor(GridGreen),
                            maxLines = 5,
                            modifier = Modifier
                                .fillMaxWidth()
                                .heightIn(min = 42.dp, max = 140.dp)
                                .focusRequester(focusRequester)
                                .onFocusChanged { focused = it.isFocused }
                                .onPreviewKeyEvent { event ->
                                    if (!enabled || event.type != KeyEventType.KeyDown) {
                                        false
                                    } else if (showSuggestions) {
                                        when (event.key) {
                                            Key.DirectionDown, Key.NumPadDirectionDown -> {
                                                selected = (selected + 1) % suggestions.size
                                                true
                                            }
                                            Key.DirectionUp, Key.NumPadDirectionUp -> {
                                                selected = (selected - 1 + suggestions.size) % suggestions.size
                                                true
                                            }
                                            Key.Tab -> {
                                                apply(suggestions[selected])
                                                true
                                            }
                                            Key.Escape -> {
                                                dismissed = true
                                                true
                                            }
                                            Key.Enter -> {
                                                if (event.isShiftPressed) {
                                                    false
                                                } else {
                                                    val entry = suggestions[selected]
                                                    val current = text.trim()
                                                    if (
                                                        entry.executeText != null &&
                                                        current.equals(entry.executeText, ignoreCase = true)
                                                    ) {
                                                        onCommand(current)
                                                        onInput(TextFieldValue(""))
                                                    } else {
                                                        apply(entry)
                                                    }
                                                    true
                                                }
                                            }
                                            else -> false
                                        }
                                    } else if (
                                        event.key == Key.Tab &&
                                        ghostSuggestion.isNotBlank() &&
                                        !text.startsWith("/")
                                    ) {
                                        onAcceptGhostSuggestion()
                                        true
                                    } else if (event.key == Key.Enter && !event.isShiftPressed) {
                                        val current = text.trim()
                                        if (current.startsWith("/")) {
                                            onCommand(current)
                                            onInput(TextFieldValue(""))
                                        } else {
                                            onSend()
                                        }
                                        true
                                    } else {
                                        false
                                    }
                                },
                            decorationBox = { innerTextField ->
                                Box(
                                    Modifier.padding(horizontal = 4.dp, vertical = 10.dp)
                                ) {
                                    innerTextField()
                                }
                            },
                        )
                    }
                    Spacer(Modifier.width(6.dp))
                    ComposerSendButton(
                        runActive = runActive,
                        busy = busy,
                        canSend = enabled && text.isNotBlank() && !busy,
                        onClick = {
                            if (runActive) {
                                onStop()
                            } else {
                                val current = text.trim()
                                if (current.startsWith("/")) {
                                    onCommand(current)
                                    onInput(TextFieldValue(""))
                                } else {
                                    onSend()
                                }
                            }
                        },
                    )
                }
                Spacer(Modifier.height(2.dp))
                Row(
                    Modifier.fillMaxWidth().padding(horizontal = 6.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Text(
                        if (runActive) {
                            "Enter to steer  ·  Stop cancels the run"
                        } else {
                            "Enter to send  ·  Shift+Enter new line  ·  / commands"
                        },
                        color = Muted.copy(alpha = 0.72f),
                        fontSize = 10.sp,
                    )
                    Spacer(Modifier.weight(1f))
                    if (busy && !runActive) {
                        Text("Working\u2026", color = Muted, fontSize = 10.sp)
                    }
                }
            }
        }
    }
}

@Composable
private fun ComposerToolButton(
    onClick: () -> Unit,
    enabled: Boolean,
    active: Boolean,
) {
    val shape = CircleShape
    Surface(
        color = if (active) GridGreen.copy(alpha = 0.18f) else Color.Transparent,
        shape = shape,
        border = null,
        modifier = Modifier
            .size(38.dp)
            .clip(shape)
            .clickable(enabled = enabled, onClick = onClick),
    ) {
        Box(contentAlignment = Alignment.Center) {
            Canvas(Modifier.size(18.dp)) {
                val stroke = 1.8.dp.toPx()
                val tint = when {
                    !enabled -> Muted.copy(alpha = 0.4f)
                    active -> GridGreen
                    else -> Muted
                }
                val cx = size.width / 2f
                val cy = size.height / 2f
                drawLine(
                    tint,
                    Offset(cx, size.height * 0.18f),
                    Offset(cx, size.height * 0.82f),
                    strokeWidth = stroke,
                    cap = StrokeCap.Round,
                )
                drawLine(
                    tint,
                    Offset(size.width * 0.18f, cy),
                    Offset(size.width * 0.82f, cy),
                    strokeWidth = stroke,
                    cap = StrokeCap.Round,
                )
            }
        }
    }
}

@Composable
private fun ComposerSendButton(
    runActive: Boolean,
    busy: Boolean,
    canSend: Boolean,
    onClick: () -> Unit,
) {
    val shape = CircleShape
    val enabled = runActive || canSend
    val background = when {
        runActive -> Danger.copy(alpha = 0.16f)
        canSend -> GridGreen
        else -> OnSurface.copy(alpha = 0.08f)
    }
    val foreground = when {
        runActive -> Danger
        canSend -> OnAccent
        else -> Muted.copy(alpha = 0.55f)
    }
    Surface(
        color = background,
        shape = shape,
        border = null,
        modifier = Modifier
            .size(38.dp)
            .clip(shape)
            .clickable(enabled = enabled, onClick = onClick),
    ) {
        Box(contentAlignment = Alignment.Center) {
            when {
                runActive -> Canvas(Modifier.size(16.dp)) {
                    drawRoundRect(
                        color = foreground,
                        cornerRadius = CornerRadius(2.dp.toPx(), 2.dp.toPx()),
                        topLeft = Offset(size.width * 0.2f, size.height * 0.2f),
                        size = Size(size.width * 0.6f, size.height * 0.6f),
                    )
                }
                busy -> CircularProgressIndicator(
                    modifier = Modifier.size(17.dp),
                    color = GridGreen,
                    strokeWidth = 2.dp,
                )
                else -> Canvas(Modifier.size(18.dp)) {
                    val stroke = 2.dp.toPx()
                    val cx = size.width / 2f
                    drawLine(
                        foreground,
                        Offset(cx, size.height * 0.82f),
                        Offset(cx, size.height * 0.20f),
                        strokeWidth = stroke,
                        cap = StrokeCap.Round,
                    )
                    drawLine(
                        foreground,
                        Offset(cx, size.height * 0.20f),
                        Offset(size.width * 0.24f, size.height * 0.48f),
                        strokeWidth = stroke,
                        cap = StrokeCap.Round,
                    )
                    drawLine(
                        foreground,
                        Offset(cx, size.height * 0.20f),
                        Offset(size.width * 0.76f, size.height * 0.48f),
                        strokeWidth = stroke,
                        cap = StrokeCap.Round,
                    )
                }
            }
        }
    }
}

private data class ProviderOption(
    val id: String,
    val name: String,
    val description: String,
    val defaultUrl: String,
    val needsKey: Boolean,
    val available: Boolean = true,
    val keySet: Boolean = false,
    val keyOptional: Boolean = false,
)

private val DEFAULT_PROVIDERS = listOf(
    ProviderOption(
        "ollama",
        "Ollama",
        "Local models on this machine",
        "http://localhost:11434",
        needsKey = false,
    ),
    ProviderOption(
        "lm_studio",
        "LM Studio",
        "Local OpenAI-compatible server",
        "http://localhost:1234/v1",
        needsKey = false,
    ),
    ProviderOption(
        "magnitude",
        "Magnitude",
        "Optional local server (run `magnitude serve`)",
        "http://127.0.0.1:10100/inference/v1",
        needsKey = false,
        keyOptional = true,
    ),
    ProviderOption(
        "openrouter",
        "OpenRouter",
        "Cloud models via openrouter.ai",
        "https://openrouter.ai/api/v1",
        needsKey = true,
    ),
    ProviderOption(
        "openai",
        "OpenAI",
        "OpenAI or OpenAI-compatible API",
        "https://api.openai.com/v1",
        needsKey = true,
    ),
    ProviderOption(
        "gemini",
        "Gemini",
        "Google Gemini via OpenAI-compatible API",
        "https://generativelanguage.googleapis.com/v1beta/openai",
        needsKey = true,
    ),
    ProviderOption(
        "groq",
        "Groq",
        "Fast cloud inference via Groq",
        "https://api.groq.com/openai/v1",
        needsKey = true,
    ),
    ProviderOption(
        "deepseek",
        "DeepSeek",
        "DeepSeek cloud models",
        "https://api.deepseek.com/v1",
        needsKey = true,
    ),
    ProviderOption(
        "xai",
        "xAI",
        "Grok models via xAI",
        "https://api.x.ai/v1",
        needsKey = true,
    ),
    ProviderOption(
        "mistral",
        "Mistral",
        "Mistral cloud models",
        "https://api.mistral.ai/v1",
        needsKey = true,
    ),
)

private data class ProviderInfo(
    val provider: String,
    val model: String,
    val baseUrl: String,
    val providers: List<ProviderOption>,
)

private data class ThreadSummary(
    val id: String,
    val title: String,
    val updatedAt: String,
    val messageCount: Int,
)

private data class StoredMessage(
    val id: String,
    val role: String,
    val content: String,
    val name: String = "",
    val args: String = "",
    val ui: String = "",
    val surfaceId: String = "",
)

private data class ClearHistoryResult(
    val cleared: Int,
    val message: String,
)

private fun providerLabel(id: String): String =
    DEFAULT_PROVIDERS.firstOrNull { it.id == id }?.name ?: id.ifBlank { "unknown" }

private fun providerDefaultUrl(id: String): String =
    DEFAULT_PROVIDERS.firstOrNull { it.id == id }?.defaultUrl ?: ""

private fun providerNeedsKey(id: String): Boolean =
    DEFAULT_PROVIDERS.firstOrNull { it.id == id }?.needsKey ?: false

private data class ModelInfo(val model: String, val models: List<String>)

private data class ToolInfo(
    val name: String,
    val description: String,
    val inputDesc: String = "",
    val subcommands: List<SlashSubcommand> = emptyList(),
)

private data class SecurityInfo(
    val networkMode: String,
    val sandboxMode: String,
    val effectiveSandbox: String,
    val trustedLocal: Boolean,
)

private fun fetchSecurity(baseUrl: String, token: String): SecurityInfo? {
    return try {
        val connection = URI.create("$baseUrl/api/v1/security")
            .toURL().openConnection() as HttpURLConnection
        connection.requestMethod = "GET"
        connection.setRequestProperty("Authorization", "Bearer $token")
        connection.connectTimeout = 3000
        connection.readTimeout = 5000
        try {
            if (connection.responseCode != 200) {
                null
            } else {
                val root = Json.parseToJsonElement(
                    connection.inputStream.bufferedReader().readText()
                ).jsonObject
                val network = root["network"]?.jsonObject
                val sandbox = root["sandbox"]?.jsonObject
                SecurityInfo(
                    networkMode = network?.get("mode")?.jsonPrimitive?.contentOrNull
                        ?: "unknown",
                    sandboxMode = sandbox?.get("mode")?.jsonPrimitive?.contentOrNull
                        ?: "unknown",
                    effectiveSandbox = root["effective_sandbox"]?.jsonPrimitive?.contentOrNull
                        ?: sandbox?.get("mode")?.jsonPrimitive?.contentOrNull
                        ?: "unknown",
                    trustedLocal = root["trusted_local"]?.jsonPrimitive?.booleanOrNull ?: false,
                )
            }
        } finally {
            connection.disconnect()
        }
    } catch (_: Exception) {
        null
    }
}

private fun postSecurityPreset(baseUrl: String, token: String, preset: String): SecurityInfo? {
    return try {
        val connection = URI.create("$baseUrl/api/v1/security/preset")
            .toURL().openConnection() as HttpURLConnection
        connection.requestMethod = "POST"
        connection.doOutput = true
        connection.setRequestProperty("Authorization", "Bearer $token")
        connection.setRequestProperty("Content-Type", "application/json")
        connection.connectTimeout = 5000
        connection.readTimeout = 15000
        try {
            val body = buildJsonObject { put("preset", preset) }.toString()
            connection.outputStream.use { it.write(body.toByteArray()) }
            if (connection.responseCode !in 200..299) {
                null
            } else {
                val root = Json.parseToJsonElement(
                    connection.inputStream.bufferedReader().readText()
                ).jsonObject
                val network = root["network"]?.jsonObject
                val sandbox = root["sandbox"]?.jsonObject
                SecurityInfo(
                    networkMode = network?.get("mode")?.jsonPrimitive?.contentOrNull
                        ?: "unknown",
                    sandboxMode = sandbox?.get("mode")?.jsonPrimitive?.contentOrNull
                        ?: "unknown",
                    effectiveSandbox = root["effective_sandbox"]?.jsonPrimitive?.contentOrNull
                        ?: sandbox?.get("mode")?.jsonPrimitive?.contentOrNull
                        ?: "unknown",
                    trustedLocal = root["trusted_local"]?.jsonPrimitive?.booleanOrNull ?: false,
                )
            }
        } finally {
            connection.disconnect()
        }
    } catch (_: Exception) {
        null
    }
}

private data class ToolRunResult(
    val tool: String,
    val ok: Boolean,
    val approvalRequired: Boolean,
    val risk: String,
    val result: String,
    val error: String,
)

private fun postToolRun(
    baseUrl: String,
    token: String,
    name: String,
    input: String,
    approve: Boolean,
): ToolRunResult {
    val connection = URI.create("$baseUrl/api/v1/tools/run")
        .toURL().openConnection() as HttpURLConnection
    connection.requestMethod = "POST"
    connection.doOutput = true
    connection.setRequestProperty("Authorization", "Bearer $token")
    connection.setRequestProperty("Content-Type", "application/json")
    connection.connectTimeout = 5000
    connection.readTimeout = 180_000
    return try {
        val body = buildJsonObject {
            put("name", name)
            put("input", input)
            put("approve", approve)
        }.toString()
        connection.outputStream.use { it.write(body.toByteArray()) }
        val code = connection.responseCode
        val stream = if (code in 200..299) connection.inputStream else connection.errorStream
        val text = stream?.bufferedReader()?.use { it.readText() }.orEmpty()
        val root = runCatching { Json.parseToJsonElement(text).jsonObject }.getOrNull()
        if (code in 200..299) {
            ToolRunResult(
                tool = name,
                ok = root?.get("ok")?.jsonPrimitive?.booleanOrNull ?: true,
                approvalRequired = false,
                risk = root?.get("risk")?.jsonPrimitive?.contentOrNull.orEmpty(),
                result = root?.get("result")?.jsonPrimitive?.contentOrNull.orEmpty(),
                error = "",
            )
        } else {
            ToolRunResult(
                tool = name,
                ok = false,
                approvalRequired = root?.get("approval_required")?.jsonPrimitive?.booleanOrNull == true,
                risk = root?.get("risk")?.jsonPrimitive?.contentOrNull.orEmpty(),
                result = "",
                error = root?.get("error")?.jsonPrimitive?.contentOrNull
                    ?: "Tool run failed (HTTP $code).",
            )
        }
    } catch (error: Exception) {
        ToolRunResult(
            tool = name,
            ok = false,
            approvalRequired = false,
            risk = "",
            result = "",
            error = error.message ?: "Tool run failed.",
        )
    } finally {
        connection.disconnect()
    }
}

private fun fetchTools(baseUrl: String, token: String): List<ToolInfo>? {
    return try {
        val connection = URI.create("$baseUrl/api/v1/tools").toURL().openConnection() as HttpURLConnection
        connection.requestMethod = "GET"
        connection.setRequestProperty("Authorization", "Bearer $token")
        connection.connectTimeout = 3000
        connection.readTimeout = 5000
        try {
            if (connection.responseCode != 200) {
                null
            } else {
                val root = Json
                    .parseToJsonElement(connection.inputStream.bufferedReader().readText())
                    .jsonObject
                root["tools"]?.jsonArray
                    ?.mapNotNull { element ->
                        val item = element.jsonObject
                        val name = item["name"]?.jsonPrimitive?.contentOrNull ?: return@mapNotNull null
                        val description = item["description"]?.jsonPrimitive?.contentOrNull ?: ""
                        val inputDesc = item["input_desc"]?.jsonPrimitive?.contentOrNull ?: ""
                        val subcommands = item["subcommands"]?.jsonArray?.mapNotNull { subElement ->
                            val sub = subElement.jsonObject
                            val subName = sub["name"]?.jsonPrimitive?.contentOrNull
                                ?: return@mapNotNull null
                            SlashSubcommand(
                                name = subName,
                                description = sub["description"]?.jsonPrimitive?.contentOrNull ?: "",
                                template = sub["template"]?.jsonPrimitive?.contentOrNull,
                            )
                        } ?: emptyList()
                        ToolInfo(name, description, inputDesc, subcommands)
                    }
            }
        } finally {
            connection.disconnect()
        }
    } catch (_: Exception) {
        null
    }
}

private fun parseSlashSubcommands(array: kotlinx.serialization.json.JsonArray?): List<SlashSubcommand> {
    if (array == null) return emptyList()
    return array.mapNotNull { element ->
        val sub = element.jsonObject
        val name = sub["name"]?.jsonPrimitive?.contentOrNull?.takeIf { it.isNotBlank() }
            ?: return@mapNotNull null
        SlashSubcommand(
            name = name,
            description = sub["description"]?.jsonPrimitive?.contentOrNull ?: "",
            template = sub["template"]?.takeIf { it !is kotlinx.serialization.json.JsonNull }
                ?.jsonPrimitive?.contentOrNull,
            subcommands = parseSlashSubcommands(sub["subcommands"]?.jsonArray),
        )
    }
}

private fun fetchCommands(baseUrl: String, token: String): List<SlashCommand>? {
    return try {
        val connection = URI.create("$baseUrl/api/v1/commands").toURL().openConnection() as HttpURLConnection
        connection.requestMethod = "GET"
        connection.setRequestProperty("Authorization", "Bearer $token")
        connection.connectTimeout = 3000
        connection.readTimeout = 5000
        try {
            if (connection.responseCode != 200) {
                null
            } else {
                val root = Json
                    .parseToJsonElement(connection.inputStream.bufferedReader().readText())
                    .jsonObject
                root["commands"]?.jsonArray?.mapNotNull { element ->
                    val item = element.jsonObject
                    val name = item["name"]?.jsonPrimitive?.contentOrNull
                        ?.takeIf { it.isNotBlank() } ?: return@mapNotNull null
                    SlashCommand(
                        name = name,
                        description = item["description"]?.jsonPrimitive?.contentOrNull ?: "",
                        template = item["template"]?.takeIf {
                            it !is kotlinx.serialization.json.JsonNull
                        }?.jsonPrimitive?.contentOrNull,
                        subcommands = parseSlashSubcommands(item["subcommands"]?.jsonArray),
                        source = item["source"]?.jsonPrimitive?.contentOrNull ?: "host",
                    )
                }
            }
        } finally {
            connection.disconnect()
        }
    } catch (_: Exception) {
        null
    }
}

private fun clearThreadHistory(
    baseUrl: String,
    token: String,
): ClearHistoryResult {
    val connection = URI.create("$baseUrl/api/v1/threads/clear")
        .toURL().openConnection() as HttpURLConnection
    connection.requestMethod = "POST"
    connection.doOutput = true
    connection.setRequestProperty("Authorization", "Bearer $token")
    connection.setRequestProperty("Content-Type", "application/json")
    connection.connectTimeout = 5000
    connection.readTimeout = 15000
    return try {
        connection.outputStream.use { it.write(ByteArray(0)) }
        val code = connection.responseCode
        val stream = if (code in 200..299) connection.inputStream else connection.errorStream
        val text = stream?.bufferedReader()?.use { it.readText() }.orEmpty()
        val root = Json.parseToJsonElement(text.ifBlank { "{}" }).jsonObject
        if (code !in 200..299) {
            throw IllegalStateException(
                root["error"]?.jsonPrimitive?.contentOrNull
                    ?: "Could not clear history (HTTP $code)"
            )
        }
        ClearHistoryResult(
            cleared = root["cleared"]?.jsonPrimitive?.intOrNull ?: 0,
            message = root["message"]?.jsonPrimitive?.contentOrNull
                ?: "Thread history cleared. Memory and persona were not changed.",
        )
    } finally {
        connection.disconnect()
    }
}

private fun deleteThreadHistory(
    baseUrl: String,
    token: String,
    threadId: String,
): String {
    val encoded = java.net.URLEncoder.encode(threadId, "UTF-8")
    val connection = URI.create("$baseUrl/api/v1/threads/$encoded")
        .toURL().openConnection() as HttpURLConnection
    connection.requestMethod = "DELETE"
    connection.setRequestProperty("Authorization", "Bearer $token")
    connection.connectTimeout = 5000
    connection.readTimeout = 15000
    return try {
        val code = connection.responseCode
        val stream = if (code in 200..299) connection.inputStream else connection.errorStream
        val text = stream?.bufferedReader()?.use { it.readText() }.orEmpty()
        val root = Json.parseToJsonElement(text.ifBlank { "{}" }).jsonObject
        if (code !in 200..299) {
            throw IllegalStateException(
                root["error"]?.jsonPrimitive?.contentOrNull
                    ?: "Could not delete chat (HTTP $code)"
            )
        }
        root["message"]?.jsonPrimitive?.contentOrNull
            ?: "Deleted chat. Memory, profile and persona were not changed."
    } finally {
        connection.disconnect()
    }
}

private fun fetchThreads(baseUrl: String, token: String): List<ThreadSummary>? {
    return try {
        val connection = URI.create("$baseUrl/api/v1/threads").toURL().openConnection() as HttpURLConnection
        connection.requestMethod = "GET"
        connection.setRequestProperty("Authorization", "Bearer $token")
        connection.connectTimeout = 3000
        connection.readTimeout = 10000
        try {
            if (connection.responseCode != 200) {
                null
            } else {
                val root = Json
                    .parseToJsonElement(connection.inputStream.bufferedReader().readText())
                    .jsonObject
                root["threads"]?.jsonArray?.mapNotNull { element ->
                    val item = element.jsonObject
                    val id = item["id"]?.jsonPrimitive?.contentOrNull
                        ?: return@mapNotNull null
                    ThreadSummary(
                        id = id,
                        title = item["title"]?.jsonPrimitive?.contentOrNull ?: "",
                        updatedAt = item["updated_at"]?.jsonPrimitive?.contentOrNull ?: "",
                        messageCount = item["message_count"]?.jsonPrimitive?.intOrNull ?: 0,
                    )
                }
            }
        } finally {
            connection.disconnect()
        }
    } catch (_: Exception) {
        null
    }
}

private fun fetchThreadMessages(
    baseUrl: String,
    token: String,
    threadId: String,
): List<StoredMessage>? {
    return try {
        val connection = URI.create("$baseUrl/api/v1/threads/$threadId")
            .toURL().openConnection() as HttpURLConnection
        connection.requestMethod = "GET"
        connection.setRequestProperty("Authorization", "Bearer $token")
        connection.connectTimeout = 3000
        connection.readTimeout = 15000
        try {
            if (connection.responseCode != 200) {
                null
            } else {
                val root = Json
                    .parseToJsonElement(connection.inputStream.bufferedReader().readText())
                    .jsonObject
                val thread = root["thread"]?.jsonObject ?: return null
                thread["messages"]?.jsonArray?.mapNotNull { element ->
                    val item = element.jsonObject
                    val role = item["role"]?.jsonPrimitive?.contentOrNull
                        ?: return@mapNotNull null
                    val content = item["content"]?.jsonPrimitive?.contentOrNull ?: ""
                    StoredMessage(
                        id = item["id"]?.jsonPrimitive?.contentOrNull
                            ?: GridAgentClient.newId("msg"),
                        role = role,
                        content = content,
                        name = item["name"]?.jsonPrimitive?.contentOrNull ?: "",
                        args = item["args"]?.jsonPrimitive?.contentOrNull ?: "",
                        ui = item["ui"]?.toString()?.takeUnless { it == "null" } ?: "",
                        surfaceId = item["surfaceId"]?.jsonPrimitive?.contentOrNull ?: "",
                    )
                }
            }
        } finally {
            connection.disconnect()
        }
    } catch (_: Exception) {
        null
    }
}

private fun fetchProviderInfo(baseUrl: String, token: String): ProviderInfo? {
    return try {
        val connection = URI.create("$baseUrl/api/v1/provider").toURL().openConnection() as HttpURLConnection
        connection.requestMethod = "GET"
        connection.setRequestProperty("Authorization", "Bearer $token")
        connection.connectTimeout = 3000
        connection.readTimeout = 10000
        try {
            if (connection.responseCode != 200) {
                null
            } else {
                val root = Json
                    .parseToJsonElement(connection.inputStream.bufferedReader().readText())
                    .jsonObject
                val providers = root["providers"]?.jsonArray?.mapNotNull { element ->
                    val item = element.jsonObject
                    val id = item["id"]?.jsonPrimitive?.contentOrNull
                        ?: return@mapNotNull null
                    ProviderOption(
                        id = id,
                        name = item["name"]?.jsonPrimitive?.contentOrNull ?: id,
                        description = item["description"]?.jsonPrimitive?.contentOrNull ?: "",
                        defaultUrl = item["default_url"]?.jsonPrimitive?.contentOrNull
                            ?: providerDefaultUrl(id),
                        needsKey = item["needs_key"]?.jsonPrimitive?.booleanOrNull ?: false,
                        available = item["available"]?.jsonPrimitive?.booleanOrNull ?: true,
                        keySet = item["key_set"]?.jsonPrimitive?.booleanOrNull ?: false,
                        keyOptional = item["key_optional"]?.jsonPrimitive?.booleanOrNull ?: false,
                    )
                } ?: DEFAULT_PROVIDERS
                ProviderInfo(
                    provider = root["provider"]?.jsonPrimitive?.contentOrNull ?: "",
                    model = root["model"]?.jsonPrimitive?.contentOrNull ?: "",
                    baseUrl = root["base_url"]?.jsonPrimitive?.contentOrNull ?: "",
                    providers = providers,
                )
            }
        } finally {
            connection.disconnect()
        }
    } catch (_: Exception) {
        null
    }
}

private data class PairingInfo(
    val url: String,
    val code: String,
    val expiresIn: Int,
)

private fun fetchPairingInfo(
    baseUrl: String,
    token: String,
    rotate: Boolean,
): PairingInfo {
    val path = if (rotate) "/api/v1/pair/rotate" else "/api/v1/pair/code"
    val connection = URI.create("$baseUrl$path").toURL().openConnection() as HttpURLConnection
    connection.requestMethod = if (rotate) "POST" else "GET"
    connection.setRequestProperty("Authorization", "Bearer $token")
    connection.connectTimeout = 5000
    connection.readTimeout = 10000
    try {
        if (rotate) {
            connection.doOutput = true
            connection.setRequestProperty("Content-Type", "application/json")
            connection.outputStream.use { it.write("{}".toByteArray(Charsets.UTF_8)) }
        }
        val code = connection.responseCode
        val stream = if (code in 200..299) connection.inputStream else connection.errorStream
        val text = stream?.bufferedReader()?.use { it.readText() }.orEmpty()
        val root = Json.parseToJsonElement(text.ifBlank { "{}" }).jsonObject
        if (code !in 200..299) {
            throw IllegalStateException(
                root["error"]?.jsonPrimitive?.contentOrNull
                    ?: "Could not load a pairing code (HTTP $code)"
            )
        }
        return PairingInfo(
            url = root["url"]?.jsonPrimitive?.contentOrNull ?: "",
            code = root["code"]?.jsonPrimitive?.contentOrNull ?: "",
            expiresIn = root["expires_in"]?.jsonPrimitive?.intOrNull ?: 0,
        )
    } finally {
        connection.disconnect()
    }
}

private data class DnaRoom(
    val id: String,
    val title: String,
    val status: String,
    val generation: Int,
    val messageCount: Int,
    val updatedAt: String,
    val archived: Boolean = false,
    val turns: Int = 0,
    val tokens: Int = 0,
    val turnBudget: Int = 0,
    val tokenBudget: Int = 0,
)

private data class DnaGeneration(
    val generation: Int,
    val name: String,
    val kind: String,
    val createdAt: String,
    val approver: String,
    val proposalId: String,
    val verificationOk: Boolean,
    val testsOk: Boolean,
    val rolledBack: Boolean,
)

private data class DnaDiffFile(
    val path: String,
    val isNew: Boolean,
    val diff: String,
)

private data class LifeStatus(
    val running: Boolean,
    val paused: Boolean,
    val status: String,
    val startedAt: String,
    val goal: String,
    val events: List<String>,
    val statusText: String,
    val goalsText: String,
    val diaryText: String,
    val error: String,
)

private data class DnaMessage(
    val id: Int,
    val sender: String,
    val kind: String,
    val content: String,
    val timestamp: String,
    val proposalId: String = "",
    val proposalName: String = "",
    val proposalKind: String = "",
    val proposalFiles: Int = 0,
    val proposalTests: String = "none",
    val proposalFileList: List<String> = emptyList(),
    val proposalPreview: String = "",
    val proposalTestsOutput: String = "",
    val proposalRepaired: Boolean = false,
    val gapTask: String = "",
    val gapExpected: String = "",
    val gapActual: String = "",
    val gapTool: String = "",
    val gapAttempts: Int = 0,
    val gapSuggested: String = "",
    val gapComplete: Boolean = false,
    val gapCorrelation: String = "",
    val gapAuto: Boolean = false,
)

private data class DnaRoomPayload(
    val room: DnaRoom,
    val messages: List<DnaMessage>,
)

private fun dnaHttpJson(
    url: String,
    token: String,
    method: String = "GET",
    body: String? = null,
): JsonObject? {
    return try {
        val connection = URI.create(url).toURL().openConnection() as HttpURLConnection
        connection.requestMethod = method
        connection.setRequestProperty("Authorization", "Bearer $token")
        connection.connectTimeout = 3000
        connection.readTimeout = 10000
        if (body != null) {
            connection.doOutput = true
            connection.setRequestProperty("Content-Type", "application/json")
            connection.outputStream.use { it.write(body.toByteArray(Charsets.UTF_8)) }
        }
        try {
            if (connection.responseCode !in 200..299) {
                null
            } else {
                Json.parseToJsonElement(
                    connection.inputStream.bufferedReader().readText()
                ).jsonObject
            }
        } finally {
            connection.disconnect()
        }
    } catch (_: Exception) {
        null
    }
}

private fun dnaRoomFrom(element: JsonElement?): DnaRoom? {
    val item = element?.jsonObject ?: return null
    val id = item["id"]?.jsonPrimitive?.contentOrNull ?: return null
    return DnaRoom(
        id = id,
        title = item["title"]?.jsonPrimitive?.contentOrNull ?: "DNA room",
        status = item["status"]?.jsonPrimitive?.contentOrNull ?: "idle",
        generation = item["generation"]?.jsonPrimitive?.intOrNull ?: 0,
        messageCount = item["message_count"]?.jsonPrimitive?.intOrNull ?: 0,
        updatedAt = item["updated_at"]?.jsonPrimitive?.contentOrNull ?: "",
        archived = item["archived"]?.jsonPrimitive?.booleanOrNull ?: false,
        turns = item["turns"]?.jsonPrimitive?.intOrNull ?: 0,
        tokens = item["tokens"]?.jsonPrimitive?.intOrNull ?: 0,
        turnBudget = item["turn_budget"]?.jsonPrimitive?.intOrNull ?: 0,
        tokenBudget = item["token_budget"]?.jsonPrimitive?.intOrNull ?: 0,
    )
}

private fun dnaMessageFrom(element: JsonElement?): DnaMessage? {
    val item = element?.jsonObject ?: return null
    val id = item["id"]?.jsonPrimitive?.intOrNull ?: return null
    val meta = item["meta"]?.jsonObject
    val testsOk = meta?.get("tests_ok")?.jsonPrimitive?.booleanOrNull ?: false
    val testsRan = meta?.get("tests_ran")?.jsonPrimitive?.booleanOrNull ?: false
    val fileList = meta?.get("file_list")?.jsonArray
        ?.mapNotNull { it.jsonPrimitive.contentOrNull }
        ?: emptyList()
    val gapTask = meta?.get("task")?.jsonPrimitive?.contentOrNull
        ?: meta?.get("trigger")?.jsonPrimitive?.contentOrNull
        ?: ""
    val gapExpected = meta?.get("expected")?.jsonPrimitive?.contentOrNull ?: ""
    val gapActual = meta?.get("actual")?.jsonPrimitive?.contentOrNull
        ?: meta?.get("evidence")?.jsonPrimitive?.contentOrNull
        ?: ""
    val gapSuggested = meta?.get("suggested_help")?.jsonPrimitive?.contentOrNull
        ?: meta?.get("request")?.jsonPrimitive?.contentOrNull
        ?: ""
    val gapComplete = meta?.get("complete")?.jsonPrimitive?.booleanOrNull
        ?: (gapExpected.isNotBlank() && gapActual.isNotBlank() && gapSuggested.isNotBlank())
    return DnaMessage(
        id = id,
        sender = item["sender"]?.jsonPrimitive?.contentOrNull ?: "system",
        kind = item["kind"]?.jsonPrimitive?.contentOrNull ?: "chat",
        content = item["content"]?.jsonPrimitive?.contentOrNull ?: "",
        timestamp = item["timestamp"]?.jsonPrimitive?.contentOrNull ?: "",
        proposalId = meta?.get("proposal_id")?.jsonPrimitive?.contentOrNull ?: "",
        proposalName = meta?.get("name")?.jsonPrimitive?.contentOrNull ?: "",
        proposalKind = meta?.get("kind")?.jsonPrimitive?.contentOrNull ?: "",
        proposalFiles = meta?.get("files")?.jsonPrimitive?.intOrNull ?: 0,
        proposalTests = when {
            !testsRan -> "none"
            testsOk -> "pass"
            else -> "fail"
        },
        proposalFileList = fileList,
        proposalPreview = meta?.get("preview")?.jsonPrimitive?.contentOrNull ?: "",
        proposalTestsOutput = meta?.get("tests_output")?.jsonPrimitive?.contentOrNull ?: "",
        proposalRepaired = (meta?.get("attempts")?.jsonPrimitive?.intOrNull ?: 1) > 1,
        gapTask = gapTask,
        gapExpected = gapExpected,
        gapActual = gapActual,
        gapTool = meta?.get("tool")?.jsonPrimitive?.contentOrNull ?: "",
        gapAttempts = meta?.get("attempts")?.jsonPrimitive?.intOrNull ?: 0,
        gapSuggested = gapSuggested,
        gapComplete = gapComplete,
        gapCorrelation = meta?.get("correlation")?.jsonPrimitive?.contentOrNull ?: "",
        gapAuto = meta?.get("auto")?.jsonPrimitive?.booleanOrNull ?: false,
    )
}

private fun lifeStatusFrom(root: JsonObject?): LifeStatus? {
    root ?: return null
    val events = root["events"]?.jsonArray
        ?.mapNotNull { it.jsonPrimitive.contentOrNull }
        ?: emptyList()
    return LifeStatus(
        running = root["running"]?.jsonPrimitive?.booleanOrNull ?: false,
        paused = root["paused"]?.jsonPrimitive?.booleanOrNull ?: false,
        status = root["status"]?.jsonPrimitive?.contentOrNull ?: "idle",
        startedAt = root["started_at"]?.jsonPrimitive?.contentOrNull ?: "",
        goal = root["goal"]?.jsonPrimitive?.contentOrNull ?: "",
        events = events,
        statusText = root["status_text"]?.jsonPrimitive?.contentOrNull ?: "",
        goalsText = root["goals_text"]?.jsonPrimitive?.contentOrNull ?: "",
        diaryText = root["diary_text"]?.jsonPrimitive?.contentOrNull ?: "",
        error = root["error"]?.jsonPrimitive?.contentOrNull ?: "",
    )
}

private fun fetchLifeStatus(baseUrl: String, token: String): LifeStatus? {
    val root = dnaHttpJson("$baseUrl/api/v1/life/status", token) ?: return null
    return lifeStatusFrom(root)
}

private fun postLifeAction(
    baseUrl: String,
    token: String,
    action: String,
    focus: String = "",
): Boolean {
    val body = if (action == "start") {
        buildJsonObject { put("focus", focus) }.toString()
    } else {
        "{}"
    }
    return dnaHttpJson(
        "$baseUrl/api/v1/life/$action",
        token,
        "POST",
        body,
    ) != null
}

private fun fetchDnaRooms(
    baseUrl: String,
    token: String,
    includeArchived: Boolean = false,
): List<DnaRoom>? {
    val suffix = if (includeArchived) "?include_archived=1" else ""
    val root = dnaHttpJson("$baseUrl/api/v1/dna/rooms$suffix", token) ?: return null
    val array = root["rooms"]?.jsonArray ?: return emptyList()
    return array.mapNotNull { dnaRoomFrom(it) }
}

private fun createDnaRoom(
    baseUrl: String,
    token: String,
    title: String,
): DnaRoom? {
    val body = buildJsonObject { put("title", title) }.toString()
    val root = dnaHttpJson("$baseUrl/api/v1/dna/rooms", token, "POST", body) ?: return null
    return dnaRoomFrom(root["room"])
}

private fun fetchDnaRoom(
    baseUrl: String,
    token: String,
    roomId: String,
    after: Int,
): DnaRoomPayload? {
    val root = dnaHttpJson(
        "$baseUrl/api/v1/dna/rooms/$roomId?after=$after",
        token,
    ) ?: return null
    val room = dnaRoomFrom(root["room"]) ?: return null
    val messages = root["messages"]?.jsonArray
        ?.mapNotNull { dnaMessageFrom(it) }
        ?: emptyList()
    return DnaRoomPayload(room, messages)
}

private fun postDnaMessage(
    baseUrl: String,
    token: String,
    roomId: String,
    sender: String,
    kind: String,
    content: String,
): Boolean {
    val body = buildJsonObject {
        put("sender", sender)
        put("kind", kind)
        put("content", content)
    }.toString()
    return dnaHttpJson(
        "$baseUrl/api/v1/dna/rooms/$roomId/messages",
        token,
        "POST",
        body,
    ) != null
}

private fun postDnaAsk(
    baseUrl: String,
    token: String,
    roomId: String,
    prompt: String,
): Boolean {
    val body = buildJsonObject { put("prompt", prompt) }.toString()
    return dnaHttpJson(
        "$baseUrl/api/v1/dna/rooms/$roomId/ask",
        token,
        "POST",
        body,
    ) != null
}

private fun postDnaGap(
    baseUrl: String,
    token: String,
    roomId: String,
    task: String,
    expected: String,
    actual: String,
    tool: String,
    attempts: Int,
    evidence: String,
    suggestedHelp: String,
    wake: Boolean = true,
): Boolean {
    val body = buildJsonObject {
        put("task", task)
        put("expected", expected)
        put("actual", actual)
        put("tool", tool)
        put("attempts", attempts)
        put("evidence", evidence)
        put("suggested_help", suggestedHelp)
        put("auto", false)
        put("wake", wake)
    }.toString()
    return dnaHttpJson(
        "$baseUrl/api/v1/dna/rooms/$roomId/gap",
        token,
        "POST",
        body,
    ) != null
}

private fun postDnaDecision(
    baseUrl: String,
    token: String,
    proposalId: String,
    approve: Boolean,
): Boolean {
    val body = buildJsonObject { put("approver", "user") }.toString()
    val action = if (approve) "approve" else "reject"
    return dnaHttpJson(
        "$baseUrl/api/v1/dna/proposals/$proposalId/$action",
        token,
        "POST",
        body,
    ) != null
}

private fun postDnaChanges(
    baseUrl: String,
    token: String,
    proposalId: String,
    notes: String,
): Boolean {
    val body = buildJsonObject { put("notes", notes) }.toString()
    return dnaHttpJson(
        "$baseUrl/api/v1/dna/proposals/$proposalId/request-changes",
        token,
        "POST",
        body,
    ) != null
}

private fun postDnaStop(baseUrl: String, token: String, roomId: String): Boolean =
    dnaHttpJson(
        "$baseUrl/api/v1/dna/rooms/$roomId/stop",
        token,
        "POST",
        "{}",
    ) != null

private fun postDnaArchive(
    baseUrl: String,
    token: String,
    roomId: String,
    archived: Boolean,
): Boolean {
    val action = if (archived) "archive" else "unarchive"
    return dnaHttpJson(
        "$baseUrl/api/v1/dna/rooms/$roomId/$action",
        token,
        "POST",
        "{}",
    ) != null
}

private fun postDnaDelete(baseUrl: String, token: String, roomId: String): Boolean =
    dnaHttpJson(
        "$baseUrl/api/v1/dna/rooms/$roomId/delete",
        token,
        "POST",
        "{}",
    ) != null

private data class DnaStreamEvent(
    val kind: String,
    val data: String,
)

private fun streamDnaRoom(
    baseUrl: String,
    token: String,
    roomId: String,
    after: Int,
    onEvent: (DnaStreamEvent) -> Unit,
) {
    var last = after
    while (!Thread.currentThread().isInterrupted) {
        val connection = URI.create(
            "$baseUrl/api/v1/dna/rooms/$roomId/events?after=$last"
        ).toURL().openConnection() as HttpURLConnection
        connection.requestMethod = "GET"
        connection.setRequestProperty("Authorization", "Bearer $token")
        connection.setRequestProperty("Accept", "text/event-stream")
        connection.connectTimeout = 3000
        connection.readTimeout = 35000
        try {
            if (connection.responseCode !in 200..299) {
                Thread.sleep(2000)
                continue
            }
            val reader = connection.inputStream.bufferedReader()
            var event = ""
            while (true) {
                val line = reader.readLine() ?: break
                if (line.startsWith("event: ")) {
                    event = line.removePrefix("event: ").trim()
                } else if (line.startsWith("data: ")) {
                    val data = line.removePrefix("data: ")
                    if (event == "message") {
                        try {
                            last = Json.parseToJsonElement(data)
                                .jsonObject["id"]
                                ?.jsonPrimitive
                                ?.intOrNull ?: last
                        } catch (_: Exception) {
                        }
                    }
                    onEvent(DnaStreamEvent(event, data))
                }
            }
        } catch (_: SocketTimeoutException) {
            // The server sends a heartbeat every 15 seconds; reconnect on a
            // quiet stream instead of treating it as a failure.
        } catch (_: Exception) {
            try {
                Thread.sleep(1500)
            } catch (_: InterruptedException) {
                Thread.currentThread().interrupt()
                return
            }
        } finally {
            connection.disconnect()
        }
        if (Thread.currentThread().isInterrupted) return
        try {
            Thread.sleep(300)
        } catch (_: InterruptedException) {
            Thread.currentThread().interrupt()
            return
        }
    }
}

private fun fetchDnaGenerations(
    baseUrl: String,
    token: String,
): List<DnaGeneration> {
    val root = dnaHttpJson("$baseUrl/api/v1/dna/generations", token) ?: return emptyList()
    val array = root["generations"]?.jsonArray ?: return emptyList()
    return array.mapNotNull { element ->
        val item = element.jsonObject
        DnaGeneration(
            generation = item["generation"]?.jsonPrimitive?.intOrNull ?: 0,
            name = item["name"]?.jsonPrimitive?.contentOrNull ?: "?",
            kind = item["kind"]?.jsonPrimitive?.contentOrNull ?: "?",
            createdAt = item["created_at"]?.jsonPrimitive?.contentOrNull ?: "",
            approver = item["approver"]?.jsonPrimitive?.contentOrNull ?: "",
            proposalId = item["proposal_id"]?.jsonPrimitive?.contentOrNull ?: "",
            verificationOk = item["verification_ok"]?.jsonPrimitive?.booleanOrNull
                ?: false,
            testsOk = item["tests_ok"]?.jsonPrimitive?.booleanOrNull ?: false,
            rolledBack = item["rolled_back"]?.jsonPrimitive?.booleanOrNull ?: false,
        )
    }
}

private fun fetchDnaDiff(
    baseUrl: String,
    token: String,
    proposalId: String,
): List<DnaDiffFile>? {
    val root = dnaHttpJson(
        "$baseUrl/api/v1/dna/proposals/$proposalId/diff",
        token,
    ) ?: return null
    val array = root["files"]?.jsonArray ?: return emptyList()
    return array.mapNotNull { element ->
        val item = element.jsonObject
        val path = item["path"]?.jsonPrimitive?.contentOrNull ?: return@mapNotNull null
        DnaDiffFile(
            path = path,
            isNew = item["new"]?.jsonPrimitive?.booleanOrNull ?: false,
            diff = item["diff"]?.jsonPrimitive?.contentOrNull ?: "",
        )
    }
}

private fun postProviderModels(
    baseUrl: String,
    token: String,
    provider: String,
    providerUrl: String,
    apiKey: String,
): List<String> {
    val connection = URI.create("$baseUrl/api/v1/provider/models").toURL().openConnection() as HttpURLConnection
    connection.requestMethod = "POST"
    connection.doOutput = true
    connection.setRequestProperty("Authorization", "Bearer $token")
    connection.setRequestProperty("Content-Type", "application/json")
    connection.connectTimeout = 5000
    connection.readTimeout = 30000
    return try {
        val payload = buildJsonObject {
            put("provider", provider)
            put("base_url", providerUrl)
            if (apiKey.isNotBlank()) put("api_key", apiKey)
        }.toString()
        connection.outputStream.use { it.write(payload.toByteArray(Charsets.UTF_8)) }
        val code = connection.responseCode
        val stream = if (code in 200..299) connection.inputStream else connection.errorStream
        val text = stream?.bufferedReader()?.use { it.readText() }.orEmpty()
        val root = Json.parseToJsonElement(text.ifBlank { "{}" }).jsonObject
        if (code !in 200..299) {
            throw IllegalStateException(
                root["error"]?.jsonPrimitive?.contentOrNull ?: "Could not load models (HTTP $code)"
            )
        }
        root["models"]?.jsonArray
            ?.mapNotNull { it.jsonPrimitive.contentOrNull }
            ?: emptyList()
    } finally {
        connection.disconnect()
    }
}

private fun postProvider(
    baseUrl: String,
    token: String,
    provider: String,
    providerUrl: String,
    model: String,
    apiKey: String,
): String {
    val connection = URI.create("$baseUrl/api/v1/provider").toURL().openConnection() as HttpURLConnection
    connection.requestMethod = "POST"
    connection.doOutput = true
    connection.setRequestProperty("Authorization", "Bearer $token")
    connection.setRequestProperty("Content-Type", "application/json")
    connection.connectTimeout = 5000
    connection.readTimeout = 30000
    try {
        val payload = buildJsonObject {
            put("provider", provider)
            put("base_url", providerUrl)
            put("model", model)
            if (apiKey.isNotBlank()) put("api_key", apiKey)
        }.toString()
        connection.outputStream.use { it.write(payload.toByteArray(Charsets.UTF_8)) }
        val code = connection.responseCode
        val stream = if (code in 200..299) connection.inputStream else connection.errorStream
        val text = stream?.bufferedReader()?.use { it.readText() }.orEmpty()
        val root = Json.parseToJsonElement(text.ifBlank { "{}" }).jsonObject
        if (code in 200..299) {
            return root["message"]?.jsonPrimitive?.contentOrNull
                ?: "Switched to ${providerLabel(provider)} · $model"
        }
        throw IllegalStateException(
            root["error"]?.jsonPrimitive?.contentOrNull ?: "Provider switch failed (HTTP $code)"
        )
    } finally {
        connection.disconnect()
    }
}

private fun fetchModelsDirect(
    provider: String,
    providerUrl: String,
    apiKey: String,
): List<String> {
    val base = providerUrl.trim().trimEnd('/').let {
        if (provider == "ollama") it.removeSuffix("/v1") else it
    }
    if (base.isBlank()) return emptyList()
    if (provider == "ollama") {
        val root = Json
            .parseToJsonElement(httpGet("$base/api/tags", null))
            .jsonObject
        return root["models"]?.jsonArray?.mapNotNull {
            it.jsonObject["name"]?.jsonPrimitive?.contentOrNull
        } ?: emptyList()
    }
    if (providerNeedsKey(provider) && apiKey.isBlank()) {
        throw IllegalStateException("${providerLabel(provider)} API key is required.")
    }
    val root = Json
        .parseToJsonElement(httpGet("$base/models", apiKey.ifBlank { null }))
        .jsonObject
    return root["data"]?.jsonArray?.mapNotNull {
        it.jsonObject["id"]?.jsonPrimitive?.contentOrNull
    } ?: emptyList()
}

private fun httpGet(url: String, apiKey: String?): String {
    val connection = URI.create(url).toURL().openConnection() as HttpURLConnection
    connection.requestMethod = "GET"
    connection.connectTimeout = 5000
    connection.readTimeout = 15000
    if (!apiKey.isNullOrBlank()) {
        connection.setRequestProperty("Authorization", "Bearer $apiKey")
    }
    try {
        val code = connection.responseCode
        val stream = if (code in 200..299) connection.inputStream else connection.errorStream
        val text = stream?.bufferedReader()?.use { it.readText() }.orEmpty()
        if (code !in 200..299) {
            throw IllegalStateException("HTTP $code from $url")
        }
        return text
    } finally {
        connection.disconnect()
    }
}

private fun findProjectRoot(): File? {
    val starts = mutableListOf<File>()
    starts.add(File(System.getProperty("user.dir")).absoluteFile)
    try {
        val appPath = System.getProperty("jpackage.app-path")
        if (!appPath.isNullOrBlank()) {
            File(appPath).absoluteFile.parentFile?.let { starts.add(it) }
        }
    } catch (_: Exception) {
    }
    for (start in starts) {
        var directory: File? = start
        repeat(6) {
            val current = directory
            if (current != null) {
                if (File(current, "grid_agent.py").isFile) return current
                directory = current.parentFile
            }
        }
    }
    return null
}

private fun consolePythonExecutable(root: File): String {
    val override = System.getenv("GRID_PYTHON")?.trim().orEmpty()
    if (override.isNotBlank() && File(override).isFile) return override
    val candidates = listOf(
        File(root, "runtime/python/python.exe"),
        File(root, "runtime/python/bin/python3"),
        File(root, "runtime/python/bin/python"),
        File(root, ".venv/Scripts/python.exe"),
        File(root, ".venv/bin/python"),
    )
    for (candidate in candidates) {
        if (candidate.isFile) return candidate.absolutePath
    }
    return if (System.getProperty("os.name").lowercase().contains("win")) "python" else "python3"
}

private fun findBundledAndroidApk(root: File?): File? {
    if (root == null) return null
    val candidates = listOf(
        File(root, "android/GRID-Android.apk"),
        File(root, "clients/androidApp/build/outputs/apk/debug/androidApp-debug.apk"),
        File(root, "clients/androidApp/build/outputs/apk/release/androidApp-release.apk"),
    )
    return candidates.firstOrNull { it.isFile && it.length() > 0 }
}

private fun saveAndroidApkToDownloads(source: File): File {
    val home = File(System.getProperty("user.home") ?: ".")
    val downloads = File(home, "Downloads").let { if (it.isDirectory) it else home }
    val target = File(downloads, "GRID-Android.apk")
    source.copyTo(target, overwrite = true)
    return target
}

private fun openFolder(path: String) {
    if (path.isBlank()) return
    try {
        val dir = File(path)
        if (dir.isDirectory && Desktop.isDesktopSupported()) {
            Desktop.getDesktop().open(dir)
            return
        }
    } catch (_: Exception) {
    }
    try {
        if (System.getProperty("os.name").lowercase().contains("win")) {
            ProcessBuilder("explorer.exe", path).start()
        }
    } catch (_: Exception) {
    }
}

private fun launchTuiWindow(root: File, baseUrl: String): String? {
    val script = File(root, "grid_tui.py")
    if (!script.isFile) return "grid_tui.py was not found in ${root.absolutePath}"
    val tokenFile = File(root, "run/api_token")
    return launchTerminalWindow(
        root,
        "GRID TUI",
        listOf(
            consolePythonExecutable(root),
            script.absolutePath,
            "--connect",
            baseUrl,
            "--token-file",
            tokenFile.absolutePath,
        ),
    )
}

private fun launchCliWindow(root: File, baseUrl: String): String? {
    val script = File(root, "grid_agent.py")
    if (!script.isFile) return "grid_agent.py was not found in ${root.absolutePath}"
    val tokenFile = File(root, "run/api_token")
    return launchTerminalWindow(
        root,
        "GRID CLI",
        listOf(
            consolePythonExecutable(root),
            script.absolutePath,
            "--connect",
            baseUrl,
            "--token-file",
            tokenFile.absolutePath,
        ),
    )
}

private fun launchTerminalWindow(root: File, title: String, command: List<String>): String? {
    return try {
        val os = System.getProperty("os.name").lowercase()
        when {
            os.contains("win") -> {
                val launcher = writeWindowsTerminalLauncher(root, title, command)
                val wt = findWindowsTerminal()
                if (wt != null) {
                    ProcessBuilder(
                        wt.absolutePath,
                        "-d",
                        root.absolutePath,
                        "--title",
                        title,
                        "cmd.exe",
                        "/c",
                        "call",
                        launcher.absolutePath,
                    ).start()
                } else {
                    ProcessBuilder(
                        "cmd.exe",
                        "/c",
                        "start",
                        "",
                        "cmd.exe",
                        "/c",
                        "call",
                        launcher.absolutePath,
                    ).directory(root).start()
                }
                null
            }
            os.contains("mac") -> {
                val launcher = writePosixTerminalLauncher(root, title, command, "command")
                ProcessBuilder("chmod", "+x", launcher.absolutePath).start().waitFor()
                ProcessBuilder("open", "-a", "Terminal", launcher.absolutePath).start()
                null
            }
            else -> {
                val launcher = writePosixTerminalLauncher(root, title, command, "sh")
                ProcessBuilder("chmod", "+x", launcher.absolutePath).start().waitFor()
                val emulators = listOf(
                    listOf("x-terminal-emulator", "-e", launcher.absolutePath),
                    listOf("gnome-terminal", "--", launcher.absolutePath),
                    listOf("konsole", "-e", launcher.absolutePath),
                    listOf("xterm", "-e", launcher.absolutePath),
                )
                var lastError = "No terminal emulator was found."
                for (candidate in emulators) {
                    try {
                        ProcessBuilder(candidate).directory(root).start()
                        return null
                    } catch (error: Exception) {
                        lastError = error.message ?: lastError
                    }
                }
                lastError
            }
        }
    } catch (error: Exception) {
        error.message ?: "Could not open a terminal window."
    }
}

private fun findWindowsTerminal(): File? {
    val base = System.getenv("LOCALAPPDATA") ?: return null
    val alias = File(base, "Microsoft/WindowsApps/wt.exe")
    return alias.takeIf { it.isFile }
}

private fun quoteWindowsArg(value: String): String = "\"" + value.replace("\"", "\"\"") + "\""

private fun writeWindowsTerminalLauncher(root: File, title: String, command: List<String>): File {
    val directory = File(root, "run/launchers")
    directory.mkdirs()
    val slug = title.lowercase().replace(Regex("[^a-z0-9]+"), "-").trim('-')
    val script = File(directory, "$slug.cmd")
    val lines = mutableListOf(
        "@echo off",
        "title $title",
        "cd /d ${quoteWindowsArg(root.absolutePath)}",
        command.joinToString(" ") { quoteWindowsArg(it) },
        "if errorlevel 1 pause",
    )
    script.writeText(lines.joinToString("\r\n") + "\r\n", Charsets.UTF_8)
    return script
}

private fun writePosixTerminalLauncher(
    root: File,
    title: String,
    command: List<String>,
    suffix: String,
): File {
    val directory = File(root, "run/launchers")
    directory.mkdirs()
    val slug = title.lowercase().replace(Regex("[^a-z0-9]+"), "-").trim('-')
    val script = File(directory, "$slug.$suffix")
    fun single(value: String): String = "'" + value.replace("'", "'\\''") + "'"
    val content = "#!/bin/sh\ncd ${single(root.absolutePath)}\n" +
        command.joinToString(" ") { single(it) } + "\n"
    script.writeText(content, Charsets.UTF_8)
    return script
}

private fun openExternalUrl(url: String) {
    if (Desktop.isDesktopSupported()) {
        val desktop = Desktop.getDesktop()
        if (desktop.isSupported(Desktop.Action.BROWSE)) {
            desktop.browse(URI(url))
            return
        }
    }
    val os = System.getProperty("os.name").lowercase()
    when {
        os.contains("win") -> ProcessBuilder("rundll32", "url.dll,FileProtocolHandler", url).start()
        os.contains("mac") -> ProcessBuilder("open", url).start()
        else -> ProcessBuilder("xdg-open", url).start()
    }
}

private fun pythonExecutable(root: File): String {
    val override = System.getenv("GRID_PYTHON")?.trim().orEmpty()
    if (override.isNotBlank() && File(override).isFile) return override
    val candidates = listOf(
        // Standalone installer layout: private embeddable Python runtime.
        File(root, "runtime/python/pythonw.exe"),
        File(root, "runtime/python/python.exe"),
        File(root, "runtime/python/bin/python3"),
        File(root, "runtime/python/bin/python"),
        // Source checkout layout.
        File(root, ".venv/Scripts/python.exe"),
        File(root, ".venv/bin/python"),
    )
    for (candidate in candidates) {
        if (candidate.isFile) return candidate.absolutePath
    }
    return if (System.getProperty("os.name").lowercase().contains("win")) "python" else "python3"
}

private fun readToken(root: File): String {
    return try {
        val file = File(root, "run/api_token")
        if (file.isFile) file.readText().trim() else ""
    } catch (_: Exception) {
        ""
    }
}

private fun pendingUpdateRequest(root: File): Boolean {
    return try {
        val file = File(root, "run/update_request.json")
        if (!file.isFile) return false
        val age = System.currentTimeMillis() - file.lastModified()
        age in 0..(15 * 60 * 1000L)
    } catch (_: Exception) {
        false
    }
}

private fun startHost(root: File) {
    val log = File(root, "run/desktop_host.log")
    log.parentFile?.mkdirs()
    val builder = ProcessBuilder(
        pythonExecutable(root),
        "grid_agent.py",
        "--api",
        "--no-input",
        "--no-banner",
    )
        .directory(root)
        .redirectErrorStream(true)
        .redirectOutput(ProcessBuilder.Redirect.appendTo(log))
    builder.environment()["PYTHONUNBUFFERED"] = "1"
    builder.start()
}

private fun readConfig(root: File): Map<String, kotlinx.serialization.json.JsonElement> {
    return try {
        val file = File(root, "config.json")
        if (!file.isFile) emptyMap()
        else Json.parseToJsonElement(file.readText()).jsonObject
    } catch (_: Exception) {
        emptyMap()
    }
}

private fun hasProviderKey(root: File, provider: String): Boolean {
    val cfg = readConfig(root)
    return when (provider) {
        "openrouter" -> !cfg["openrouter_api_key"]?.jsonPrimitive?.contentOrNull.isNullOrBlank()
        "openai" -> !cfg["openai_api_key"]?.jsonPrimitive?.contentOrNull.isNullOrBlank()
        "magnitude" -> !cfg["magnitude_api_key"]?.jsonPrimitive?.contentOrNull.isNullOrBlank()
        "gemini" -> !cfg["gemini_api_key"]?.jsonPrimitive?.contentOrNull.isNullOrBlank()
        "groq" -> !cfg["groq_api_key"]?.jsonPrimitive?.contentOrNull.isNullOrBlank()
        "deepseek" -> !cfg["deepseek_api_key"]?.jsonPrimitive?.contentOrNull.isNullOrBlank()
        "xai" -> !cfg["xai_api_key"]?.jsonPrimitive?.contentOrNull.isNullOrBlank()
        "mistral" -> !cfg["mistral_api_key"]?.jsonPrimitive?.contentOrNull.isNullOrBlank()
        else -> true
    }
}

private fun writeConfig(
    root: File,
    provider: String,
    providerUrl: String,
    model: String,
    apiKey: String,
) {
    val existing = readConfig(root).toMutableMap()
    existing["backend_type"] = JsonPrimitive(provider)
    existing["base_url"] = JsonPrimitive(providerUrl.trimEnd('/'))
    existing["model"] = JsonPrimitive(model)
    if (apiKey.isNotBlank()) {
        val providerKeyField = when (provider) {
            "openrouter" -> "openrouter_api_key"
            "openai" -> "openai_api_key"
            "gemini" -> "gemini_api_key"
            "groq" -> "groq_api_key"
            "deepseek" -> "deepseek_api_key"
            "xai" -> "xai_api_key"
            "mistral" -> "mistral_api_key"
            else -> ""
        }
        if (providerKeyField.isNotBlank()) {
            existing[providerKeyField] = JsonPrimitive(apiKey)
        }
    }
    val file = File(root, "config.json")
    file.writeText(
        Json { prettyPrint = true }
            .encodeToString(JsonObject.serializer(), JsonObject(existing))
    )
}

private fun fetchModelInfo(baseUrl: String, token: String): ModelInfo? {
    return try {
        val connection = URI.create("$baseUrl/api/v1/model").toURL().openConnection() as HttpURLConnection
        connection.requestMethod = "GET"
        connection.setRequestProperty("Authorization", "Bearer $token")
        connection.connectTimeout = 3000
        connection.readTimeout = 5000
        try {
            if (connection.responseCode != 200) {
                null
            } else {
                val root = Json
                    .parseToJsonElement(connection.inputStream.bufferedReader().readText())
                    .jsonObject
                val current = root["model"]?.jsonPrimitive?.contentOrNull ?: ""
                val available = root["models"]?.jsonArray
                    ?.mapNotNull { it.jsonPrimitive.contentOrNull }
                    ?: emptyList()
                ModelInfo(current, available)
            }
        } finally {
            connection.disconnect()
        }
    } catch (_: Exception) {
        null
    }
}

private fun postUiAction(
    baseUrl: String,
    token: String,
    surfaceId: String,
    action: String,
    payload: String,
): String {
    val connection = URI.create("$baseUrl/api/v1/ui/action")
        .toURL().openConnection() as HttpURLConnection
    connection.requestMethod = "POST"
    connection.doOutput = true
    connection.setRequestProperty("Authorization", "Bearer $token")
    connection.setRequestProperty("Content-Type", "application/json")
    connection.connectTimeout = 5000
    connection.readTimeout = 15000
    try {
        val payloadElement = if (payload.isBlank()) {
            JsonObject(emptyMap())
        } else {
            runCatching { Json.parseToJsonElement(payload) }
                .getOrElse { JsonObject(emptyMap()) }
        }
        val body = buildJsonObject {
            put("surfaceId", surfaceId)
            put("action", action)
            put("payload", payloadElement)
        }.toString()
        connection.outputStream.use { it.write(body.toByteArray(Charsets.UTF_8)) }
        val code = connection.responseCode
        val stream = if (code in 200..299) connection.inputStream else connection.errorStream
        val text = stream?.bufferedReader()?.use { it.readText() }.orEmpty()
        val root = Json.parseToJsonElement(text.ifBlank { "{}" }).jsonObject
        if (code in 200..299) {
            return root["message"]?.jsonPrimitive?.contentOrNull ?: "Action received."
        }
        throw IllegalStateException(
            root["error"]?.jsonPrimitive?.contentOrNull ?: "Action failed (HTTP $code)"
        )
    } finally {
        connection.disconnect()
    }
}

private data class ActiveAgentRun(
    val runId: String,
    val threadId: String,
    val displayPrompt: String,
    val prompt: String,
    val status: String,
)

private fun fetchActiveAgentRun(baseUrl: String, token: String): ActiveAgentRun? {
    val connection = URI.create("$baseUrl/api/v1/agent/runs?active=1")
        .toURL().openConnection() as HttpURLConnection
    connection.requestMethod = "GET"
    connection.setRequestProperty("Authorization", "Bearer $token")
    connection.connectTimeout = 3000
    connection.readTimeout = 10000
    try {
        val code = connection.responseCode
        if (code !in 200..299) return null
        val text = connection.inputStream.bufferedReader().use { it.readText() }
        val root = Json.parseToJsonElement(text.ifBlank { "{}" }).jsonObject
        val first = root["runs"]?.jsonArray?.firstOrNull()?.jsonObject ?: return null
        val runId = first["runId"]?.jsonPrimitive?.contentOrNull.orEmpty()
        if (runId.isBlank()) return null
        val prompt = first["prompt"]?.jsonPrimitive?.contentOrNull.orEmpty()
        return ActiveAgentRun(
            runId = runId,
            threadId = first["threadId"]?.jsonPrimitive?.contentOrNull.orEmpty(),
            displayPrompt = first["displayPrompt"]?.jsonPrimitive?.contentOrNull
                .orEmpty().ifBlank { prompt },
            prompt = prompt,
            status = first["status"]?.jsonPrimitive?.contentOrNull.orEmpty(),
        )
    } catch (_: Exception) {
        return null
    } finally {
        connection.disconnect()
    }
}

private fun postAgentJson(
    baseUrl: String,
    token: String,
    path: String,
    payload: JsonObject,
): JsonObject {
    val connection = URI.create("$baseUrl/api/v1$path")
        .toURL().openConnection() as HttpURLConnection
    connection.requestMethod = "POST"
    connection.doOutput = true
    connection.setRequestProperty("Authorization", "Bearer $token")
    connection.setRequestProperty("Content-Type", "application/json")
    connection.connectTimeout = 5000
    connection.readTimeout = 15000
    try {
        connection.outputStream.use { it.write(payload.toString().toByteArray(Charsets.UTF_8)) }
        val code = connection.responseCode
        val stream = if (code in 200..299) connection.inputStream else connection.errorStream
        val text = stream?.bufferedReader()?.use { it.readText() }.orEmpty()
        val root = Json.parseToJsonElement(text.ifBlank { "{}" }).jsonObject
        if (code !in 200..299) {
            throw IllegalStateException(
                root["error"]?.jsonPrimitive?.contentOrNull ?: "Request failed (HTTP $code)"
            )
        }
        return root
    } finally {
        connection.disconnect()
    }
}

private fun postAgentSteer(
    baseUrl: String,
    token: String,
    runId: String,
    text: String,
): JsonObject = postAgentJson(
    baseUrl,
    token,
    "/agent/steer",
    buildJsonObject {
        put("runId", runId)
        put("text", text)
    },
)

private fun postAgentCancel(
    baseUrl: String,
    token: String,
    runId: String,
): JsonObject = postAgentJson(
    baseUrl,
    token,
    "/agent/cancel",
    buildJsonObject { put("runId", runId) },
)

private fun askSideChat(
    baseUrl: String,
    token: String,
    question: String,
    context: List<SideChatContextItem>,
): String {
    val payload = buildJsonObject {
        put("question", question)
        put(
            "context",
            buildJsonArray {
                context.forEach { item ->
                    add(
                        buildJsonObject {
                            put("role", item.role)
                            put("text", item.text)
                        }
                    )
                }
            },
        )
    }
    val root = postAgentJson(baseUrl, token, "/agent/side", payload)
    return root["answer"]?.jsonPrimitive?.contentOrNull.orEmpty()
}

private fun postCommand(baseUrl: String, token: String, command: String): String {
    val connection = URI.create("$baseUrl/api/v1/command").toURL().openConnection() as HttpURLConnection
    connection.requestMethod = "POST"
    connection.doOutput = true
    connection.setRequestProperty("Authorization", "Bearer $token")
    connection.setRequestProperty("Content-Type", "application/json")
    connection.connectTimeout = 5000
    connection.readTimeout = 600000
    try {
        val payload = buildJsonObject { put("command", command) }.toString()
        connection.outputStream.use { it.write(payload.toByteArray(Charsets.UTF_8)) }
        val code = connection.responseCode
        val stream = if (code in 200..299) connection.inputStream else connection.errorStream
        val text = stream?.bufferedReader()?.use { it.readText() }.orEmpty()
        val root = Json.parseToJsonElement(text.ifBlank { "{}" }).jsonObject
        if (code in 200..299) {
            return root["output"]?.jsonPrimitive?.contentOrNull ?: "(no output)"
        }
        throw IllegalStateException(
            root["error"]?.jsonPrimitive?.contentOrNull ?: "Command failed (HTTP $code)"
        )
    } finally {
        connection.disconnect()
    }
}

private fun postShutdown(baseUrl: String, token: String): String {
    val connection = URI.create("$baseUrl/api/v1/shutdown").toURL().openConnection() as HttpURLConnection
    connection.requestMethod = "POST"
    connection.doOutput = true
    connection.setRequestProperty("Authorization", "Bearer $token")
    connection.setRequestProperty("Content-Type", "application/json")
    connection.connectTimeout = 5000
    connection.readTimeout = 15000
    try {
        connection.outputStream.use { it.write(ByteArray(0)) }
        val code = connection.responseCode
        val stream = if (code in 200..299) connection.inputStream else connection.errorStream
        val text = stream?.bufferedReader()?.use { it.readText() }.orEmpty()
        val root = Json.parseToJsonElement(text.ifBlank { "{}" }).jsonObject
        if (code in 200..299) {
            return root["message"]?.jsonPrimitive?.contentOrNull ?: "GRID host stopped."
        }
        throw IllegalStateException(
            root["error"]?.jsonPrimitive?.contentOrNull ?: "Shutdown failed (HTTP $code)"
        )
    } finally {
        connection.disconnect()
    }
}

private fun postModel(baseUrl: String, token: String, model: String): Boolean {
    return try {
        val connection = URI.create("$baseUrl/api/v1/model").toURL().openConnection() as HttpURLConnection
        connection.requestMethod = "POST"
        connection.doOutput = true
        connection.setRequestProperty("Authorization", "Bearer $token")
        connection.setRequestProperty("Content-Type", "application/json")
        connection.connectTimeout = 3000
        connection.readTimeout = 5000
        try {
            val escaped = model.replace("\\", "\\\\").replace("\"", "\\\"")
            connection.outputStream.use {
                it.write("{\"model\":\"$escaped\"}".toByteArray())
            }
            connection.responseCode in 200..299
        } finally {
            connection.disconnect()
        }
    } catch (_: Exception) {
        false
    }
}

private fun formatDuration(ms: Long): String =
    if (ms <= 0) "0.0s" else "%.1fs".format(ms / 1000.0)

private fun formatTokens(tokens: Int): String =
    if (tokens >= 1000) "%.1fk".format(tokens / 1000.0) else tokens.toString()

private fun apiHealthy(baseUrl: String, token: String): Boolean {
    return try {
        val client = HttpClient.newBuilder()
            .connectTimeout(java.time.Duration.ofSeconds(2))
            .build()
        val request = HttpRequest.newBuilder()
            .uri(URI.create("$baseUrl/api/v1/health"))
            .header("Authorization", "Bearer $token")
            .timeout(java.time.Duration.ofSeconds(3))
            .GET()
            .build()
        client.send(request, HttpResponse.BodyHandlers.ofString()).statusCode() == 200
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

private fun postApproval(
    baseUrl: String,
    token: String,
    approvalId: String,
    decision: String,
): Boolean {
    return try {
        val client = HttpClient.newHttpClient()
        val request = HttpRequest.newBuilder()
            .uri(URI.create("$baseUrl/api/v1/approvals/$approvalId"))
            .header("Authorization", "Bearer $token")
            .header("Content-Type", "application/json")
            .POST(HttpRequest.BodyPublishers.ofString("{\"decision\":\"$decision\"}"))
            .build()
        val response = client.send(request, HttpResponse.BodyHandlers.ofString())
        response.statusCode() in 200..299
    } catch (_: Exception) {
        false
    }
}

private fun openPath(path: String) {
    try {
        val file = File(path)
        if (Desktop.isDesktopSupported()) {
            Desktop.getDesktop().open(file)
        }
    } catch (_: Exception) {
        try {
            if (System.getProperty("os.name").lowercase().contains("win")) {
                ProcessBuilder("notepad.exe", path).start()
            }
        } catch (_: Exception) {
            // The report stays on disk even when no handler is registered.
        }
    }
}

private fun chooseAttachmentFile(): String? {
    return try {
        val dialog = FileDialog(null as Frame?, "Attach a file to GRID", FileDialog.LOAD)
        dialog.isVisible = true
        val name = dialog.file ?: return null
        val file = File(dialog.directory ?: "", name)
        if (!file.isFile || file.length() > 5_000_000) return null
        file.absolutePath
    } catch (_: Exception) {
        null
    }
}

private fun promptWithAttachment(path: String, prompt: String): String {
    val file = File(path)
    val suffix = file.extension.lowercase()
    if (suffix in setOf("png", "jpg", "jpeg", "gif", "bmp", "webp")) {
        return "[Attached image: ${file.absolutePath}]\n$prompt\n" +
            "Use analyze_image on the attached path if needed."
    }
    val text = try {
        file.readText()
    } catch (error: Exception) {
        return "$prompt\n\n[Attachment could not be read: ${error.message}]"
    }.let {
        if (it.length > 60_000) it.take(60_000) + "\n[attachment truncated]" else it
    }
    return "[Attached file: ${file.absolutePath}]\n---\n$text\n---\n\n$prompt"
}

private fun argument(args: Array<String>, name: String): String? {
    val index = args.indexOf(name)
    return if (index >= 0 && args.size > index + 1) args[index + 1] else null
}

private fun loadToken(args: Array<String>): String {
    System.getenv("GRID_API_TOKEN")?.trim()?.takeIf { it.isNotEmpty() }?.let { return it }
    val candidates = buildList {
        argument(args, "--token-file")?.let { add(Path.of(it)) }
        add(Path.of("run", "api_token"))
        add(Path.of("..", "run", "api_token"))
        add(Path.of("..", "..", "run", "api_token"))
    }
    for (path in candidates) {
        try {
            if (Files.exists(path)) return Files.readString(path).trim()
        } catch (_: Exception) {
            // Try the next location.
        }
    }
    return ""
}
