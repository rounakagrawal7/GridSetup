import { useState } from "react";
import { motion } from "motion/react";
import { ArrowRight, KeyRound, ShieldCheck } from "lucide-react";

export function LoginScreen({
  onLogin,
  error,
  busy,
  hostOffline,
  onRetryHealth,
}: {
  onLogin: (code: string) => Promise<void>;
  error: string;
  busy: boolean;
  hostOffline?: boolean;
  onRetryHealth?: () => void;
}) {
  const [code, setCode] = useState("");

  async function submit() {
    if (code.length !== 6 || busy) return;
    await onLogin(code);
  }

  return (
    <div className="login-screen">
      <div className="login-grid" />
      <motion.section
        className="login-card"
        initial={{ opacity: 0, y: 18, scale: 0.98 }}
        animate={{ opacity: 1, y: 0, scale: 1 }}
        transition={{ duration: 0.45, ease: "easeOut" }}
      >
        <div className="login-core">
          <div className="login-core-glow" />
          <img src="/grid-mark.svg" alt="" className="login-mark" />
        </div>
        <div className="login-eyebrow">GRID // COMMAND DECK</div>
        <h1>Establish a local link</h1>
        <p className="login-copy">
          This interface talks to the GRID host running on your machine. Enter
          the 6-digit pairing code shown by <code>/pair</code> in the TUI or
          <strong> Pair phone</strong> in the desktop app.
        </p>
        {hostOffline ? (
          <div className="login-error">
            <span>Cannot reach the GRID host at this address.</span>
            <button type="button" className="ghost-btn" onClick={onRetryHealth}>
              Retry
            </button>
          </div>
        ) : (
          <form
            className="login-form"
            onSubmit={(event) => {
              event.preventDefault();
              void submit();
            }}
          >
            <label htmlFor="pair-code">Pairing code</label>
            <div className="pair-input-wrap">
              <KeyRound size={18} />
              <input
                id="pair-code"
                className="pair-input"
                inputMode="numeric"
                autoComplete="one-time-code"
                autoFocus
                maxLength={6}
                placeholder="000000"
                value={code}
                onChange={(event) =>
                  setCode(event.target.value.replace(/\D/g, "").slice(0, 6))
                }
              />
              <button
                type="submit"
                className="primary-btn"
                disabled={busy || code.length !== 6}
              >
                {busy ? "Linking…" : "Link"}
                <ArrowRight size={16} />
              </button>
            </div>
            {error ? <div className="login-error">{error}</div> : null}
          </form>
        )}
        <div className="login-foot">
          <ShieldCheck size={14} />
          <span>
            Sessions use an HttpOnly cookie. Your long-lived host token never
            enters browser storage.
          </span>
        </div>
      </motion.section>
    </div>
  );
}
