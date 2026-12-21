package ai.grid.android

import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertTrue

class SlashPaletteTest {
    private val toolCommands = listOf(
        SlashCommand(
            name = "/rea",
            description = "Authorized teardown",
            template = "/rea ",
            subcommands = listOf(
                SlashSubcommand("authorized", "One-off authorization", "authorized "),
                SlashSubcommand("authorize", "Add a host", "authorize "),
                SlashSubcommand("revoke", "Remove a host", "revoke "),
                SlashSubcommand("list", "List authorized hosts"),
                SlashSubcommand("status", "Show REA status"),
                SlashSubcommand("help", "Show REA help"),
            ),
        ),
        SlashCommand("/satellite", "Satellite tracking", template = "/satellite "),
        SlashCommand("/read_file", "Read a file", template = "/read_file "),
    )

    private fun palette(input: String): SlashPalette? =
        buildSlashPalette(input, mergeSlashCommands(APP_COMMANDS, toolCommands))

    @Test
    fun plainTextHasNoPalette() {
        assertNull(palette("hello"))
        assertNull(palette(""))
    }

    @Test
    fun slashFiltersCommands() {
        val result = assertNotNull(palette("/re"))
        assertTrue(result.header.startsWith("COMMANDS"))
        assertEquals(listOf("/rea", "/read_file", "/ref"), result.suggestions.map { it.label })
    }

    @Test
    fun commandWithSubcommandsAppliesTrailingSpace() {
        val result = assertNotNull(palette("/rea"))
        val rea = result.suggestions.first { it.label == "/rea" }
        assertEquals("/rea ", rea.applyText)
    }

    @Test
    fun subcommandsAreFilteredAndTemplated() {
        val result = assertNotNull(palette("/rea "))
        assertEquals("SUBCOMMANDS · /rea · 6", result.header)
        val authorized = result.suggestions.first { it.label == "authorized" }
        assertEquals("/rea authorized ", authorized.applyText)
    }

    @Test
    fun subcommandFilterNarrowsResults() {
        val result = assertNotNull(palette("/rea rev"))
        assertEquals(listOf("revoke"), result.suggestions.map { it.label })
        assertEquals("/rea revoke ", result.suggestions.single().applyText)
    }

    @Test
    fun argsAfterSubcommandHideThePalette() {
        assertNull(palette("/rea authorized https://example.com"))
        assertNull(palette("/memory status extra"))
    }

    @Test
    fun appSubcommandsSurviveMerge() {
        val result = assertNotNull(palette("/memory "))
        assertEquals("SUBCOMMANDS · /memory · 12", result.header)
        val labels = result.suggestions.map { it.label }
        assertEquals(
            listOf(
                "status", "list", "search", "profile", "add", "forget",
                "forget-item", "edit", "tombstones", "build-profile",
                "clear-profile", "clear",
            ),
            labels,
        )
        val add = result.suggestions.first { it.label == "add" }
        assertEquals("/memory add ", add.applyText)
    }

    @Test
    fun memorySubcommandFilterNarrowsResults() {
        val result = assertNotNull(palette("/memory forget-i"))
        assertEquals(listOf("forget-item"), result.suggestions.map { it.label })
        assertEquals("/memory forget-item ", result.suggestions.single().applyText)
    }

    @Test
    fun securityCommandAndSubcommandsAreAvailable() {
        val command = assertNotNull(palette("/sec"))
        assertTrue(command.suggestions.any { it.label == "/security" })
        val result = assertNotNull(palette("/security "))
        assertEquals("SUBCOMMANDS · /security · 6", result.header)
        val trusted = result.suggestions.first { it.label == "trusted_local" }
        assertEquals("/security trusted_local ", trusted.applyText)
        val filtered = assertNotNull(palette("/security rem"))
        assertEquals(listOf("remove"), filtered.suggestions.map { it.label })
    }

    @Test
    fun subagentsCommandAndSubcommandsAreAvailable() {
        val command = assertNotNull(palette("/sub"))
        assertTrue(command.suggestions.any { it.label == "/subagents" })
        val result = assertNotNull(palette("/subagents "))
        assertEquals("SUBCOMMANDS · /subagents · 4", result.header)
        val run = result.suggestions.first { it.label == "run" }
        assertEquals("/subagents run ", run.applyText)
        val filtered = assertNotNull(palette("/subagents ro"))
        assertEquals(listOf("roles"), filtered.suggestions.map { it.label })
    }

