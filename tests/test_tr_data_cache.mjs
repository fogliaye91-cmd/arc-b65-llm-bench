#!/usr/bin/env node
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { performance } from "node:perf_hooks";
import { fileURLToPath } from "node:url";
import vm from "node:vm";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(__dirname, "..");
const INDEX_HTML_PATH = path.join(ROOT, "docs", "index.html");
const DATA_JS_PATH = path.join(ROOT, "docs", "assets", "data.js");

const indexHtml = fs.readFileSync(INDEX_HTML_PATH, "utf8");
const dataJs = fs.readFileSync(DATA_JS_PATH, "utf8");

// Extract the actual trDataCache + trData implementation from docs/index.html
const trDataMatch = indexHtml.match(
  /const trDataCache = new Map\(\);\s*function trData\(s\)\s*\{[\s\S]*?\n\s*\}/
);
assert.ok(
  trDataMatch,
  "Could not locate `const trDataCache = new Map(); function trData(s) { ... }` in docs/index.html"
);

// Evaluate DATA_EN, BENCH_DATA, and the extracted trData implementation in a clean VM context
const sandbox = {
  LANG: "en",
  __exports: {},
};
vm.createContext(sandbox);
vm.runInContext(
  `${dataJs}\n${trDataMatch[0]}\n__exports = { BENCH_DATA, DATA_EN, trData, trDataCache };`,
  sandbox
);

const { BENCH_DATA, DATA_EN, trData, trDataCache } = sandbox.__exports;
assert.ok(Array.isArray(BENCH_DATA) && BENCH_DATA.length > 0, "BENCH_DATA must be non-empty");
assert.ok(Array.isArray(DATA_EN) && DATA_EN.length > 0, "DATA_EN must be non-empty");

function uncachedTrData(s, lang = "en") {
  if (lang !== "en" || typeof s !== "string") return s;
  let r = s;
  for (const pair of DATA_EN) r = r.replaceAll(pair[0], pair[1]);
  return r;
}

// 1. Non-string and non-English guard checks (must not touch trDataCache)
trDataCache.clear();
sandbox.LANG = "zh";
assert.equal(trData("bench 测速"), "bench 测速");
assert.equal(trData(""), "");
assert.equal(trData(null), null);
assert.equal(trData(undefined), undefined);
assert.equal(trData(42), 42);
assert.equal(trDataCache.size, 0, "Non-English calls must not populate trDataCache");

sandbox.LANG = "en";
assert.equal(trData(null), null);
assert.equal(trData(undefined), undefined);
assert.equal(trData(0), 0);
assert.equal(trData(42), 42);
assert.equal(trDataCache.size, 0, "Non-string inputs must not populate trDataCache");

// 2. Empty string caching check (uses .has() rather than truthiness)
assert.equal(trData(""), "");
assert.equal(trDataCache.has(""), true, "Empty string must be cached in trDataCache");
assert.equal(trDataCache.get(""), "");
assert.equal(trData(""), "");

// 3. Ordered DATA_EN substring dependency checks
const orderedEdgeCases = [
  "bench 测速",
  "测速",
  "旧轮A",
  "旧轮B",
  "旧轮",
  "未测长文",
  "未测",
  "专家 LRU",
  "专家",
  "4-bit 专家 + int8 稠密 / Q4_K_M + 专家 LRU",
  "bench 测速 / 测速 / 旧轮A / 旧轮B / 旧轮 / 未测长文 / 未测",
  ...DATA_EN.map((pair) => pair[0]),
];

let mismatches = 0;
for (const input of orderedEdgeCases) {
  const expected = uncachedTrData(input, "en");
  const cold = trData(input);
  const warm = trData(input);
  if (cold !== expected || warm !== expected) {
    mismatches++;
  }
}
assert.equal(mismatches, 0, "Ordered DATA_EN substring cases must have zero mismatches");

// 4. Exhaustive BENCH_DATA field equivalence across cold and warm passes + language toggles
function collectRenderInputs(records) {
  const inputs = [];
  for (const r of records) {
    // Mirrors renderBarChart, renderLineChart, renderTable, and tooltip calls in docs/index.html
    inputs.push(
      r.version.split("(")[0].trim(),
      r.version || "",
      r.quant || "—",
      r.max_tested_ctx || "—",
      r.version,
      r.quant,
      r.max_tested_ctx,
      r.ttft_detail,
      r.notes,
      r.tag
    );
  }
  return inputs;
}

trDataCache.clear();
const renderInputs = collectRenderInputs(BENCH_DATA);
const uniqueStrings = new Set(renderInputs.filter((v) => typeof v === "string"));

