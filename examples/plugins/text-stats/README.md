# Text Stats plugin

A bundled example tool plugin for GRID. It is pure computation: no filesystem,
network, subprocess or shell access is requested (and the tool worker blocks
those operations).

Install it from the catalog (`catalog import grid-text-stats`), the Web
**Settings → Plugins** catalog, or `POST /api/v1/plugins/catalog/import`. It is
installed disabled by default; enable it explicitly and then call the
`plugin_text_stats` tool in chat or run it from the Plugins card.
