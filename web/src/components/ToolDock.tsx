import { useMemo, useState } from "react";
import {
  AudioLines,
  ChevronUp,
  Database,
  FolderOpen,
  LoaderCircle,
  Play,
  Radar,
  Radio,
  ShieldAlert,
  Sparkles,
  Terminal,
  Workflow,
  Wrench,
  X,
} from "lucide-react";
import { runTool } from "../api";
import type { ToolInfo } from "../types";

interface GroupDef {
  id: string;
  label: string;
  icon: typeof FolderOpen;
  names: string[];
  accent: string;
}

const GROUPS: GroupDef[] = [
  {
    id: "files",
    label: "Files",
    icon: FolderOpen,
    accent: "green",
    names: [
      "read_file", "write_file", "delete_file", "create_directory",
      "list_directory", "file_search", "get_cwd", "document_read",
      "data_analyze", "table",
    ],
  },
  {
    id: "research",
    label: "Research",
    icon: Radar,
    accent: "cyan",
    names: [
      "web_search", "web_fetch", "http_request", "osint", "dork",
      "youtube_transcript", "browser", "weather", "rea", "sherlock_scan",
      "nuclei_scan", "webcam",
    ],
  },
  {
    id: "voice",
    label: "Voice",
    icon: AudioLines,
    accent: "mint",
    names: ["voice"],
  },
  {
    id: "memory",
    label: "Memory",
    icon: Database,
    accent: "violet",
    names: [
      "memory_add", "memory_recall", "memory_status", "ref_read",
      "ref_search", "db_query", "db_analytics",
    ],
  },
  {
    id: "system",
    label: "System",
    icon: Terminal,
    accent: "amber",
    names: [
      "run_command", "run_code", "system_info", "process_manager",
      "screenshot", "screenshot_ocr", "analyze_image", "detect_faces",
      "compare_faces", "video_analyze", "camera_check", "mouse_move",
      "mouse_click", "mouse_scroll", "mouse_pos", "type_text",
      "press_keys", "screen_res", "ping", "dns_lookup", "netstat",
      "nmap_scan", "nc_listen", "nc_connect", "nc_scan",
      "nc_banner_grab", "nc_transfer", "nc_proxy", "nc_chat",
    ],
  },
  {
    id: "skills",
    label: "Skills",
    icon: Sparkles,
    accent: "green",
    names: [
      "list_skills", "skill_search", "skill_load", "skill_read",
      "save_skill", "delete_skill",
    ],
  },
  {
    id: "automation",
    label: "Auto",
    icon: Workflow,
    accent: "cyan",
    names: [
      "subagent", "mcp_servers", "mcp_tools", "mcp_call", "ghostcam",
      "ctf", "game", "pio_build",
    ],
  },
  {
    id: "comms",
    label: "Comms",
    icon: Radio,
    accent: "violet",
    names: [
      "social", "telegram_send", "telegram_status", "email_send",
      "gcal", "gsheet", "radio", "micro", "satellite", "comms",
      "pb_status", "pb_sync", "pb_upload",
    ],
  },
];

export function toolGroupId(name: string): string {
  const found = GROUPS.find((group) => group.names.includes(name));
  return found ? found.id : "other";
}

