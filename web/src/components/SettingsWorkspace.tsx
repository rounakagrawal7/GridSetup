import { useCallback, useEffect, useMemo, useState } from "react";
import {
  Activity,
  AlertTriangle,
  BrainCircuit,
  Check,
  Cloud,
  Cpu,
  Database,
  Globe,
  KeyRound,
  Lock,
  Plus,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  Trash2,
  Volume2,
  X,
} from "lucide-react";
import {
  ApiError,
  editSecurityNetwork,
  getApiKeys,
  getSecurity,
  setApiKey,
  setSecurityPreset,
} from "../api";
import type { SpeechController } from "../speech";
import type {
  ApiKeyInfo,
  HealthInfo,
  ModelInfo,
  ProviderInfo,
  SecurityStatus,
  SttStatus,
} from "../types";
import { MessagingCard } from "./MessagingCard";
import { PluginsCard } from "./PluginsCard";
import { UpdatesCard } from "./UpdatesCard";

function providerLabel(providerId: string): string {
  if (!providerId) return "Unknown";
  return providerId
    .replace(/_/g, " ")
    .replace(/\b\w/g, (char) => char.toUpperCase());
}

export function SettingsWorkspace({
  health,
  modelInfo,
  providerInfo,
  speech,
  sttStatus,
  browserDictation,
  onOpenProvider,
  onOpenVoice,
  onAuthLost,
}: {
  health: HealthInfo | null;
  modelInfo: ModelInfo | null;
  providerInfo: ProviderInfo | null;
  speech: SpeechController;
  sttStatus?: SttStatus | null;
  browserDictation?: boolean;
  onOpenProvider: () => void;
  onOpenVoice: () => void;
  onAuthLost: () => void;
}) {
  const [security, setSecurity] = useState<SecurityStatus | null>(null);
  const [loadingSecurity, setLoadingSecurity] = useState(true);
  const [presetBusy, setPresetBusy] = useState("");
  const [confirmTrusted, setConfirmTrusted] = useState(false);
  const [networkAction, setNetworkAction] = useState<"allow" | "deny">("allow");
  const [networkInput, setNetworkInput] = useState("");
  const [networkFilter, setNetworkFilter] = useState("");
  const [networkBusy, setNetworkBusy] = useState("");
  const [keys, setKeys] = useState<ApiKeyInfo[]>([]);
  const [loadingKeys, setLoadingKeys] = useState(true);
  const [keyInputs, setKeyInputs] = useState<Record<string, string>>({});
  const [keyBusy, setKeyBusy] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const handleFailure = useCallback(
    (exc: unknown, prefix: string) => {
      if (exc instanceof ApiError && exc.status === 401) {
        onAuthLost();
        return;
      }
      setError(`${prefix}: ${exc instanceof Error ? exc.message : "request failed"}`);
    },
    [onAuthLost],
  );

  const loadSecurity = useCallback(async () => {
    try {
      const data = await getSecurity();
      setSecurity(data);
    } catch (exc) {
      if (exc instanceof ApiError && exc.status === 401) {
        onAuthLost();
        return;
      }
      setError(
        `Could not load security status: ${
          exc instanceof Error ? exc.message : "host unreachable"
        }`,
      );
    } finally {
      setLoadingSecurity(false);
    }
  }, [onAuthLost]);

  const loadKeys = useCallback(async () => {
    try {
      const data = await getApiKeys();
      setKeys(data.keys || []);
    } catch (exc) {
      if (exc instanceof ApiError && exc.status === 401) {
        onAuthLost();
        return;
      }
      setError(
        `Could not load API key status: ${
          exc instanceof Error ? exc.message : "host unreachable"
        }`,
      );
    } finally {
      setLoadingKeys(false);
    }
  }, [onAuthLost]);

  useEffect(() => {
    void loadSecurity();
    void loadKeys();
  }, [loadSecurity, loadKeys]);

  useEffect(() => {
    if (!notice) return;
    const timer = window.setTimeout(() => setNotice(""), 5000);
    return () => window.clearTimeout(timer);
  }, [notice]);

  const backend =
    providerInfo?.provider || modelInfo?.backend || health?.backend || "";
  const isLocal = ["ollama", "lm_studio", "magnitude"].includes(backend);
  const providerName =
    providerInfo?.providers?.find((item) => item.id === backend)?.name ||
    providerLabel(backend);
  const model = modelInfo?.model || providerInfo?.model || health?.model || "unknown";

  async function applyPreset(preset: "safe" | "trusted_local") {
    if (presetBusy) return;
    setPresetBusy(preset);
    setError("");
    try {
      const result = await setSecurityPreset(preset);
      setSecurity(result);
      setConfirmTrusted(false);
      setNotice(
        preset === "safe"
          ? "Safe mode enabled — allowlisted network + fail-closed shell sandbox."
          : "Trusted local enabled — open network + host shell override.",
      );
    } catch (exc) {
      handleFailure(exc, "Could not update security preset");
    } finally {
      setPresetBusy("");
    }
  }

  async function addNetworkPattern() {
    const value = networkInput.trim();
    if (!value || networkBusy) return;
    setNetworkBusy(`add:${value}`);
    setError("");
    try {
      const result = await editSecurityNetwork(networkAction, value);
      setSecurity(result);
      setNetworkInput("");
      setNotice(
        networkAction === "allow"
          ? `Allowed ${value} in the network policy.`
          : `Denied ${value} in the network policy.`,
      );
    } catch (exc) {
      handleFailure(exc, "Could not update network policy");
    } finally {
      setNetworkBusy("");
    }
  }

  async function removeNetworkPattern(value: string) {
    if (networkBusy) return;
    setNetworkBusy(`remove:${value}`);
    setError("");
    try {
      const result = await editSecurityNetwork("remove", value);
      setSecurity(result);
      setNotice(`Removed ${value} from the network policy.`);
    } catch (exc) {
      handleFailure(exc, "Could not update network policy");
    } finally {
      setNetworkBusy("");
    }
  }

  async function saveKey(key: string, value: string) {
    const trimmed = value.trim();
    if (!trimmed || keyBusy) return;
    setKeyBusy(key);
    setError("");
    try {
      const result = await setApiKey(key, trimmed);
      setKeys((prev) =>
        prev.map((row) =>
          row.key === key ? { ...row, set: Boolean(result.set) } : row,
        ),
      );
      setKeyInputs((prev) => ({ ...prev, [key]: "" }));
      setNotice(`${key} saved on the host.`);
    } catch (exc) {
      handleFailure(exc, `Could not save ${key}`);
    } finally {
      setKeyBusy("");
    }
  }

  async function clearKey(key: string) {
    if (keyBusy) return;
    setKeyBusy(key);
    setError("");
    try {
      const result = await setApiKey(key, "");
      setKeys((prev) =>
        prev.map((row) =>
          row.key === key ? { ...row, set: Boolean(result.set) } : row,
        ),
      );
      setNotice(`${key} cleared from host config.`);
    } catch (exc) {
      handleFailure(exc, `Could not clear ${key}`);
    } finally {
      setKeyBusy("");
    }
  }

  const allowList = security?.network.allow || [];
  const denyList = security?.network.deny || [];
  const filter = networkFilter.trim().toLowerCase();
  const visibleAllow = useMemo(() => {
    const list = filter
      ? allowList.filter((item) => item.toLowerCase().includes(filter))
      : allowList;
    return [...list].sort((a, b) => a.localeCompare(b));
  }, [allowList, filter]);
  const visibleDeny = useMemo(() => {
    const list = filter
      ? denyList.filter((item) => item.toLowerCase().includes(filter))
      : denyList;
    return [...list].sort((a, b) => a.localeCompare(b));
  }, [denyList, filter]);

  const networkMode = security?.network.mode || "allowlist";
  const trusted = Boolean(security?.trusted_local);
  const dockerAvailable = Boolean(security?.docker_available);

  return (
    <div className="workspace-view settings-workspace">
      <section className="settings-hero">
        <div className="settings-hero-copy">
          <span className="eyebrow">
            <Lock size={13} /> HOST POLICY // LOCAL CONTROL
          </span>
          <h1>Settings</h1>
          <p>
            Security posture, network egress policy, API keys, voice and brain
            routing for this GRID host. Everything is stored locally in the
            clone&apos;s <code>config.json</code>.
          </p>
        </div>
        <div className="settings-hero-side">
          <button
            type="button"
            className="ghost-btn small"
            onClick={() => {
              void loadSecurity();
              void loadKeys();
            }}
            disabled={loadingSecurity || loadingKeys}
          >
            <RefreshCw
              size={12}
              className={loadingSecurity || loadingKeys ? "spin" : ""}
            />
            Refresh all
          </button>
        </div>
      </section>

      {error ? (
        <div className="workspace-alert error">
          <ShieldAlert size={15} />
          <div>
            <strong>Settings action failed</strong>
            <span>{error}</span>
          </div>
          <button
            type="button"
            className="icon-btn small"
            onClick={() => setError("")}
            aria-label="Dismiss error"
          >
            <X size={12} />
          </button>
        </div>
      ) : null}
      {notice ? (
        <div className="workspace-alert success">
          <Check size={15} />
          <div>
            <span>{notice}</span>
          </div>
          <button
            type="button"
            className="icon-btn small"
            onClick={() => setNotice("")}
            aria-label="Dismiss notice"
          >
            <X size={12} />
          </button>
        </div>
      ) : null}

      <div className="settings-quick-grid">
        <section className="settings-quick-card">
          <header>
            <span className="eyebrow">
              <Activity size={12} /> HOST
            </span>
            <span className={`settings-chip ${health?.ok ? "ok" : "warn"}`}>
              {health?.ok ? "ONLINE" : "OFFLINE"}
            </span>
          </header>
          <strong>{health?.name || "GRID host"}</strong>
          <dl className="settings-kv">
            <div>
              <dt>Protocol</dt>
              <dd>{health?.protocol || "1.0"}</dd>
            </div>
            <div>
              <dt>PID</dt>
              <dd>{health?.pid ?? "—"}</dd>
            </div>
            <div>
              <dt>Threads</dt>
              <dd>{health?.threads ?? 0}</dd>
            </div>
            <div>
              <dt>Runtime</dt>
              <dd>{health?.runtime || "local"}</dd>
            </div>
          </dl>
        </section>

        <section className="settings-quick-card">
          <header>
            <span className="eyebrow">
              {isLocal ? <Cpu size={12} /> : <Cloud size={12} />} BRAIN
            </span>
            <span className={`settings-chip ${isLocal ? "ok" : "cloud"}`}>
              {isLocal ? "LOCAL" : "CLOUD"}
            </span>
          </header>
          <strong>{providerName}</strong>
          <span className="settings-quick-sub mono">{model}</span>
          <button
            type="button"
            className="ghost-btn small"
            onClick={onOpenProvider}
          >
            <BrainCircuit size={13} /> Provider &amp; model
          </button>
        </section>

        <section className="settings-quick-card">
          <header>
            <span className="eyebrow">
              <Volume2 size={12} /> VOICE
            </span>
            <span className={`settings-chip ${speech.speaking ? "ok" : ""}`}>
              {speech.speaking ? "SPEAKING" : speech.settings.mode.toUpperCase()}
            </span>
          </header>
          <strong>{speech.effectiveLabel}</strong>
          <span className="settings-quick-sub mono">
            auto-speak {speech.settings.autoSpeak ? "on" : "off"} · gender{" "}
            {speech.settings.gender}
          </span>
          <span className="settings-quick-sub mono">
            dictation:{" "}
            {sttStatus?.available
              ? `host ${sttStatus.backend || "stt"} (${sttStatus.model || "base"})`
              : browserDictation
                ? "browser speech recognition"
                : "not available"}
          </span>
          <button type="button" className="ghost-btn small" onClick={onOpenVoice}>
            <Volume2 size={13} /> Voice settings
          </button>
        </section>
      </div>

      <section className="settings-card">
        <header className="settings-card-head">
          <div>
            <span className="eyebrow">
              <ShieldCheck size={13} /> SECURITY POSTURE // SAFE BY DEFAULT
            </span>
            <h2>Security preset &amp; sandbox</h2>
          </div>
          <span className={`settings-chip ${trusted ? "danger" : "ok"}`}>
            {trusted ? "TRUSTED LOCAL" : "SAFE MODE"}
          </span>
        </header>

        {security ? (
          <>
            <div className="settings-preset-grid">
              <div
                className={`settings-preset-card ${
                  !trusted ? "active" : ""
                }`}
              >
                <div className="settings-preset-head">
                  <ShieldCheck size={16} />
                  <strong>Safe mode</strong>
                  {!trusted ? <span className="settings-chip ok">ACTIVE</span> : null}
                </div>
                <p>
                  Allowlisted network egress and Docker-backed shell sandbox.
                  If Docker is missing, shell commands fail closed.
                </p>
                <button
                  type="button"
                  className="primary-btn small"
                  disabled={!trusted || Boolean(presetBusy)}
                  onClick={() => void applyPreset("safe")}
                >
                  {presetBusy === "safe" ? "Applying…" : "Use safe mode"}
                </button>
              </div>

              <div
                className={`settings-preset-card danger ${
                  trusted ? "active" : ""
                }`}
              >
                <div className="settings-preset-head">
                  <AlertTriangle size={16} />
                  <strong>Trusted local</strong>
                  {trusted ? (
                    <span className="settings-chip danger">ACTIVE</span>
                  ) : null}
                </div>
                <p>
                  Opens outbound network access and runs shell commands directly
                  on this host. Use only on a machine and network you trust.
                </p>
                <button
                  type="button"
                  className="ghost-btn small danger"
                  disabled={trusted || Boolean(presetBusy)}
                  onClick={() => setConfirmTrusted(true)}
                >
                  Enable trusted local
                </button>
              </div>
            </div>

            {confirmTrusted ? (
              <div className="settings-confirm danger">
                <AlertTriangle size={15} />
                <div>
                  <strong>Enable Trusted local?</strong>
                  <span>
                    This sets network mode to <code>open</code> and shell
                    sandbox to <code>host</code>, so tools are no longer
                    restricted to the allowlist or Docker sandbox.
                  </span>
                </div>
                <button
                  type="button"
                  className="ghost-btn small"
                  onClick={() => setConfirmTrusted(false)}
                >
                  Cancel
                </button>
                <button
                  type="button"
                  className="ghost-btn small danger"
                  disabled={Boolean(presetBusy)}
                  onClick={() => void applyPreset("trusted_local")}
                >
                  {presetBusy === "trusted_local"
                    ? "Applying…"
                    : "Confirm trusted local"}
                </button>
              </div>
            ) : null}

            <div className="settings-status-grid">
              <div>
                <span>Network mode</span>
                <strong className={networkMode === "open" ? "warn-text" : ""}>
                  {networkMode}
                </strong>
              </div>
              <div>
                <span>Effective shell sandbox</span>
                <strong
                  className={
                    security.effective_sandbox === "host"
                      ? "warn-text"
                      : security.effective_sandbox === "blocked"
                        ? "danger-text"
                        : ""
                  }
                >
                  {security.effective_sandbox}
                </strong>
              </div>
              <div>
                <span>Sandbox setting</span>
                <strong>{security.sandbox.mode}</strong>
              </div>
              <div>
                <span>Docker</span>
                <strong>{dockerAvailable ? "available" : "not found"}</strong>
              </div>
            </div>

            {security.effective_sandbox === "blocked" ? (
              <div className="settings-inline-note warn">
                <AlertTriangle size={14} />
                <span>
                  Docker is unavailable, so {`shell`} commands are blocked in
                  safe mode. Install/start Docker or switch to trusted local on
                  a machine you control.
                </span>
              </div>
            ) : null}

            <div className="settings-sandbox-line mono">
              sandbox: {security.sandbox.backend || "docker"} · image{" "}
              {security.sandbox.image || "python:3.12-slim"} · network{" "}
              {security.sandbox.network || "none"} · memory{" "}
              {security.sandbox.memory || "512m"} · cpus{" "}
              {security.sandbox.cpus || "1"} · pids{" "}
              {security.sandbox.pids_limit ?? 128}
            </div>
          </>
        ) : (
          <div className="workspace-empty">
            {loadingSecurity ? "Reading security status…" : "Security status unavailable."}
          </div>
        )}
      </section>

      <section className="settings-card">
        <header className="settings-card-head">
          <div>
            <span className="eyebrow">
              <Globe size={13} /> NETWORK POLICY // EGRESS
            </span>
            <h2>Allowlist &amp; deny rules</h2>
          </div>
          <span className={`settings-chip ${networkMode === "open" ? "warn" : "ok"}`}>
            {networkMode.toUpperCase()}
          </span>
        </header>

        {networkMode !== "allowlist" ? (
          <div className="settings-inline-note warn">
            <AlertTriangle size={14} />
            <span>
              Network mode is <code>{networkMode}</code>. The allowlist is only
              enforced in <code>allowlist</code> mode (Safe mode).
            </span>
          </div>
        ) : null}

        <form
          className="settings-network-form"
          onSubmit={(event) => {
            event.preventDefault();
            void addNetworkPattern();
          }}
        >
          <div className="settings-seg" role="group" aria-label="Rule type">
            <button
              type="button"
              className={networkAction === "allow" ? "active" : ""}
              onClick={() => setNetworkAction("allow")}
            >
              Allow
            </button>
            <button
              type="button"
              className={networkAction === "deny" ? "active" : ""}
              onClick={() => setNetworkAction("deny")}
            >
              Deny
            </button>
          </div>
          <input
            className="text-input"
            placeholder="example.com · *.example.com · 10.0.0.0/24"
            value={networkInput}
            onChange={(event) => setNetworkInput(event.target.value)}
          />
          <button
            type="submit"
            className="primary-btn small"
            disabled={!networkInput.trim() || Boolean(networkBusy)}
          >
            <Plus size={13} />{" "}
            {networkAction === "allow" ? "Allow pattern" : "Deny pattern"}
          </button>
        </form>

        <div className="settings-network-filter-row">
          <div className="memory-search-input-wrap settings-filter">
            <Globe size={14} />
            <input
              className="text-input"
              placeholder="Filter allow and deny patterns…"
              value={networkFilter}
              onChange={(event) => setNetworkFilter(event.target.value)}
            />
          </div>
          <span className="settings-net-count mono">
            {allowList.length} allowed · {denyList.length} denied
          </span>
        </div>

        <div className="settings-network-lists">
          <div className="settings-network-list">
            <div className="settings-network-list-head">
              <span>DENY // {visibleDeny.length}</span>
              <small>Deny always wins — overrides allow and open modes.</small>
            </div>
            <div className="settings-pattern-wrap">
              {denyList.length === 0 ? (
                <div className="workspace-empty compact">
                  No denied hosts or patterns.
                </div>
              ) : visibleDeny.length === 0 ? (
                <div className="workspace-empty compact">
                  No deny rules match the filter.
                </div>
              ) : (
                visibleDeny.map((pattern) => (
                  <span key={pattern} className="settings-pattern deny">
                    {pattern}
                    <button
                      type="button"
                      disabled={Boolean(networkBusy)}
                      onClick={() => void removeNetworkPattern(pattern)}
                      aria-label={`Remove deny rule ${pattern}`}
                      title="Remove rule"
                    >
                      <X size={11} />
                    </button>
                  </span>
                ))
              )}
            </div>
          </div>

          <div className="settings-network-list">
            <div className="settings-network-list-head">
              <span>ALLOW // {visibleAllow.length}</span>
              <small>
                Exact hosts, wildcard suffixes, CIDR blocks; loopback/private
                flags apply.
              </small>
            </div>
            <div className="settings-pattern-wrap allow-wrap">
              {visibleAllow.length === 0 ? (
                <div className="workspace-empty compact">
                  {allowList.length === 0
                    ? "Allowlist is empty."
                    : "No allow rules match the filter."}
                </div>
              ) : (
                visibleAllow.map((pattern) => (
                  <span key={pattern} className="settings-pattern">
                    {pattern}
                    <button
                      type="button"
                      disabled={Boolean(networkBusy)}
                      onClick={() => void removeNetworkPattern(pattern)}
                      aria-label={`Remove allow rule ${pattern}`}
                      title="Remove rule"
                    >
                      <X size={11} />
                    </button>
                  </span>
                ))
              )}
            </div>
          </div>
        </div>
      </section>

      <section className="settings-card">
        <header className="settings-card-head">
          <div>
            <span className="eyebrow">
              <KeyRound size={13} /> API KEYS // WRITE-ONLY FROM THIS SCREEN
            </span>
            <h2>Host API keys</h2>
          </div>
          <span className="settings-chip">
            {keys.filter((row) => row.set).length} / {keys.length} SET
          </span>
        </header>
        <p className="settings-help">
          Keys are saved to the host&apos;s local <code>config.json</code> and
          never shown back in the browser. Provider keys (OpenRouter / OpenAI /
          optional Magnitude remote) can also be entered from the Model &amp;
          provider modal.
        </p>
        {keys.length === 0 && loadingKeys ? (
          <div className="workspace-empty">Reading key status…</div>
        ) : (
          <div className="settings-key-list">
            {keys.map((row) => {
              const value = keyInputs[row.key] || "";
              const saving = keyBusy === row.key;
              return (
                <div
                  key={row.key}
                  className={`settings-key-row ${row.set ? "is-set" : ""}`}
                >
                  <div className="settings-key-info">
                    <strong>{row.description}</strong>
                    <span className="mono">{row.key}</span>
                  </div>
                  <span
                    className={`settings-key-badge ${row.set ? "set" : ""}`}
                  >
                    {row.set ? "SET" : "NOT SET"}
                  </span>
                  <div className="settings-key-edit">
                    <div className="provider-key-input">
                      <KeyRound size={13} />
                      <input
                        className="text-input"
                        type="password"
                        autoComplete="off"
                        spellCheck={false}
                        placeholder={
                          row.set
                            ? "Leave blank to keep — paste new key to replace"
                            : "Paste key"
                        }
                        value={value}
                        disabled={saving}
                        onChange={(event) =>
                          setKeyInputs((prev) => ({
                            ...prev,
                            [row.key]: event.target.value,
                          }))
                        }
                        onKeyDown={(event) => {
                          if (event.key === "Enter") {
                            event.preventDefault();
                            void saveKey(row.key, value);
                          }
                        }}
                      />
                    </div>
                    <button
                      type="button"
                      className="primary-btn tiny"
                      disabled={saving || !value.trim()}
                      onClick={() => void saveKey(row.key, value)}
                    >
                      {saving ? "Saving…" : "Save"}
                    </button>
                    {row.set ? (
                      <button
                        type="button"
                        className="ghost-btn tiny danger"
                        disabled={saving}
                        onClick={() => void clearKey(row.key)}
                        title={`Clear ${row.key}`}
                      >
                        <Trash2 size={11} /> Clear
                      </button>
                    ) : null}
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </section>

      <UpdatesCard onAuthLost={onAuthLost} />
      <MessagingCard onAuthLost={onAuthLost} />
      <PluginsCard onAuthLost={onAuthLost} />

      <section className="settings-card settings-info-card">
        <header className="settings-card-head">
          <div>
            <span className="eyebrow">
              <Database size={13} /> LOCAL DATA // PRIVACY
            </span>
            <h2>How GRID keeps this machine yours</h2>
          </div>
        </header>
        <ul className="settings-info-list">
          <li>
            <strong>Session cookie:</strong> the web client stores only an{" "}
            <code>HttpOnly</code>, <code>SameSite=Strict</code> cookie;{" "}
            <code>run/api_token</code> never enters browser storage.
          </li>
          <li>
            <strong>Secrets:</strong> <code>config.json</code>, <code>run/</code>,{" "}
            <code>logs/</code> and <code>refs/</code> are gitignored; API keys
            are write-only from this screen.
          </li>
          <li>
            <strong>Audit trail:</strong> tool calls append redacted previews to{" "}
            <code>logs/audit.jsonl</code>. Set <code>GRID_AUDIT=off</code> to
            disable it.
          </li>
          <li>
            <strong>Egress:</strong> OSINT targets and authorized REA hosts are
            temporarily allowed for that explicit operation only; everything
            else follows the network policy above.
          </li>
          <li>
            <strong>DNA:</strong> OpenCode and <code>dna_cli.py</code> use the
            scoped <code>run/dna_token</code>, which cannot reach non-DNA
            endpoints.
          </li>
        </ul>
      </section>
    </div>
  );
}
