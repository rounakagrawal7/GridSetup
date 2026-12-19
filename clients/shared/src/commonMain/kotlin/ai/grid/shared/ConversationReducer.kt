package ai.grid.shared

/**
 * Conversation items shared by the desktop and Android clients.
 *
 * The clients still own their Compose state, but the event-to-item reduction
 * lives here so tool cards, assistant streaming, UI surfaces and activity
 * counters cannot drift between platforms.
 */
sealed interface GridItem {
    data class User(val text: String) : GridItem

    data class Assistant(
        val id: String,
        val text: String,
        val durationMs: Long = 0,
        val tokens: Int = 0,
        val estimated: Boolean = false,
    ) : GridItem

    data class Tool(
        val callId: String,
        val name: String,
        val args: String,
        val result: String?,
        val uiRoot: String? = null,
        val surfaceId: String = "",
    ) : GridItem

    data class Artifact(val path: String) : GridItem

    data class Ui(
        val surfaceId: String,
        val root: String,
        val fallback: String = "",
        val artifactPath: String = "",
    ) : GridItem

    data class Activity(
        val commands: Int = 0,
        val edits: Int = 0,
        val reads: Int = 0,
        val thoughts: Int = 0,
        val tools: Int = 0,
        val running: Boolean = true,
    ) : GridItem {
        val total: Int get() = commands + edits + reads + tools
    }

    data class Approval(
        val id: String,
        val tool: String,
        val input: String,
        val risk: String,
        val resolved: Boolean = false,
    ) : GridItem

    data class Error(val message: String) : GridItem
    data class Note(val text: String) : GridItem
    data class System(val message: String) : GridItem
}

enum class GridToolKind { Command, Edit, Read, Tool }

fun gridToolKind(name: String): GridToolKind = when (name.lowercase()) {
    "run_command", "run_code" -> GridToolKind.Command
    "write_file", "delete_file", "create_directory", "save_skill", "delete_skill",
    "memory_add" -> GridToolKind.Edit
    "read_file", "document_read", "file_search", "list_directory", "get_cwd",
    "ref_read", "skill_read", "skill_search", "list_skills",
    "memory_recall", "memory_status", "db_query", "db_analytics" ->
        GridToolKind.Read
    else -> GridToolKind.Tool
}

/**
 * Side effects of one event that are not part of the item list.
 *
 * The UI applies these to its thread/status/token state. Nullable fields mean
 * "leave unchanged"; counters are deltas.
 */
data class GridEventEffects(
    val threadId: String? = null,
    val status: String? = null,
    val assistantId: String? = null,
    val clearAssistant: Boolean = false,
    val totalTokensDelta: Int = 0,
    val lastLatency: Long? = null,
    val lastTokens: Int? = null,
    val runCountDelta: Int = 0,
    val model: String? = null,
    val finished: Boolean = false,
    val error: Boolean = false,
)

fun activityIndex(items: List<GridItem>): Int =
    items.indexOfLast { it is GridItem.Activity }

fun addDuringRun(items: MutableList<GridItem>, item: GridItem) {
    val index = activityIndex(items)
    if (index >= 0) items.add(index, item) else items.add(item)
}

fun recordTool(items: MutableList<GridItem>, name: String) {
    val index = activityIndex(items)
    if (index < 0) return
    val activity = items[index] as GridItem.Activity
    items[index] = when (gridToolKind(name)) {
        GridToolKind.Command -> activity.copy(
            commands = activity.commands + 1,
            thoughts = activity.thoughts + 1,
        )
        GridToolKind.Edit -> activity.copy(
            edits = activity.edits + 1,
            thoughts = activity.thoughts + 1,
        )
        GridToolKind.Read -> activity.copy(
            reads = activity.reads + 1,
            thoughts = activity.thoughts + 1,
        )
        GridToolKind.Tool -> activity.copy(
            tools = activity.tools + 1,
            thoughts = activity.thoughts + 1,
        )
    }
}

fun finishActivity(items: MutableList<GridItem>) {
    val index = activityIndex(items)
    if (index < 0) return
    val activity = items[index] as GridItem.Activity
    if (activity.total == 0) {
        items.removeAt(index)
    } else if (activity.running) {
        items[index] = activity.copy(running = false)
    }
}

/**
 * Apply one AG-UI event to the shared item list.
 *
 * The caller passes its current assistant id so the stats event lands on the
 * right message, then applies [GridEventEffects] to its local UI state.
 */
