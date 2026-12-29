#!/usr/bin/env node
/**
 * Instrumentation harness and regression check for docs/index.html.
 *
 * Loads docs/assets/data.js, docs/assets/prompts.js, and the inline <script>
 * from docs/index.html in an isolated Node.js vm context with a lightweight
 * DOM, fake timers, and Chart.js mock.
 *
 * Usage:
 *   node harness/test_dashboard.mjs               # run full regression assertions
 *   node harness/test_dashboard.mjs --report-only # print metrics without failing
 */

import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(__dirname, "..");
const INDEX_HTML_PATH = path.join(ROOT, "docs", "index.html");
const DATA_JS_PATH = path.join(ROOT, "docs", "assets", "data.js");
const PROMPTS_JS_PATH = path.join(ROOT, "docs", "assets", "prompts.js");

const REPORT_ONLY = process.argv.includes("--report-only");

class FakeClassList {
  constructor(initial = []) {
    this.set = new Set(initial);
  }
  add(...names) {
    for (const n of names) if (n) this.set.add(n);
  }
  remove(...names) {
    for (const n of names) this.set.delete(n);
  }
  toggle(name, force) {
    if (force === undefined) {
      if (this.set.has(name)) {
        this.set.delete(name);
        return false;
      }
      this.set.add(name);
      return true;
    }
    if (force) {
      this.set.add(name);
      return true;
    }
    this.set.delete(name);
    return false;
  }
  contains(name) {
    return this.set.has(name);
  }
}

class FakeElement {
  constructor(tagName, { id = "", classes = [], dataset = {}, attrs = {} } = {}) {
    this.tagName = tagName.toUpperCase();
    this.id = id;
    this.classList = new FakeClassList(classes);
    this.dataset = { ...dataset };
    this.attributes = { ...attrs };
    this.style = {
      _props: new Map(),
      setProperty: (k, v) => this.style._props.set(k, v),
      getPropertyValue: (k) => this.style._props.get(k) || "",
    };
    this.children = [];
    this.parentNode = null;
    this.listeners = new Map();
    this.textContent = "";
    this._innerHTML = "";
    this.value = "";
    this.checked = false;
    this.hidden = false;
    this.placeholder = "";
    this.title = "";
    this.selected = false;
    this.href = "";
    this.download = "";
    this.appendChildCalls = 0;
  }

  get className() {
    return [...this.classList.set].join(" ");
  }
  set className(val) {
    this.classList = new FakeClassList(String(val).split(/\s+/).filter(Boolean));
  }

  get innerHTML() {
    return this._innerHTML;
  }
  set innerHTML(val) {
    this._innerHTML = String(val);
    if (val === "") {
      this.children = [];
    }
  }

  appendChild(node) {
    this.appendChildCalls += 1;
    if (node && node.tagName === "#DOCUMENT-FRAGMENT") {
      for (const child of node.children) {
        child.parentNode = this;
        this.children.push(child);
      }
      node.children = [];
      return node;
    }
    if (node) {
      node.parentNode = this;
      this.children.push(node);
    }
    return node;
  }

  append(...nodes) {
    for (const node of nodes) {
      this.appendChild(node);
    }
  }

  get parentElement() {
    return this.parentNode;
  }

  get nextElementSibling() {
    if (!this.parentNode) return null;
    const idx = this.parentNode.children.indexOf(this);
    if (idx < 0 || idx + 1 >= this.parentNode.children.length) return null;
    return this.parentNode.children[idx + 1];
  }

  insertAdjacentElement(position, element) {
    if (!element) return null;
    if (position === "afterend") {
      if (!this.parentNode) return null;
      const idx = this.parentNode.children.indexOf(this);
      if (idx < 0) return null;
      element.parentNode = this.parentNode;
      this.parentNode.children.splice(idx + 1, 0, element);
      return element;
    }
    if (position === "beforeend") {
      return this.appendChild(element);
    }
    return element;
  }

  closest(selector) {
    let cur = this;
    while (cur) {
      if (matchesSimple(cur, selector)) return cur;
      cur = cur.parentNode;
    }
    return null;
  }

  remove() {
    if (this.parentNode) {
      const idx = this.parentNode.children.indexOf(this);
      if (idx >= 0) this.parentNode.children.splice(idx, 1);
      this.parentNode = null;
    }
  }

  setAttribute(k, v) {
    this.attributes[k] = String(v);
  }

