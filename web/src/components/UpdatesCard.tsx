import { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  Check,
  Download,
  RefreshCw,
  Rocket,
  ShieldCheck,
  X,
} from "lucide-react";
import {
  ApiError,
  checkForUpdate,
  downloadUpdate,
  getUpdateStatus,
  installUpdate,
} from "../api";
import type { UpdateStatus } from "../types";

function formatBytes(size: number): string {
  if (!Number.isFinite(size) || size <= 0) return "0 B";
  if (size < 1024) return `${size} B`;
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KB`;
  return `${(size / (1024 * 1024)).toFixed(1)} MB`;
}

function formatWhen(seconds?: number): string {
  if (!seconds) return "not checked yet";
  const date = new Date(seconds * 1000);
  if (Number.isNaN(date.getTime())) return "not checked yet";
  return date.toLocaleString();
}

export function UpdatesCard({ onAuthLost }: { onAuthLost: () => void }) {
  const [status, setStatus] = useState<UpdateStatus | null>(null);
  const [busy, setBusy] = useState<"" | "check" | "download" | "install">("");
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

  const load = useCallback(async () => {
    try {
      const result = await getUpdateStatus();
      setStatus(result);
    } catch (exc) {
      handleFailure(exc, "Could not read update status");
    }
  }, [handleFailure]);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    if (!notice) return;
    const timer = window.setTimeout(() => setNotice(""), 6000);
    return () => window.clearTimeout(timer);
  }, [notice]);

  async function check() {
    if (busy) return;
    setBusy("check");
    setError("");
    setNotice("");
    try {
      const result = await checkForUpdate();
      setStatus(result);
      if (!result.ok) {
        setError(result.error || "Update check failed.");
      } else if (result.update_available) {
        setNotice(`GRID ${result.latest} is available.`);
      } else {
        setNotice("GRID is up to date.");
      }
    } catch (exc) {
      handleFailure(exc, "Update check failed");
    } finally {
      setBusy("");
    }
  }

  async function download() {
    if (busy) return;
    setBusy("download");
    setError("");
    setNotice("");
    try {
      const result = await downloadUpdate();
      setStatus((previous) =>
        previous ? { ...previous, downloaded: result.downloaded } : previous,
      );
      setNotice(result.message || `Downloaded ${result.downloaded.name}.`);
    } catch (exc) {
      handleFailure(exc, "Update download failed");
    } finally {
      setBusy("");
    }
  }

  async function install() {
    if (busy) return;
    setBusy("install");
    setError("");
    setNotice("");
    try {
      const result = await installUpdate();
      setNotice(result.message || "Installer started.");
    } catch (exc) {
      handleFailure(exc, "Could not start installer");
    } finally {
      setBusy("");
    }
  }

  const current = status?.current || "…";
  const available = Boolean(status?.ok && status?.update_available);
  const downloaded = status?.downloaded;
  const asset = status?.asset;
  const disabled = status?.enabled === false;

  return (
    <section className="settings-card update-card">
      <header className="settings-card-head">
        <div>
          <span className="eyebrow">
            <Download size={13} /> UPDATES // GITHUB RELEASES
          </span>
          <h2>GRID updates</h2>
        </div>
        <span className={`settings-chip ${available ? "warn" : "ok"}`}>
          {available ? `v${status?.latest} READY` : `v${current}`}
        </span>
      </header>
      <p className="settings-help">
        GRID checks the configured GitHub Releases repository for a newer
        installer. No telemetry is sent. Downloads are size-limited, restricted
        to GitHub release hosts, and verified against the published SHA-256
        digest when available. Installing saves memory, stops GRID and the
        local host, closes the Desktop app, and then opens the installer so
        Windows can replace files safely.
      </p>

      {error ? (
        <div className="workspace-alert error" role="alert">
          <AlertTriangle size={15} />
          <div>
            <strong>Update action failed</strong>
            <span>{error}</span>
          </div>
          <button
            type="button"
            className="icon-btn small"
            onClick={() => setError("")}
            aria-label="Dismiss update error"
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
            aria-label="Dismiss update notice"
          >
            <X size={12} />
          </button>
        </div>
      ) : null}

      {disabled ? (
        <div className="settings-inline-note warn">
          <AlertTriangle size={14} />
          <span>
            Updates are disabled in <code>config.json</code> (
            <code>updates.enabled = false</code>).
          </span>
        </div>
      ) : (
        <>
          <div className="update-status-grid">
            <div>
              <span>Installed version</span>
              <strong>v{current}</strong>
            </div>
            <div>
              <span>Latest known</span>
              <strong>{status?.latest ? `v${status.latest}` : "—"}</strong>
            </div>
            <div>
              <span>Last checked</span>
              <strong>{formatWhen(status?.checked_at)}</strong>
            </div>
            <div>
              <span>Repository</span>
              <strong className="mono">{status?.repo || "rounakagrawal7/GridSetup"}</strong>
            </div>
          </div>

          {available ? (
            <div className="update-available">
              <div className="update-available-head">
                <Rocket size={16} />
                <div>
                  <strong>GRID {status?.latest} is available</strong>
                  <span>
                    {asset?.name || "Release installer"}
                    {asset?.size ? ` · ${formatBytes(asset.size)}` : ""}
                  </span>
                </div>
              </div>
              {status?.notes ? (
                <pre className="update-notes">{status.notes.slice(0, 1200)}</pre>
              ) : null}
            </div>
          ) : status?.ok && status?.checked_at ? (
            <div className="settings-inline-note ok">
              <ShieldCheck size={14} />
              <span>GRID is running the latest published release.</span>
            </div>
          ) : null}

          {downloaded ? (
            <div className="update-downloaded">
              <Check size={14} />
              <div>
                <strong>Downloaded {downloaded.name}</strong>
                <span className="mono">
                  {formatBytes(downloaded.size)} · sha256{" "}
                  {downloaded.sha256.slice(0, 16)}…{" "}
                  {downloaded.digest_verified ? "verified" : "unverified"}
                </span>
              </div>
            </div>
          ) : null}

          <div className="update-actions">
            <button
              type="button"
              className="ghost-btn small update-check-btn"
              onClick={() => void check()}
              disabled={Boolean(busy)}
            >
              <RefreshCw size={13} className={busy === "check" ? "spin" : ""} />
              {busy === "check" ? "Checking…" : "Check for updates"}
            </button>
            {available ? (
              <button
                type="button"
                className="primary-btn small update-download-btn"
                onClick={() => void download()}
                disabled={Boolean(busy)}
              >
                <Download size={13} />
                {busy === "download" ? "Downloading…" : "Download installer"}
              </button>
            ) : null}
            {downloaded ? (
              <button
                type="button"
                className="primary-btn small update-install-btn"
                onClick={() => void install()}
                disabled={Boolean(busy)}
              >
                <Rocket size={13} />
                {busy === "install" ? "Stopping GRID…" : "Install update"}
              </button>
            ) : null}
          </div>
        </>
      )}
    </section>
  );
}
