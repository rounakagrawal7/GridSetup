package ai.grid.android

import java.net.HttpURLConnection
import java.net.URL
import org.json.JSONObject

internal data class SlashSubcommand(
    val name: String,
    val description: String,
    val template: String? = null,
    val subcommands: List<SlashSubcommand> = emptyList(),
)

internal data class SlashCommand(
    val name: String,
    val description: String,
    val template: String? = null,
    val subcommands: List<SlashSubcommand> = emptyList(),
    val source: String = "client",
)

internal data class SlashSuggestion(
    val label: String,
    val description: String,
    val applyText: String,
)

internal data class SlashPalette(
    val header: String,
    val suggestions: List<SlashSuggestion>,
)

/** Commands handled by POST /api/v1/command on the host. */
internal val SERVER_COMMANDS = setOf(
    "/help", "/memory", "/security", "/subagents", "/browser", "/voice", "/life",
    "/schedule", "/gateway", "/rea", "/plan", "/compact", "/prompt", "/ref",
    "/jobs", "/pb", "/persona", "/social", "/comms", "/ctf", "/game", "/video",
    "/last30days", "/cli_harness", "/machines", "/catalog", "/plugins", "/ops",
    "/gcal", "/gsheet", "/save", "/export", "/model", "/tools", "/pair",
)

/**
 * Android's command catalog. It mirrors the desktop app minus host-only
 * actions that do not make sense on a companion (provider switching, token
 * meters, /shutdown), plus the Android-only /settings.
 */
internal val APP_COMMANDS = listOf(
    SlashCommand("/help", "Show commands and GRID tools"),
    SlashCommand("/new", "Start a new thread"),
    SlashCommand("/clear", "Clear this conversation view"),
    SlashCommand("/settings", "Change the host or token"),
    SlashCommand("/model", "Show the active and available models"),
    SlashCommand("/tools", "List every GRID tool"),
    SlashCommand("/pair", "Show the phone pairing code and LAN URL"),
    SlashCommand("/tool", "Run a tool: /tool <name> <input>", template = "/tool "),
    SlashCommand(
        "/rea",
        "Authorized passive teardown: /rea authorized <url>",
        template = "/rea authorized ",
    ),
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
            SlashSubcommand("tick", "Run one autonomous cycle"),
            SlashSubcommand("awake", "Awake run (terminal): [task]", "awake "),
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
    SlashCommand("/export", "Export server chat (json/txt/html)", template = "/export "),
    SlashCommand("/save", "Save server conversation memory"),
    SlashCommand("/comms", "Communication tools reference"),
    SlashCommand("/ctf", "Local CTF sandbox"),
    SlashCommand("/game", "Game worlds"),
    SlashCommand("/gcal", "Google Calendar"),
    SlashCommand("/gsheet", "Google Sheets + Excel"),
)

/**
 * Merges client commands with the canonical host `/api/v1/commands` catalog.
 * Client descriptions win when a name exists in both; host subcommands win
 * when present so new subcommands appear without client updates.
 */
internal fun mergeSlashCommands(
    app: List<SlashCommand>,
    tools: List<SlashCommand>,
): List<SlashCommand> {
    val merged = LinkedHashMap<String, SlashCommand>()
    app.forEach { command ->
        merged[command.name.lowercase()] = command
    }
    tools.forEach { host ->
        val key = host.name.lowercase()
        val base = merged[key]
        merged[key] = if (base == null) {
            host
        } else {
            base.copy(
                template = base.template ?: host.template,
                subcommands = if (host.subcommands.isNotEmpty()) {
                    host.subcommands
                } else {
                    base.subcommands
                },
                source = host.source,
            )
        }
    }
    return merged.values.sortedBy { it.name }
}

