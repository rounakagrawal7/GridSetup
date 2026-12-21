import { useCallback, useEffect, useState } from "react";
import { Check, Play, Plus, Puzzle, RefreshCw, ShieldCheck, Trash2 } from "lucide-react";
import {
  ApiError,
  getPluginCatalog,
  getPlugins,
  importPluginCatalog,
  installPlugin,
  pluginAction,
  runPluginTool,
  type PluginCatalogEntry,
  type PluginRecord,
} from "../api";

export function PluginsCard({ onAuthLost }: { onAuthLost: () => void }) {
  const [plugins, setPlugins] = useState<PluginRecord[]>([]);
  const [catalog, setCatalog] = useState<PluginCatalogEntry[]>([]);
  const [path, setPath] = useState("");
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [pendingImport, setPendingImport] = useState("");
  const [toolInputs, setToolInputs] = useState<Record<string, string>>({});
  const [toolResults, setToolResults] = useState<Record<string, string>>({});

  const load = useCallback(async () => {
    try {
      const [data, catalogData] = await Promise.all([getPlugins(), getPluginCatalog()]);
      setPlugins(data.plugins || []);
      setCatalog(catalogData.entries || []);
    } catch (exc) {
      if (exc instanceof ApiError && exc.status === 401) {
        onAuthLost();
        return;
      }
      setError(`Could not load plugins: ${exc instanceof Error ? exc.message : "request failed"}`);
    }
  }, [onAuthLost]);

  useEffect(() => {
    void load();
  }, [load]);

  async function importFromCatalog(entry: PluginCatalogEntry) {
    if (busy) return;
    setBusy(`catalog:${entry.id}`);
    setError("");
    try {
      const result = await importPluginCatalog(entry.id);
      setPendingImport("");
      setNotice(
        `${result.plugin.name || entry.name} imported${result.plugin_id ? ` as ${result.plugin_id}` : ""} (disabled until you enable it).`,
      );
      await load();
    } catch (exc) {
      if (exc instanceof ApiError && exc.status === 401) {
        onAuthLost();
        return;
      }
      setError(`Catalog import failed: ${exc instanceof Error ? exc.message : "request failed"}`);
    } finally {
      setBusy("");
    }
  }

  async function install() {
    const value = path.trim();
    if (!value || busy) return;
    setBusy("install");
    setError("");
    try {
      const result = await installPlugin(value);
      setPath("");
      setNotice(`${result.plugin.name} installed (disabled until you enable it).`);
      await load();
    } catch (exc) {
      if (exc instanceof ApiError && exc.status === 401) {
        onAuthLost();
        return;
      }
      setError(`Install failed: ${exc instanceof Error ? exc.message : "request failed"}`);
    } finally {
      setBusy("");
    }
  }

  async function act(plugin: PluginRecord, action: "enable" | "disable" | "remove") {
    if (busy) return;
    setBusy(`${plugin.id}:${action}`);
    setError("");
    try {
      await pluginAction(plugin.id, action);
      setNotice(
        action === "remove"
          ? `${plugin.name} removed.`
          : `${plugin.name} ${action === "enable" ? "enabled" : "disabled"}.`,
      );
      await load();
    } catch (exc) {
      if (exc instanceof ApiError && exc.status === 401) {
        onAuthLost();
        return;
      }
      setError(`Plugin ${action} failed: ${exc instanceof Error ? exc.message : "request failed"}`);
    } finally {
      setBusy("");
    }
  }

  async function runTool(plugin: PluginRecord) {
    if (busy) return;
    setBusy(`${plugin.id}:run`);
    setError("");
    try {
      const response = await runPluginTool(plugin.id, toolInputs[plugin.id] || "");
      setToolResults((current) => ({ ...current, [plugin.id]: response.result || "(no output)" }));
    } catch (exc) {
      if (exc instanceof ApiError && exc.status === 401) {
        onAuthLost();
        return;
      }
      setError(`Tool run failed: ${exc instanceof Error ? exc.message : "request failed"}`);
    } finally {
      setBusy("");
    }
  }

  return (
    <section className="settings-card plugins-card">
      <header className="settings-card-head">
        <div>
          <span className="eyebrow">
            <Puzzle size={13} /> PLUGINS // LOCAL EXTENSIONS
          </span>
          <h2>Plugins</h2>
        </div>
        <div className="settings-card-head-actions">
          <span className="settings-chip">{plugins.length} installed</span>
          <button type="button" className="ghost-btn small" onClick={() => void load()}>
            <RefreshCw size={12} /> Refresh
          </button>
        </div>
      </header>
      <p className="settings-help">
        Install local content/tool plugins from a folder containing{" "}
        <code>grid-plugin.json</code>. Installs stay disabled until enabled, are hash-checked,
        and tool plugins run in a restricted pure-computation worker.
      </p>
      <div className="plugins-install-row">
        <input
          className="text-input"
          placeholder="Local plugin folder path"
          value={path}
          onChange={(event) => setPath(event.target.value)}
          aria-label="Plugin folder path"
        />
        <button
          type="button"
          className="primary-btn small plugins-install-btn"
          onClick={() => void install()}
          disabled={!path.trim() || busy === "install"}
        >
          <Plus size={13} /> Install folder
        </button>
      </div>
      {error ? <div className="workspace-alert error"><span>{error}</span></div> : null}
      {notice ? <div className="workspace-alert success"><Check size={13} /><span>{notice}</span></div> : null}
      <div className="plugins-catalog">
        <div className="plugins-catalog-head">
          <div>
            <strong>Catalog</strong>
            <span className="plugin-meta">
              Local, license-vetted plugin entries · nothing is downloaded during import
            </span>
          </div>
          <span className="settings-chip">
            {catalog.filter((entry) => entry.importable && !entry.installed).length} available
          </span>
        </div>
        {catalog.length === 0 ? (
          <div className="settings-inline-note">No plugin catalog entries.</div>
        ) : (
          <div className="plugins-catalog-list">
            {catalog.map((entry) => (
              <div
                className={`plugin-catalog-row${entry.importable && !entry.installed ? "" : " muted"}`}
                key={entry.id}
                data-catalog={entry.id}
              >
                <div className="plugin-catalog-main">
                  <strong>{entry.name}</strong>
                  <span className="plugin-meta">
                    {entry.id} · {entry.kind} · {entry.license}
                    {entry.plugin_id ? ` · tool ${entry.plugin_id}` : ""}
                  </span>
                  <p className="settings-help">{entry.description}</p>
                  {entry.notes ? <span className="plugin-meta">{entry.notes}</span> : null}
                </div>
                <div className="plugin-catalog-action">
                  <span
                    className={`settings-chip ${
                      entry.installed ? "ok" : entry.importable ? "" : "danger"
                    }`}
                  >
                    {entry.installed
                      ? "INSTALLED"
                      : entry.importable
                        ? "AVAILABLE"
                        : "REFERENCE ONLY"}
                  </span>
                  {entry.importable && !entry.installed ? (
                    pendingImport === entry.id ? (
                      <div className="plugin-confirm-row">
                        <button
                          type="button"
                          className="primary-btn small plugin-catalog-confirm-btn"
                          onClick={() => void importFromCatalog(entry)}
                          disabled={busy === `catalog:${entry.id}`}
                        >
                          Confirm import
                        </button>
                        <button
                          type="button"
                          className="ghost-btn small plugin-catalog-cancel-btn"
                          onClick={() => setPendingImport("")}
                        >
                          Cancel
                        </button>
                      </div>
                    ) : (
                      <button
                        type="button"
                        className="ghost-btn small plugin-catalog-import-btn"
                        onClick={() => setPendingImport(entry.id)}
                      >
                        <Plus size={12} /> Import local
                      </button>
                    )
                  ) : null}
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
      {plugins.length === 0 ? (
        <div className="settings-inline-note">No plugins installed yet.</div>
      ) : (
        <div className="plugins-list">
          {plugins.map((plugin) => (
            <div className="plugin-row" key={plugin.id} data-plugin={plugin.id}>
              <div className="plugin-row-head">
                <div>
                  <strong>{plugin.name}</strong>
                  <span className="plugin-meta">
                    {plugin.id} · v{plugin.version} · {plugin.kind} · {plugin.license}
                  </span>
                </div>
                <div className="plugin-row-badges">
                  <span className={`settings-chip ${plugin.enabled ? "ok" : ""}`}>
                    {plugin.enabled ? "ENABLED" : "DISABLED"}
                  </span>
                  <span className={`settings-chip ${plugin.integrity_ok ? "ok" : "danger"}`}>
                    <ShieldCheck size={10} /> {plugin.integrity_ok ? "VERIFIED" : "TAMPERED"}
                  </span>
                </div>
              </div>
              <p className="settings-help">{plugin.description}</p>
              <div className="plugin-row-meta">
                <span>by {plugin.author}</span>
                {plugin.permissions?.length ? (
                  <span>permissions: {plugin.permissions.join(", ")}</span>
                ) : null}
                {plugin.tool_name ? <span>tool: {plugin.tool_name}</span> : null}
              </div>
              {plugin.kind === "tool" && plugin.enabled && plugin.integrity_ok ? (
                <div className="plugin-tool-row">
                  <input
                    className="text-input"
                    placeholder="Tool input"
                    value={toolInputs[plugin.id] || ""}
                    onChange={(event) =>
                      setToolInputs((current) => ({ ...current, [plugin.id]: event.target.value }))
                    }
                  />
                  <button
                    type="button"
                    className="ghost-btn small plugin-run-btn"
                    onClick={() => void runTool(plugin)}
                    disabled={busy === `${plugin.id}:run`}
                  >
                    <Play size={12} /> Run
                  </button>
                </div>
              ) : null}
              {toolResults[plugin.id] ? (
                <pre className="plugin-result">{toolResults[plugin.id]}</pre>
              ) : null}
              <div className="plugin-row-actions">
                {plugin.enabled ? (
                  <button
                    type="button"
                    className="ghost-btn small plugin-toggle-btn"
                    onClick={() => void act(plugin, "disable")}
                  >
                    Disable
                  </button>
                ) : (
                  <button
                    type="button"
                    className="primary-btn small plugin-toggle-btn"
                    onClick={() => void act(plugin, "enable")}
                    disabled={!plugin.integrity_ok}
                  >
                    Enable
                  </button>
                )}
                <button
                  type="button"
                  className="ghost-btn small danger plugin-remove-btn"
                  onClick={() => void act(plugin, "remove")}
                >
                  <Trash2 size={12} /> Remove
                </button>
              </div>
            </div>
          ))}
        </div>
      )}
    </section>
  );
}
