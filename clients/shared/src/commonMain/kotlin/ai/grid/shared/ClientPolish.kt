package ai.grid.shared

/** Shared client-polish helpers used by Desktop and Android. */

enum class DiffLineKind { Add, Del, Hunk, Meta, Context, Empty }

data class DiffLine(
    val kind: DiffLineKind,
    val text: String,
    val sign: String,
    val body: String,
)

sealed interface MessageBlock {
    data class Text(val text: String) : MessageBlock
    data class Diff(val text: String, val lines: List<DiffLine>) : MessageBlock
}

data class SideChatContextItem(val role: String, val text: String)

private val ERROR_RE = Regex(
    """\b(?:error|failed|exception|traceback|blocked|denied|timed out)\b""",
    RegexOption.IGNORE_CASE,
)
private val TEST_RE = Regex(
    """\b(?:tests?|pytest|unittest|spec|verification)\b""",
    RegexOption.IGNORE_CASE,
)
private val FILE_RE = Regex(
    """\b[\w./\\-]+\.(?:py|ts|tsx|js|jsx|json|md|kt|java|css|html|sh|ps1|yml|yaml)\b""",
    RegexOption.IGNORE_CASE,
)
private val DIFF_RE = Regex(
    """```diff|^diff --git |^@@ """,
    RegexOption.MULTILINE,
)
private val DIFF_ADD_DEL_RE = Regex("""^[+-][^+-]""")

fun looksLikeUnifiedDiff(text: String): Boolean {
    val value = text
    if (value.trim().isEmpty()) return false
    val lines = value.split(Regex("\\r?\\n")).take(80)
    var markers = 0
    for (line in lines) {
        if (
            line.startsWith("diff --git ") ||
            line.startsWith("--- ") ||
            line.startsWith("+++ ") ||
            line.startsWith("@@ ") ||
            line.startsWith("@@@ ") ||
            DIFF_ADD_DEL_RE.containsMatchIn(line)
        ) {
            markers += 1
        }
    }
    return markers >= 2 && lines.any { line ->
        line.startsWith("@@ ") ||
            line.startsWith("@@@ ") ||
            line.startsWith("diff --git ") ||
            line.startsWith("--- ")
    }
}

fun classifyDiffLine(line: String): DiffLineKind {
    if (line.isEmpty()) return DiffLineKind.Empty
    if (
        line.startsWith("diff --git ") ||
        line.startsWith("index ") ||
        line.startsWith("--- ") ||
        line.startsWith("+++ ") ||
        line.startsWith("new file ") ||
        line.startsWith("deleted file ") ||
        line.startsWith("similarity index ") ||
        line.startsWith("rename ")
    ) {
        return DiffLineKind.Meta
    }
    if (line.startsWith("@@ ") || line.startsWith("@@@ ")) return DiffLineKind.Hunk
    if (line.startsWith("+")) return DiffLineKind.Add
    if (line.startsWith("-")) return DiffLineKind.Del
    return DiffLineKind.Context
}

fun parseDiffLines(text: String): List<DiffLine> {
    val lines = text.replace("\r\n", "\n").split("\n").toMutableList()
    if (lines.isNotEmpty() && lines.last().isEmpty()) lines.removeAt(lines.lastIndex)
    return lines.map { line ->
        val kind = classifyDiffLine(line)
        val sign = when (kind) {
            DiffLineKind.Add -> "+"
            DiffLineKind.Del -> "-"
            DiffLineKind.Hunk -> "@@"
            else -> " "
        }
        val body = when (kind) {
            DiffLineKind.Add, DiffLineKind.Del -> line.drop(1)
            else -> line
        }
        DiffLine(kind = kind, text = line, sign = sign, body = body)
    }
}

/**
 * Split assistant text into prose and fenced diff blocks (or treat a raw
 * unified diff as one diff block). Non-diff fenced code stays in text blocks.
 */
