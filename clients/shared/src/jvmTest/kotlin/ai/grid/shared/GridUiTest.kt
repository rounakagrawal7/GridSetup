package ai.grid.shared

import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertIs
import kotlin.test.assertNull
import kotlin.test.assertTrue

class GridUiTest {
    @Test
    fun parsesTables() {
        val node = parseGridUi(
            """
            {
              "type": "table",
              "columns": ["Host", "Status"],
              "rows": [["db.internal", "up"], ["cache.internal", "down"]]
            }
            """.trimIndent()
        )

        val table = assertIs<GridUiNode.Table>(node)
        assertEquals(listOf("Host", "Status"), table.columns)
        assertEquals(2, table.rows.size)
        assertEquals("down", table.rows[1][1])
    }

    @Test
    fun parsesCardsWithKeyValueChildren() {
        val node = parseGridUi(
            """
            {
              "type": "card",
              "title": "System",
              "subtitle": "Host snapshot",
              "children": [
                {
                  "type": "keyValue",
                  "items": [
                    {"label": "OS", "value": "Windows"},
                    {"label": "Arch", "value": "x64"}
                  ]
                }
              ]
            }
            """.trimIndent()
        )

        val card = assertIs<GridUiNode.Card>(node)
        assertEquals("System", card.title)
        assertEquals(1, card.children.size)
        val values = assertIs<GridUiNode.KeyValue>(card.children.first())
        assertEquals("OS", values.items.first().label)
        assertEquals("x64", values.items.last().value)
    }

    @Test
    fun unknownComponentsStayRenderable() {
        val node = parseGridUi("""{"type":"chart","series":[]}""")
        val unknown = assertIs<GridUiNode.Unknown>(node)
        assertEquals("chart", unknown.type)
    }

    @Test
    fun malformedInputReturnsNull() {
        assertNull(parseGridUi("not json"))
    }

    @Test
    fun artifactHasSensibleDefaults() {
        val node = parseGridUi("""{"type":"artifact","path":"refs/rea/report.md"}""")
        val artifact = assertIs<GridUiNode.Artifact>(node)
        assertTrue(artifact.path.endsWith("report.md"))
        assertEquals("Open", artifact.label)
        assertEquals("file", artifact.kind)
    }
}