internal fun buildSlashPalette(input: String, commands: List<SlashCommand>): SlashPalette? {
    val trimmed = input.trimStart()
    if (!trimmed.startsWith("/")) return null

    val hasSpace = trimmed.contains(" ")
    val commandName = trimmed.substringBefore(" ")
    val afterCommand = trimmed.substringAfter(" ", "").trimStart()
    val activeCommand = commands.firstOrNull {
        it.name.equals(commandName, ignoreCase = true)
    }

    if (!hasSpace) {
        val filtered = commands.filter {
            it.name.removePrefix("/").startsWith(
                commandName.removePrefix("/"),
                ignoreCase = true,
            )
        }
        if (filtered.isEmpty()) return null
        return SlashPalette(
            header = "COMMANDS · ${filtered.size}/${commands.size}",
            suggestions = filtered.map { command ->
                SlashSuggestion(
                    label = command.name,
                    description = command.description,
                    applyText = if (command.subcommands.isNotEmpty()) {
                        "${command.name} "
                    } else {
                        command.template ?: "${command.name} "
                    },
                )
            },
        )
    }

    if (activeCommand == null) return null
    val nested = afterCommand.contains(" ")
    if (!nested) {
        val filtered = activeCommand.subcommands.filter {
            it.name.startsWith(afterCommand, ignoreCase = true)
        }
        if (filtered.isEmpty()) return null
        return SlashPalette(
            header = "SUBCOMMANDS · ${activeCommand.name} · ${filtered.size}",
            suggestions = filtered.map { sub ->
                SlashSuggestion(
                    label = sub.name,
                    description = sub.description,
                    applyText = if (sub.template != null) {
                        "${activeCommand.name} ${sub.template}"
                    } else {
                        "${activeCommand.name} ${sub.name} "
                    },
                )
            },
        )
    }
    val parentName = afterCommand.substringBefore(" ")
    val nestedRest = afterCommand.substringAfter(" ").trimStart()
    if (nestedRest.contains(" ")) return null
    val parent = activeCommand.subcommands.firstOrNull {
        it.name.equals(parentName, ignoreCase = true)
    } ?: return null
    if (parent.subcommands.isEmpty()) return null
    val filtered = parent.subcommands.filter {
        it.name.startsWith(nestedRest, ignoreCase = true)
    }
    if (filtered.isEmpty()) return null
    return SlashPalette(
        header = "SUBCOMMANDS · ${activeCommand.name} ${parent.name} · ${filtered.size}",
        suggestions = filtered.map { sub ->
            SlashSuggestion(
                label = sub.name,
                description = sub.description,
                applyText = if (sub.template != null) {
                    "${activeCommand.name} ${parent.name} ${sub.template}"
                } else {
                    "${activeCommand.name} ${parent.name} ${sub.name} "
                },
            )
        },
    )
}

/** Loads the canonical host command catalog so commands, nested subcommands and tool commands autocomplete. */
internal fun fetchToolCommands(baseUrl: String, token: String): List<SlashCommand> {
    return try {
        val connection = URL("$baseUrl/api/v1/commands").openConnection() as HttpURLConnection
        connection.requestMethod = "GET"
        connection.setRequestProperty("Authorization", "Bearer $token")
        connection.connectTimeout = 3000
        connection.readTimeout = 8000
        try {
            if (connection.responseCode != 200) {
                emptyList()
            } else {
                val text = connection.inputStream.bufferedReader().use { it.readText() }
                val array = JSONObject(text).optJSONArray("commands") ?: return emptyList()
                (0 until array.length()).mapNotNull { index ->
                    val item = array.optJSONObject(index) ?: return@mapNotNull null
                    val name = item.optString("name").takeIf { it.isNotBlank() }
                        ?: return@mapNotNull null
                    SlashCommand(
                        name = name,
                        description = item.optString("description"),
                        template = if (!item.has("template") || item.isNull("template")) {
                            null
                        } else {
                            item.optString("template")
                        },
                        subcommands = parseSlashSubcommands(item.optJSONArray("subcommands")),
                        source = item.optString("source").ifBlank { "host" },
                    )
                }
            }
        } finally {
            connection.disconnect()
        }
    } catch (_: Exception) {
        emptyList()
    }
}

private fun parseSlashSubcommands(array: org.json.JSONArray?): List<SlashSubcommand> {
    if (array == null) return emptyList()
    return (0 until array.length()).mapNotNull { index ->
        val sub = array.optJSONObject(index) ?: return@mapNotNull null
        val subName = sub.optString("name").takeIf { it.isNotBlank() }
            ?: return@mapNotNull null
        SlashSubcommand(
            name = subName,
            description = sub.optString("description"),
            template = if (!sub.has("template") || sub.isNull("template")) {
                null
            } else {
                sub.optString("template")
            },
            subcommands = parseSlashSubcommands(sub.optJSONArray("subcommands")),
        )
    }
}

/** Runs a host-side slash command such as /memory status or /pb status. */
internal fun postServerCommand(baseUrl: String, token: String, command: String): String {
    val connection = URL("$baseUrl/api/v1/command").openConnection() as HttpURLConnection
    connection.requestMethod = "POST"
    connection.doOutput = true
    connection.setRequestProperty("Authorization", "Bearer $token")
    connection.setRequestProperty("Content-Type", "application/json")
    connection.connectTimeout = 5000
    connection.readTimeout = 600000
    try {
        val payload = JSONObject().put("command", command).toString()
        connection.outputStream.use { it.write(payload.toByteArray(Charsets.UTF_8)) }
        val code = connection.responseCode
        val stream = if (code in 200..299) connection.inputStream else connection.errorStream
        val text = stream?.bufferedReader()?.use { it.readText() }.orEmpty()
        val root = JSONObject(text.ifBlank { "{}" })
        if (code in 200..299) {
            return root.optString("output").ifBlank { "(no output)" }
        }
        throw IllegalStateException(
            root.optString("error").ifBlank { "Command failed (HTTP $code)" },
        )
    } finally {
        connection.disconnect()
    }
}