export function ToolDock({
  tools,
  onResult,
}: {
  tools: ToolInfo[];
  onResult: (name: string, input: string, result: string) => void;
}) {
  const [activeGroup, setActiveGroup] = useState<string | null>(null);
  const [selectedTool, setSelectedTool] = useState<ToolInfo | null>(null);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [approvalRisk, setApprovalRisk] = useState("");
  const [error, setError] = useState("");

  const grouped = useMemo(() => {
    const map = new Map<string, ToolInfo[]>();
    for (const tool of tools) {
      const id = toolGroupId(tool.name);
      const list = map.get(id) || [];
      list.push(tool);
      map.set(id, list);
    }
    const other = map.get("other") || [];
    return { map, other };
  }, [tools]);

  function chooseGroup(id: string) {
    setActiveGroup((current) => (current === id ? null : id));
    setSelectedTool(null);
    setInput("");
    setApprovalRisk("");
    setError("");
  }

  function chooseTool(tool: ToolInfo) {
    setSelectedTool(tool);
    setInput("");
    setApprovalRisk("");
    setError("");
  }

  async function execute(approve = false) {
    if (!selectedTool || busy) return;
    setBusy(true);
    setError("");
    try {
      const response = await runTool(selectedTool.name, input, approve);
      if (response.approval_required) {
        setApprovalRisk(response.risk || response.error || "approval required");
        return;
      }
      if (!response.ok) {
        setError(response.error || `Tool failed (${response.status})`);
        return;
      }
      setApprovalRisk("");
      onResult(selectedTool.name, input, response.result || "(no output)");
      setSelectedTool(null);
      setInput("");
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : "Tool run failed.");
    } finally {
      setBusy(false);
    }
  }

  const activeTools =
    activeGroup === "other"
      ? grouped.other
      : activeGroup
        ? grouped.map.get(activeGroup) || []
        : [];

  return (
    <div className="tool-dock-area">
      {activeGroup ? (
        <section className="tool-drawer">
          <header className="tool-drawer-head">
            <div>
              <span className="eyebrow">TOOL ARRAY</span>
              <strong>
                {activeGroup === "other"
                  ? "Other"
                  : GROUPS.find((group) => group.id === activeGroup)?.label}
              </strong>
              <span className="tool-drawer-count">{activeTools.length} tools</span>
            </div>
            <button
              type="button"
              className="icon-btn"
              onClick={() => setActiveGroup(null)}
              aria-label="Close tool drawer"
            >
              <X size={16} />
            </button>
          </header>
          {selectedTool ? (
            <div className="tool-runner">
              <div className="tool-runner-head">
                <div>
                  <strong>{selectedTool.name}</strong>
                  <p>{selectedTool.description}</p>
                </div>
                <button
                  type="button"
                  className="ghost-btn"
                  onClick={() => {
                    setSelectedTool(null);
                    setApprovalRisk("");
                    setError("");
                  }}
                >
                  Back
                </button>
              </div>
              <textarea
                className="tool-input"
                rows={3}
                placeholder={selectedTool.input_desc || "Tool input"}
                value={input}
                onChange={(event) => setInput(event.target.value)}
              />
              {approvalRisk ? (
                <div className="tool-approval">
                  <ShieldAlert size={16} />
                  <span>
                    This tool needs approval ({approvalRisk}). Approve to run it once.
                  </span>
                  <button
                    type="button"
                    className="primary-btn small"
                    onClick={() => void execute(true)}
                    disabled={busy}
                  >
                    Approve &amp; run
                  </button>
                  <button
                    type="button"
                    className="ghost-btn small"
                    onClick={() => setApprovalRisk("")}
                  >
                    Cancel
                  </button>
                </div>
              ) : (
                <div className="tool-runner-actions">
                  <button
                    type="button"
                    className="primary-btn small"
                    onClick={() => void execute(false)}
                    disabled={busy}
                  >
                    {busy ? <LoaderCircle size={14} className="spin" /> : <Play size={14} />}
                    {busy ? "Running…" : "Run tool"}
                  </button>
                  <span className="tool-input-hint">{selectedTool.input_desc}</span>
                </div>
              )}
              {error ? <div className="inline-error">{error}</div> : null}
            </div>
          ) : (
            <div className="tool-grid">
              {activeTools.map((tool) => (
                <button
                  type="button"
                  key={tool.name}
                  className="tool-tile"
                  onClick={() => chooseTool(tool)}
                >
                  <span className="tool-tile-name">
                    <Wrench size={13} />
                    {tool.name}
                  </span>
                  <span className="tool-tile-desc">{tool.description}</span>
                  <span className={`tool-status ${tool.enabled ? "on" : "off"}`}>
                    {tool.enabled ? "enabled" : "disabled"}
                  </span>
                </button>
              ))}
            </div>
          )}
        </section>
      ) : null}
      <div className="tool-dock">
        <span className="dock-label">TOOLS</span>
        <div className="dock-strip">
          {GROUPS.map((group) => {
            const list = grouped.map.get(group.id) || [];
            const enabled = list.filter((tool) => tool.enabled).length;
            const Icon = group.icon;
            return (
              <button
                type="button"
                key={group.id}
                className={`dock-group accent-${group.accent} ${activeGroup === group.id ? "active" : ""}`}
                onClick={() => chooseGroup(group.id)}
                title={`${group.label}: ${enabled}/${list.length} enabled`}
              >
                <Icon size={14} />
                <span>{group.label}</span>
                <em>{list.length}</em>
                <i className={enabled > 0 ? "live" : ""} />
              </button>
            );
          })}
          {grouped.other.length ? (
            <button
              type="button"
              className={`dock-group accent-amber ${activeGroup === "other" ? "active" : ""}`}
              onClick={() => chooseGroup("other")}
            >
              <Wrench size={14} />
              <span>Other</span>
              <em>{grouped.other.length}</em>
            </button>
          ) : null}
        </div>
        {activeGroup ? (
          <button
            type="button"
            className="dock-collapse"
            onClick={() => setActiveGroup(null)}
            aria-label="Collapse tools"
          >
            <ChevronUp size={14} />
          </button>
        ) : null}
      </div>
    </div>
  );
}
