import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { FormEvent } from "react";
import {
  CalendarClock,
  CalendarPlus,
  CheckCircle2,
  ClipboardList,
  Download,
  FileText,
  LifeBuoy,
  Plus,
  RefreshCw,
  Search,
  Sparkles,
  X,
} from "lucide-react";
import {
  ApiError,
  applyMeetingToLife,
  createMeeting,
  exportMeetingCalendar,
  getMeeting,
  getMeetings,
} from "../api";
import type {
  MeetingAttribution,
  MeetingRecord,
  MeetingSummary,
} from "../types";

function splitCsv(value: string): string[] {
  return value
    .split(",")
    .map((item) => item.trim())
    .filter(Boolean);
}

function formatWhen(value?: string): string {
  if (!value) return "";
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return value.slice(0, 16).replace("T", " ");
  return parsed.toLocaleString([], {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function attributionLine(item: MeetingAttribution): string {
  const parts: string[] = [];
  if (item.speaker) parts.push(item.speaker);
  if (item.timestamp) parts.push(item.timestamp);
  return parts.join(" · ");
}

function AttributionList({
  items,
  kind,
}: {
  items: MeetingAttribution[];
  kind: "decisions" | "actions" | "follow_ups" | "risks" | "quotes";
}) {
  if (!items.length) return null;
  return (
    <ul className={`meeting-items meeting-items-${kind}`}>
      {items.map((item, index) => {
        const where = attributionLine(item);
        return (
          <li key={item.id || `${kind}-${index}`}>
            <div className="meeting-item-text">{item.text || "(empty)"}</div>
            <div className="meeting-item-meta">
              {where ? <span>{where}</span> : null}
              {item.owner ? <span>owner: {item.owner}</span> : null}
              {item.due ? <span>due: {item.due}</span> : null}
              {item.status ? <span>status: {item.status}</span> : null}
              {item.life_commitment_id ? (
                <span className="meeting-linked">
                  Life: {item.life_commitment_id}
                </span>
              ) : null}
            </div>
          </li>
        );
      })}
    </ul>
  );
}

export function MeetingsWorkspace({ onAuthLost }: { onAuthLost: () => void }) {
  const [meetings, setMeetings] = useState<MeetingSummary[]>([]);
  const [selectedId, setSelectedId] = useState("");
  const [detail, setDetail] = useState<MeetingRecord | null>(null);
  const [query, setQuery] = useState("");
  const [searchNote, setSearchNote] = useState("");
  const [loadingList, setLoadingList] = useState(true);
  const [loadingDetail, setLoadingDetail] = useState(false);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [showForm, setShowForm] = useState(false);
  const [createGoal, setCreateGoal] = useState(false);
  const [form, setForm] = useState({
    title: "",
    attendees: "",
    tags: "",
    transcript: "",
  });
  const fileRef = useRef<HTMLInputElement>(null);

  const fail = useCallback(
    (exc: unknown, prefix: string) => {
      if (exc instanceof ApiError && exc.status === 401) {
        onAuthLost();
        return;
      }
      setError(`${prefix}: ${exc instanceof Error ? exc.message : "request failed"}`);
    },
    [onAuthLost],
  );

  const loadDetail = useCallback(
    async (id: string) => {
      if (!id) {
        setDetail(null);
        return;
      }
      setLoadingDetail(true);
      try {
        const data = await getMeeting(id);
        setDetail(data.meeting);
      } catch (exc) {
        if (exc instanceof ApiError && exc.status === 401) {
          onAuthLost();
          return;
        }
        if (exc instanceof ApiError && exc.status === 404) {
          setDetail(null);
          setSelectedId("");
          return;
        }
        fail(exc, "Could not load meeting");
      } finally {
        setLoadingDetail(false);
      }
    },
    [fail, onAuthLost],
  );

  const refreshList = useCallback(
    async (rawQuery = query) => {
      setLoadingList(true);
      try {
        const data = await getMeetings(rawQuery.trim());
        setMeetings(data.meetings || []);
        setSearchNote(rawQuery.trim() ? `Search: ${rawQuery.trim()}` : "");
        setSelectedId((current) => {
          if (current) return current;
          return data.meetings?.[0]?.id || "";
        });
      } catch (exc) {
        if (exc instanceof ApiError && exc.status === 401) {
          onAuthLost();
          return;
        }
        fail(exc, "Could not load meetings");
      } finally {
        setLoadingList(false);
      }
    },
    [fail, onAuthLost, query],
  );

  useEffect(() => {
    void refreshList("");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (selectedId) void loadDetail(selectedId);
    else setDetail(null);
  }, [selectedId, loadDetail]);

  useEffect(() => {
    if (!notice) return;
    const timer = window.setTimeout(() => setNotice(""), 6000);
    return () => window.clearTimeout(timer);
  }, [notice]);

  async function submitSearch(event: FormEvent) {
    event.preventDefault();
    await refreshList(query);
  }

  async function clearSearch() {
    setQuery("");
    await refreshList("");
  }

  async function importFile(file: File | undefined) {
    if (!file) return;
    if (file.size > 2_000_000) {
      setError("Transcript file is too large (max 2 MB).");
      return;
    }
    try {
      const text = await file.text();
      setForm((prev) => ({
        ...prev,
        transcript: text,
        title: prev.title.trim() || file.name.replace(/\.[^.]+$/, ""),
      }));
    } catch (exc) {
      setError(
        `Could not read transcript file: ${exc instanceof Error ? exc.message : "read failed"}`,
      );
    }
  }

  async function submitMeeting(event: FormEvent) {
    event.preventDefault();
    if (busy) return;
    const title = form.title.trim();
    const transcript = form.transcript.trim();
    if (!transcript) {
      setError("Paste or import a transcript first.");
      return;
    }
    setBusy("create");
    setError("");
    try {
      const res = await createMeeting({
        title,
        transcript,
        attendees: splitCsv(form.attendees),
        tags: splitCsv(form.tags),
      });
      setForm({ title: "", attendees: "", tags: "", transcript: "" });
      setShowForm(false);
      setSelectedId(res.meeting.id);
      setNotice("Meeting notes saved locally.");
      await refreshList("");
    } catch (exc) {
      fail(exc, "Could not save meeting");
    } finally {
      setBusy("");
    }
  }

  async function applyToLife() {
    if (!detail || busy) return;
    setBusy("life");
    setError("");
    try {
      const res = await applyMeetingToLife(detail.id, createGoal);
      const parts = [
        `${res.commitments_created?.length || 0} commitment(s) added`,
        res.commitments_skipped ? `${res.commitments_skipped} already linked` : "",
        res.goal_created ? "follow-up goal added" : "",
      ].filter(Boolean);
      setNotice(`Life updated: ${parts.join(", ")}.`);
      await loadDetail(detail.id);
    } catch (exc) {
      fail(exc, "Could not apply meeting to Life");
    } finally {
      setBusy("");
    }
  }

  async function downloadCalendar() {
    if (!detail || busy) return;
    setBusy("calendar");
    setError("");
    try {
      const res = await exportMeetingCalendar(detail.id);
      const ics = typeof res.ics === "string" ? res.ics : "";
      if (!ics) {
        setError("Host did not return calendar content.");
        return;
      }
      const blob = new Blob([ics], { type: "text/calendar;charset=utf-8" });
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = `${detail.id}.ics`;
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
      URL.revokeObjectURL(url);
      setNotice(
        `Calendar exported locally (${res.events || 0} event${res.events === 1 ? "" : "s"}).`,
      );
    } catch (exc) {
      fail(exc, "Could not export calendar");
    } finally {
      setBusy("");
    }
  }

  const linkedCommitments = useMemo(
    () => detail?.linked?.life_commitment_ids?.length || 0,
    [detail],
  );

  return (
    <div className="workspace-view workflow-workspace meetings-workspace">
      <section className="workflow-hero">
        <div>
          <span className="eyebrow">LOCAL-FIRST MEETING NOTES // NO BOT, NO CLOUD</span>
          <h1>Meeting Notes</h1>
          <p>
            Import a transcript or paste one, get deterministic decisions and action
            items, then opt in to Life commitments or a local .ics calendar file.
          </p>
        </div>
        <div className="workflow-hero-meta">
          <span className="workflow-badge">
            <Sparkles size={12} /> {meetings.length} saved
          </span>
          <span className="workflow-badge muted">refs/meetings/</span>
        </div>
      </section>

      {error ? (
        <div className="workspace-alert error" role="alert">
          <X size={15} />
          <div>
            <strong>Meeting Notes error</strong>
            <span>{error}</span>
          </div>
          <button
            type="button"
            className="ghost-btn tiny"
            onClick={() => setError("")}
          >
            Dismiss
          </button>
        </div>
      ) : null}
      {notice ? (
        <div className="workspace-alert success" role="status">
          <CheckCircle2 size={15} />
          <div>
            <strong>Done</strong>
            <span>{notice}</span>
          </div>
        </div>
      ) : null}

      <div className="workflow-layout">
        <aside className="workflow-pane panel workflow-list-pane">
          <header className="workflow-pane-head">
            <div>
              <span className="eyebrow">MEETINGS</span>
              <strong>{searchNote || `${meetings.length} note${meetings.length === 1 ? "" : "s"}`}</strong>
            </div>
            <div className="workflow-head-actions">
              <button
                type="button"
                className="primary-btn small"
                onClick={() => {
                  setShowForm(true);
                  setError("");
                }}
              >
                <Plus size={13} /> New
              </button>
              <button
                type="button"
                className="icon-btn small"
                title="Refresh meetings"
                aria-label="Refresh meetings"
                onClick={() => void refreshList(query)}
              >
                <RefreshCw size={13} className={loadingList ? "spin" : ""} />
              </button>
            </div>
          </header>

          <form className="workflow-search-form" onSubmit={(event) => void submitSearch(event)}>
            <Search size={13} />
            <input
              id="meeting-search"
              className="text-input"
              placeholder="Search notes, decisions, actions..."
              value={query}
              onChange={(event) => setQuery(event.target.value)}
            />
            <button type="submit" className="ghost-btn tiny">
              Search
            </button>
            {searchNote ? (
              <button
                type="button"
                className="ghost-btn tiny"
                onClick={() => void clearSearch()}
              >
                Clear
              </button>
            ) : null}
          </form>

          <div className="workflow-list">
            {loadingList && !meetings.length ? (
              <div className="workspace-empty">Loading meetings...</div>
            ) : meetings.length === 0 ? (
              <div className="workspace-empty">
                {searchNote
                  ? "No meeting notes matched that search."
                  : "No meetings yet. Click New to paste or import a transcript."}
              </div>
            ) : (
              meetings.map((item) => (
                <button
                  key={item.id}
                  type="button"
                  className={`workflow-list-row ${selectedId === item.id ? "active" : ""}`}
                  onClick={() => {
                    setSelectedId(item.id);
                    setShowForm(false);
                    setError("");
                  }}
                >
                  <span className="workflow-list-title">
                    <CalendarClock size={13} /> {item.title || "Untitled meeting"}
                  </span>
                  <span className="workflow-list-sub">
                    {formatWhen(item.created_at)} · decisions {item.decisions ?? 0} ·
                    open actions {item.open_actions ?? 0}
                  </span>
                  {item.snippet ? (
                    <span className="workflow-list-snippet">{item.snippet}</span>
                  ) : item.summary ? (
                    <span className="workflow-list-snippet">{item.summary}</span>
                  ) : null}
                </button>
              ))
            )}
          </div>
        </aside>

        <section className="workflow-pane panel workflow-detail-pane">
          {showForm ? (
            <form className="workflow-form" onSubmit={(event) => void submitMeeting(event)}>
              <header className="workflow-detail-head">
                <div>
                  <span className="eyebrow">NEW MEETING NOTE</span>
                  <h2>Paste or import a transcript</h2>
                </div>
                <button
                  type="button"
                  className="icon-btn small"
                  onClick={() => setShowForm(false)}
                  aria-label="Close new meeting form"
                >
                  <X size={14} />
                </button>
              </header>
              <div className="workflow-form-grid">
                <label>
                  <span>TITLE</span>
                  <input
                    id="meeting-title"
                    className="text-input"
                    value={form.title}
                    placeholder="Weekly sync"
                    onChange={(event) =>
                      setForm((prev) => ({ ...prev, title: event.target.value }))
                    }
                  />
                </label>
                <label>
                  <span>ATTENDEES</span>
                  <input
                    id="meeting-attendees"
                    className="text-input"
                    value={form.attendees}
                    placeholder="Alice, Bob"
                    onChange={(event) =>
                      setForm((prev) => ({ ...prev, attendees: event.target.value }))
                    }
                  />
                </label>
                <label>
                  <span>TAGS</span>
                  <input
                    id="meeting-tags"
                    className="text-input"
                    value={form.tags}
                    placeholder="planning, launch"
                    onChange={(event) =>
                      setForm((prev) => ({ ...prev, tags: event.target.value }))
                    }
                  />
                </label>
              </div>
              <div className="workflow-form-actions">
                <input
                  ref={fileRef}
                  type="file"
                  accept=".txt,.md,.vtt,.srt,.json,text/plain,application/json"
                  hidden
                  onChange={(event) => {
                    const file = event.target.files?.[0];
                    event.target.value = "";
                    void importFile(file);
                  }}
                />
                <button
                  type="button"
                  className="ghost-btn small"
                  onClick={() => fileRef.current?.click()}
                >
                  <FileText size={13} /> Import transcript file
                </button>
                <span className="workflow-hint">
                  Local .txt/.md/.vtt/.srt/.json; nothing is uploaded.
                </span>
              </div>
              <label className="workflow-transcript-label">
                <span>TRANSCRIPT</span>
                <textarea
                  id="meeting-transcript"
                  className="text-area workflow-transcript"
                  rows={12}
                  value={form.transcript}
                  placeholder={"[00:00] Alice: We decided to ship Friday.\n[00:10] Bob: Action: update pricing by 2026-12-24."}
                  onChange={(event) =>
                    setForm((prev) => ({ ...prev, transcript: event.target.value }))
                  }
                />
              </label>
              <div className="workflow-form-actions end">
                <button
                  type="button"
                  className="ghost-btn small"
                  onClick={() => setShowForm(false)}
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  className="primary-btn small"
                  disabled={busy === "create" || !form.transcript.trim()}
                >
                  <ClipboardList size={13} />
                  {busy === "create" ? "Saving..." : "Save meeting notes"}
                </button>
              </div>
            </form>
          ) : loadingDetail && !detail ? (
            <div className="workspace-empty">Loading meeting notes...</div>
          ) : !detail ? (
            <div className="workflow-detail-empty">
              <CalendarClock size={28} />
              <h2>No meeting selected</h2>
              <p>
                Choose a meeting on the left, or create a new one from a local
                transcript. Notes stay on this host.
              </p>
            </div>
          ) : (
            <div className="meeting-detail">
              <header className="workflow-detail-head">
                <div>
                  <span className="eyebrow">MEETING // {detail.source || "transcript"}</span>
                  <h2>{detail.title || "Untitled meeting"}</h2>
                  <div className="workflow-meta-chips">
                    <span>{formatWhen(detail.started_at || detail.created_at)}</span>
                    {detail.participants?.length ? (
                      <span>{detail.participants.join(", ")}</span>
                    ) : null}
                    {(detail.tags || []).map((tag) => (
                      <span key={tag} className="workflow-chip">
                        #{tag}
                      </span>
                    ))}
                  </div>
                </div>
                <div className="workflow-head-actions">
                  <button
                    type="button"
                    className="ghost-btn small"
                    disabled={busy === "life" || detail.action_items?.length === 0}
                    onClick={() => void applyToLife()}
                    title="Write open action items into GRID Life commitments"
                  >
                    <LifeBuoy size={13} />
                    {busy === "life" ? "Applying..." : "Apply to Life"}
                  </button>
                  <button
                    type="button"
                    className="ghost-btn small"
                    disabled={busy === "calendar"}
                    onClick={() => void downloadCalendar()}
                  >
                    <Download size={13} />
                    {busy === "calendar" ? "Exporting..." : "Download .ics"}
                  </button>
                </div>
              </header>

              <div className="meeting-life-options">
                <label className="workflow-check">
                  <input
                    type="checkbox"
                    checked={createGoal}
                    onChange={(event) => setCreateGoal(event.target.checked)}
                  />
                  <span>Also create a Life follow-up goal</span>
                </label>
                {linkedCommitments ? (
                  <span className="workflow-hint">
                    {linkedCommitments} action item(s) already linked to Life
                  </span>
                ) : null}
              </div>

              {detail.summary ? (
                <section className="meeting-section">
                  <h3>Summary</h3>
                  <p className="meeting-summary">{detail.summary}</p>
                </section>
              ) : null}

              {detail.key_points?.length ? (
                <section className="meeting-section">
                  <h3>Key points</h3>
                  <ul className="meeting-key-points">
                    {detail.key_points.map((point, index) => (
                      <li key={`${index}-${point.slice(0, 20)}`}>{point}</li>
                    ))}
                  </ul>
                </section>
              ) : null}

              {detail.decisions?.length ? (
                <section className="meeting-section">
                  <h3>
                    <CheckCircle2 size={14} /> Decisions ({detail.decisions.length})
                  </h3>
                  <AttributionList items={detail.decisions} kind="decisions" />
                </section>
              ) : null}

              {detail.action_items?.length ? (
                <section className="meeting-section">
                  <h3>
                    <ClipboardList size={14} /> Action items ({detail.action_items.length})
                  </h3>
                  <AttributionList items={detail.action_items} kind="actions" />
                </section>
              ) : null}

              {detail.follow_ups?.length ? (
                <section className="meeting-section">
                  <h3>Follow-ups</h3>
                  <AttributionList items={detail.follow_ups} kind="follow_ups" />
                </section>
              ) : null}

              {detail.risks?.length ? (
                <section className="meeting-section">
                  <h3>Risks</h3>
                  <AttributionList items={detail.risks} kind="risks" />
                </section>
              ) : null}

              {detail.quotes?.length ? (
                <section className="meeting-section">
                  <h3>Quotes</h3>
                  <AttributionList items={detail.quotes} kind="quotes" />
                </section>
              ) : null}

              {detail.transcript ? (
                <details className="meeting-transcript-details">
                  <summary>Transcript ({detail.transcript.length.toLocaleString()} chars)</summary>
                  <pre>{detail.transcript}</pre>
                </details>
              ) : null}
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
