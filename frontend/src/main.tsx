import React from "react";
import ReactDOM from "react-dom/client";
import { App } from "./app/App";
import { applyThemeToDom, readStoredThemeMode } from "./hooks/useTheme";
import "./styles/index.css";

applyThemeToDom(readStoredThemeMode());

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>
);
