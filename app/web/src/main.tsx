import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import { addressWithoutToken, readUrlToken, token } from "./demo";
import "./styles.css";

// Rehearsing in a plain tab: a token in the address fragment (#token=...) is read once into memory, then taken
// out of the address bar so it never shows on screen.
const fromAddress = readUrlToken(window.location.hash);
if (fromAddress) {
  token.set(fromAddress);
  window.history.replaceState(window.history.state, "", addressWithoutToken(window.location));
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
