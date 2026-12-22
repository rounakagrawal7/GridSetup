export interface SlashSub {
  name: string;
  description: string;
  template?: string | null;
  subcommands?: SlashSub[];
}

export interface SlashCommand {
  name: string;
  description: string;
  template?: string | null;
  source?: "host" | "tool" | "client";
  subcommands?: SlashCommand[];
}

/** Fallback list used only if the host catalog cannot be fetched. */
export const SLASH_COMMANDS: SlashCommand[] = [
  { name: "/help", description: "Show command reference", source: "host" },
  { name: "/new", description: "Start a new chat", source: "client" },
  { name: "/clear", description: "Clear the current conversation view", source: "client" },
  { name: "/memory", description: "Recall, edit or forget layered memory", source: "host" },
  { name: "/security", description: "Network and sandbox policy", source: "host" },
  { name: "/browser", description: "Headless browser automation", source: "host" },
  { name: "/voice", description: "Local voice/TTS and voice selection", source: "host" },
  { name: "/life", description: "GRID Life status, goals and diary", source: "host" },
  { name: "/subagents", description: "Isolated subagents and background jobs", source: "host" },
  { name: "/schedule", description: "Scheduled prompts and delivery", source: "host" },
  { name: "/gateway", description: "Messaging channel status and test sends", source: "host" },
  { name: "/model", description: "Show the active model and available models", source: "host" },
  { name: "/tools", description: "List every GRID tool", source: "host" },
  { name: "/pair", description: "Show host URL and pairing code", source: "host" },
  { name: "/plan", description: "Toggle planner mode", source: "host" },
  { name: "/persona", description: "View or set GRID persona", source: "host" },
  { name: "/jobs", description: "Dynamic skill jobs", source: "host" },
  { name: "/save", description: "Save conversation memory", source: "host" },
  { name: "/export", description: "Export chat history", source: "host" },
];

/** Workspace shortcuts handled by the Web client itself. */
export const WEB_CLIENT_COMMANDS: SlashCommand[] = [
  { name: "/dna", description: "Open the DNA workspace", source: "client" },
  { name: "/canvas", description: "Open the Canvas workspace", source: "client" },
  { name: "/meetings", description: "Open the Meeting Notes workspace", source: "client" },
  { name: "/pilot", description: "Open Pilot Mode approvals", source: "client" },
  { name: "/reviews", description: "Open Design Review and Coding Fleet cards", source: "client" },
  { name: "/settings", description: "Open Settings", source: "client" },
];

export function mergeSlashCommands(
  host: SlashCommand[],
  client: SlashCommand[],
): SlashCommand[] {
  const byName = new Map<string, SlashCommand>();
  for (const command of host) {
    if (!command?.name) continue;
    byName.set(command.name.toLowerCase(), { ...command });
  }
  for (const command of client) {
    if (!command?.name) continue;
    const key = command.name.toLowerCase();
    const existing = byName.get(key);
    if (!existing) {
      byName.set(key, { ...command });
      continue;
    }
    byName.set(key, {
      ...existing,
      description: command.description || existing.description,
      template: command.template ?? existing.template,
      source: command.source || existing.source,
      subcommands: command.subcommands?.length
        ? command.subcommands
        : existing.subcommands,
    });
  }
  return Array.from(byName.values()).sort((left, right) =>
    left.name.localeCompare(right.name),
  );
}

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

function subEntry(
  commandName: string,
  parentParts: string[],
  sub: SlashSub,
): PaletteEntry {
  const base = [commandName, ...parentParts, sub.name].join(" ");
  const nested = sub.subcommands || [];
  if (nested.length) {
    return {
      label: sub.name,
      description: sub.description,
      insertText: `${base} `,
    };
  }
  if (sub.template) {
    return {
      label: sub.name,
      description: sub.description,
      insertText: `${commandName} ${sub.template}`,
    };
  }
  return {
    label: sub.name,
    description: sub.description,
    insertText: `${base} `,
    executeText: base,
  };
}

export function buildSlashPalette(
  input: string,
  commands: SlashCommand[] = SLASH_COMMANDS,
): PaletteState | null {
  const text = input.trimStart();
  if (!text.startsWith("/") || /\s{2,}/.test(text)) return null;
  if (!text.includes(" ")) {
    const prefix = text.toLowerCase();
    const matches = commands.filter((command) =>
      command.name.toLowerCase().startsWith(prefix),
    );
    if (!matches.length) return null;
    return {
      mode: "commands",
      header: `COMMANDS · ${matches.length}/${commands.length}`,
      entries: matches.map((command) => {
        const nested = command.subcommands || [];
        const base = command.name;
        return {
          label: command.name,
          description: command.description,
          insertText:
            command.template || (nested.length ? `${base} ` : `${base} `),
          executeText: nested.length ? undefined : base,
        };
      }),
    };
  }

  const tokens = text.split(/\s+/).filter(Boolean);
  if (!tokens.length) return null;
  const command = commands.find(
    (item) => item.name.toLowerCase() === tokens[0].toLowerCase(),
  );
  if (!command || !command.subcommands?.length) return null;
  const trailingSpace = /\s$/.test(text);

  // "/cmd " or "/cmd <prefix>"
  if (tokens.length === 1 || (tokens.length === 2 && !trailingSpace)) {
    const prefix = tokens.length === 2 ? tokens[1].toLowerCase() : "";
    const matches = command.subcommands.filter((sub) =>
      sub.name.toLowerCase().startsWith(prefix),
    );
    if (!matches.length) return null;
    return {
      mode: "subcommands",
      header: `SUBCOMMANDS · ${command.name} · ${matches.length}`,
      entries: matches.map((sub) => subEntry(command.name, [], sub)),
    };
  }

  // "/cmd sub " or "/cmd sub <prefix>"
  if (tokens.length === 2 || (tokens.length === 3 && !trailingSpace)) {
    const parent = command.subcommands.find(
      (sub) => sub.name.toLowerCase() === (tokens[1] || "").toLowerCase(),
    );
    if (!parent?.subcommands?.length) return null;
    const prefix = tokens.length === 3 ? tokens[2].toLowerCase() : "";
    const matches = parent.subcommands.filter((sub) =>
      sub.name.toLowerCase().startsWith(prefix),
    );
    if (!matches.length) return null;
    return {
      mode: "subcommands",
      header: `SUBCOMMANDS · ${command.name} ${parent.name} · ${matches.length}`,
      entries: matches.map((sub) =>
        subEntry(command.name, [parent.name], sub),
      ),
    };
  }
  return null;
}

export function helpText(
  commands: SlashCommand[] = mergeSlashCommands(SLASH_COMMANDS, WEB_CLIENT_COMMANDS),
): string {
  const lines = [
    "GRID Web commands",
    "/new — start a new thread",
    "/clear — clear current conversation view",
    "/help — this reference",
    "",
    "Host and tool commands (autocomplete fetches the host catalog):",
  ];
  for (const command of commands) {
    if (["/new", "/clear", "/help"].includes(command.name)) continue;
    lines.push(`${command.name.padEnd(18)} ${command.description}`);
  }
  return lines.join("\n");
}