  getAttribute(k) {
    return this.attributes[k] ?? null;
  }

  addEventListener(type, fn) {
    if (!this.listeners.has(type)) this.listeners.set(type, []);
    this.listeners.get(type).push(fn);
  }

  dispatchEvent(type, eventObj = {}) {
    const handlers = this.listeners.get(type) || [];
    const ev = { target: this, preventDefault() {}, ...eventObj };
    for (const fn of handlers) fn(ev);
  }

  click() {
    this.dispatchEvent("click");
  }

  select() {}

  getContext() {
    return { canvas: this };
  }

  querySelectorAll(selector) {
    return matchSelectorAll(this, selector);
  }

  querySelector(selector) {
    return matchSelectorAll(this, selector)[0] || null;
  }
}

function walkElements(root, out = []) {
  for (const child of root.children) {
    out.push(child);
    walkElements(child, out);
  }
  return out;
}

function matchesSimple(el, sel) {
  if (sel.startsWith("#")) return el.id === sel.slice(1);
  if (sel.startsWith(".")) return el.classList.contains(sel.slice(1));
  if (sel === "[data-i18n]") return "i18n" in el.dataset;
  if (sel === "[data-i18n-html]") return "i18nHtml" in el.dataset;
  if (sel === "[data-i18n-placeholder]") return "i18nPlaceholder" in el.dataset;
  if (sel === "[data-i18n-aria]") return "i18nAria" in el.dataset;
  const sortMatch = sel.match(/^th\[data-sort="([^"]+)"\]$/);
  if (sortMatch) return el.tagName === "TH" && el.dataset.sort === sortMatch[1];
  if (sel === "th[data-sort]") return el.tagName === "TH" && "sort" in el.dataset;
  return el.tagName.toLowerCase() === sel.toLowerCase();
}

function matchSelectorAll(root, selector) {
  const parts = selector.trim().split(/\s+/);
  let candidates = [root];
  for (const part of parts) {
    const next = [];
    for (const c of candidates) {
      for (const desc of walkElements(c)) {
        if (matchesSimple(desc, part) && !next.includes(desc)) {
          next.push(desc);
        }
      }
    }
    candidates = next;
  }
  return candidates;
}

