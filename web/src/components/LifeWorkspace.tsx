import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Activity,
  BookOpen,
  Pause,
  Play,
  RefreshCw,
  Square,
  Target,
  Terminal,
} from "lucide-react";
import { ApiError, getLifeStatus, postLifeAction } from "../api";
import type { LifeAction, LifeStatus } from "../types";

type LifeTab = "status" | "goals" | "diary";

function eventTone(line: string): string {
  if (line.startsWith("[life error]")) return "error";
  if (line.startsWith("Cycle")) return "accent";
  if (line.startsWith("Goal")) return "goal";
  if (line.startsWith("Running tool") || line.startsWith("Tool")) return "tool";
  if (line.startsWith("Stop requested")) return "warn";
  if (line.startsWith("Thinking") || line.startsWith("Resting")) return "muted";
  return "default";
}

function formatStarted(value?: string): string {
  if (!value) return "not started";
  return value.replace("T", " ").slice(0, 19);
}

export function LifeWorkspace({ onAuthLost }: { onAuthLost: () => void }) {
  const [life, setLife] = useState<LifeStatus | null>(null);
  const [focus, setFocus] = useState("");
  const [busy, setBusy] = useState<LifeAction | "refresh" | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [unavailable, setUnavailable] = useState("");
  const [tab, setTab] = useState<LifeTab>("status");
  const feedRef = useRef<HTMLDivElement>(null);

  const refresh = useCallback(
    async (surfaceError = false): Promise<LifeStatus | null> => {
      try {
        const status = await getLifeStatus();
        setLife(status);
        setUnavailable("");
        if (surfaceError) setError("");
        return status;
      } catch (exc) {
        if (exc instanceof ApiError && exc.status === 401) {
          onAuthLost();
          return null;
        }
        if (exc instanceof ApiError && exc.status === 503) {
          setUnavailable(exc.message);
          setLife(null);
          return null;
        }
        if (surfaceError) {
          setError(
            `Life status failed: ${exc instanceof Error ? exc.message : "host unreachable"}`,
          );
        }
        return null;
      } finally {
        setLoading(false);
      }
    },
    [onAuthLost],
  );

  useEffect(() => {
    void refresh(false);
    const timer = window.setInterval(() => {
      if (!document.hidden) void refresh(false);
    }, 2500);
    return () => window.clearInterval(timer);
  }, [refresh]);

  const events = life?.events || [];
  useEffect(() => {
    const node = feedRef.current;
    if (node) node.scrollTop = node.scrollHeight;
  }, [events.length]);

  async function act(action: LifeAction) {
    if (busy) return;
    setBusy(action);
    setError("");
    try {
      await postLifeAction(action, action === "start" ? focus.trim() : "");
      if (action === "start") setFocus("");
      await refresh(false);
    } catch (exc) {
      if (exc instanceof ApiError && exc.status === 401) {
        onAuthLost();
        return;
      }
      if (exc instanceof ApiError && exc.status === 503) {
        setUnavailable(exc.message);
        return;
      }
      setError(
        `Life ${action} failed: ${exc instanceof Error ? exc.message : "request failed"}`,
      );
    } finally {
      setBusy(null);
    }
  }

  async function manualRefresh() {
    if (busy) return;
    setBusy("refresh");
    setError("");
    await refresh(true);
    setBusy(null);
  }

  const status = life?.status || "idle";
  const running = Boolean(life?.running);
  const paused = Boolean(life?.paused);
  const stopping = status === "stopping";
  const canStart = !busy && !unavailable && !running;
  const canPause = !busy && running && !stopping;
  const canStop = !busy && running && !stopping;

  const infoBody = useMemo(() => {
    if (!life) return "";
    if (tab === "goals") return life.goals_text || "";
    if (tab === "diary") return life.diary_text || "";
    return life.status_text || "";
  }, [life, tab]);

  return (
    <div className="workspace-view life-workspace">
      <section className={`life-hero state-${status}`}>
        <div className="life-hero-copy">
          <span className="eyebrow">AUTONOMOUS LOOP // HOST RESIDENT</span>
          <h1>GRID Life</h1>
          <p>
            {life?.goal?.trim()
              ? `Active goal: ${life.goal}`
              : running
                ? "Life is running on the host — GRID picks its own next goal when the agenda is empty."
                : "Let GRID pursue goals, run tools and write its diary autonomously on this host."}
          </p>
        </div>
        <div className="life-hero-status">
          <span className={`life-state-pill state-${status}`}>
            <i /> {status.toUpperCase()}
          </span>
          <div className="life-meta">
            <span>STARTED // {formatStarted(life?.started_at)}</span>
            <span>EVENTS // {events.length}</span>
            <span>AUTO-REFRESH // 2.5s</span>
          </div>
        </div>
      </section>

      <section className="life-control-bar">
        <div className="life-focus-field">
          <label htmlFor="life-focus">FOCUS FOR NEXT RUN</label>
          <input
            id="life-focus"
            className="text-input"
            value={focus}
            placeholder={
              running
                ? "Stop Life to start a new focused run…"
                : "Optional: what should GRID focus on?"
            }
            disabled={running || Boolean(busy)}
            onChange={(event) => setFocus(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Enter" && canStart) void act("start");
            }}
          />
        </div>
        <div className="life-actions">
          <button
            type="button"
            className="primary-btn life-btn"
            onClick={() => void act("start")}
            disabled={!canStart}
          >
            <Play size={14} /> {busy === "start" ? "Starting…" : "Start"}
          </button>
          <button
            type="button"
            className="ghost-btn life-btn"
            onClick={() => void act(paused ? "resume" : "pause")}
            disabled={!canPause}
          >
            {paused ? <Play size={14} /> : <Pause size={14} />}
            {busy === "pause" || busy === "resume"
              ? "Working…"
              : paused
                ? "Resume"
                : "Pause"}
          </button>
          <button
            type="button"
            className="ghost-btn life-btn danger"
            onClick={() => void act("stop")}
            disabled={!canStop}
          >
            <Square size={13} /> {busy === "stop" ? "Stopping…" : "Stop"}
          </button>
          <button
            type="button"
            className="icon-btn life-refresh"
            onClick={() => void manualRefresh()}
            disabled={Boolean(busy)}
            title="Refresh Life status"
            aria-label="Refresh Life status"
          >
            <RefreshCw size={14} className={busy === "refresh" ? "spin" : ""} />
          </button>
        </div>
      </section>

      {unavailable ? (
        <div className="workspace-alert warn">
          <Activity size={15} />
          <div>
            <strong>Life unavailable on this host</strong>
            <span>{unavailable}</span>
          </div>
        </div>
      ) : null}
      {error ? (
        <div className="workspace-alert error">
          <Terminal size={15} />
          <div>
            <strong>Life action failed</strong>
            <span>{error}</span>
          </div>
        </div>
      ) : null}
      {life?.error ? (
        <div className="workspace-alert error">
          <Terminal size={15} />
          <div>
            <strong>Runner error</strong>
            <span>{life.error}</span>
          </div>
        </div>
      ) : null}
      {stopping ? (
        <div className="workspace-alert warn">
          <Pause size={15} />
          <div>
            <strong>Stopping Life</strong>
            <span>Waiting for the current model call to finish…</span>
          </div>
        </div>
      ) : null}

      <div className="life-grid">
        <section className="life-card life-feed-card">
          <header className="life-card-head">
            <span className="eyebrow">
              <Activity size={13} /> ACTIVITY FEED // {events.length}
            </span>
            <span className={`life-live-dot ${running && !paused ? "on" : ""}`}>
              <i /> {running && !paused ? "LIVE" : paused ? "PAUSED" : "IDLE"}
            </span>
          </header>
          <div className="life-feed" ref={feedRef} data-testid="life-feed">
            {loading && !life ? (
              <div className="workspace-empty">Reading Life status…</div>
            ) : events.length === 0 ? (
              <div className="workspace-empty">
                {running
                  ? "Life is starting up — cycles and tool events will stream here."
                  : "Start Life to see cycles, tools and checkpoints."}
              </div>
            ) : (
              events.map((line, index) => (
                <div
                  key={`${index}-${line.slice(0, 24)}`}
                  className={`life-event tone-${eventTone(line)}`}
                >
                  <span className="life-event-index">
                    {String(index + 1).padStart(3, "0")}
                  </span>
                  <span className="life-event-text">{line}</span>
                </div>
              ))
            )}
          </div>
        </section>

        <section className="life-card life-info-card">
          <header className="life-card-head">
            <span className="eyebrow">
              {tab === "goals" ? (
                <Target size={13} />
              ) : tab === "diary" ? (
                <BookOpen size={13} />
              ) : (
                <Activity size={13} />
              )}
              {tab === "goals"
                ? "GOALS"
                : tab === "diary"
                  ? "DIARY // LAST 5"
                  : "STATUS"}
            </span>
            <div className="life-tabs" role="tablist" aria-label="Life views">
              {(["status", "goals", "diary"] as LifeTab[]).map((item) => (
                <button
                  key={item}
                  type="button"
                  role="tab"
                  aria-selected={tab === item}
                  className={`life-tab ${tab === item ? "active" : ""}`}
                  onClick={() => setTab(item)}
                >
                  {item}
                </button>
              ))}
            </div>
          </header>
          <pre className={`life-info-body tab-${tab}`}>
            {infoBody.trim() || (loading ? "Reading…" : "No data yet.")}
          </pre>
        </section>
      </div>
    </div>
  );
}
