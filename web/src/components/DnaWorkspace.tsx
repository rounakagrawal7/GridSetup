import { useCallback, useEffect, useRef, useState } from "react";
import {
  Archive,
  ArchiveRestore,
  Check,
  ChevronDown,
  Copy,
  FilePlus2,
  GitBranch,
  History,
  Layers,
  MessageSquare,
  Plus,
  RefreshCw,
  Sparkles,
  Trash2,
  Wrench,
  X,
} from "lucide-react";
import {
  ApiError,
  archiveDnaRoom,
  askDnaRoom,
  createDnaRoom,
  decideDnaProposal,
  deleteDnaRoom,
  getDnaDiff,
  getDnaGenerations,
  getDnaRoom,
  getDnaRooms,
  postDnaGap,
  proposeDnaRoom,
  sendDnaMessage,
  stopDnaRoom,
  streamDnaRoom,
} from "../api";
import type {
  DnaDiffFile,
  DnaGeneration,
  DnaMessage,
  DnaRoom,
} from "../types";
import { DnaMessageCard } from "./DnaMessageCard";

const ROOM_TITLE = "GRID x OpenCode";

function budgetText(room: DnaRoom): string {
  const turns =
    room.turn_budget > 0
      ? `${room.turns}/${room.turn_budget}`
      : `${room.turns}/∞`;
  const tokens =
    room.token_budget > 0
      ? `~${room.tokens}/${room.token_budget}`
      : `~${room.tokens}/∞`;
  return `turns ${turns} · tokens ${tokens}`;
}

function formatWhen(value?: string): string {
  if (!value) return "";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value.slice(0, 16);
  const now = new Date();
  if (date.toDateString() === now.toDateString()) {
    return date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  }
  return date.toLocaleDateString([], { month: "short", day: "numeric" });
}

function metaText(message: DnaMessage, key: string): string {
  const value = message.meta?.[key];
  return typeof value === "string" ? value : "";
}

function metaNum(message: DnaMessage, key: string): number {
  const value = message.meta?.[key];
  return typeof value === "number" ? value : Number(value) || 0;
}

function emptyGapForm() {
  return {
    task: "",
    expected: "",
    actual: "",
    tool: "",
    suggested_help: "",
    attempts: "",
  };
}

