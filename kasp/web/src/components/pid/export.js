/**
 * Clean standalone SVG, theme-aware PNG, and AutoCAD R12 DXF exporters
 * for KASP 2D P&ID schematics.
 */

import { computePidLayout } from "./renderer.js";

const CSS_VAR_FALLBACKS = {
  "--color-bg": "#0b1120",
  "--color-surface": "#0f172a",
  "--color-text": "#e2e8f0",
  "--color-text-secondary": "#94a3b8",
  "--color-border": "#334155",
  "--color-primary": "#38bdf8",
  "--font-mono": "ui-monospace, SFMono-Regular, Menlo, monospace",
};

/**
 * Clone an SVG element and resolve CSS custom properties (var(--...)) so the
 * exported SVG renders accurately in Inkscape, Illustrator, and browsers.
 */
export function serializeStandaloneSvg(svgEl) {
  const clone = svgEl.cloneNode(true);
  const baseW = svgEl.getAttribute("data-base-w");
  const baseH = svgEl.getAttribute("data-base-h");
  if (baseW && baseH) {
    clone.setAttribute("viewBox", `0 0 ${baseW} ${baseH}`);
    clone.setAttribute("width", baseW);
    clone.setAttribute("height", baseH);
  }
  let xml = new XMLSerializer().serializeToString(clone);
  const rootStyle =
    typeof getComputedStyle === "function" && typeof document !== "undefined"
      ? getComputedStyle(document.documentElement)
      : null;

  xml = xml.replace(/var\((--[\w-]+)(?:\s*,\s*([^)]+))?\)/g, (_m, varName, inlineFallback) => {
    const computed = rootStyle ? rootStyle.getPropertyValue(varName).trim() : "";
    return computed || (inlineFallback || "").trim() || CSS_VAR_FALLBACKS[varName] || "#e2e8f0";
  });
  return xml;
}

