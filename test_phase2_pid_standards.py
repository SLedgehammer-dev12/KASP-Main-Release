"""Phase 2 2D P&ID ANSI/ISA-5.1 + ISO 10628-2 & desktop diagram_svg regression tests."""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from kasp.services.station_service import calculate_station_process_model
from kasp.ui.diagram_svg import generate_3layer_diagram_svg

ROOT = Path(__file__).resolve().parent


def test_desktop_diagram_svg_boxes_inside_viewbox():
    svg = generate_3layer_diagram_svg({})
    rects = re.findall(r'<rect[^>]*y="([-\d.]+)"[^>]*height="([-\d.]+)"', svg)
    assert len(rects) >= 10
    for y_s, h_s in rects:
        y = float(y_s)
        h = float(h_s)
        assert 0.0 <= y, f"rect y out of bounds: {y}"
        assert y + h <= 560.0, f"rect bottom out of viewBox (560): y={y}, h={h}"


def test_station_service_exposes_pid_topology():
    res = calculate_station_process_model({
        "p_in": 45.0,
        "p_out": 75.0,
        "t_in": 20.0,
        "flow": 80.0,
        "poly_eff": 82.0,
        "mech_eff": 98.0,
        "therm_eff": 36.0,
        "gas_comp": {"METHANE": 92.0, "ETHANE": 5.0, "PROPANE": 2.0, "NITROGEN": 1.0},
        "design_num_units": 3,
    })
    topo = res.get("pid_topology")
    assert topo is not None
    assert topo["schema"] == "kasp-pid-topology/1"
    assert len(topo["lines"]) >= 20
    assert any(v["tag"] == "ASV-1" for v in topo["valves"])
    assert any(v["tag"] == "BDV-LP" for v in topo["valves"])
    assert any(i["tag_code"] == "PDT" and i["loop_num"] == "101" for i in topo["instruments"])
    assert any(i["tag_code"] == "ESD" and i["mount"] == "sis" for i in topo["instruments"])
    assert len(topo["interlocks"]) >= 3


def test_pid_isa51_strict_gate_passes():
    node = shutil.which("node")
    if not node:
        pytest.skip("node not installed")
    script = ROOT / ".agents" / "skills" / "pid-isa51" / "scripts" / "audit_pid_svg.mjs"
    proc = subprocess.run([node, str(script)], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=120, check=False)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    payload = json.loads(proc.stdout)
    assert payload["ok"] is True
    for sc in payload["scenarios"]:
        assert sc["xmlValid"] is True
        assert sc["overflowCount"] == 0
        assert sc["textOverlapCount"] == 0
        assert sc["lineTagCoveragePct"] >= 95.0


def test_pid_dxf_exporter_generates_valid_r12_dxf():
    node = shutil.which("node")
    if not node:
        pytest.skip("node not installed")
    export_url = (ROOT / "kasp/web/src/components/pid/export.js").as_uri()
    js = f"""
import {{ buildPidDxfString }} from {json.dumps(export_url)};
const dxf = buildPidDxfString({{
  equipment_sizing: {{
    cyclones: {{ operating_count: 2 }},
    cartridge_filters: {{ operating_count: 2 }},
    turbo_compressors: {{ operating_count: 2 }},
    air_coolers: {{ bay_count: 4 }},
  }},
  station_summary: {{ suction_pressure_bar: 45, discharge_pressure_bar: 75, total_mass_flow_kgs: 80 }},
  pid_topology: {{ lines: [{{ tag: 'L-101', designation: '48"-PG-L-101-CL600' }}] }},
}});
console.log(dxf);
"""
    proc = subprocess.run([node, "--input-type=module", "-e", js], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", check=True)
    dxf = proc.stdout
    for token in ("SECTION", "AC1009", "ENTITIES", "PIPING", "EQUIP", "VALVES", "INSTR", "TITLEBLOCK", "EOF"):
        assert token in dxf, f"DXF missing {token}"


def test_compressor_building_does_not_occlude_compressors():
    renderer_src = (ROOT / "kasp/web/src/components/pid/renderer.js").read_text(encoding="utf-8")
    assert 'fill-opacity="0.32" pointer-events="none"' in renderer_src
    assert 'fill="none" stroke="#eab308" stroke-width="1.6" stroke-dasharray="6 3" pointer-events="stroke"' in renderer_src


def test_station_bypass_routes_filter_downstream_to_pre_usm_with_forward_check():
    renderer_src = (ROOT / "kasp/web/src/components/pid/renderer.js").read_text(encoding="utf-8")
    assert "const bpLeftX = recycleValveX - 138;" in renderer_src
    assert "const bpRightX = recycleValveX + 138;" in renderer_src
    assert "M ${bpLeftX} ${layout.recycleY} L ${bpLeftX} ${layout.bypassTopY} L ${bpRightX} ${layout.bypassTopY} L ${bpRightX} ${layout.recycleY}" in renderer_src
    assert 'renderIsoCheckValve({ cx: recycleValveX, cy: layout.bypassTopY, dir: "right"' in renderer_src
    assert "NRV-BP-101" in renderer_src


def test_station_recycle_and_parallel_anti_surge_header():
    renderer_src = (ROOT / "kasp/web/src/components/pid/renderer.js").read_text(encoding="utf-8")
    assert "const asHdrX = compSuctHdrX + 48;" in renderer_src
    assert "AS HDR" in renderer_src
    assert "L ${layout.asHdrX} ${asvY}" in renderer_src
    assert 'x1="${layout.asHdrX}" y1="${asHdrTopY}" x2="${layout.compSuctHdrX}" y2="${asHdrTopY}"' in renderer_src
    assert "const recycleSrcX = layout.coolerOutHdrX + 54;" in renderer_src
    assert "M ${recycleSrcX} ${layout.midY} L ${recycleSrcX} ${layout.recycleY} L ${layout.compSuctHdrX} ${layout.recycleY} L ${layout.compSuctHdrX} ${layout.headerTopY + 12}" in renderer_src
