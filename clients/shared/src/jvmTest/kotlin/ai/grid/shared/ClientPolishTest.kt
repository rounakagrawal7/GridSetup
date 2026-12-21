package ai.grid.shared

import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertIs
import kotlin.test.assertTrue

class ClientPolishTest {
    private val diffText = """
        Updated the parser:

        ```diff
        --- a/demo.py
        +++ b/demo.py
        @@ -1 +1 @@
        -old line
        +new line
        ```

        The change is ready.
    """.trimIndent()

    @Test
    fun detectsAndClassifiesUnifiedDiffs() {
        assertTrue(looksLikeUnifiedDiff(diffText))
        assertFalse(looksLikeUnifiedDiff("plain answer with a + sign"))

        val lines = parseDiffLines(
            "--- a/demo.py\n+++ b/demo.py\n@@ -1 +1 @@\n-old line\n+new line\n context"
        )
        assertEquals(DiffLineKind.Meta, lines[0].kind)
        assertEquals(DiffLineKind.Hunk, lines[2].kind)
        assertEquals(DiffLineKind.Del, lines[3].kind)
        assertEquals("-", lines[3].sign)
        assertEquals("old line", lines[3].body)
        assertEquals(DiffLineKind.Add, lines[4].kind)
        assertEquals("new line", lines[4].body)
        assertEquals(DiffLineKind.Context, lines[5].kind)
    }

    @Test
    fun splitsFencedDiffsFromProse() {
        val blocks = splitMessageBlocks(diffText)
        assertEquals(3, blocks.size)
        val first = assertIs<MessageBlock.Text>(blocks[0])
        assertTrue(first.text.contains("Updated the parser"))
        val diff = assertIs<MessageBlock.Diff>(blocks[1])
        assertTrue(diff.lines.any { it.kind == DiffLineKind.Add && it.body == "new line" })
        assertTrue(diff.lines.any { it.kind == DiffLineKind.Del && it.body == "old line" })
        val last = assertIs<MessageBlock.Text>(blocks[2])
        assertTrue(last.text.contains("The change is ready"))
    }

    @Test
    fun plainTextAndRawUnifiedDiffStayRenderable() {
        val plain = splitMessageBlocks("hello\nworld")
        assertEquals(1, plain.size)
        assertEquals("hello\nworld", assertIs<MessageBlock.Text>(plain.single()).text)

        val raw = splitMessageBlocks("--- a/x\n+++ b/x\n@@ -1 +1 @@\n-a\n+b")
        val diff = assertIs<MessageBlock.Diff>(raw.single())
        assertEquals(5, diff.lines.size)
    }

    @Test
    fun sideChatContextUsesVisibleItemsAndBounds() {
        val items = mutableListOf<GridItem>()
        repeat(45) { items.add(GridItem.Note("note-$it")) }
        items.add(GridItem.User("question"))
        items.add(GridItem.Assistant("msg-side", "answer"))
        items.add(GridItem.Tool("call-1", "read_file", "a.py", "x".repeat(3000)))
        items.add(GridItem.Approval("apr-1", "delete_file", "x", "dangerous"))

        val context = buildSideChatContext(items, maxItems = 4, maxChars = 2400)
        assertEquals(3, context.size)
        assertEquals("question", context[0].text)
        assertEquals("assistant", context[1].role)
        assertEquals("tool:read_file", context[2].role)
        assertEquals(2400, context[2].text.length)
    }

    @Test
    fun nextPromptSuggestionsFollowTheLastAssistantTurn() {
        val items = mutableListOf<GridItem>(
            GridItem.User("rename old to new"),
            GridItem.Assistant("msg-1", diffText),
        )
        assertEquals(
            "Review this diff and summarize the key changes",
            suggestNextPrompt(items, "", running = false, hasAttachments = false, paletteOpen = false),
        )
        assertEquals("", suggestNextPrompt(items, "typing", false, false, false))
        assertEquals("", suggestNextPrompt(items, "", true, false, false))
        assertEquals("", suggestNextPrompt(items, "", false, true, false))
        assertEquals("", suggestNextPrompt(items, "", false, false, true))

        val failed = mutableListOf<GridItem>(
            GridItem.Assistant("msg-2", "The command failed with an error."),
        )
        assertEquals(
            "Fix the error above and explain the cause",
            suggestNextPrompt(failed, "", false, false, false),
        )

        val withTool = mutableListOf<GridItem>(
            GridItem.Assistant("msg-3", "Done."),
            GridItem.Tool("c1", "system_info", "", "OS: Windows"),
        )
        assertEquals(
            "Explain the key findings from the tool output above",
            suggestNextPrompt(withTool, "", false, false, false),
        )
    }

    @Test
    fun pendingApprovalSuppressesSuggestion() {
        val items = mutableListOf<GridItem>(
            GridItem.Assistant("msg-4", "I need permission."),
            GridItem.Approval("apr-1", "run_command", "ls", "dangerous"),
        )
        assertEquals("", suggestNextPrompt(items, "", false, false, false))
        val resolved = mutableListOf<GridItem>(
            GridItem.Assistant("msg-4", "I need permission."),
            GridItem.Approval("apr-1", "run_command", "ls", "dangerous", resolved = true),
        )
        assertEquals("", suggestNextPrompt(resolved, "", false, false, false))
    }
}