export function DnaWorkspace({ onAuthLost }: { onAuthLost: () => void }) {
  const [rooms, setRooms] = useState<DnaRoom[]>([]);
  const [includeArchived, setIncludeArchived] = useState(false);
  const [activeRoomId, setActiveRoomId] = useState("");
  const [room, setRoom] = useState<DnaRoom | null>(null);
  const [messages, setMessages] = useState<DnaMessage[]>([]);
  const [loadingRooms, setLoadingRooms] = useState(true);
  const [loadingRoom, setLoadingRoom] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [input, setInput] = useState("");
  const [roomsOpen, setRoomsOpen] = useState(false);
  const [deleteArmId, setDeleteArmId] = useState("");
  const [generations, setGenerations] = useState<DnaGeneration[]>([]);
  const [showGenerations, setShowGenerations] = useState(false);
  const [diffs, setDiffs] = useState<Record<string, DnaDiffFile[]>>({});
  const [diffLoading, setDiffLoading] = useState("");
  const [changesFor, setChangesFor] = useState("");
  const [changesNotes, setChangesNotes] = useState("");
  const [proposeOpen, setProposeOpen] = useState(false);
  const [proposeText, setProposeText] = useState("");
  const [gapOpen, setGapOpen] = useState(false);
  const [gapForm, setGapForm] = useState(emptyGapForm);
  const [copied, setCopied] = useState(false);

  const bootedRef = useRef(false);
  const activeRoomRef = useRef("");
  const lastIdRef = useRef(0);
  const nearBottomRef = useRef(true);
  const listRef = useRef<HTMLDivElement>(null);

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

  const applyRoom = useCallback((next: DnaRoom) => {
    setRoom((prev) =>
      prev && prev.id === next.id ? { ...prev, ...next } : prev,
    );
    setRooms((prev) => {
      if (!prev.some((item) => item.id === next.id)) return prev;
      return prev.map((item) =>
        item.id === next.id ? { ...item, ...next } : item,
      );
    });
  }, []);

  const mergeMessages = useCallback((incoming: DnaMessage[]) => {
    if (!incoming.length) return;
    setMessages((prev) => {
      const map = new Map<number, DnaMessage>();
      for (const item of prev) map.set(item.id, item);
      for (const item of incoming) {
        if (item.id > lastIdRef.current) lastIdRef.current = item.id;
        const existing = map.get(item.id);
        map.set(item.id, existing ? { ...existing, ...item } : item);
      }
      return Array.from(map.values()).sort((a, b) => a.id - b.id);
    });
  }, []);

  const clearRoom = useCallback(() => {
    activeRoomRef.current = "";
    setActiveRoomId("");
    setRoom(null);
    setMessages([]);
    setLoadingRoom(false);
    setRoomsOpen(false);
    setChangesFor("");
    setChangesNotes("");
    setProposeOpen(false);
    setGapOpen(false);
    lastIdRef.current = 0;
  }, []);

  const loadDelta = useCallback(
    async (id: string) => {
      try {
        const payload = await getDnaRoom(id, lastIdRef.current);
        if (activeRoomRef.current !== id) return;
        applyRoom(payload.room);
        mergeMessages(payload.messages || []);
      } catch (exc) {
        if (exc instanceof ApiError && exc.status === 401) onAuthLost();
      }
    },
    [applyRoom, mergeMessages, onAuthLost],
  );

  const loadRoom = useCallback(
    async (id: string, seed?: DnaRoom | null, known?: DnaRoom[]) => {
      activeRoomRef.current = id;
      setActiveRoomId(id);
      setRoomsOpen(false);
      setLoadingRoom(true);
      setError("");
      setInput("");
      setDeleteArmId("");
      setChangesFor("");
      setChangesNotes("");
      setProposeOpen(false);
      setProposeText("");
      setGapOpen(false);
      setGapForm(emptyGapForm());
      setMessages([]);
      lastIdRef.current = 0;
      nearBottomRef.current = true;
      const fallback =
        seed ||
        known?.find((item) => item.id === id) ||
        rooms.find((item) => item.id === id) ||
        null;
      setRoom(fallback);
      try {
        const payload = await getDnaRoom(id, 0);
        if (activeRoomRef.current !== id) return;
        applyRoom(payload.room);
        const sorted = [...(payload.messages || [])].sort((a, b) => a.id - b.id);
        setMessages(sorted);
        lastIdRef.current = sorted.length ? sorted[sorted.length - 1].id : 0;
        setRooms((prev) => {
          if (prev.some((item) => item.id === payload.room.id)) {
            return prev.map((item) =>
              item.id === payload.room.id ? { ...item, ...payload.room } : item,
            );
          }
          return [payload.room, ...prev];
        });
      } catch (exc) {
        if (activeRoomRef.current === id) fail(exc, "Could not open room");
      } finally {
        if (activeRoomRef.current === id) setLoadingRoom(false);
      }
    },
    [applyRoom, fail, rooms],
  );

  // Bootstrap: load rooms, create a starter room when the bus is empty, open it.
  useEffect(() => {
    if (bootedRef.current) return;
    bootedRef.current = true;
    let cancelled = false;
    (async () => {
      setLoadingRooms(true);
      try {
        let list = (await getDnaRooms(false)).rooms || [];
        if (!list.some((item) => !item.archived)) {
          const created = await createDnaRoom(ROOM_TITLE);
          list = [created.room, ...list];
        }
        if (cancelled) return;
        setRooms(list);
        const first = list.find((item) => !item.archived) || list[0];
        if (first) await loadRoom(first.id, first, list);
      } catch (exc) {
        if (!cancelled) fail(exc, "Could not load DNA rooms.");
      } finally {
        if (!cancelled) {
          setLoadingRooms(false);
          setLoadingRoom(false);
        }
      }
    })();
    return () => {
      cancelled = true;
    };
    // Boot runs once on mount; loadRoom captures the initial state.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Live room events (SSE) with reconnect; falls back to polling if needed.
  useEffect(() => {
    if (!activeRoomId || loadingRoom) return;
    const id = activeRoomId;
    let stopped = false;
    const controller = new AbortController();
    async function connect() {
      while (!stopped) {
        try {
          await streamDnaRoom(
            id,
            lastIdRef.current,
            {
              onRoom: (next) => {
                if (!stopped && next.id === id) applyRoom(next);
              },
              onMessage: (message) => {
                if (!stopped) mergeMessages([message]);
              },
            },
            controller.signal,
          );
        } catch (exc) {
          if (stopped) return;
          if (exc instanceof ApiError && exc.status === 401) {
            onAuthLost();
            return;
          }
          if (exc instanceof ApiError && (exc.status === 404 || exc.status === 400)) {
            return;
          }
        }
        if (stopped) return;
        await new Promise((resolve) => setTimeout(resolve, 1500));
      }
    }
    void connect();
    const fallback = window.setInterval(() => {
      if (!document.hidden && !stopped) void loadDelta(id);
    }, 4000);
    return () => {
      stopped = true;
      controller.abort();
      window.clearInterval(fallback);
    };
  }, [activeRoomId, loadingRoom, applyRoom, mergeMessages, onAuthLost, loadDelta]);

  useEffect(() => {
    const node = listRef.current;
    if (node && nearBottomRef.current) node.scrollTop = node.scrollHeight;
  }, [messages.length, activeRoomId]);

  const status = room?.status || "idle";
  const busyStatus = ["thinking", "proposing", "stopping"].includes(status);
  const canInteract = Boolean(room) && !busy;

  function handleListScroll() {
    const node = listRef.current;
    if (!node) return;
    nearBottomRef.current =
      node.scrollHeight - node.scrollTop - node.clientHeight < 120;
  }

  async function refreshRooms(archived = includeArchived) {
    try {
      const res = await getDnaRooms(archived);
      setRooms(res.rooms || []);
      return res.rooms || [];
    } catch (exc) {
      fail(exc, "Could not refresh DNA rooms.");
      return null;
    }
  }

  async function createRoom() {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      const created = await createDnaRoom(ROOM_TITLE);
      setRooms((prev) => [
        created.room,
        ...prev.filter((item) => item.id !== created.room.id),
      ]);
      setRoomsOpen(false);
      await loadRoom(created.room.id, created.room);
    } catch (exc) {
      fail(exc, "Could not create a DNA room.");
    } finally {
      setBusy(false);
    }
  }

  async function openRoom(id: string, seed?: DnaRoom) {
    if (id === activeRoomRef.current && room) {
      setRoomsOpen(false);
      return;
    }
    await loadRoom(id, seed);
  }

  async function sendUserMessage() {
    const current = room;
    if (!current || busy) return;
    const text = input.trim();
    if (!text || current.status === "thinking") return;
    setInput("");
    setBusy(true);
    setError("");
    try {
      const res = await sendDnaMessage(current.id, text);
      mergeMessages([res.message]);
      await loadDelta(current.id);
    } catch (exc) {
      setInput(text);
      fail(exc, "Could not send message");
    } finally {
      setBusy(false);
    }
  }

  async function askGrid() {
    const current = room;
    if (!current || busy) return;
    const text = input.trim();
    if (!text || current.status === "thinking") return;
    setInput("");
    setBusy(true);
    setError("");
    try {
      await askDnaRoom(current.id, text);
      await loadDelta(current.id);
    } catch (exc) {
      setInput(text);
      fail(exc, "GRID could not start replying");
    } finally {
      setBusy(false);
    }
  }

  async function stopRoom() {
    const current = room;
    if (!current || busy) return;
    setBusy(true);
    setError("");
    try {
      await stopDnaRoom(current.id);
      await loadDelta(current.id);
    } catch (exc) {
      fail(exc, "Could not stop room");
    } finally {
      setBusy(false);
    }
  }

  async function decideProposal(proposalId: string, approve: boolean) {
    const current = room;
    if (!current || busy || !proposalId) return;
    setBusy(true);
    setError("");
    try {
      await decideDnaProposal(
        proposalId,
        approve ? "approve" : "reject",
        approve ? { approver: "user" } : {},
      );
      setChangesFor("");
      setChangesNotes("");
      await loadDelta(current.id);
    } catch (exc) {
      fail(exc, "Could not submit proposal decision");
    } finally {
      setBusy(false);
    }
  }

  async function submitChanges(proposalId: string) {
    const current = room;
    if (!current || busy || !proposalId) return;
    setBusy(true);
    setError("");
    try {
      await decideDnaProposal(proposalId, "request-changes", {
        notes: changesNotes.trim(),
      });
      setChangesFor("");
      setChangesNotes("");
      await loadDelta(current.id);
    } catch (exc) {
      fail(exc, "Could not request changes");
    } finally {
      setBusy(false);
    }
  }

  async function loadDiff(proposalId: string) {
    if (!proposalId || diffLoading === proposalId) return;
    setDiffLoading(proposalId);
    setError("");
    try {
      const res = await getDnaDiff(proposalId);
      setDiffs((prev) => ({ ...prev, [proposalId]: res.files || [] }));
    } catch (exc) {
      fail(exc, "Could not load proposal diff");
    } finally {
      setDiffLoading("");
    }
  }

  async function submitProposal() {
    const current = room;
    if (!current || busy) return;
    const request = proposeText.trim();
    if (!request) return;
    setBusy(true);
    setError("");
    try {
      await proposeDnaRoom(current.id, request);
      setProposeText("");
      setProposeOpen(false);
      await loadDelta(current.id);
    } catch (exc) {
      fail(exc, "Could not start proposal");
    } finally {
      setBusy(false);
    }
  }

  async function submitGap() {
    const current = room;
    if (!current || busy) return;
    const task = gapForm.task.trim();
    if (!task) {
      setError("Gap task is required.");
      return;
    }
    setBusy(true);
    setError("");
    try {
      await postDnaGap(current.id, {
        task,
        expected: gapForm.expected.trim(),
        actual: gapForm.actual.trim(),
        tool: gapForm.tool.trim(),
        attempts: Number(gapForm.attempts) || 0,
        evidence: gapForm.actual.trim(),
        suggested_help: gapForm.suggested_help.trim(),
        wake: true,
      });
      setGapForm(emptyGapForm());
      setGapOpen(false);
      await loadDelta(current.id);
    } catch (exc) {
      fail(exc, "Could not record gap");
    } finally {
      setBusy(false);
    }
  }

  async function askGap(message: DnaMessage) {
    const current = room;
    if (!current || busy) return;
    const task = metaText(message, "task") || metaText(message, "trigger");
    const expected = metaText(message, "expected");
    const actual =
      metaText(message, "actual") || metaText(message, "evidence");
    const suggested =
      metaText(message, "suggested_help") || metaText(message, "request");
    if (!task) return;
    setBusy(true);
    setError("");
    try {
      await postDnaGap(current.id, {
        task,
        expected,
        actual,
        evidence: actual,
        tool: metaText(message, "tool"),
        attempts: metaNum(message, "attempts"),
        suggested_help: suggested,
        wake: true,
      });
      await loadDelta(current.id);
    } catch (exc) {
      fail(exc, "Could not ask OpenCode");
    } finally {
      setBusy(false);
    }
  }

  async function toggleArchived() {
    if (busy) return;
    const next = !includeArchived;
    setIncludeArchived(next);
    setError("");
    await refreshRooms(next);
  }

  async function toggleArchiveRoom(target: DnaRoom) {
    if (busy) return;
    const archive = !target.archived;
    setBusy(true);
    setError("");
    try {
      await archiveDnaRoom(target.id, archive);
      const list = await refreshRooms(includeArchived);
      if (archive && target.id === activeRoomRef.current) {
        const nextRoom = (list || []).find((item) => !item.archived);
        if (nextRoom) await loadRoom(nextRoom.id, nextRoom, list || undefined);
        else clearRoom();
      }
    } catch (exc) {
      fail(exc, "Could not archive room");
    } finally {
      setBusy(false);
    }
  }

  async function confirmDelete(target: DnaRoom) {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      await deleteDnaRoom(target.id);
      setDeleteArmId("");
      const remaining = rooms.filter((item) => item.id !== target.id);
      setRooms(remaining);
      if (target.id === activeRoomRef.current) {
        const nextRoom = remaining.find((item) => !item.archived) || remaining[0];
        if (nextRoom) await loadRoom(nextRoom.id, nextRoom, remaining);
        else clearRoom();
      }
    } catch (exc) {
      fail(exc, "Could not delete room");
    } finally {
      setBusy(false);
    }
  }

  async function toggleGenerations() {
    const next = !showGenerations;
    setShowGenerations(next);
    if (!next) return;
    try {
      const res = await getDnaGenerations();
      setGenerations(res.generations || []);
    } catch (exc) {
      fail(exc, "Could not load generations");
    }
  }

  async function refreshGenerations() {
    try {
      const res = await getDnaGenerations();
      setGenerations(res.generations || []);
    } catch (exc) {
      fail(exc, "Could not load generations");
    }
  }

  async function copyTranscript() {
    if (!room) return;
    const transcript = buildTranscript(room, messages);
    try {
      await navigator.clipboard.writeText(transcript);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1500);
    } catch {
      // clipboard unavailable
    }
  }

  return (
    <div className={`workspace-view dna-workspace ${roomsOpen ? "rooms-open" : ""}`}>
      <div className="dna-layout">
        <aside className="dna-rooms-pane panel">
          <header className="dna-pane-head">
            <div>
              <span className="eyebrow">DNA BUS // ROOMS</span>
              <strong>
                {rooms.length} channel{rooms.length === 1 ? "" : "s"}
              </strong>
            </div>
            <div className="dna-pane-head-actions">
              <button
                type="button"
                className="icon-btn small"
                onClick={() => void refreshRooms()}
                title="Refresh rooms"
                aria-label="Refresh rooms"
              >
                <RefreshCw size={13} />
              </button>
              <button
                type="button"
                className="icon-btn small dna-rooms-close"
                onClick={() => setRoomsOpen(false)}
                aria-label="Close rooms"
              >
                <X size={14} />
              </button>
            </div>
          </header>
          <div className="dna-room-controls">
            <button
              type="button"
              className="primary-btn small"
              onClick={() => void createRoom()}
              disabled={busy}
            >
              <Plus size={13} /> New room
            </button>
            <button
              type="button"
              className={`ghost-btn small ${includeArchived ? "active" : ""}`}
              onClick={() => void toggleArchived()}
              disabled={busy}
            >
              <Archive size={12} />
              {includeArchived ? "Hide archived" : "Archived"}
            </button>
          </div>
          <div className="dna-room-list">
            {loadingRooms && !rooms.length ? (
              <div className="workspace-empty">Loading rooms…</div>
            ) : rooms.length === 0 ? (
              <div className="workspace-empty">
                No rooms yet. Create one to open a DNA channel.
              </div>
            ) : (
              rooms.map((item) => {
                const active = item.id === activeRoomId;
                return (
                  <div
                    key={item.id}
                    className={`dna-room-row ${active ? "active" : ""} ${
                      item.archived ? "archived" : ""
                    }`}
                  >
                    <button
                      type="button"
                      className="dna-room-open"
                      onClick={() => void openRoom(item.id, item)}
                    >
                      <span className="dna-room-title">
                        {item.title}
                        {item.archived ? " · archived" : ""}
                      </span>
                      <span className="dna-room-meta">
                        <i className={`dna-status-dot status-${item.status}`} />
                        {item.status} · gen {item.generation} ·{" "}
                        {item.message_count} msg
                      </span>
                      <span className="dna-room-budget">
                        {budgetText(item)} · {formatWhen(item.updated_at)}
                      </span>
                    </button>
                    <div className="dna-room-row-actions">
                      {deleteArmId === item.id ? (
                        <>
                          <button
                            type="button"
                            className="ghost-btn tiny danger"
                            disabled={busy}
                            onClick={() => void confirmDelete(item)}
                          >
                            Delete
                          </button>
                          <button
                            type="button"
                            className="ghost-btn tiny"
                            onClick={() => setDeleteArmId("")}
                          >
                            Cancel
                          </button>
                        </>
                      ) : (
                        <>
                          <button
                            type="button"
                            className="icon-btn small"
                            title={item.archived ? "Restore room" : "Archive room"}
                            aria-label={
                              item.archived ? "Restore room" : "Archive room"
                            }
                            disabled={busy}
                            onClick={() => void toggleArchiveRoom(item)}
                          >
                            {item.archived ? (
                              <ArchiveRestore size={12} />
                            ) : (
                              <Archive size={12} />
                            )}
                          </button>
                          <button
                            type="button"
                            className="icon-btn small danger"
                            title="Delete room"
                            aria-label="Delete room"
                            disabled={busy}
                            onClick={() => setDeleteArmId(item.id)}
                          >
                            <Trash2 size={12} />
                          </button>
                        </>
                      )}
                    </div>
                  </div>
                );
              })
            )}
          </div>
          <div className="dna-generations">
            <div className="dna-generations-head">
              <button
                type="button"
                className="dna-generations-toggle"
                onClick={() => void toggleGenerations()}
                aria-expanded={showGenerations}
              >
                <History size={13} />
                <span>GENERATIONS // {generations.length}</span>
                <ChevronDown
                  size={13}
                  className={showGenerations ? "open" : ""}
                />
              </button>
              {showGenerations ? (
                <button
                  type="button"
                  className="icon-btn small"
                  onClick={() => void refreshGenerations()}
                  title="Refresh generations"
                  aria-label="Refresh generations"
                >
                  <RefreshCw size={12} />
                </button>
              ) : null}
            </div>
            {showGenerations ? (
              <div className="dna-gen-list">
                {generations.length === 0 ? (
                  <div className="workspace-empty compact">
                    No generations yet. Approved Level 2 proposals land here.
                  </div>
                ) : (
                  generations.map((row) => (
                    <div
                      key={`${row.generation}-${row.proposal_id || row.name}`}
                      className={`dna-gen-row ${row.rolled_back ? "rolled" : ""}`}
                    >
                      <span className="dna-gen-num">gen {row.generation}</span>
                      <div>
                        <strong>
                          {row.name} · {row.kind}
                        </strong>
                        <span>
                          {row.rolled_back ? "rolled back" : "active"} · tests{" "}
                          {row.tests_ok ? "pass" : "fail"} ·{" "}
                          {row.proposal_id || "—"}
                        </span>
                      </div>
                    </div>
                  ))
                )}
              </div>
            ) : null}
          </div>
        </aside>

        <section className="dna-room-pane panel">
          {room ? (
            <>
              <header className="dna-room-head">
                <button
                  type="button"
                  className="ghost-btn small dna-rooms-toggle"
                  onClick={() => setRoomsOpen(true)}
                >
                  <Layers size={12} /> Rooms
                </button>
                <div className="dna-room-title-wrap">
                  <span className="eyebrow">DNA ROOM // {room.id}</span>
                  <strong>{room.title}</strong>
                </div>
                <span className={`dna-room-status status-${room.status}`}>
                  <i /> {room.status.toUpperCase()}
                </span>
                <span className="dna-room-stat">GEN {room.generation}</span>
                <span className="dna-room-stat budget">{budgetText(room)}</span>
                {busyStatus ? (
                  <button
                    type="button"
                    className="ghost-btn small danger"
                    onClick={() => void stopRoom()}
                    disabled={busy || room.status === "stopping"}
                  >
                    {room.status === "stopping" ? "Stopping…" : "Stop"}
                  </button>
                ) : null}
                <button
                  type="button"
                  className="ghost-btn small"
                  onClick={() => void copyTranscript()}
                  title="Copy transcript"
                >
                  {copied ? <Check size={12} /> : <Copy size={12} />}
                  {copied ? "Copied" : "Copy"}
                </button>
              </header>

              {error ? (
                <div className="dna-error-banner">
                  <span>{error}</span>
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

              <div
                className="dna-messages"
                ref={listRef}
                onScroll={handleListScroll}
                data-testid="dna-messages"
              >
                {loadingRoom && !messages.length ? (
                  <div className="workspace-empty">
                    Opening the DNA room…
                  </div>
                ) : messages.length === 0 ? (
                  <div className="workspace-empty">
                    No messages yet. Send a note or ask GRID to start the
                    thread.
                  </div>
                ) : (
                  messages.map((message) => {
                    const pid = metaText(message, "proposal_id");
                    return (
                      <DnaMessageCard
                        key={message.id}
                        message={message}
                        canDecide={room.status === "review"}
                        diff={pid ? diffs[pid] : undefined}
                        diffLoading={Boolean(pid) && diffLoading === pid}
                        busy={busy}
                        changesOpen={Boolean(pid) && changesFor === pid}
                        changesNotes={changesNotes}
                        onChangesNotesChange={setChangesNotes}
                        onOpenChanges={(id) => {
                          setChangesFor(id);
                          setChangesNotes("");
                        }}
                        onCancelChanges={() => {
                          setChangesFor("");
                          setChangesNotes("");
                        }}
                        onSubmitChanges={(id) => void submitChanges(id)}
                        onDecision={(id, approve) =>
                          void decideProposal(id, approve)
                        }
                        onLoadDiff={(id) => void loadDiff(id)}
                        onAskGap={(msg) => void askGap(msg)}
                      />
                    );
                  })
                )}
              </div>

              {status === "thinking" ? (
                <div className="dna-room-activity">
                  <i /> GRID is replying into the room…
                </div>
              ) : status === "proposing" ? (
                <div className="dna-room-activity amber">
                  <i /> OpenCode is building a Level 2 proposal…
                </div>
              ) : status === "stopping" ? (
                <div className="dna-room-activity amber">
                  <i /> Stopping after the current step…
                </div>
              ) : null}

              <div className="dna-composer">
                {proposeOpen ? (
                  <form
                    className="dna-inline-form"
                    onSubmit={(event) => {
                      event.preventDefault();
                      void submitProposal();
                    }}
                  >
                    <label htmlFor="dna-propose">
                      LEVEL 2 PROPOSAL // OpenCode builds a skill package from
                      this request
                    </label>
                    <textarea
                      id="dna-propose"
                      className="text-area"
                      rows={2}
                      autoFocus
                      placeholder="Describe the skill or procedure GRID should learn…"
                      value={proposeText}
                      onChange={(event) => setProposeText(event.target.value)}
                    />
                    <div className="dna-inline-actions">
                      <button
                        type="button"
                        className="ghost-btn small"
                        onClick={() => setProposeOpen(false)}
                      >
                        Cancel
                      </button>
                      <button
                        type="submit"
                        className="primary-btn small"
                        disabled={busy || !proposeText.trim()}
                      >
                        <GitBranch size={12} /> Build proposal
                      </button>
                    </div>
                  </form>
                ) : null}

                {gapOpen ? (
                  <form
                    className="dna-inline-form dna-gap-form"
                    onSubmit={(event) => {
                      event.preventDefault();
                      void submitGap();
                    }}
                  >
                    <label htmlFor="dna-gap-task">
                      RECORD GAP // what failed and what would have helped
                    </label>
                    <input
                      id="dna-gap-task"
                      className="text-input"
                      placeholder="Task (required)"
                      value={gapForm.task}
                      onChange={(event) =>
                        setGapForm((prev) => ({
                          ...prev,
                          task: event.target.value,
                        }))
                      }
                    />
                    <textarea
                      className="text-area"
                      rows={2}
                      placeholder="Expected outcome"
                      value={gapForm.expected}
                      onChange={(event) =>
                        setGapForm((prev) => ({
                          ...prev,
                          expected: event.target.value,
                        }))
                      }
                    />
                    <textarea
                      className="text-area"
                      rows={2}
                      placeholder="Actual outcome / evidence"
                      value={gapForm.actual}
                      onChange={(event) =>
                        setGapForm((prev) => ({
                          ...prev,
                          actual: event.target.value,
                        }))
                      }
                    />
                    <div className="dna-gap-form-row">
                      <input
                        className="text-input"
                        placeholder="Tool"
                        value={gapForm.tool}
                        onChange={(event) =>
                          setGapForm((prev) => ({
                            ...prev,
                            tool: event.target.value,
                          }))
                        }
                      />
                      <input
                        className="text-input"
                        inputMode="numeric"
                        placeholder="Attempts"
                        value={gapForm.attempts}
                        onChange={(event) =>
                          setGapForm((prev) => ({
                            ...prev,
                            attempts: event.target.value.replace(/\D/g, ""),
                          }))
                        }
                      />
                    </div>
                    <textarea
                      className="text-area"
                      rows={2}
                      placeholder="Suggested help for OpenCode"
                      value={gapForm.suggested_help}
                      onChange={(event) =>
                        setGapForm((prev) => ({
                          ...prev,
                          suggested_help: event.target.value,
                        }))
                      }
                    />
                    <div className="dna-inline-actions">
                      <button
                        type="button"
                        className="ghost-btn small"
                        onClick={() => setGapOpen(false)}
                      >
                        Cancel
                      </button>
                      <button
                        type="submit"
                        className="primary-btn small"
                        disabled={busy || !gapForm.task.trim()}
                      >
                        <Wrench size={12} /> Record gap
                      </button>
                    </div>
                  </form>
                ) : null}

                <div className="dna-composer-shell">
                  <textarea
                    className="dna-composer-input"
                    rows={2}
                    placeholder="Message the room… (Enter asks GRID, Shift+Enter newline)"
                    value={input}
                    onChange={(event) => setInput(event.target.value)}
                    onKeyDown={(event) => {
                      if (event.key === "Enter" && !event.shiftKey) {
                        event.preventDefault();
                        void askGrid();
                      }
                    }}
                  />
                  <div className="dna-composer-actions">
                    <button
                      type="button"
                      className="ghost-btn small"
                      disabled={
                        !canInteract ||
                        !input.trim() ||
                        room.status === "thinking"
                      }
                      onClick={() => void sendUserMessage()}
                      title="Send as a user message without invoking GRID"
                    >
                      <MessageSquare size={12} /> Send
                    </button>
                    <button
                      type="button"
                      className="primary-btn small"
                      disabled={
                        !canInteract ||
                        !input.trim() ||
                        room.status === "thinking"
                      }
                      onClick={() => void askGrid()}
                    >
                      <Sparkles size={12} /> Ask GRID
                    </button>
                  </div>
                </div>
                <div className="dna-composer-foot">
                  <div className="dna-composer-tools">
                    <button
                      type="button"
                      className={`ghost-btn tiny ${proposeOpen ? "active" : ""}`}
                      disabled={!canInteract || busyStatus}
                      onClick={() => {
                        setProposeOpen((value) => !value);
                        setGapOpen(false);
                      }}
                    >
                      <FilePlus2 size={11} /> Propose skill
                    </button>
                    <button
                      type="button"
                      className={`ghost-btn tiny ${gapOpen ? "active" : ""}`}
                      disabled={!canInteract}
                      onClick={() => {
                        setGapOpen((value) => !value);
                        setProposeOpen(false);
                      }}
                    >
                      <Wrench size={11} /> Record gap
                    </button>
                  </div>
                  <span className="dna-hint">
                    generation {room.generation} · {budgetText(room)}
                  </span>
                </div>
              </div>
            </>
          ) : (
            <div className="dna-room-empty">
              <div className="dna-empty-glyph">
                <GitBranch size={30} />
              </div>
              <span className="eyebrow">DNA EVOLUTION BUS</span>
              <h2>{loadingRooms ? "Opening DNA workspace…" : "No room selected."}</h2>
              <p>
                DNA rooms connect GRID, OpenCode and you. Ask GRID in a room,
                record capability gaps, and review Level 2 skill proposals with
                generation history.
              </p>
              {!loadingRooms ? (
                <button
                  type="button"
                  className="primary-btn"
                  onClick={() => void createRoom()}
                  disabled={busy}
                >
                  <Plus size={14} /> New room
                </button>
              ) : null}
            </div>
          )}
        </section>
      </div>
    </div>
  );
}

function buildTranscript(room: DnaRoom, messages: DnaMessage[]): string {
  const lines = [
    `DNA room: ${room.title} (${room.id})`,
    `Status: ${room.status} · generation ${room.generation}`,
    "",
  ];
  for (const message of messages) {
    lines.push(`[${message.sender}] ${message.content}`, "");
  }
  return lines.join("\n");
}
