export interface SlashSub {
  name: string;
  description: string;
  template?: string;
}

export interface SlashCommand {
  name: string;
  description: string;
  subcommands?: SlashSub[];
}

export const SLASH_COMMANDS: SlashCommand[] = [
  {
    name: "/help",
    description: "Show Command Deck and host command reference",
  },
  {
    name: "/new",
    description: "Start a new thread",
  },
  {
    name: "/clear",
    description: "Clear the current conversation view",
  },
  {
    name: "/voice",
    description: "Local voice/TTS and voice selection",
    subcommands: [
      { name: "status", description: "Engine, voice, playback and auto-speak state" },
      { name: "voices", description: "List installed host voices with gender" },
      { name: "speak", description: "Speak text on the host: <text>", template: "speak " },
      { name: "save", description: "Save speech audio: [path] | <text>", template: "save " },
      { name: "stop", description: "Stop host speech playback" },
      { name: "auto", description: "Host auto-speak: on|off", template: "auto " },
      { name: "gender", description: "Select host voice gender: male|female|any", template: "gender " },
      { name: "set", description: "Choose a specific host voice: <name>", template: "set " },
      { name: "help", description: "Voice reference" },
    ],
  },
  {
    name: "/memory",
    description: "Layered memory and profile commands",
    subcommands: [
      { name: "status", description: "Memory status" },
      { name: "list", description: "Stored memory with provenance" },
      { name: "search", description: "Hybrid keyword + semantic recall: <query>", template: "search " },
      { name: "profile", description: "Show the user profile" },
      { name: "add", description: "Save a durable fact: <fact>", template: "add " },
      { name: "forget", description: "Forget matching profile facts: <text>", template: "forget " },
      { name: "forget-item", description: "Forget a memory item: <layer> <id>", template: "forget-item " },
      { name: "edit", description: "Edit an atom: <atom_id> <new text>", template: "edit " },
      { name: "tombstones", description: "Recent deletion tombstones" },
      { name: "clear", description: "Clear layered technical memory" },
    ],
  },
  {
    name: "/security",
    description: "Network and sandbox policy",
    subcommands: [
      { name: "status", description: "Show network and sandbox policy" },
      { name: "safe", description: "Allowlist network + Docker shell when available" },
      { name: "trusted_local", description: "Open network + host shell override" },
      { name: "allow", description: "Allow a host pattern: <host>", template: "allow " },
      { name: "deny", description: "Deny a host pattern: <host>", template: "deny " },
      { name: "remove", description: "Remove a host rule: <host>", template: "remove " },
    ],
  },
  {
    name: "/browser",
    description: "Headless browser automation",
    subcommands: [
      { name: "status", description: "Playwright, system browser and session state" },
      { name: "open", description: "Open a URL: <url>", template: "open " },
      { name: "newtab", description: "Open a new tab: [url]", template: "newtab " },
      { name: "tabs", description: "List open tabs" },
      { name: "tab", description: "Switch to tab number: <n>", template: "tab " },
      { name: "closetab", description: "Close a tab: [n]", template: "closetab " },
      { name: "close", description: "Close the browser session" },
      { name: "back", description: "Go back in history" },
      { name: "forward", description: "Go forward in history" },
      { name: "reload", description: "Reload the current page" },
      { name: "info", description: "Show current URL, title and tab count" },
      { name: "text", description: "Extract visible text: [selector]", template: "text " },
      { name: "html", description: "Extract HTML: [selector]", template: "html " },
      { name: "links", description: "List links: [selector]", template: "links " },
      { name: "click", description: "Click an element: <selector>", template: "click " },
      { name: "fill", description: "Fill an input: <selector> | <value>", template: "fill " },
      { name: "select", description: "Select an option: <selector> | <value>", template: "select " },
      { name: "press", description: "Press a key: <key>", template: "press " },
      { name: "wait", description: "Wait ms or visible selector: <ms|selector>", template: "wait " },
      { name: "screenshot", description: "Capture a screenshot: [path]", template: "screenshot " },
      { name: "pdf", description: "Save the page as PDF: [path]", template: "pdf " },
    ],
  },
  {
    name: "/subagents",
    description: "Isolated subagents",
    subcommands: [
      { name: "status", description: "Show limits and run counts" },
      { name: "roles", description: "List subagent roles and tools" },
      { name: "history", description: "Recent subagent runs" },
      { name: "run", description: "Run a subagent: <role> | <task>", template: "run " },
    ],
  },
  {
    name: "/life",
    description: "GRID Life status, goals, diary",
    subcommands: [
      { name: "status", description: "Current autopilot state" },
      { name: "log", description: "Recent activity: [n]", template: "log " },
      { name: "diary", description: "GRID diary entries: [n]", template: "diary " },
      { name: "goals", description: "Active goals" },
      { name: "goal", description: "add <title> | done <id>", template: "goal " },
      { name: "commitments", description: "Open commitments" },
      { name: "pause", description: "Pause autonomous work" },
      { name: "resume", description: "Resume autonomous work" },
      { name: "identity", description: "Show persona and identity" },
    ],
  },
  {
    name: "/schedule",
    description: "Scheduled prompts and delivery",
    subcommands: [
      { name: "list", description: "List scheduled prompts" },
      {
        name: "add",
        description: "Schedule a prompt: <when> | <prompt>",
        template: "add in 10m | ",
      },
      { name: "remove", description: "Remove a scheduled prompt: <id>", template: "remove " },
      { name: "pause", description: "Pause a schedule: <id>", template: "pause " },
      { name: "resume", description: "Resume a schedule: <id>", template: "resume " },
      { name: "run", description: "Run a schedule now: <id>", template: "run " },
    ],
  },
  {
    name: "/gateway",
    description: "Messaging channel status and test sends",
    subcommands: [
      { name: "status", description: "Show messaging gateway channels" },
      { name: "send", description: "Send via channel: <channel> <text>", template: "send " },
    ],
  },
  {
    name: "/model",
    description: "Show active model and available models",
  },
  {
    name: "/tools",
    description: "List every GRID tool",
  },
  {
    name: "/pair",
    description: "Show host URL and pairing code",
  },
  {
    name: "/plan",
    description: "Toggle planner mode",
  },
  {
    name: "/ref",
    description: "Read or search offloaded tool outputs",
    subcommands: [
      { name: "search", description: "Search refs: <query>", template: "search " },
    ],
  },
  {
    name: "/persona",
    description: "View or set GRID persona",
    subcommands: [
      { name: "status", description: "Show current persona" },
      { name: "set", description: "Set persona: <name>", template: "set " },
      { name: "clear", description: "Clear persona" },
    ],
  },
  {
    name: "/jobs",
    description: "Dynamic skills",
    subcommands: [
      { name: "list", description: "List dynamic skills" },
      { name: "show", description: "Show a skill: <name>", template: "show " },
      { name: "toggle", description: "Enable/disable: <name>", template: "toggle " },
    ],
  },
  {
    name: "/save",
    description: "Save conversation memory",
  },
  {
    name: "/export",
    description: "Export server chat history",
    subcommands: [
      { name: "txt", description: "Export as text" },
      { name: "json", description: "Export as JSON" },
      { name: "html", description: "Export as HTML" },
    ],
  },
];

