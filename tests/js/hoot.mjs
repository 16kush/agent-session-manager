/** Lightweight HOOT-style JS test harness + minimal DOM/storage stub for Node. */

import assert from "node:assert/strict";

const suites = [];
let currentSuite = null;

export function describe(name, fn) {
  const prev = currentSuite;
  currentSuite = { name, tests: [], beforeEachFns: [] };
  suites.push(currentSuite);
  fn();
  currentSuite = prev;
}

export function beforeEach(fn) {
  if (currentSuite) currentSuite.beforeEachFns.push(fn);
}

export function test(name, fn) {
  if (!currentSuite) throw new Error("test() must be inside describe()");
  currentSuite.tests.push({ name, fn });
}

export function expect(actual) {
  return {
    toBe: (expected) => assert.strictEqual(actual, expected),
    toEqual: (expected) => assert.deepStrictEqual(actual, expected),
    toContain: (sub) => {
      if (typeof actual === "string") assert.ok(actual.includes(sub), `Expected ${JSON.stringify(actual)} to contain ${JSON.stringify(sub)}`);
      else assert.ok(Array.isArray(actual) && actual.includes(sub), `Expected array to include ${sub}`);
    },
    notToContain: (sub) => assert.ok(!String(actual).includes(sub), `Expected not to contain ${sub}`),
    toBeTruthy: () => assert.ok(actual),
    toBeFalsy: () => assert.ok(!actual),
    toHaveLength: (n) => assert.strictEqual(actual.length, n),
  };
}

class MockClassList {
  constructor(el) { this.el = el; this.set = new Set(); }
  add(...names) { names.forEach((n) => this.set.add(n)); }
  remove(...names) { names.forEach((n) => this.set.delete(n)); }
  toggle(name, force) {
    if (force === undefined) force = !this.set.has(name);
    if (force) this.set.add(name); else this.set.delete(name);
    return force;
  }
  contains(name) { return this.set.has(name); }
}

export class MockElement {
  constructor(tag = "div", id = "") {
    this.tagName = tag.toUpperCase();
    this.id = id;
    this.children = [];
    this.attributes = {};
    this.dataset = {};
    this.style = {};
    this.classList = new MockClassList(this);
    this.listeners = {};
    this.hidden = false;
    this.disabled = false;
    this.checked = false;
    this.open = false;
    this.value = "";
    this._innerHTML = "";
    this._textContent = "";
  }
  set className(v) { this.classList.set = new Set(String(v).split(/\s+/).filter(Boolean)); }
  get className() { return Array.from(this.classList.set).join(" "); }
  set innerHTML(v) { this._innerHTML = String(v); this.children = []; }
  get innerHTML() { return this._innerHTML || this.children.map((c) => c.outerHTML || c._innerHTML || c._textContent).join(""); }
  set textContent(v) { this._textContent = String(v); }
  get textContent() { return this._textContent; }
  setAttribute(k, v) { this.attributes[k] = String(v); }
  getAttribute(k) { return this.attributes[k] ?? null; }
  appendChild(child) { this.children.push(child); return child; }
  append(...nodes) { nodes.forEach((n) => this.appendChild(n)); }
  addEventListener(ev, fn) { (this.listeners[ev] ||= []).push(fn); }
  showModal() { this.open = true; }
  close() { this.open = false; }
  focus() { globalThis.document.activeElement = this; }
  contains(node) { return Boolean(node) && (node === this || this.children.some((c) => c.contains?.(node))); }
  querySelector(sel) {
    if (sel.startsWith("#")) {
      const id = sel.slice(1);
      if (this.id === id) return this;
      for (const c of this.children) {
        const hit = c.querySelector?.(sel);
        if (hit) return hit;
      }
      if (this._innerHTML.includes(`id="${id}"`)) return new MockElement("div", id);
    }
    if (sel.startsWith(".")) {
      const cls = sel.slice(1);
      if (this.classList.contains(cls)) return this;
      for (const c of this.children) {
        const hit = c.querySelector?.(sel);
        if (hit) return hit;
      }
      if (this._innerHTML.includes(cls)) return new MockElement("button");
    }
    return null;
  }
  querySelectorAll() { return []; }
}

export function installMockDom(ids = []) {
  const byId = new Map();
  for (const id of ids) byId.set(id, new MockElement("div", id));
  const store = new Map();

  globalThis.window = { location: { search: "" } };
  globalThis.location = globalThis.window.location;
  globalThis.history = { replaceState() {} };
  globalThis.localStorage = {
    getItem: (k) => store.get(k) ?? null,
    setItem: (k, v) => store.set(k, String(v)),
    removeItem: (k) => store.delete(k),
    clear: () => store.clear(),
    key: (i) => Array.from(store.keys())[i] ?? null,
    get length() { return store.size; },
  };
  globalThis.document = {
    activeElement: null,
    documentElement: new MockElement("html"),
    getElementById: (id) => {
      if (!byId.has(id)) byId.set(id, new MockElement("div", id));
      return byId.get(id);
    },
    querySelector: () => new MockElement("div"),
    querySelectorAll: () => [],
    createElement: (tag) => new MockElement(tag),
  };
  return { byId, store };
}

export async function runHoot() {
  let passed = 0;
  let failed = 0;
  for (const suite of suites) {
    for (const t of suite.tests) {
      try {
        for (const bf of suite.beforeEachFns) await bf();
        await t.fn();
        passed++;
        console.log(`  PASS  ${suite.name} > ${t.name}`);
      } catch (err) {
        failed++;
        console.error(`  FAIL  ${suite.name} > ${t.name}\n        ${err?.stack || err}`);
      }
    }
  }
  console.log(`\nhoot summary: ${passed} passed, ${failed} failed`);
  if (failed > 0) process.exit(1);
}
