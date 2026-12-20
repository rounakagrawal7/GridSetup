import { useState } from "react";
import { motion } from "motion/react";
import {
  ArrowRight,
  BrainCircuit,
  KeyRound,
  Radio,
  ShieldCheck,
} from "lucide-react";
import { OrbCore } from "./OrbCore";
import { AmbientBackground } from "./AmbientBackground";

export function LoginScreen({
  onLogin,
  error,
  busy,
  hostOffline,
  onRetryHealth,
  reducedMotion = false,
}: {
  onLogin: (code: string) => Promise<void>;
  error: string;
  busy: boolean;
  hostOffline?: boolean;
  onRetryHealth?: () => void;
  reducedMotion?: boolean;
}) {
  const [code, setCode] = useState("");

  async function submit() {
    if (code.length !== 6 || busy) return;
    await onLogin(code);
  }

  return (
    <div className="login-screen">
      <AmbientBackground reducedMotion={reducedMotion} />
      <div className="login-grid" />
      <div className="login-nebula nebula-one" />
      <div className="login-nebula nebula-two" />
      <div className="login-orbit orbit-one" />
      <div className="login-orbit orbit-two" />
      <motion.section
        className="login-shell"
        initial={{ opacity: 0, y: 22, scale: 0.975 }}
        animate={{ opacity: 1, y: 0, scale: 1 }}
        transition={{ duration: 0.55, ease: "easeOut" }}
      >
        <div className="login-visual">
          <div className="login-orb-wrap">
            <OrbCore state={busy ? "thinking" : "idle"} reducedMotion={reducedMotion} />
          </div>
          <div className="login-visual-copy">
            <div className="login-eyebrow">GRID</div>
            <h2>
              Your local workspace.
              <br />
              <span>No cloud required.</span>
            </h2>
            <p>
              Chat, run tools and keep memory on this machine. Pair this
              browser to open GRID.
            </p>
          </div>
          <div className="login-telemetry">
            <div>
              <BrainCircuit size={14} />
              <span>Private by default</span>
              <i />
            </div>
            <div>
              <ShieldCheck size={14} />
              <span>Secure session cookie</span>
              <i />
            </div>
            <div>
              <Radio size={14} />
              <span>Runs on localhost</span>
              <i />
            </div>
          </div>
        </div>

        <div className="login-panel">
          <div className="login-panel-top">
            <div className="login-core">
              <div className="login-core-glow" />
              <img src="/grid-mark.svg" alt="" className="login-mark" />
            </div>
            <div className="login-eyebrow">Local access</div>
            <h1>Pair this browser</h1>
            <p className="login-copy">
              Enter the 6-digit code from <code>/pair</code> on the host, or
              press <strong>Pair phone</strong> in the Desktop app.
            </p>
          </div>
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
                <KeyRound size={19} />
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
                  className="primary-btn link-btn"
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
        </div>
      </motion.section>
    </div>
  );
}
