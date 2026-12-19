package ai.grid.shared

import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertIs
import kotlin.test.assertTrue

class ConversationReducerTest {
    @Test
    fun toolEventsUpdateActivityAndResult() {
        val items = mutableListOf<GridItem>()
        items.add(GridItem.Activity())
        reduceGridEvent(items, GridEvent.ToolStarted("call-1", "get_cwd"))
        reduceGridEvent(items, GridEvent.ToolArgs("call-1", "detail"))
        reduceGridEvent(items, GridEvent.ToolResult("call-1", "C:\\work"))

        val tool = items.filterIsInstance<GridItem.Tool>().single()
        assertEquals("detail", tool.args)
        assertEquals("C:\\work", tool.result)
        val activity = items.filterIsInstance<GridItem.Activity>().single()
        assertEquals(1, activity.reads)
        assertEquals(1, activity.total)
    }

    @Test
    fun statsFinishActivityAndDecorateAssistant() {
        val items = mutableListOf<GridItem>()
        reduceGridEvent(items, GridEvent.MessageStarted("msg-1"))
        reduceGridEvent(items, GridEvent.TextDelta("msg-1", "hello"))
        val effects = reduceGridEvent(
            items,
            GridEvent.Stats(
                durationMs = 1200,
                inputTokens = 30,
                outputTokens = 10,
                totalTokens = 40,
                model = "local-model",
                toolCalls = 1,
                estimated = false,
            ),
            currentAssistantId = "msg-1",
        )

        val assistant = items.filterIsInstance<GridItem.Assistant>().single()
        assertEquals("hello", assistant.text)
        assertEquals(1200, assistant.durationMs.toInt())
        assertEquals(40, assistant.tokens)
        assertEquals(40, effects.totalTokensDelta)
        assertEquals("local-model", effects.model)
        assertTrue(items.none { it is GridItem.Activity })
    }

    @Test
    fun uiAttachesToMatchingTool() {
        val items = mutableListOf<GridItem>()
        reduceGridEvent(items, GridEvent.ToolStarted("call-1", "system_info"))
        reduceGridEvent(
            items,
            GridEvent.Ui(
                surfaceId = "surface-1",
                toolCallId = "call-1",
                artifactPath = "",
                artifactKind = "",
                fallback = "fallback",
                root = """{"type":"table","columns":["a"],"rows":[["b"]]}""",
            ),
        )

        val tool = items.filterIsInstance<GridItem.Tool>().single()
        assertEquals("surface-1", tool.surfaceId)
        assertIs<GridUiNode.Table>(parseGridUi(tool.uiRoot!!))
    }

    @Test
    fun richReaSuppressesDuplicateArtifact() {
        val items = mutableListOf<GridItem>()
        reduceGridEvent(items, GridEvent.ToolStarted("call-1", "rea"))
        reduceGridEvent(
            items,
            GridEvent.Ui(
                surfaceId = "surface-1",
                toolCallId = "call-1",
                artifactPath = "refs/rea/report.md",
                artifactKind = "markdown",
                fallback = "report",
                root = """{"type":"markdown","text":"report"}""",
            ),
        )
        reduceGridEvent(items, GridEvent.Artifact("refs/rea/report.md", "markdown"))

        assertTrue(items.none { it is GridItem.Artifact })
    }

    @Test
    fun steeringAndApprovalResolutionUpdateItems() {
        val items = mutableListOf<GridItem>()
        reduceGridEvent(items, GridEvent.ApprovalRequired("apr-1", "delete_file", "x", "dangerous"))
        val pendingEffects = reduceGridEvent(items, GridEvent.SteerQueued("steer-1", "focus"))
        assertEquals("Steering queued", pendingEffects.status)
        val appliedEffects = reduceGridEvent(
            items,
            GridEvent.SteerApplied(listOf("focus")),
        )
        assertEquals("Running with steering", appliedEffects.status)
        val resolvedEffects = reduceGridEvent(
            items,
            GridEvent.ApprovalResolved("apr-1", "approve"),
        )
        assertEquals("Running", resolvedEffects.status)
        assertTrue(items.filterIsInstance<GridItem.Approval>().single().resolved)
        assertTrue(items.filterIsInstance<GridItem.Note>().any { it.text.contains("focus") })
    }

    @Test
    fun errorFinishesActivityAndAddsError() {
        val items = mutableListOf<GridItem>()
        reduceGridEvent(items, GridEvent.ToolStarted("call-1", "get_cwd"))
        val effects = reduceGridEvent(items, GridEvent.Error("boom"))

        assertTrue(effects.error)
        assertTrue(effects.clearAssistant)
        assertEquals("Error", effects.status)
        assertIs<GridItem.Error>(items.last())
    }
}
