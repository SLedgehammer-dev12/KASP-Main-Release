#!/usr/bin/env node
/**
 * Headless Node.js + Three.js spatial audit for KASP station3dView.js.
 * Loads real stationData from Python calculate_station_process_model and runs
 * window.__KASP_3D__.audit(), clashAudit(), sceneStats(), and setCameraPreset().
 */

import os from "node:os";
import fs from "node:fs";
import vm from "node:vm";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import { execFileSync } from "node:child_process";

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const ROOT = path.resolve(__dirname, "../../../..");

function parseArgs(argv) {
  let units = [2, 3, 4];
  let reportOnly = false;
  for (let i = 0; i < argv.length; i++) {
    if (argv[i] === "--report-only") reportOnly = true;
    else if (argv[i] === "--units" && argv[i + 1]) {
      units = argv[++i].split(",").map((s) => parseInt(s.trim(), 10)).filter((n) => n >= 1 && n <= 8);
    }
  }
  return { units, reportOnly };
}

function makeEl(tag = "div") {
  const attrs = new Map();
  const listeners = new Map();
  const children = [];
  const style = new Proxy(
    {},
    {
      set(target, prop, val) { target[prop] = val; return true; },
      get(target, prop) {
        if (prop === "setProperty") return (k, v) => { target[k] = v; };
        if (prop === "removeProperty") return (k) => { delete target[k]; };
        return target[prop] ?? "";
      },
    }
  );
  const classSet = new Set();
  const el = {
    tagName: tag.toUpperCase(),
    id: "",
    style,
    dataset: {},
    children,
    parentNode: null,
    clientWidth: 1280,
    clientHeight: 720,
    offsetWidth: 1280,
    offsetHeight: 720,
    width: 1280,
    height: 720,
    value: "",
    textContent: "",
    _innerHTML: "",
    classList: {
      add: (...cs) => cs.forEach((c) => classSet.add(c)),
      remove: (...cs) => cs.forEach((c) => classSet.delete(c)),
      contains: (c) => classSet.has(c),
      toggle: (c) => (classSet.has(c) ? (classSet.delete(c), false) : (classSet.add(c), true)),
    },
    setAttribute(k, v) { attrs.set(k, String(v)); if (k === "id") el.id = String(v); },
    getAttribute(k) { return attrs.get(k) ?? null; },
    removeAttribute(k) { attrs.delete(k); },
    appendChild(child) { if (child) { child.parentNode = el; children.push(child); } return child; },
    removeChild(child) { const i = children.indexOf(child); if (i >= 0) children.splice(i, 1); return child; },
    remove() { if (el.parentNode) el.parentNode.removeChild(el); },
    addEventListener(type, fn) { if (!listeners.has(type)) listeners.set(type, []); listeners.get(type).push(fn); },
    removeEventListener() {},
    dispatchEvent() { return true; },
    getBoundingClientRect() { return { left: 0, top: 0, width: 1280, height: 720, right: 1280, bottom: 720 }; },
    getContext() {
      return {
        fillStyle: "",
        strokeStyle: "",
        lineWidth: 1,
        font: "",
        textAlign: "left",
        textBaseline: "middle",
        fillRect() {},
        strokeRect() {},
        clearRect() {},
        beginPath() {},
        closePath() {},
        moveTo() {},
        lineTo() {},
        arc() {},
        roundRect() {},
        fill() {},
        stroke() {},
        fillText() {},
        strokeText() {},
        rect() {},
        arcTo() {},
        quadraticCurveTo() {},
        bezierCurveTo() {},
        ellipse() {},
        clip() {},
        drawImage() {},
        measureText: (s) => ({ width: String(s || "").length * 12 }),
        createLinearGradient: () => ({ addColorStop() {} }),
        createRadialGradient: () => ({ addColorStop() {} }),
        save() {},
        restore() {},
        translate() {},
        rotate() {},
        scale() {},
        getImageData: () => ({ data: new Uint8ClampedArray(4) }),
        putImageData() {},
        setLineDash() {},
      };
    },
    toDataURL: () => "data:image/png;base64,",
    querySelector(sel) {
      if (sel.startsWith("#")) {
        const want = sel.slice(1);
        const found = findById(el, want);
        if (found) return found;
        const stub = makeEl("div");
        stub.id = want;
        el.appendChild(stub);
        return stub;
      }
      return null;
    },
    querySelectorAll() { return []; },
    contains() { return false; },
    focus() {},
    blur() {},
  };
  Object.defineProperty(el, "innerHTML", {
    get() { return el._innerHTML; },
    set(v) { el._innerHTML = String(v || ""); },
  });
  return el;
}

function findById(root, id) {
  if (root.id === id) return root;
  for (const c of root.children || []) {
    const f = findById(c, id);
    if (f) return f;
  }
  return null;
}

