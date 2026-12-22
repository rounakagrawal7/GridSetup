import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import "@fontsource/jetbrains-mono/latin-400.css";
import "@fontsource/jetbrains-mono/latin-500.css";
import App from "./App";
import "./styles.css";
import "./deck.css";
import "./focus.css";
import "./avatar.css";
import "./workspaces.css";
import "./workflow-workspaces.css";
import "./provider.css";
import "./settings-memory.css";
import "./canvas-media.css";
import "./polish.css";
import "./client-polish.css";
import "./design.css";

if (import.meta.env.PROD && "serviceWorker" in navigator) {
  window.addEventListener("load", () => {
    navigator.serviceWorker.register("/sw.js").catch(() => {
      // Offline shell is optional; the app still works online.
    });
  });
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