fun splitMessageBlocks(text: String): List<MessageBlock> {
    val normalized = text.replace("\r\n", "\n")
    if (normalized.isBlank()) return listOf(MessageBlock.Text(text))
    val lines = normalized.split("\n")
    val blocks = mutableListOf<MessageBlock>()
    val textBuffer = StringBuilder()
    fun flushText() {
        val value = textBuffer.toString().trim('\n')
        if (value.isNotBlank()) blocks.add(MessageBlock.Text(value))
        textBuffer.setLength(0)
    }
    var index = 0
    while (index < lines.size) {
        val line = lines[index]
        val trimmed = line.trimStart()
        if (trimmed.startsWith("```")) {
            val language = trimmed.removePrefix("```").trim().lowercase()
            val content = mutableListOf<String>()
            var end = index + 1
            while (end < lines.size && !lines[end].trimStart().startsWith("```")) {
                content.add(lines[end])
                end += 1
            }
            val body = content.joinToString("\n")
            val isDiffFence = language == "diff" || language == "patch" || language == "udiff"
            if (content.isNotEmpty() && (isDiffFence || looksLikeUnifiedDiff(body))) {
                flushText()
                blocks.add(MessageBlock.Diff(body, parseDiffLines(body)))
                index = if (end < lines.size) end + 1 else end
                continue
            }
        }
        textBuffer.append(line).append('\n')
        index += 1
    }
    flushText()
    if (blocks.size == 1 && blocks[0] is MessageBlock.Text && looksLikeUnifiedDiff(normalized)) {
        return listOf(MessageBlock.Diff(normalized, parseDiffLines(normalized)))
    }
    return blocks.ifEmpty { listOf(MessageBlock.Text(text)) }
}

/** Build the ephemeral side-chat context payload from visible chat items. */
fun buildSideChatContext(
    items: List<GridItem>,
    maxItems: Int = 40,
    maxChars: Int = 2400,
): List<SideChatContextItem> {
    val rows = mutableListOf<SideChatContextItem>()
    for (item in items.takeLast(maxItems)) {
        val role: String
        val text: String
        when (item) {
            is GridItem.User -> {
                role = "user"
                text = item.text
            }
            is GridItem.Assistant -> {
                role = "assistant"
                text = item.text
            }
            is GridItem.Tool -> {
                role = "tool:${item.name}"
                text = item.result ?: item.args
            }
            is GridItem.Note -> {
                role = "note"
                text = item.text
            }
            else -> continue
        }
        if (text.isBlank()) continue
        rows.add(SideChatContextItem(role, text.trim().take(maxChars)))
    }
    return rows
}

fun suggestNextPrompt(
    items: List<GridItem>,
    input: String,
    running: Boolean,
    hasAttachments: Boolean,
    paletteOpen: Boolean,
): String {
    if (running || input.trim().isNotEmpty() || hasAttachments || paletteOpen) return ""
    if (items.any { it is GridItem.Approval && !it.resolved }) return ""

    val lastAssistantIndex = items.indexOfLast { it is GridItem.Assistant }
    if (lastAssistantIndex < 0) return ""
    val afterAssistant = items.drop(lastAssistantIndex + 1)
    if (afterAssistant.any { it is GridItem.User || it is GridItem.Approval }) return ""
    val assistant = items[lastAssistantIndex] as GridItem.Assistant
    val text = assistant.text.trim()
    val lastTool = afterAssistant.asReversed().firstOrNull {
        it is GridItem.Tool && !it.result.isNullOrEmpty()
    } as? GridItem.Tool
    val haystack = "$text\n${lastTool?.result.orEmpty()}"
    if (text.isEmpty() && lastTool == null) return ""

    return when {
        ERROR_RE.containsMatchIn(haystack) -> "Fix the error above and explain the cause"
        DIFF_RE.containsMatchIn(haystack) -> "Review this diff and summarize the key changes"
        TEST_RE.containsMatchIn(haystack) -> "Run the tests and report the results"
        FILE_RE.containsMatchIn(haystack) -> "Review the changes and list any follow-ups"
        lastTool != null -> "Explain the key findings from the tool output above"
        else -> "Summarize the key findings and suggest the next step"
    }
}
