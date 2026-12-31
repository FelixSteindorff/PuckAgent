import React from "react";
import ReactDOM from "react-dom/client";
import App from "./App";
import { Announcer } from "./announce";
import { markDesktopShell } from "./desktop";
import { applyLang } from "./i18n";
import { signInReturn } from "./sign-in-return";
import { SignInReturn } from "./screens/SignInReturn";
import { StoreProvider } from "./store";
import { applyTheme } from "./theme";
import "./index.css";

applyLang();
applyTheme();
markDesktopShell();
// The end of a sign-in the desktop app's window began: this browser shows its code and nothing else,
// signed in to Puck or not.
const back = signInReturn(window.location.hash);
ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    {back ? (
      <SignInReturn back={back} />
    ) : (
      <StoreProvider>
        <App />
        <Announcer />
      </StoreProvider>
    )}
  </React.StrictMode>,
);
