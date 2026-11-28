import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import "vis-timeline/styles/vis-timeline-graph2d.min.css";
import "./styles.css";
import App from "./App";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
