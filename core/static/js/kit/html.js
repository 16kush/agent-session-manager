/** Auto-escaping HTML template tag and delegated event helper. */

import { escapeHtml } from "../utils.js";

const RAW_TAG = Symbol("raw-html");

export function raw(str) {
  return { [RAW_TAG]: true, value: str == null ? "" : String(str) };
}

function renderValue(val) {
  if (val == null || val === false) return "";
  if (Array.isArray(val)) return val.map(renderValue).join("");
  if (typeof val === "object" && val[RAW_TAG]) return val.value;
  return escapeHtml(String(val));
}

export function html(strings, ...values) {
  let out = strings[0] || "";
  for (let i = 0; i < values.length; i += 1) {
    out += renderValue(values[i]) + (strings[i + 1] || "");
  }
  return out;
}

export function on(root, event, selector, handler, signal) {
  const listener = (e) => {
    const match = e.target?.closest?.(selector);
    if (match && (!root.contains || root.contains(match))) {
      handler(e, match);
    }
  };
  root.addEventListener(event, listener, signal ? { signal } : undefined);
  return listener;
}