function buildMockDocument() {
  const docRoot = new FakeElement("html");
  const body = new FakeElement("body");
  docRoot.appendChild(body);

  const byId = new Map();
  function make(tag, opts = {}) {
    const el = new FakeElement(tag, opts);
    if (opts.id) byId.set(opts.id, el);
    return el;
  }

  // Palette bar & language switcher
  const paletteBar = make("div", { id: "paletteBar" });
  body.appendChild(paletteBar);

  for (const lang of ["zh", "en"]) {
    const btn = make("button", { classes: ["lang-btn"], dataset: { lang } });
    body.appendChild(btn);
  }

  // Page tabs & containers
  for (const page of ["bench", "prompts"]) {
    const tab = make("button", {
      classes: page === "bench" ? ["page-tab", "active"] : ["page-tab"],
      dataset: { page },
    });
    body.appendChild(tab);
  }
  body.appendChild(make("div", { id: "page-bench" }));
  body.appendChild(make("div", { id: "page-prompts" }));

  // KPI elements
  for (const id of [
    "kpiCount",
    "kpiCountSub",
    "kpiMaxDecode",
    "kpiMaxDecodeSub",
    "kpiMaxPrefill",
    "kpiMaxPrefillSub",
    "kpiMinTtft",
    "kpiMinTtftSub",
  ]) {
    body.appendChild(make("div", { id }));
  }

  // Filters
  const gpuFilter = make("div", { id: "gpuFilter" });
  for (const gpu of ["all", "1", "2"]) {
    gpuFilter.appendChild(
      make("button", {
        classes: gpu === "all" ? ["seg-btn", "active"] : ["seg-btn"],
        dataset: { gpu },
      })
    );
  }
  body.appendChild(gpuFilter);

  const metricToggle = make("div", { id: "metricToggle" });
  for (const metric of ["decode", "prefill"]) {
    metricToggle.appendChild(
      make("button", {
        classes: metric === "decode" ? ["seg-btn", "active"] : ["seg-btn"],
        dataset: { metric },
      })
    );
  }
  body.appendChild(metricToggle);

  body.appendChild(make("select", { id: "modelFilter" }));
  body.appendChild(make("select", { id: "engineFilter" }));
  body.appendChild(make("select", { id: "trendModelSelect" }));
  body.appendChild(make("input", { id: "latestOnly" }));
  body.appendChild(make("input", { id: "searchInput" }));
  body.appendChild(make("button", { id: "exportJsonBtn" }));

  // Charts
  body.appendChild(make("div", { id: "modelCharts" }));
  body.appendChild(make("div", { id: "trendSubtitle" }));
  const lineChartBox = make("div", { classes: ["chart-box"] });
  lineChartBox.appendChild(make("canvas", { id: "lineChart" }));
  body.appendChild(lineChartBox);

  // Table
  const thead = make("thead");
  const tr = make("tr");
  for (const key of [
    "date",
    "model",
    "gpu_count",
    "engine",
    "quant",
    "decode_tps",
    "prefill_tps",
    "ttft_short_ms",
    "max_tested_ctx",
  ]) {
    const th = make("th", { dataset: { sort: key } });
    const sortBtn = make("button", { classes: ["sort-btn"] });
    sortBtn.appendChild(make("span", { classes: ["sort-ind"] }));
    th.appendChild(sortBtn);
    tr.appendChild(th);
  }
  thead.appendChild(tr);
  body.appendChild(thead);
  body.appendChild(make("tbody", { id: "tableBody" }));

  // Prompts page
  body.appendChild(make("span", { id: "promptRule" }));
  const diffFilter = make("div", { id: "diffFilter" });
  for (const diff of ["all", "简单", "普通", "困难"]) {
    diffFilter.appendChild(
      make("button", {
        classes: diff === "all" ? ["seg-btn", "active"] : ["seg-btn"],
        dataset: { diff },
      })
    );
  }
  body.appendChild(diffFilter);
  body.appendChild(make("input", { id: "promptSearch" }));
  body.appendChild(make("button", { id: "exportPromptsBtn" }));
  body.appendChild(make("div", { id: "promptCountSub" }));
  body.appendChild(make("aside", { id: "promptList" }));
  const promptDetail = make("article", { id: "promptDetail" });
  promptDetail.appendChild(make("button", { id: "copyPromptBtn" }));
  promptDetail.appendChild(make("button", { id: "prevPromptBtn" }));
  promptDetail.appendChild(make("button", { id: "nextPromptBtn" }));
  body.appendChild(promptDetail);
  body.appendChild(make("div", { id: "promptToast" }));

  // Sample i18n nodes to verify applyLang updates
  body.appendChild(make("h1", { id: "i18nSample", dataset: { i18n: "barTitle" } }));

  const docListeners = new Map();
  const document = {
    documentElement: docRoot,
    body,
    title: "",
    getElementById(id) {
      return byId.get(id) || null;
    },
    querySelectorAll(selector) {
      return matchSelectorAll(docRoot, selector);
    },
    querySelector(selector) {
      return matchSelectorAll(docRoot, selector)[0] || null;
    },
    createElement(tag) {
      return new FakeElement(tag);
    },
    createDocumentFragment() {
      return new FakeElement("#DOCUMENT-FRAGMENT");
    },
    addEventListener(type, fn) {
      if (!docListeners.has(type)) docListeners.set(type, []);
      docListeners.get(type).push(fn);
    },
    execCommand() {
      return true;
    },
  };

  return { document, byId };
}

function extractInlineScript(html) {
  const matches = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)];
  assert.ok(matches.length > 0, "Expected inline <script> block in docs/index.html");
  return matches[matches.length - 1][1];
}

function instrumentScript(code) {
  const fns = [
    "getFilteredData",
    "updateAll",
    "updateKPIs",
    "renderBarChart",
    "renderLineChart",
    "renderCharts",
    "renderTable",
  ];
  let out = code;
  for (const fn of fns) {
    const re = new RegExp(`(function\\s+${fn}\\s*\\([^)]*\\)\\s*\\{)`);
    assert.ok(re.test(out), `Could not find function declaration for ${fn}`);
    out = out.replace(re, `$1 __metrics.inc("${fn}");`);
  }
  return out;
}