export function exportCleanSvg(svgEl, filename = "kasp_station_pid.svg") {
  const xml = serializeStandaloneSvg(svgEl);
  const blob = new Blob([xml], { type: "image/svg+xml;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  URL.revokeObjectURL(url);
}

export function exportCleanPng(svgEl, baseW, baseH, filename = "kasp_station_pid.png") {
  const xml = serializeStandaloneSvg(svgEl);
  const rootStyle =
    typeof getComputedStyle === "function" && typeof document !== "undefined"
      ? getComputedStyle(document.documentElement)
      : null;
  const bg = (rootStyle ? rootStyle.getPropertyValue("--color-surface").trim() : "") || "#0b1120";
  const svgBlob = new Blob([xml], { type: "image/svg+xml;charset=utf-8" });
  const url = URL.createObjectURL(svgBlob);
  const img = new Image();
  img.onload = () => {
    const canvas = document.createElement("canvas");
    canvas.width = Math.max(1, Math.round(baseW * 2));
    canvas.height = Math.max(1, Math.round(baseH * 2));
    const ctx = canvas.getContext("2d");
    ctx.fillStyle = bg;
    ctx.fillRect(0, 0, canvas.width, canvas.height);
    ctx.drawImage(img, 0, 0, canvas.width, canvas.height);
    URL.revokeObjectURL(url);
    canvas.toBlob((pngBlob) => {
      if (!pngBlob) return;
      const pngUrl = URL.createObjectURL(pngBlob);
      const a = document.createElement("a");
      a.href = pngUrl;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      URL.revokeObjectURL(pngUrl);
    }, "image/png");
  };
  img.src = url;
}

function dxfLine(layer, x1, y1, x2, y2, H) {
  return `0\nLINE\n8\n${layer}\n10\n${x1.toFixed(2)}\n20\n${(H - y1).toFixed(2)}\n30\n0\n11\n${x2.toFixed(2)}\n21\n${(H - y2).toFixed(2)}\n31\n0\n`;
}

function dxfRect(layer, x, y, w, h, H) {
  return (
    dxfLine(layer, x, y, x + w, y, H) +
    dxfLine(layer, x + w, y, x + w, y + h, H) +
    dxfLine(layer, x + w, y + h, x, y + h, H) +
    dxfLine(layer, x, y + h, x, y, H)
  );
}

function dxfText(layer, x, y, text, height, H) {
  const safe = String(text ?? "").replace(/[\r\n]+/g, " ");
  return `0\nTEXT\n8\n${layer}\n10\n${x.toFixed(2)}\n20\n${(H - y).toFixed(2)}\n30\n0\n40\n${height.toFixed(2)}\n1\n${safe}\n`;
}

/**
 * Generate a pure-ASCII AutoCAD R12 DXF string with standard P&ID layers.
 */
export function buildPidDxfString(data = {}) {
  const L = computePidLayout(data);
  const H = L.totalH;
  const sm = data.station_summary || {};
  const lines = data.pid_topology?.lines || [];

  let entities = "";
  // Drawing border & title block
  entities += dxfRect("TITLEBLOCK", 8, 8, L.totalW - 16, L.totalH - 16, H);
  entities += dxfRect("TITLEBLOCK", L.totalW - 372, L.lineStripY, 348, 122, H);
  entities += dxfText(
    "TITLEBLOCK",
    L.totalW - 360,
    L.lineStripY + 22,
    `KASP COMPRESSOR STATION P&ID (${L.numComps - 1}+1 UNITS)`,
    10,
    H
  );
  entities += dxfText(
    "TEXT",
    L.totalW - 360,
    L.lineStripY + 46,
    `${sm.suction_pressure_bar ?? 45} -> ${sm.discharge_pressure_bar ?? 75} bar(a) | ${sm.total_mass_flow_kgs ?? 0} kg/s`,
    8,
    H
  );

  // Main piping headers
  entities += dxfLine("PIPING", 20, L.mainLineY, L.pigRX - 32, L.mainLineY, H);
  entities += dxfLine("PIPING", L.dischHdrX + 16, L.midY, L.coolerX0, L.midY, H);
  entities += dxfLine("PIPING", L.coolerEndX, L.midY, L.pigLX - 30, L.midY, H);
  entities += dxfLine("PIPING", L.pigLX + 30, L.midY, L.totalW - 22, L.midY, H);
  entities += dxfLine("PIPING", L.dischHdrX + 8, L.recycleY, L.suctHdrX + 8, L.recycleY, H);

  // Equipment boxes
  entities += dxfRect("EQUIP", L.pigRX - 32, L.mainLineY - 24, 64, 48, H);
  entities += dxfText("TEXT", L.pigRX - 18, L.mainLineY + 4, "PIG-R", 8, H);
  entities += dxfRect("EQUIP", L.suctHdrX, L.headerTopY, 16, L.bodyH, H);
  entities += dxfRect("EQUIP", L.shelterX, L.headerTopY - 6, L.shelterW, L.bodyH + 12, H);
  entities += dxfRect("EQUIP", L.dischHdrX, L.headerTopY + 12, 16, L.bodyH - 24, H);
  entities += dxfRect("EQUIP", L.coolerX0, L.midY - 46, L.coolerW, 92, H);
  entities += dxfRect("EQUIP", L.pigLX - 30, L.midY - 24, 60, 48, H);
  entities += dxfText("TEXT", L.pigLX - 18, L.midY + 4, "PIG-L", 8, H);

  // Valves & instruments markers
  entities += dxfRect("VALVES", L.svOutX - 8, L.midY - 8, 16, 16, H);
  entities += dxfText("TEXT", L.svOutX - 18, L.midY + 20, "SV-OUT", 6.5, H);
  entities += dxfRect("INSTR", L.usmX - 24, L.midY - 16, 48, 32, H);
  entities += dxfText("TEXT", L.usmX - 14, L.midY + 4, "USM", 7, H);

  // Line list
  lines.slice(0, 21).forEach((ln, idx) => {
    const col = Math.floor(idx / 7);
    const row = idx % 7;
    entities += dxfText(
      "TEXT",
      36 + col * 240,
      L.lineStripY + 28 + row * 14,
      ln.designation || ln.tag,
      6.5,
      H
    );
  });

  return `0\nSECTION\n2\nHEADER\n9\n$ACADVER\n1\nAC1009\n0\nENDSEC\n0\nSECTION\n2\nENTITIES\n${entities}0\nENDSEC\n0\nEOF\n`;
}

export function exportPidDxf(data, filename = "kasp_station_pid.dxf") {
  const dxf = buildPidDxfString(data);
  const blob = new Blob([dxf], { type: "application/dxf;charset=ascii" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  URL.revokeObjectURL(url);
}