for (let pass = 0; pass < 2; pass++) {
  for (const val of renderInputs) {
    const expected = uncachedTrData(val, "en");
    const actual = trData(val);
    if (actual !== expected) {
      mismatches++;
    }
  }
}
assert.equal(mismatches, 0, "All BENCH_DATA fields must match uncached output with 0 mismatches");
assert.equal(
  trDataCache.size,
  uniqueStrings.size,
  `Expected trDataCache.size (${trDataCache.size}) === unique string count (${uniqueStrings.size})`
);

// Language toggle check: zh returns raw, toggling back to en still hits cache with identical output
sandbox.LANG = "zh";
for (const val of renderInputs) {
  assert.equal(trData(val), val);
}
sandbox.LANG = "en";
const cacheSizeBeforeSecondEn = trDataCache.size;
for (const val of renderInputs) {
  assert.equal(trData(val), uncachedTrData(val, "en"));
}
assert.equal(
  trDataCache.size,
  cacheSizeBeforeSecondEn,
  "Language toggle back to en must reuse existing cache entries"
);

// 5. Verify cache hit bypasses DATA_EN iteration completely
let dataEnIterations = 0;
const instrumentedSandbox = { LANG: "en", __exports: {} };
vm.createContext(instrumentedSandbox);
vm.runInContext(
  `const DATA_EN = new Proxy(${JSON.stringify(DATA_EN)}, {
     get(target, prop, receiver) {
       if (prop === Symbol.iterator) {
         return function () {
           __inc();
           return Array.prototype[Symbol.iterator].call(target);
         };
       }
       return Reflect.get(target, prop, receiver);
     }
   });
   ${trDataMatch[0]}
   __exports = { trData, trDataCache };`,
  Object.assign(instrumentedSandbox, { __inc: () => { dataEnIterations++; } })
);
instrumentedSandbox.__exports.trData("bench 测速");
instrumentedSandbox.__exports.trData("bench 测速");
instrumentedSandbox.__exports.trData("");
instrumentedSandbox.__exports.trData("");
assert.equal(
  dataEnIterations,
  2,
  `Expected DATA_EN to iterate once per unique string (2), got ${dataEnIterations}`
);

// 6. Microbenchmark: uncached vs cached full English render workload (1x and 10x scale)
function buildWorkload(scale) {
  const calls = [];
  for (let s = 0; s < scale; s++) {
    for (const r of BENCH_DATA) {
      // Bar chart (4 per row) + Line chart (4 per row) + Table (4 per row)
      calls.push(
        r.version.split("(")[0].trim(),
        r.version || "",
        r.quant || "—",
        r.max_tested_ctx || "—",
        r.version,
        r.version || "",
        r.quant || "—",
        r.max_tested_ctx || "—",
        r.version,
        r.quant,
        r.ttft_detail,
        r.max_tested_ctx
      );
    }
  }
  return calls;
}

function benchmark(scale, iterations) {
  const workload = buildWorkload(scale);
  const uniqueCount = new Set(workload.filter((v) => typeof v === "string")).size;

  // Warm up JIT
  trDataCache.clear();
  for (let i = 0; i < 5; i++) {
    for (const v of workload) uncachedTrData(v, "en");
    for (const v of workload) trData(v);
  }

  let uncachedSink = 0;
  const t0 = performance.now();
  for (let i = 0; i < iterations; i++) {
    for (const v of workload) {
      const out = uncachedTrData(v, "en");
      if (typeof out === "string") uncachedSink += out.length;
    }
  }
  const uncachedMs = (performance.now() - t0) / iterations;

  // Measure warm-cache render time (after initial population)
  trDataCache.clear();
  for (const v of workload) trData(v);

  let cachedSink = 0;
  const t1 = performance.now();
  for (let i = 0; i < iterations; i++) {
    for (const v of workload) {
      const out = trData(v);
      if (typeof out === "string") cachedSink += out.length;
    }
  }
  const cachedMs = (performance.now() - t1) / iterations;

  assert.equal(cachedSink, uncachedSink, "Benchmark output length checksum mismatch");

  const speedup = uncachedMs / Math.max(cachedMs, 1e-9);
  console.log(
    `[scale=${scale}x, records=${BENCH_DATA.length * scale}, calls=${workload.length}, unique=${uniqueCount}] ` +
      `uncached=${uncachedMs.toFixed(3)} ms, cached=${cachedMs.toFixed(3)} ms, speedup=${speedup.toFixed(1)}x`
  );
  assert.ok(cachedMs < uncachedMs, `Expected cached (${cachedMs}ms) to be faster than uncached (${uncachedMs}ms)`);
}

benchmark(1, 200);
benchmark(10, 40);

console.log("PASS: trData Map cache equivalence and benchmark checks succeeded (0 mismatches).");