function createDashboardSandbox({ initialLang = "zh", initialPalette = "04" } = {}) {
  const { document, byId } = buildMockDocument();
  const storage = new Map([
    ["b65_lang", initialLang],
    ["b65_palette", initialPalette],
  ]);

  let now = 0;
  let nextTimerId = 1;
  const timers = new Map();

  function fakeSetTimeout(fn, delay = 0) {
    const id = nextTimerId++;
    timers.set(id, { id, fn, runAt: now + Math.max(0, Number(delay) || 0) });
    return id;
  }

  function fakeClearTimeout(id) {
    timers.delete(id);
  }

  function advanceTimersBy(ms) {
    const target = now + ms;
    while (true) {
      let earliest = null;
      for (const timer of timers.values()) {
        if (timer.runAt <= target && (!earliest || timer.runAt < earliest.runAt)) {
          earliest = timer;
        }
      }
      if (!earliest) break;
      timers.delete(earliest.id);
      now = earliest.runAt;
      earliest.fn();
    }
    now = target;
  }

  const metrics = {
    counts: {},
    newChartCalls: [],
    destroyCalls: 0,
    exportedBlobs: [],
    inc(name) {
      this.counts[name] = (this.counts[name] || 0) + 1;
    },
    reset() {
      this.counts = {};
      this.newChartCalls = [];
      this.destroyCalls = 0;
      this.exportedBlobs = [];
      byId.get("modelCharts").appendChildCalls = 0;
    },
    snapshot() {
      const barNew = this.newChartCalls.filter((c) => c.type === "bar").length;
      const lineNew = this.newChartCalls.filter((c) => c.type === "line").length;
      return {
        newChartTotal: this.newChartCalls.length,
        newChartBar: barNew,
        newChartLine: lineNew,
        chartDestroy: this.destroyCalls,
        getFilteredData: this.counts.getFilteredData || 0,
        updateAll: this.counts.updateAll || 0,
        renderBarChart: this.counts.renderBarChart || 0,
        renderLineChart: this.counts.renderLineChart || 0,
        renderTable: this.counts.renderTable || 0,
        modelChartsAppends: byId.get("modelCharts").appendChildCalls,
      };
    },
  };

  class MockChart {
    constructor(target, config) {
      this.target = target;
      this.config = config;
      this.type = config.type;
      this.destroyed = false;
      metrics.newChartCalls.push({ type: config.type, config });
    }
    destroy() {
      this.destroyed = true;
      metrics.destroyCalls += 1;
    }
  }

  class MockBlob {
    constructor(parts, options) {
      this.parts = parts;
      this.options = options;
      this.textContent = parts.join("");
    }
  }

  const context = vm.createContext({
    document,
    localStorage: {
      getItem: (k) => (storage.has(k) ? storage.get(k) : null),
      setItem: (k, v) => storage.set(k, String(v)),
    },
    navigator: {
      clipboard: { writeText: async () => {} },
    },
    Chart: MockChart,
    Blob: MockBlob,
    URL: {
      createObjectURL(blob) {
        metrics.exportedBlobs.push(blob.textContent);
        return "blob:mock";
      },
      revokeObjectURL() {},
    },
    setTimeout: fakeSetTimeout,
    clearTimeout: fakeClearTimeout,
    console,
    __metrics: metrics,
  });

  const dataJs = fs.readFileSync(DATA_JS_PATH, "utf8");
  const promptsJs = fs.readFileSync(PROMPTS_JS_PATH, "utf8");
  const html = fs.readFileSync(INDEX_HTML_PATH, "utf8");
  const script = instrumentScript(extractInlineScript(html));

  vm.runInContext(dataJs, context, { filename: "docs/assets/data.js" });
  vm.runInContext(promptsJs, context, { filename: "docs/assets/prompts.js" });
  vm.runInContext(script, context, { filename: "docs/index.html" });

  return { context, document, byId, metrics, advanceTimersBy };
}