    @Test
    fun browserCommandAndSubcommandsAreAvailable() {
        val command = assertNotNull(palette("/brow"))
        assertTrue(command.suggestions.any { it.label == "/browser" })
        val result = assertNotNull(palette("/browser "))
        assertEquals("SUBCOMMANDS · /browser · 22", result.header)
        val fill = result.suggestions.first { it.label == "fill" }
        assertEquals("/browser fill ", fill.applyText)
        val filtered = assertNotNull(palette("/browser scre"))
        assertEquals(listOf("screenshot"), filtered.suggestions.map { it.label })
    }

    @Test
    fun voiceCommandAndSubcommandsAreAvailable() {
        val command = assertNotNull(palette("/voi"))
        assertTrue(command.suggestions.any { it.label == "/voice" })
        val result = assertNotNull(palette("/voice "))
        assertEquals("SUBCOMMANDS · /voice · 9", result.header)
        val auto = result.suggestions.first { it.label == "auto" }
        assertEquals("/voice auto ", auto.applyText)
        val gender = result.suggestions.first { it.label == "gender" }
        assertEquals("/voice gender ", gender.applyText)
        val filtered = assertNotNull(palette("/voice spe"))
        assertEquals(listOf("speak"), filtered.suggestions.map { it.label })
    }

    @Test
    fun serverSubcommandsFillAppCommandsWithoutTheirs() {
        val result = assertNotNull(palette("/rea "))
        assertTrue(result.suggestions.any { it.label == "authorized" })
    }

    @Test
    fun mergingDeduplicatesToolNames() {
        val merged = mergeSlashCommands(APP_COMMANDS, toolCommands)
        assertEquals(merged.size, merged.map { it.name.lowercase() }.distinct().size)
        val rea = merged.first { it.name == "/rea" }
        assertEquals("Authorized passive teardown: /rea authorized <url>", rea.description)
        assertEquals(6, rea.subcommands.size)
    }

    @Test
    fun pluginsCommandIsServerRoutedWithSubcommands() {
        assertTrue("/plugins" in SERVER_COMMANDS)
        val catalog = mergeSlashCommands(
            APP_COMMANDS,
            listOf(
                SlashCommand(
                    name = "/plugins",
                    description = "Local plugins",
                    subcommands = listOf(
                        SlashSubcommand("list", "List installed plugins"),
                        SlashSubcommand("run", "Run a tool plugin", "run "),
                    ),
                    source = "host",
                )
            ),
        )
        val palette = assertNotNull(buildSlashPalette("/plugins ", catalog))
        assertTrue(palette.suggestions.any { it.label == "run" })
        assertEquals(
            "/plugins run ",
            palette.suggestions.first { it.label == "run" }.applyText,
        )
    }

    @Test
    fun hostSubcommandsOverrideStaleClientLists() {
        val host = listOf(
            SlashCommand(
                name = "/memory",
                description = "Host memory",
                subcommands = listOf(
                    SlashSubcommand("status", "Status"),
                    SlashSubcommand("context", "Context breakdown"),
                ),
                source = "host",
            )
        )
        val merged = mergeSlashCommands(APP_COMMANDS, host)
        val memory = merged.first { it.name == "/memory" }
        assertEquals(listOf("status", "context"), memory.subcommands.map { it.name })
    }

    @Test
    fun nestedSubcommandsAutocomplete() {
        val catalog = mergeSlashCommands(
            APP_COMMANDS,
            listOf(
                SlashCommand(
                    name = "/life",
                    description = "Life",
                    subcommands = listOf(
                        SlashSubcommand(
                            name = "goal",
                            description = "Goal controls",
                            subcommands = listOf(
                                SlashSubcommand("add", "Add a goal", "add "),
                                SlashSubcommand("done", "Complete a goal", "done "),
                            ),
                        )
                    ),
                    source = "host",
                )
            ),
        )
        val nested = assertNotNull(buildSlashPalette("/life goal ", catalog))
        assertEquals(listOf("add", "done"), nested.suggestions.map { it.label })
        assertEquals("/life goal add ", nested.suggestions.first().applyText)
        val filtered = assertNotNull(buildSlashPalette("/life goal d", catalog))
        assertEquals(listOf("done"), filtered.suggestions.map { it.label })
        assertNull(buildSlashPalette("/life goal add task", catalog))
    }
}
