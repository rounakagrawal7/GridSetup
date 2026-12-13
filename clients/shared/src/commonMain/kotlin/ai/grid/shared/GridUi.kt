package ai.grid.shared

import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive

/**
 * Native model for GRID's constrained server-driven UI (the `grid.ui` event).
 *
 * The payload is a JSON component tree, never HTML or JavaScript. Clients can
 * render the known nodes and fall back to the event's plain-text fallback for
 * anything newer than they understand.
 */
sealed interface GridUiNode {
    data class Card(
        val title: String,
        val subtitle: String,
        val tone: String,
        val children: List<GridUiNode>,
    ) : GridUiNode

    data class Markdown(val text: String) : GridUiNode
    data class KeyValue(val items: List<GridUiItem>) : GridUiNode
    data class Table(
        val columns: List<String>,
        val rows: List<List<String>>,
    ) : GridUiNode

    data class Artifact(
        val path: String,
        val label: String,
        val kind: String,
    ) : GridUiNode

    data class Unknown(val type: String) : GridUiNode
}

data class GridUiItem(val label: String, val value: String)

fun parseGridUi(root: String): GridUiNode? {
    val node = runCatching {
        Json.parseToJsonElement(root).jsonObject
    }.getOrNull() ?: return null
    return parseGridUiNode(node)
}

private fun parseGridUiNode(node: JsonObject): GridUiNode {
    return when (val type = node.string("type")) {
        "card" -> GridUiNode.Card(
            title = node.string("title"),
            subtitle = node.string("subtitle"),
            tone = node.string("tone"),
            children = node.objects("children").map(::parseGridUiNode),
        )
        "markdown" -> GridUiNode.Markdown(node.string("text"))
        "keyValue" -> GridUiNode.KeyValue(
            node.objects("items").mapNotNull { item ->
                val label = item.string("label")
                if (label.isBlank()) {
                    null
                } else {
                    GridUiItem(label, item.string("value"))
                }
            }
        )
        "table" -> GridUiNode.Table(
            columns = node.strings("columns"),
            rows = node.arrays("rows").map { row ->
                row.mapNotNull { cell ->
                    (cell as? JsonPrimitive)?.contentOrNull
                }
            },
        )
        "artifact" -> GridUiNode.Artifact(
            path = node.string("path"),
            label = node.string("label").ifBlank { "Open" },
            kind = node.string("kind").ifBlank { "file" },
        )
        else -> GridUiNode.Unknown(type.ifBlank { "unknown" })
    }
}

private fun JsonObject.string(key: String): String =
    this[key]?.jsonPrimitive?.contentOrNull ?: ""

private fun JsonObject.objects(key: String): List<JsonObject> =
    (this[key] as? JsonArray)
        ?.mapNotNull { it as? JsonObject }
        ?: emptyList()

private fun JsonObject.arrays(key: String): List<JsonArray> =
    (this[key] as? JsonArray)
        ?.mapNotNull { it as? JsonArray }
        ?: emptyList()

private fun JsonObject.strings(key: String): List<String> =
    (this[key] as? JsonArray)
        ?.mapNotNull { (it as? JsonPrimitive)?.contentOrNull }
        ?: emptyList()
