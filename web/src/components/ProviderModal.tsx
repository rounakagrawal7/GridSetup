import { useEffect, useMemo, useRef, useState } from "react";
import {
  Check,
  Cloud,
  Cpu,
  KeyRound,
  RefreshCw,
  X,
} from "lucide-react";
import {
  ApiError,
  getProviderModels,
  setModel,
  setProvider,
} from "../api";
import type { ProviderInfo, ProviderOption } from "../types";

function isCloudProvider(option: ProviderOption): boolean {
  return option.id === "openrouter" || option.id === "openai";
}

function normalizeUrl(value: string): string {
  return value.trim().replace(/\/+$/, "");
}

export function ProviderModal({
  info,
  currentModels,
  onClose,
  onApplied,
  onAuthLost,
}: {
  info: ProviderInfo | null;
  currentModels: string[];
  onClose: () => void;
  onApplied: (message: string) => Promise<void> | void;
  onAuthLost: () => void;
}) {
  const providers = info?.providers || [];
  const initial =
    providers.find((item) => item.id === info?.provider) ||
    providers.find((item) => item.available) ||
    providers[0] ||
    null;

  const [selectedId, setSelectedId] = useState(initial?.id || "");
  const [baseUrl, setBaseUrl] = useState(
    initial
      ? initial.id === info?.provider && info?.base_url
        ? info.base_url
        : initial.default_url
      : "",
  );
  const [apiKey, setApiKey] = useState("");
  const [models, setModels] = useState<string[]>(
    initial && initial.id === info?.provider ? currentModels : [],
  );
  const [modelsFor, setModelsFor] = useState(
    initial && initial.id === info?.provider && currentModels.length
      ? initial.id
      : "",
  );
  const [selectedModel, setSelectedModel] = useState(
    initial && initial.id === info?.provider ? info?.model || "" : "",
  );
  const [filter, setFilter] = useState("");
  const [loadingModels, setLoadingModels] = useState(false);
  const [applying, setApplying] = useState(false);
  const [error, setError] = useState("");
  const requestSeq = useRef(0);
  const bootedRef = useRef(false);

  const option = providers.find((item) => item.id === selectedId) || null;
  const isCurrent = Boolean(option && option.id === info?.provider);
  const needsKeyMissing = Boolean(
    option?.needs_key && !option.key_set && !apiKey.trim(),
  );
  const baseUrlDirty = Boolean(
    option &&
      normalizeUrl(baseUrl) !==
        normalizeUrl(
          isCurrent && info?.base_url
            ? info.base_url
            : option.default_url,
        ),
  );
  const canApply =
    Boolean(option && selectedModel) &&
    !loadingModels &&
    !applying &&
    (!isCurrent ||
      selectedModel !== info?.model ||
      apiKey.trim() !== "" ||
      baseUrlDirty);

  useEffect(() => {
    const handler = (event: KeyboardEvent) => {
      if (event.key === "Escape" && !applying) {
        event.preventDefault();
        onClose();
      }
    };
    window.addEventListener("keydown", handler);
    return () => window.removeEventListener("keydown", handler);
  }, [applying, onClose]);

  async function loadModels(
    providerId = selectedId,
    url = baseUrl,
    key = apiKey,
  ) {
    const provider = providers.find((item) => item.id === providerId);
    if (!provider) return;
    requestSeq.current += 1;
    const seq = requestSeq.current;
    setLoadingModels(true);
    setError("");
    try {
      const result = await getProviderModels(
        providerId,
        url.trim() || provider.default_url,
        key,
      );
      if (requestSeq.current !== seq) return;
      const list = result.models || [];
      setModels(list);
      setModelsFor(providerId);
      setSelectedModel((previous) => {
        if (previous && list.includes(previous)) return previous;
        if (
          providerId === info?.provider &&
          info?.model &&
          list.includes(info.model)
        ) {
          return info.model;
        }
        return list.length === 1 ? list[0] : "";
      });
    } catch (exc) {
      if (requestSeq.current !== seq) return;
      if (exc instanceof ApiError && exc.status === 401) {
        onAuthLost();
        return;
      }
      setModels([]);
      setModelsFor("");
      setError(
        exc instanceof Error ? exc.message : "Could not load provider models.",
      );
    } finally {
      if (requestSeq.current === seq) setLoadingModels(false);
    }
  }

  useEffect(() => {
    if (bootedRef.current) return;
    bootedRef.current = true;
    if (!initial) return;
    if (
      initial.id === info?.provider &&
      currentModels.length === 0 &&
      initial.available &&
      (!initial.needs_key || initial.key_set)
    ) {
      void loadModels(
        initial.id,
        info?.base_url || initial.default_url,
        "",
      );
    }
    // Auto-load runs once when the modal opens.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  function selectProvider(next: ProviderOption) {
    if (!next.available || applying) return;
    const url =
      next.id === info?.provider && info?.base_url
        ? info.base_url
        : next.default_url;
    requestSeq.current += 1;
    setSelectedId(next.id);
    setBaseUrl(url);
    setApiKey("");
    setFilter("");
    setError("");
    setLoadingModels(false);
    setModels([]);
    setModelsFor("");
    setSelectedModel("");
    if (next.id === info?.provider && currentModels.length) {
      setModels(currentModels);
      setModelsFor(next.id);
      setSelectedModel(info?.model || "");
      return;
    }
    if (!next.needs_key || next.key_set) {
      void loadModels(next.id, url, "");
    }
  }

  async function apply() {
    if (!option || !selectedModel || applying) return;
    setApplying(true);
    setError("");
    try {
      let message = "";
      if (isCurrent && !apiKey.trim() && !baseUrlDirty) {
        await setModel(selectedModel);
        message = `Brain switched to ${selectedModel}.`;
      } else {
        const result = await setProvider(
          selectedId,
          selectedModel,
          baseUrl.trim() || option.default_url,
          apiKey.trim(),
        );
        message =
          result.message || `Switched to ${option.name} · ${selectedModel}`;
      }
      await onApplied(message);
    } catch (exc) {
      if (exc instanceof ApiError && exc.status === 401) {
        onAuthLost();
        return;
      }
      setError(
        exc instanceof Error ? exc.message : "Could not switch provider.",
      );
    } finally {
      setApplying(false);
    }
  }

  const filteredModels = useMemo(() => {
    const query = filter.trim().toLowerCase();
    const list = query
      ? models.filter((name) => name.toLowerCase().includes(query))
      : models;
    return { list: list.slice(0, 250), total: list.length };
  }, [models, filter]);

  const activeProvider = providers.find((item) => item.id === info?.provider);
  const modelsAreForSelection = modelsFor === selectedId;

  return (
    <div className="modal-backdrop" onMouseDown={onClose}>
      <section
        className="modal-panel provider-panel"
        onMouseDown={(event) => event.stopPropagation()}
        role="dialog"
        aria-modal="true"
        aria-label="Model and provider"
      >
        <header className="modal-head">
          <div>
            <div className="eyebrow">BRAIN MATRIX // ROUTING</div>
            <h2>Model &amp; provider</h2>
          </div>
          <button
            type="button"
            className="icon-btn"
            onClick={onClose}
            aria-label="Close provider settings"
          >
            <X size={18} />
          </button>
        </header>

        {info ? (
          <div className="provider-current-line">
            <span className="provider-current-dot" />
            <span>
              Active brain:{" "}
              <strong>{activeProvider?.name || info.provider || "unknown"}</strong>{" "}
              · <code>{info.model || "no model"}</code>
            </span>
            {info.base_url ? <small>{info.base_url}</small> : null}
          </div>
        ) : (
          <div className="provider-note">
            Provider configuration is unavailable. Reconnect the host and try
            again.
          </div>
        )}

        <div className="provider-section">
          <div className="field-label">Provider</div>
          <div className="provider-list" role="radiogroup" aria-label="Provider">
            {providers.map((item) => {
              const active = item.id === info?.provider;
              const selected = item.id === selectedId;
              const cloud = isCloudProvider(item);
              const status = !item.available
                ? "unavailable"
                : active
                  ? "active"
                  : item.needs_key && !item.key_set
                    ? "key missing"
                    : item.needs_key
                      ? "key saved"
                      : "ready";
              const statusTone =
                !item.available || (item.needs_key && !item.key_set)
                  ? "warn"
                  : active
                    ? "active"
                    : "";
              return (
                <button
                  key={item.id}
                  type="button"
                  role="radio"
                  aria-checked={selected}
                  className={`provider-option ${selected ? "selected" : ""} ${
                    cloud ? "cloud" : "local"
                  }`}
                  disabled={!item.available || applying}
                  onClick={() => selectProvider(item)}
                >
                  <span className="provider-option-icon">
                    {cloud ? <Cloud size={15} /> : <Cpu size={15} />}
                  </span>
                  <span className="provider-option-copy">
                    <strong>{item.name}</strong>
                    <small>{item.description}</small>
                  </span>
                  <span className={`provider-status ${statusTone}`}>
                    {status}
                  </span>
                </button>
              );
            })}
            {providers.length === 0 ? (
              <div className="provider-note">No providers reported by host.</div>
            ) : null}
          </div>
        </div>

        {option ? (
          <>
            <div className="provider-section provider-config">
              <div className="provider-field">
                <label htmlFor="provider-base-url">Base URL</label>
                <div className="provider-inline-field">
                  <input
                    id="provider-base-url"
                    className="text-input"
                    value={baseUrl}
                    placeholder={option.default_url}
                    disabled={applying}
                    onChange={(event) => setBaseUrl(event.target.value)}
                  />
                  <button
                    type="button"
                    className="ghost-btn tiny"
                    disabled={
                      applying ||
                      normalizeUrl(baseUrl) === normalizeUrl(option.default_url)
                    }
                    onClick={() => setBaseUrl(option.default_url)}
                    title="Reset to provider default URL"
                  >
                    Default
                  </button>
                </div>
              </div>

              {option.needs_key || option.key_optional ? (
                <div className="provider-field">
                  <label htmlFor="provider-api-key">
                    API key{" "}
                    {option.key_set ? (
                      <span className="provider-key-state">saved on host</span>
                    ) : option.needs_key ? (
                      <span className="provider-key-state missing">
                        required
                      </span>
                    ) : option.key_optional ? (
                      <span className="provider-key-state">optional (remote)</span>
                    ) : null}
                  </label>
                  <div className="provider-inline-field">
                    <div className="provider-key-input">
                      <KeyRound size={14} />
                      <input
                        id="provider-api-key"
                        className="text-input"
                        type="password"
                        autoComplete="off"
                        spellCheck={false}
                        value={apiKey}
                        placeholder={
                          option.key_set
                            ? "•••••••• saved — leave blank to keep or paste a new key"
                            : option.needs_key
                              ? `Paste ${option.name} API key`
                              : `Paste ${option.name} API key (optional)`
                        }
                        disabled={applying}
                        onChange={(event) => setApiKey(event.target.value)}
                        onKeyDown={(event) => {
                          if (
                            event.key === "Enter" &&
                            !needsKeyMissing &&
                            !loadingModels
                          ) {
                            event.preventDefault();
                            void loadModels();
                          }
                        }}
                      />
                    </div>
                    <button
                      type="button"
                      className="ghost-btn tiny"
                      disabled={applying || loadingModels || needsKeyMissing}
                      onClick={() => void loadModels()}
                      title={
                        needsKeyMissing
                          ? "Enter an API key first"
                          : "Reload models for this provider"
                      }
                    >
                      <RefreshCw
                        size={11}
                        className={loadingModels ? "spin" : ""}
                      />
                      Load
                    </button>
                  </div>
                  <p className="field-help">
                    {option.key_optional
                      ? "Optional for local Magnitude; required only for remote servers with network access enabled. "
                      : ""}
                    Keys are stored only on the local GRID host config and are
                    never written to browser storage.
                  </p>
                </div>
              ) : null}
            </div>

            <div className="provider-section">
              <div className="provider-model-head">
                <div className="field-label">
                  Model{" "}
                  <span className="provider-model-count">
                    {modelsAreForSelection
                      ? `${models.length} available`
                      : loadingModels
                        ? "loading…"
                        : ""}
                  </span>
                </div>
                <div className="provider-model-tools">
                  <button
                    type="button"
                    className="ghost-btn tiny"
                    disabled={applying || loadingModels || needsKeyMissing}
                    onClick={() => void loadModels()}
                    title={
                      needsKeyMissing
                        ? "Enter an API key first"
                        : "Reload models"
                    }
                  >
                    <RefreshCw
                      size={11}
                      className={loadingModels ? "spin" : ""}
                    />
                    {loadingModels ? "Loading…" : "Refresh"}
                  </button>
                </div>
              </div>

              {modelsAreForSelection && models.length > 8 ? (
                <input
                  className="text-input provider-filter"
                  placeholder={`Filter ${models.length} models…`}
                  value={filter}
                  disabled={applying}
                  onChange={(event) => setFilter(event.target.value)}
                />
              ) : null}

              <div
                className="provider-model-list"
                role="listbox"
                aria-label="Provider models"
              >
                {loadingModels ? (
                  <div className="provider-model-empty">
                    Loading models from {option.name}…
                  </div>
                ) : needsKeyMissing ? (
                  <div className="provider-model-empty">
                    Enter the {option.name} API key above, then press{" "}
                    <strong>Load</strong> to fetch models.
                  </div>
                ) : !modelsAreForSelection || models.length === 0 ? (
                  <div className="provider-model-empty">
                    {option.id === "magnitude" ? (
                      <>
                        Start Magnitude manually with{" "}
                        <code>magnitude serve</code>, check the base URL, then
                        press <strong>Refresh</strong>.
                      </>
                    ) : (
                      <>
                        No models loaded yet. Check the base URL
                        {option.needs_key ? " and key" : ""}, then press{" "}
                        <strong>Refresh</strong>.
                      </>
                    )}
                  </div>
                ) : filteredModels.list.length === 0 ? (
                  <div className="provider-model-empty">
                    No models match “{filter}”.
                  </div>
                ) : (
                  <>
                    {filteredModels.list.map((name) => {
                      const selected = name === selectedModel;
                      const active = isCurrent && name === info?.model;
                      return (
                        <button
                          key={name}
                          type="button"
                          role="option"
                          aria-selected={selected}
                          className={`provider-model-row ${
                            selected ? "selected" : ""
                          } ${active ? "current" : ""}`}
                          disabled={applying}
                          onClick={() => setSelectedModel(name)}
                        >
                          <span className="provider-model-name">{name}</span>
                          {active ? (
                            <span className="provider-model-badge">ACTIVE</span>
                          ) : null}
                          {selected ? (
                            <Check size={13} className="provider-model-check" />
                          ) : null}
                        </button>
                      );
                    })}
                    {filteredModels.total > filteredModels.list.length ? (
                      <div className="provider-model-more">
                        Showing {filteredModels.list.length} of{" "}
                        {filteredModels.total} — filter to narrow the list.
                      </div>
                    ) : null}
                  </>
                )}
              </div>
            </div>

            {error ? (
              <div className="provider-error" role="alert">
                {error}
              </div>
            ) : null}

            <div className="provider-actions">
              <span className="provider-foot-note">
                {isCurrent
                  ? "Model changes apply immediately on the host."
                  : `Switching provider reinitializes GRID's active brain.`}
              </span>
              <button
                type="button"
                className="ghost-btn"
                disabled={applying}
                onClick={onClose}
              >
                Cancel
              </button>
              <button
                type="button"
                className="primary-btn"
                disabled={!canApply}
                onClick={() => void apply()}
              >
                {applying
                  ? "Switching…"
                  : isCurrent
                    ? "Use model"
                    : `Switch to ${option.name}`}
              </button>
            </div>
          </>
        ) : null}
      </section>
    </div>
  );
}
