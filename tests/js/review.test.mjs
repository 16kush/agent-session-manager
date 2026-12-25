/** JS Hoot tests for modules/review/static/index.js and the link that opens it. */

import { describe, expect, installMockDom, runHoot, test } from "./hoot.mjs";

installMockDom([]);
globalThis.window.__ASM_TEST__ = true;

const { emptyHtml, pairRows, diffPairHtml, notesMessage, renderFileBody } = await import("../../modules/review/static/index.js");
const { parseLink } = await import("../../core/static/js/shell.js");

const ROWS = [[" ", 1, 1, "same"], ["-", 2, null, "old <b>"], ["-", 3, null, "gone"], ["+", null, 2, "new"], [" ", 4, 3, "end"]];
const FILE = { path: "a/x.py", status: "changed", added: 1, removed: 2, binary: false, hunks: [{ title: "def f():", rows: ROWS }] };
const REVIEW = { parts: [{ repo: "odoo", files_shown: [FILE] }] };

describe("review", () => {
  test("replaced lines sit next to each other", () => {
    expect(pairRows(ROWS).map(([l, r]) => [l?.[3] ?? null, r?.[3] ?? null])).toEqual([
      ["same", "same"], ["old <b>", "new"], ["gone", null], ["end", "end"],
    ]);
  });

  test("code and notes are escaped in both layouts", () => {
    const notes = { "0/a/x.py": { "old:2": "<img src=x>" } };
    for (const split of [true, false]) {
      const out = renderFileBody({ ...FILE, key: "0/a/x.py" }, { split, notes, editing: null });
      expect(out.includes("old &lt;b&gt;")).toBe(true);
      expect(out.includes("&lt;img src=x&gt;")).toBe(true);
      expect(out.includes("<img")).toBe(false);
    }
  });

  test("an unchanged line shows its note once", () => {
    const notes = { k: { "new:1": "only once" } };
    const out = renderFileBody({ ...FILE, key: "k" }, { split: true, notes, editing: null });
    expect(out.split("only once").length).toBe(2);
  });

  test("the notes become one message with file and line", () => {
    const notes = { "0/a/x.py": { "new:2": "Why?", "old:3": "Keep this" } };
    expect(notesMessage(REVIEW, notes)).toBe(
      "My notes on your changes:\n\nodoo/a/x.py:3 (removed line)\n> gone\nKeep this\n\nodoo/a/x.py:2\n> new\nWhy?");
    expect(notesMessage(REVIEW, {})).toBe("");
  });

  test("word-level inline diff highlights only changed tokens and escapes HTML", () => {
    const [left, right] = diffPairHtml("const value = foo + 1;", "const value = bar + 1;");
    expect(left).toBe('const value = <mark class="rv-wdel">foo</mark> + 1;');
    expect(right).toBe('const value = <mark class="rv-wadd">bar</mark> + 1;');
    const [el, er] = diffPairHtml("<a>x</a>", "<b>x</b>");
    expect(el.includes("<a")).toBe(false);
    expect(er.includes("<b")).toBe(false);
    expect(el.includes("&lt;")).toBe(true);
  });

  test("split-mode notes align to their column instead of spanning all four", () => {
    const notes = { k: { "old:2": "left note", "new:2": "right note" } };
    const out = renderFileBody({ ...FILE, key: "k" }, { split: true, notes, editing: null });
    expect(out.includes('colspan="2" class="rv-note-cell"')).toBe(true);
    expect(out.includes("left note") && out.includes("right note")).toBe(true);
  });

  test("scroll mode disables line wrapping", () => {
    const out = renderFileBody({ ...FILE, key: "k" }, { split: false, notes: {}, editing: null, wrap: false });
    expect(out.includes("rv-scroll-wrap")).toBe(true);
    expect(out.includes("rv-table rv-scroll")).toBe(true);
  });

  test("the empty page says how to turn it on, and only while it is off", () => {
    const off = emptyHtml({ hooks_installed: false, install_command: "'/a <b>/run.sh' review-hooks install" });
    expect(off.includes("&lt;b&gt;/run.sh")).toBe(true);
    expect(emptyHtml({ hooks_installed: true, install_command: "x" }).includes("Nothing to review yet")).toBe(true);
  });

  test("only a tab with a key is a link", () => {
    expect(parseLink("#review/20261223-1-ab")).toEqual({ tabId: "review", key: "20261223-1-ab" });
    expect(parseLink("#review/<x>")).toBe(null);
    expect(parseLink("")).toBe(null);
  });
});

const failed = await runHoot();
if (failed > 0) process.exit(1);
