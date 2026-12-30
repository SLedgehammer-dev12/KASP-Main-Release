"""Phase 3 3D Digital Twin IBL/PBR, CAD fidelity, InstancedMesh, and Teardown regression tests."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent


def test_station3d_p0_fixes_and_pbr_ibl_wired():
    s3d = (ROOT / "kasp/web/src/components/station3dView.js").read_text(encoding="utf-8")
    pbr = (ROOT / "kasp/web/src/components/scene3d/pbrKit.js").read_text(encoding="utf-8")

    # P0 bug fixes
    assert "dischHeaderOdMm" not in s3d, "Undefined dischHeaderOdMm still referenced"
    assert "suctHeaderOdMm" not in s3d, "Undefined suctHeaderOdMm still referenced"
    assert "eq.fuel_gas?.total_fuel_kgh" in s3d
    assert "matInternalMesh" not in s3d
    assert "raycaster.intersectObjects(interactiveObjects, false)" in s3d

    # PBR / IBL / sRGB / Instancing / UX
    assert "createProceduralIBL" in s3d and "PMREMGenerator" in pbr
    assert "createProceduralTextures" in s3d and "CanvasTexture" in pbr
    assert "sRGBEncoding" in s3d
    assert "HemisphereLight" in s3d
    assert "InstancedMesh" in s3d
    assert "btn-3d-color-mode" in s3d
    assert "btn-3d-snapshot" in s3d
    assert "TRANSFORMER 1 & 2" in s3d and "bushing" in s3d
    assert "silencerBox" in s3d and "intakeDuct" in s3d
    assert "#7c3aed" not in s3d and "#c084fc" not in s3d


def test_headless_3d_scene_audit_instancing_and_zero_ground_penetration():
    node = shutil.which("node")
    if not node:
        pytest.skip("node not installed")
    script = ROOT / ".agents/skills/station-3d-cad/scripts/audit_3d_scene.mjs"
    proc = subprocess.run(
        [node, str(script), "--units", "2,3", "--report-only"],
        cwd=ROOT,
        capture_output=True,
        text=True, encoding="utf-8",
        timeout=120,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    payload = json.loads(proc.stdout)
    assert len(payload["configs"]) == 2
    for cfg in payload["configs"]:
        assert cfg["routeCount"] > 30
        stats = cfg["sceneStats"]
        assert stats["instancedMeshCount"] >= 1, f"Expected InstancedMesh batching, got {stats}"
        assert cfg["clashAudit"]["groundPenetrationCount"] == 0
        assert "tJunctionCount" in cfg["clashAudit"]


def test_teardown_supports_all_6_equipment_types_in_node():
    node = shutil.which("node")
    if not node:
        pytest.skip("node not installed")
    three_uri = (ROOT / "kasp/web/vendor/three.min.js").as_uri()
    td_uri = (ROOT / "kasp/web/src/components/equipmentTeardown.js").as_uri()
    js = f"""
import fs from "node:fs";
import vm from "node:vm";

function makeEl(tag = "div") {{
  const attrs = new Map();
  const kids = [];
  const el = {{
    tagName: tag.toUpperCase(), id: "", style: {{}}, dataset: {{}}, children: kids, parentNode: null,
    clientWidth: 800, clientHeight: 600, value: "0.35", textContent: "", _html: "",
    classList: {{ add(){{}}, remove(){{}}, toggle(){{return false;}}, contains(){{return false;}} }},
    setAttribute(k, v) {{ attrs.set(k, String(v)); if (k === "id") el.id = String(v); }},
    getAttribute(k) {{ return attrs.get(k) ?? null; }},
    appendChild(c) {{ c.parentNode = el; kids.push(c); return c; }},
    removeChild(c) {{ const i = kids.indexOf(c); if (i >= 0) kids.splice(i, 1); return c; }},
    remove() {{ if (el.parentNode) el.parentNode.removeChild(el); }},
    addEventListener() {{}}, removeEventListener() {{}}, focus() {{}},
    getBoundingClientRect() {{ return {{ left: 0, top: 0, width: 800, height: 600 }}; }},
    querySelector(sel) {{
      if (sel.startsWith("#")) {{
        const id = sel.slice(1);
        const f = kids.find(k => k.id === id);
        if (f) return f;
        const s = makeEl("div"); s.id = id; kids.push(s); return s;
      }}
      return makeEl("div");
    }},
    querySelectorAll() {{ return []; }},
  }};
  Object.defineProperty(el, "innerHTML", {{ get() {{ return el._html; }}, set(v) {{ el._html = String(v || ""); }} }});
  return el;
}}

const body = makeEl("body");
globalThis.localStorage = {{ getItem: () => null, setItem() {{}}, removeItem() {{}} }};
globalThis.requestAnimationFrame = () => 1;
globalThis.cancelAnimationFrame = () => {{}};
globalThis.ResizeObserver = class {{ observe(){{}} disconnect(){{}} }};
globalThis.document = {{
  body,
  documentElement: makeEl("html"),
  createElement: makeEl,
  getElementById: (id) => body.children.find(c => c.id === id) || null,
  querySelector: () => null,
  querySelectorAll: () => [],
  addEventListener() {{}}, removeEventListener() {{}},
}};
globalThis.window = globalThis;
globalThis.addEventListener = () => {{}};
globalThis.removeEventListener = () => {{}};

vm.runInThisContext(fs.readFileSync(new URL({json.dumps(three_uri)}), "utf8"));
const THREE = globalThis.THREE;
THREE.WebGLRenderer = class Mock {{
  constructor() {{ this.domElement = makeEl("canvas"); this.shadowMap = {{ enabled: false }}; this.clippingPlanes = []; }}
  setPixelRatio() {{}} setClearColor() {{}} setSize() {{}} render() {{}} dispose() {{}} forceContextLoss() {{}}
}};

const mod = await import({json.dumps(td_uri)});
const keys = ["air_coolers", "cyclones", "cartridge_filters", "turbo_compressors", "anti_surge", "safety_relief"];
const counts = {{}};
for (const key of keys) {{
  mod.openEquipmentTeardown(key, {{ eq: {{}}, sm: {{}}, numCyclones: 3, numFilters: 3, numCoolerBays: 4 }});
  const ov = globalThis.document.getElementById("kasp-equipment-teardown");
  const partCount = ov.__kaspTeardown?.scene?.children?.find(c => c.type === "Group")?.children?.length || 0;
  counts[key] = partCount;
  mod.closeEquipmentTeardown();
}}
console.log(JSON.stringify(counts));
"""
    proc = subprocess.run([node, "--input-type=module", "-e", js], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", check=True)
    counts = json.loads(proc.stdout.strip())
    for key, n in counts.items():
        assert n >= 4, f"Teardown {key} has too few parts: {n}"


def test_raycast_filters_hidden_ancestor_objects():
    src = (ROOT / "kasp/web/src/components/station3dView.js").read_text(encoding="utf-8")
    assert "function isObjectChainVisible(obj)" in src
    assert src.count(".filter((h) => isObjectChainVisible(h.object))") >= 2
