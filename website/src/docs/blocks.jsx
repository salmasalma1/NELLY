import React, { useState } from "react";
import { Check, Copy, Info, TriangleAlert } from "lucide-react";

/* Small building blocks for doc pages. Section headings carry an id
   so the "On this page" list can find and scroll to them. */

export const slug = (text) =>
  String(text).toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/(^-|-$)/g, "");

export function H2({ children }) {
  return <h2 id={slug(children)} className="doc-h2">{children}</h2>;
}

export function Lead({ children }) {
  return <p className="doc-lead">{children}</p>;
}

export function Note({ kind = "info", title, children }) {
  const Icon = kind === "warn" ? TriangleAlert : Info;
  return (
    <aside className={`doc-note ${kind}`}>
      <Icon size={16} aria-hidden="true" />
      <div>
        {title && <strong>{title}</strong>}
        {children}
      </div>
    </aside>
  );
}

export function Code({ children, lang = "powershell" }) {
  const [copied, setCopied] = useState(false);
  const copy = () => {
    navigator.clipboard?.writeText(children).then(() => {
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    }).catch(() => {});
  };
  return (
    <div className="doc-code">
      <div className="doc-code-bar">
        <span>{lang}</span>
        <button type="button" onClick={copy} aria-label="Copy code">
          {copied ? <Check size={13} /> : <Copy size={13} />} {copied ? "Copied" : "Copy"}
        </button>
      </div>
      <pre><code>{children}</code></pre>
    </div>
  );
}

/* rows: arrays of cells; a cell may be a string or JSX */
export function Table({ head, rows, numeric = [] }) {
  return (
    <div className="doc-table-wrap">
      <table className="doc-table">
        <thead>
          <tr>{head.map((h, i) => <th key={h} className={numeric.includes(i) ? "num" : ""}>{h}</th>)}</tr>
        </thead>
        <tbody>
          {rows.map((r, ri) => (
            <tr key={ri}>
              {r.map((c, ci) => <td key={ci} className={numeric.includes(ci) ? "num" : ""}>{c}</td>)}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

const STATUS = { built: "Built", progress: "In progress", planned: "Planned", target: "Thesis target" };
export function Status({ s }) {
  return <span className={`doc-status ${s}`}>{STATUS[s]}</span>;
}

/* A left-to-right chain of boxes; wraps on narrow screens. */
export function Flow({ steps, loop }) {
  return (
    <ol className={`doc-flow${loop ? " loop" : ""}`}>
      {steps.map((s, i) => (
        <li key={s.title}>
          <span className="doc-flow-num">{String(i + 1).padStart(2, "0")}</span>
          <strong>{s.title}</strong>
          {s.text && <span>{s.text}</span>}
        </li>
      ))}
    </ol>
  );
}

/* Big figures in a row. */
export function Stats({ items }) {
  return (
    <div className="doc-stats">
      {items.map((it) => (
        <div key={it.label} className="doc-stat">
          <span className="doc-stat-value">{it.value}</span>
          <span className="doc-stat-label">{it.label}</span>
          {it.sub && <span className="doc-stat-sub">{it.sub}</span>}
        </div>
      ))}
    </div>
  );
}

/* Horizontal bars: items [{label, value}], scaled to the largest. */
export function Bars({ items, unit = "" }) {
  const max = Math.max(...items.map((i) => i.value));
  return (
    <ul className="doc-bars">
      {items.map((it) => (
        <li key={it.label}>
          <span className="doc-bar-label">{it.label}</span>
          <span className="doc-bar-track"><span className={`doc-bar-fill ${it.tone || ""}`} style={{ width: `${(it.value / max) * 100}%` }} /></span>
          <span className="doc-bar-value">{it.value}{unit}</span>
        </li>
      ))}
    </ul>
  );
}