fun reduceGridEvent(
    items: MutableList<GridItem>,
    event: GridEvent,
    currentAssistantId: String? = null,
): GridEventEffects = when (event) {
    is GridEvent.RunStarted -> {
        GridEventEffects(
            threadId = event.threadId,
            status = "Running ${event.runId.take(10)}",
            clearAssistant = true,
        )
    }

    is GridEvent.StepStarted -> GridEventEffects(status = "Step: ${event.name}")
    is GridEvent.StepFinished -> GridEventEffects(status = "Working")

    is GridEvent.MessageStarted -> {
        if (items.none { it is GridItem.Assistant && it.id == event.messageId }) {
            items.add(GridItem.Assistant(event.messageId, ""))
        }
        GridEventEffects(assistantId = event.messageId)
    }

    is GridEvent.TextDelta -> {
        val index = items.indexOfLast {
            it is GridItem.Assistant && it.id == event.messageId
        }
        if (index >= 0) {
            val old = items[index] as GridItem.Assistant
            items[index] = old.copy(text = old.text + event.delta)
        } else {
            items.add(GridItem.Assistant(event.messageId, event.delta))
        }
        GridEventEffects(assistantId = event.messageId)
    }

    is GridEvent.MessageFinished -> GridEventEffects()

    is GridEvent.ToolStarted -> {
        addDuringRun(items, GridItem.Tool(event.callId, event.name, "", null))
        recordTool(items, event.name)
        GridEventEffects()
    }

    is GridEvent.ToolArgs -> {
        val index = items.indexOfLast {
            it is GridItem.Tool && it.callId == event.callId
        }
        if (index >= 0) {
            val old = items[index] as GridItem.Tool
            items[index] = old.copy(args = old.args + event.delta)
        }
        GridEventEffects()
    }

    is GridEvent.ToolEnded -> GridEventEffects()

    is GridEvent.ToolResult -> {
        val index = items.indexOfLast {
            it is GridItem.Tool && it.callId == event.callId
        }
        if (index >= 0) {
            val old = items[index] as GridItem.Tool
            items[index] = old.copy(result = event.content)
        }
        GridEventEffects()
    }

    is GridEvent.Activity -> GridEventEffects(status = event.activityType)

    is GridEvent.Artifact -> {
        val richRea = items.any {
            it is GridItem.Tool && it.name == "rea" && it.uiRoot != null
        }
        if (!richRea) addDuringRun(items, GridItem.Artifact(event.path))
        GridEventEffects()
    }

    is GridEvent.ApprovalRequired -> {
        addDuringRun(
            items,
            GridItem.Approval(
                id = event.approvalId,
                tool = event.tool,
                input = event.input,
                risk = event.risk,
            ),
        )
        GridEventEffects(status = "Awaiting approval")
    }

    is GridEvent.ApprovalResolved -> {
        val index = items.indexOfLast {
            it is GridItem.Approval && it.id == event.approvalId
        }
        if (index >= 0) {
            val old = items[index] as GridItem.Approval
            items[index] = old.copy(resolved = true)
        }
        val pending = items.any { it is GridItem.Approval && !it.resolved }
        GridEventEffects(
            status = if (pending) "Awaiting approval" else "Running",
        )
    }

    is GridEvent.SteerQueued -> {
        addDuringRun(
            items,
            GridItem.Note(
                if (event.text.isNotBlank()) {
                    "Steering queued \u2014 ${event.text}"
                } else {
                    "Steering queued."
                }
            ),
        )
        GridEventEffects(status = "Steering queued")
    }

    is GridEvent.SteerApplied -> {
        val joined = event.texts.joinToString(" \u00b7 ")
        addDuringRun(
            items,
            GridItem.Note(
                if (joined.isNotBlank()) "Steering applied: $joined"
                else "Steering applied."
            ),
        )
        GridEventEffects(status = "Running with steering")
    }

    is GridEvent.RunResumed -> GridEventEffects(
        status = "Resumed run",
        clearAssistant = true,
    )

    is GridEvent.Stats -> {
        finishActivity(items)
        val index = items.indexOfLast { item ->
            item is GridItem.Assistant &&
                (currentAssistantId == null || item.id == currentAssistantId)
        }
        if (index >= 0) {
            val old = items[index] as GridItem.Assistant
            items[index] = old.copy(
                durationMs = event.durationMs,
                tokens = event.totalTokens,
                estimated = event.estimated,
            )
        }
        GridEventEffects(
            totalTokensDelta = event.totalTokens,
            lastLatency = event.durationMs,
            lastTokens = event.totalTokens,
            runCountDelta = 1,
            model = event.model.ifBlank { null },
        )
    }

    is GridEvent.Ui -> {
        if (event.root.isBlank()) {
            GridEventEffects()
        } else if (event.toolCallId.isNotBlank()) {
            val index = items.indexOfLast {
                it is GridItem.Tool && it.callId == event.toolCallId
            }
            if (index >= 0) {
                val old = items[index] as GridItem.Tool
                items[index] = old.copy(
                    uiRoot = event.root,
                    surfaceId = event.surfaceId,
                )
            } else {
                addDuringRun(
                    items,
                    GridItem.Ui(
                        surfaceId = event.surfaceId,
                        root = event.root,
                        artifactPath = event.artifactPath,
                        fallback = event.fallback,
                    ),
                )
            }
            GridEventEffects()
        } else {
            if (event.artifactPath.isNotBlank()) {
                val artifactIndex = items.indexOfLast {
                    it is GridItem.Artifact && it.path == event.artifactPath
                }
                if (artifactIndex >= 0) items.removeAt(artifactIndex)
            }
            addDuringRun(
                items,
                GridItem.Ui(
                    surfaceId = event.surfaceId,
                    root = event.root,
                    artifactPath = event.artifactPath,
                    fallback = event.fallback,
                ),
            )
            GridEventEffects()
        }
    }

    is GridEvent.Custom -> GridEventEffects()

    is GridEvent.RunFinished -> {
        finishActivity(items)
        GridEventEffects(status = "Ready", clearAssistant = true, finished = true)
    }

    is GridEvent.Error -> {
        finishActivity(items)
        items.add(GridItem.Error(event.message))
        GridEventEffects(status = "Error", clearAssistant = true, error = true)
    }

    is GridEvent.Other -> GridEventEffects()
}