function installBrowserShims() {
  const docBody = makeEl("body");
  const storage = new Map();
  const rafs = new Map();
  let nextRaf = 1;

  globalThis.localStorage = {
    getItem: (k) => (storage.has(k) ? storage.get(k) : null),
    setItem: (k, v) => storage.set(k, String(v)),
    removeItem: (k) => storage.delete(k),
    clear: () => storage.clear(),
  };
  Object.defineProperty(globalThis, "navigator", {
    value: { userAgent: "node-kasp-3d-audit", language: "tr-TR" },
    configurable: true,
  });
  globalThis.location = { hash: "#station", href: "http://127.0.0.1/", origin: "http://127.0.0.1" };
  globalThis.devicePixelRatio = 1;
  globalThis.innerWidth = 1280;
  globalThis.innerHeight = 720;
  globalThis.requestAnimationFrame = (fn) => { const id = nextRaf++; rafs.set(id, fn); return id; };
  globalThis.cancelAnimationFrame = (id) => { rafs.delete(id); };
  globalThis.ResizeObserver = class { observe() {} unobserve() {} disconnect() {} };
  globalThis.matchMedia = () => ({ matches: false, addEventListener() {}, removeEventListener() {} });
  globalThis.getComputedStyle = () => ({ getPropertyValue: () => "" });
  globalThis.document = {
    body: docBody,
    documentElement: makeEl("html"),
    createElement: (tag) => makeEl(tag),
    getElementById: (id) => findById(docBody, id),
    querySelector: () => null,
    querySelectorAll: () => [],
    addEventListener() {},
    removeEventListener() {},
    fullscreenElement: null,
  };
  globalThis.window = globalThis;
  globalThis.addEventListener = () => {};
  globalThis.removeEventListener = () => {};

  const threePath = path.join(ROOT, "kasp/web/vendor/three.min.js");
  const orbitPath = path.join(ROOT, "kasp/web/vendor/OrbitControls.js");
  vm.runInThisContext(fs.readFileSync(threePath, "utf8"));
  if (fs.existsSync(orbitPath)) {
    vm.runInThisContext(fs.readFileSync(orbitPath, "utf8"));
  }
  const THREE = globalThis.THREE;
  THREE.WebGLRenderer = class MockWebGLRenderer {
    constructor() {
      this.domElement = makeEl("canvas");
      this.shadowMap = { enabled: false, type: 0 };
      this.toneMapping = 0;
      this.toneMappingExposure = 1.0;
      this.outputEncoding = 0;
      this.localClippingEnabled = false;
    }
    setPixelRatio() {}
    setClearColor() {}
    setSize() {}
    render() {}
    dispose() {}
    forceContextLoss() {}
  };
  return { rafs };
}

function fetchStationData(numOperating) {
  const outPath = path.join(os.tmpdir(), `kasp_audit3d_${process.pid}_${numOperating}.json`);
  const py = `
import json, os
devnull = os.open(os.devnull, os.O_WRONLY)
s1, s2 = os.dup(1), os.dup(2)
os.dup2(devnull, 1); os.dup2(devnull, 2); os.close(devnull)
try:
    from kasp.services.station_service import calculate_station_process_model
    res = calculate_station_process_model({
        "p_in": 45.0,
        "p_out": 75.0,
        "t_in": 20.0,
        "flow": 80.0,
        "poly_eff": 82.0,
        "mech_eff": 98.0,
        "therm_eff": 36.0,
        "gas_comp": {"METHANE": 92.0, "ETHANE": 5.0, "PROPANE": 2.0, "NITROGEN": 1.0},
        "design_num_units": ${numOperating},
    })
    with open(${JSON.stringify(outPath)}, "w", encoding="utf-8") as fh:
        json.dump(res, fh, default=str)
finally:
    os.dup2(s1, 1); os.dup2(s2, 2); os.close(s1); os.close(s2)
`;
  try {
    execFileSync("python3", ["-c", py], { cwd: ROOT, stdio: "ignore" });
    return JSON.parse(fs.readFileSync(outPath, "utf8"));
  } finally {
    try { fs.unlinkSync(outPath); } catch {}
  }
}

async function main() {
  const { units, reportOnly } = parseArgs(process.argv.slice(2));
  installBrowserShims();

  const modUrl = pathToFileURL(path.join(ROOT, "kasp/web/src/components/station3dView.js")).href;
  const { createStation3dView } = await import(modUrl);

  const results = [];
  let allOk = true;
  for (const n of units) {
    const stationData = fetchStationData(n);
    const container = makeEl("div");
    globalThis.document.body.appendChild(container);
    let instance = null;
    try {
      instance = createStation3dView(container, stationData, () => {}, {});
      const bridge = globalThis.window.__KASP_3D__;
      const auditRoutes = bridge?.audit ? bridge.audit() : [];
      const stats = bridge?.sceneStats ? bridge.sceneStats() : {};
      const clash = bridge?.clashAudit ? bridge.clashAudit() : { ok: false, error: "clashAudit missing" };
      const presetOk = bridge?.setCameraPreset ? bridge.setCameraPreset("iso") : false;
      const ok = auditRoutes.length > 30 && Boolean(clash.ok) && Boolean(presetOk);
      if (!ok) allOk = false;
      results.push({
        operatingUnits: n,
        ok,
        routeCount: auditRoutes.length,
        presetIsoOk: presetOk,
        presets: bridge?.presets || [],
        sceneStats: stats,
        clashAudit: clash,
      });
    } catch (err) {
      allOk = false;
      results.push({
        operatingUnits: n,
        ok: false,
        error: `${err?.name || "Error"}: ${err?.message || String(err)}`,
        stack: String(err?.stack || "").split("\n").slice(0, 6),
      });
    } finally {
      try { instance?.destroy?.(); } catch {}
      container.remove();
    }
  }

  const payload = {
    command: "audit-3d",
    ok: allOk,
    report_only: reportOnly,
    configs: results,
  };
  console.log(JSON.stringify(payload, null, 2));
  process.exit(reportOnly || allOk ? 0 : 1);
}

main().catch((err) => {
  console.log(JSON.stringify({ command: "audit-3d", ok: false, error: String(err) }, null, 2));
  process.exit(1);
});