function runSuite() {
  const sandbox = createDashboardSandbox();
  const { document, byId, metrics, advanceTimersBy, context } = sandbox;

  // 1. Startup metrics
  const startup = metrics.snapshot();
  const initialLineChartConfig = metrics.newChartCalls.find((c) => c.type === "line")?.config;
  const initialBarChartCount = byId.get("modelCharts").children.length;

  // 2. Rapid 5-character search: q -> qw -> qwe -> qwen -> qwen4
  metrics.reset();
  const searchInput = byId.get("searchInput");
  for (const val of ["q", "qw", "qwe", "qwen", "qwen4"]) {
    searchInput.value = val;
    searchInput.dispatchEvent("input");
    advanceTimersBy(20);
  }
  const searchBeforeDebounce = metrics.snapshot();

  // Export JSON before debounce timer fires to verify state.search is synchronized
  const filteredBeforeExport = metrics.counts.getFilteredData || 0;
  byId.get("exportJsonBtn").click();
  const exportFilteredCalls = (metrics.counts.getFilteredData || 0) - filteredBeforeExport;
  const preDebounceExport = JSON.parse(metrics.exportedBlobs[metrics.exportedBlobs.length - 1]);
  const expectedQwen4Count = vm.runInContext(
    `BENCH_DATA.filter(d => \`\${d.date} \${d.model} \${d.engine} \${d.version} \${d.quant} \${d.notes}\`.toLowerCase().includes("qwen4")).length`,
    context
  );

  // Advance past 150 ms debounce window (subtracting the 1 getFilteredData call from exportJsonBtn)
  advanceTimersBy(150);
  const searchAfterDebounce = metrics.snapshot();
  searchAfterDebounce.getFilteredDataExcludingExport =
    searchAfterDebounce.getFilteredData - exportFilteredCalls;

  // Reset search back to empty so subsequent tests run on full dataset
  searchInput.value = "";
  searchInput.dispatchEvent("input");
  advanceTimersBy(200);

  // 3. Metric toggle click (decode -> prefill)
  metrics.reset();
  const prefillBtn = document
    .querySelectorAll("#metricToggle .seg-btn")
    .find((b) => b.dataset.metric === "prefill");
  prefillBtn.click();
  const metricToggle = metrics.snapshot();

  // Switch back to decode
  const decodeBtn = document
    .querySelectorAll("#metricToggle .seg-btn")
    .find((b) => b.dataset.metric === "decode");
  decodeBtn.click();

  // 4. Palette switch (04 -> 02)
  metrics.reset();
  const palette02Btn = document
    .querySelectorAll(".palette-btn")
    .find((b) => b.dataset.id === "02");
  palette02Btn.click();
  const paletteSwitch = metrics.snapshot();
  const palette02LineConfig = metrics.newChartCalls.find((c) => c.type === "line")?.config;
  const palette02BarConfig = metrics.newChartCalls.find((c) => c.type === "bar")?.config;

  // 5. Language switch (zh -> en)
  metrics.reset();
  const enBtn = document.querySelectorAll(".lang-btn").find((b) => b.dataset.lang === "en");
  enBtn.click();
  const langSwitch = metrics.snapshot();
  const enLineConfig = metrics.newChartCalls.find((c) => c.type === "line")?.config;
  const enPromptRule = byId.get("promptRule").textContent;

  // 6. Trend model change (#trendModelSelect)
  metrics.reset();
  const trendSelect = byId.get("trendModelSelect");
  const nextTrendModel = trendSelect.children.find((opt) => opt.value !== "nemochonk-mistral")?.value;
  trendSelect.value = nextTrendModel;
  trendSelect.dispatchEvent("change");
  const trendChange = metrics.snapshot();

  // 7. Table sorting immutability & fallback check
  const immutabilityResult = vm.runInContext(
    `(() => {
      const sample = getFilteredData();
      const beforeOrder = sample.map(r => r.date + "|" + r.model + "|" + r.decode_tps);
      state.sortKey = "decode_tps";
      state.sortDir = "asc";
      renderTable(sample);
      const afterOrder = sample.map(r => r.date + "|" + r.model + "|" + r.decode_tps);
      renderTable(); // fallback without arguments
      return {
        preserved: JSON.stringify(beforeOrder) === JSON.stringify(afterOrder),
        hasRows: document.getElementById("tableBody").innerHTML.includes("<tr>"),
      };
    })()`,
    context
  );

  // 8. Startup with saved English language preference
  const enStartupSandbox = createDashboardSandbox({ initialLang: "en", initialPalette: "02" });
  const enStartup = enStartupSandbox.metrics.snapshot();
  const enStartupRule = enStartupSandbox.byId.get("promptRule").textContent;

  const summary = {
    startup,
    initialBarChartCount,
    searchBeforeDebounce,
    searchAfterDebounce,
    preDebounceExportCount: preDebounceExport.length,
    expectedQwen4Count,
    metricToggle,
    paletteSwitch,
    langSwitch,
    trendChange,
    immutabilityResult,
    enStartup,
  };

  console.log(JSON.stringify(summary, null, 2));

  if (REPORT_ONLY) return;

  // Regression assertions
  // Startup
  assert.equal(startup.newChartTotal, 12, `Expected 12 new Chart() calls on startup, got ${startup.newChartTotal}`);
  assert.equal(startup.newChartBar, 11, `Expected 11 bar charts on startup, got ${startup.newChartBar}`);
  assert.equal(startup.newChartLine, 1, `Expected 1 line chart on startup, got ${startup.newChartLine}`);
  assert.equal(startup.chartDestroy, 0, `Expected 0 chart.destroy() calls on startup, got ${startup.chartDestroy}`);
  assert.equal(startup.getFilteredData, 1, `Expected 1 getFilteredData() call on startup, got ${startup.getFilteredData}`);
  assert.equal(startup.modelChartsAppends, 1, `Expected 1 live #modelCharts append on startup, got ${startup.modelChartsAppends}`);
  assert.equal(initialBarChartCount, 11, `Expected 11 model chart cards in DOM, got ${initialBarChartCount}`);
  assert.ok(initialLineChartConfig, "Expected initial line chart to be created");

  // Debounced 5-character search
  assert.equal(searchBeforeDebounce.updateAll, 0, "Expected 0 updateAll() calls before 150ms debounce elapses");
  assert.equal(preDebounceExport.length, expectedQwen4Count, "Expected exportJsonBtn before debounce to reflect current state.search");
  assert.equal(searchAfterDebounce.updateAll, 1, `Expected 1 debounced updateAll() call, got ${searchAfterDebounce.updateAll}`);
  assert.equal(
    searchAfterDebounce.getFilteredDataExcludingExport,
    1,
    `Expected 1 getFilteredData() call for debounced search, got ${searchAfterDebounce.getFilteredDataExcludingExport}`
  );
  assert.equal(searchAfterDebounce.renderLineChart, 0, "Search must not invoke renderLineChart()");
  assert.equal(searchAfterDebounce.newChartLine, 0, "Search must not recreate #lineChart");

  // Metric toggle
  assert.equal(metricToggle.renderLineChart, 0, "Metric toggle must not invoke renderLineChart()");
  assert.equal(metricToggle.newChartLine, 0, "Metric toggle must not recreate #lineChart");
  assert.ok(metricToggle.newChartBar > 0, "Metric toggle must recreate matching bar charts");
  assert.equal(metricToggle.chartDestroy, 11, "Metric toggle must destroy only the 11 previous bar charts");
  assert.equal(metricToggle.modelChartsAppends, 1, "Metric toggle must batch DOM insertion into 1 #modelCharts append");

  // Palette switch
  assert.equal(paletteSwitch.renderLineChart, 1, "Palette switch must update #lineChart once");
  assert.equal(paletteSwitch.newChartLine, 1, "Palette switch must recreate #lineChart once");
  assert.equal(paletteSwitch.newChartBar, 11, "Palette switch must recreate all 11 bar charts");
  assert.equal(palette02LineConfig.data.datasets[0].borderColor, "#2EC4B3", "Line chart should use palette 02 dualBar color");
  assert.equal(palette02BarConfig.data.datasets[0].backgroundColor[0], "#2EC4B3", "Bar chart should use palette 02 dualBar color");

  // Language switch
  assert.equal(langSwitch.renderLineChart, 1, "Language switch must update #lineChart once");
  assert.equal(langSwitch.newChartLine, 1, "Language switch must recreate #lineChart once");
  assert.equal(enLineConfig.data.datasets[0].label, "2×B65 dual", "Line chart legend should be translated to English");
  assert.ok(enPromptRule.includes("Difficulty rule:"), "Prompt rule should be translated to English");

  // Trend model change
  assert.equal(trendChange.renderLineChart, 1, "Trend model select must update #lineChart");
  assert.equal(trendChange.renderBarChart, 0, "Trend model select must not rebuild bar charts");
  assert.equal(trendChange.newChartBar, 0, "Trend model select must not create bar charts");

  // Table immutability & fallback
  assert.equal(immutabilityResult.preserved, true, "renderTable(rows) must not mutate caller rows array");
  assert.equal(immutabilityResult.hasRows, true, "renderTable() fallback must render rows");

  // English startup
  assert.equal(enStartup.newChartTotal, 12, "English startup must also allocate 12 charts");
  assert.equal(enStartup.chartDestroy, 0, "English startup must have 0 chart.destroy() calls");
  assert.ok(enStartupRule.includes("Difficulty rule:"), "English startup must preserve English promptRule");

  console.log("\nALL REGRESSION CHECKS PASSED.");
}

runSuite();
