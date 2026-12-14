import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import "./styles/app.css";
import App from "./App";
import { initLanguage } from "./i18n";

// The language from last time (or the computer's), before the first frame.
initLanguage();

// The theme from last time, before the engine answers, so the window never flashes the other theme while it starts.
try { if (localStorage.getItem("wumin.theme") === "light") document.documentElement.classList.add("theme-light"); } catch { /* ignore */ }

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