export interface PaletteEntry {
  label: string;
  description: string;
  insertText: string;
  executeText?: string;
}

export interface PaletteState {
  mode: "commands" | "subcommands";
  header: string;
  entries: PaletteEntry[];
}

export function buildSlashPalette(input: string): PaletteState | null {
  const text = input.trimStart();
  if (!text.startsWith("/") || /\s{2,}/.test(text)) return null;
  if (!text.includes(" ")) {
    const prefix = text.toLowerCase();
    const matches = SLASH_COMMANDS.filter((command) =>
      command.name.toLowerCase().startsWith(prefix),
    );
    if (!matches.length) return null;
    return {
      mode: "commands",
      header: `COMMANDS · ${matches.length}/${SLASH_COMMANDS.length}`,
      entries: matches.map((command) => ({
        label: command.name,
        description: command.description,
        insertText: `${command.name} `,
        executeText:
          !command.subcommands && (command.name === "/help" || command.name === "/new" || command.name === "/clear")
            ? command.name
            : undefined,
      })),
    };
  }
  const [commandName, ...rest] = text.split(" ");
  const active = SLASH_COMMANDS.find(
    (command) => command.name.toLowerCase() === commandName.toLowerCase(),
  );
  if (!active || !active.subcommands?.length) return null;
  const after = rest.join(" ");
  if (after.includes(" ")) return null;
  const prefix = after.toLowerCase();
  const matches = active.subcommands.filter((sub) =>
    sub.name.toLowerCase().startsWith(prefix),
  );
  if (!matches.length) return null;
  return {
    mode: "subcommands",
    header: `SUBCOMMANDS · ${active.name} · ${matches.length}`,
    entries: matches.map((sub) => ({
      label: sub.name,
      description: sub.description,
      insertText: sub.template
        ? `${active.name} ${sub.template}`
        : `${active.name} ${sub.name}`,
      executeText: sub.template ? undefined : `${active.name} ${sub.name}`,
    })),
  };
}

export function helpText(): string {
  const lines = [
    "GRID Command Deck — web commands",
    "/new — start a new thread",
    "/clear — clear current conversation view",
    "/help — this reference",
    "",
    "Host commands run on the GRID host:",
  ];
  for (const command of SLASH_COMMANDS) {
    if (["/new", "/clear", "/help"].includes(command.name)) continue;
    lines.push(`${command.name.padEnd(12)} ${command.description}`);
  }
  return lines.join("\n");
}
