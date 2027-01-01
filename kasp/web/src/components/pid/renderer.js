/**
 * Parametric ANSI/ISA-5.1 & ISO 10628-2 2D P&ID SVG Renderer for KASP.
 * CAD-grade orthogonal piping manifolds, flare/vent collection header, closed drain gutters,
 * dual-tap PDTs, spec-breaks at the suction header tie-ins, inline masked line tags, vector legend,
 * ISO 5457 zoned drawing frame, and zero-overlap layout for 1..8 trains & 2..16 cooler bays.
 */

import {
  PID_BG,
  PID_FONT,
  escapeXml,
  renderFlange,
  renderBlindFlange,
  renderTeeDot,
  renderPipeJump,
  renderFlowArrow,
  renderLineTagBadge,
  renderIsaInstrument,
  renderIsoValve,
  renderIsoCheckValve,
  renderIsoPsv,
  renderIsoCompressor,
  renderIsoGasTurbine,
  renderIsoReducer,
  renderIsoPigTrap,
  renderIsoCyclone,
  renderIsoFilter,
  renderIsoUsmMeter,
  renderIsoCondensateDrum,
  renderIsoFlareStack,
  renderSpecBreak,
} from "./symbols.js";

/**
 * Compute deterministic parametric layout for any compressor station configuration.
 */
export function computePidLayout(data = {}) {
  const eq = data.equipment_sizing || {};
  const numCyclones = Math.max(1, (eq.cyclones?.operating_count || 2) + 1);
  const numFilters = Math.max(1, (eq.cartridge_filters?.operating_count || 2) + 1);
  const numComps = Math.max(1, (eq.turbo_compressors?.operating_count || 2) + 1);
  const numCoolers = Math.max(1, eq.air_coolers?.bay_count || 4);

  const rowPitch = 112;
  const maxRows = Math.max(numCyclones, numFilters, numComps, 3);
  const headerTopY = 256;
  const bodyH = Math.max(350, maxRows * rowPitch + 44);
  const headerBotY = headerTopY + bodyH;
  const midY = Math.round((headerTopY + headerBotY) / 2);

  // Top horizontal utility / recycle / local bypass bands (strictly separated)
  const flareHdrY = 48;
  const bypassTopY = 92;
  const recycleY = 136;
  const instrBandY = 190;

  // Horizontal columns (left -> right)
  const pigRX = 92;
  const suctHdrX = 248;
  const cycX = 336;
  const interHdrX = 424;
  const fltX = 516;
  const compSuctHdrX = 608;
  const asHdrX = compSuctHdrX + 48;
  const shelterX = asHdrX + 34;
  const shelterW = 426;
  const shelterEndX = shelterX + shelterW;
  const dischHdrX = shelterEndX + 52;
  const coolerInHdrX = dischHdrX + 62;
  const coolerX0 = coolerInHdrX + 24;
  const bayW = 46;
  const bayGap = 10;
  const bayStep = bayW + bayGap;
  const coolerW = Math.max(176, numCoolers * bayStep + 14);
  const coolerEndX = coolerX0 + coolerW;
  const coolerOutHdrX = coolerEndX + 24;
  const psvX = coolerOutHdrX + 148;
  const usmX = psvX + 112;
  const svOutX = usmX + 86;
  const pigLX = svOutX + 78;
  const flareStackX = pigLX + 118;
  const totalW = Math.max(2100, flareStackX + 112);

  const mainLineY = midY;
  const drainHdrY = headerBotY + 34;
  const bottomBandY = drainHdrY + 28;
  const mlbvY = bottomBandY + 98;
  const lineStripY = mlbvY + 42;
  const totalH = lineStripY + 150;

  const focusZones = {
    all: { x: 0, y: 0, w: totalW, h: totalH, label: "Tüm Tesis" },
    pig_r: { x: 0, y: Math.max(0, midY - 190), w: 380, h: 380, label: "PIG-R Giriş" },
    filtration: { x: suctHdrX - 55, y: instrBandY - 40, w: compSuctHdrX - suctHdrX + 130, h: bodyH + 170, label: "Siklon & Kartuş Filtre" },
    compressors: { x: shelterX - 45, y: instrBandY - 30, w: shelterW + 110, h: bodyH + 140, label: "Ünite Binası & Kompresörler" },
    cooler: { x: dischHdrX - 40, y: Math.max(0, midY - 210), w: coolerW + 240, h: 420, label: "Hava Soğutucu & Baypas" },
    psv_bdv: { x: psvX - 95, y: flareHdrY - 30, w: totalW - (psvX - 95), h: bottomBandY - flareHdrY, label: "PSV / BDV & PIG-L" },
  };

  return {
    numCyclones,
    numFilters,
    numComps,
    numCoolers,
    rowPitch,
    headerTopY,
    headerBotY,
    bodyH,
    midY,
    mainLineY,
    bypassTopY,
    flareHdrY,
    recycleY,
    instrBandY,
    pigRX,
    suctHdrX,
    cycX,
    interHdrX,
    fltX,
    compSuctHdrX,
    asHdrX,
    shelterX,
    shelterW,
    shelterEndX,
    dischHdrX,
    coolerInHdrX,
    coolerX0,
    bayW,
    bayGap,
    bayStep,
    coolerW,
    coolerEndX,
    coolerOutHdrX,
    psvX,
    usmX,
    svOutX,
    pigLX,
    flareStackX,
    drainHdrY,
    bottomBandY,
    mlbvY,
    lineStripY,
    totalW,
    totalH,
    focusZones,
  };
}

function rowCenterY(layout, count, idx) {
  if (count <= 1) return layout.midY;
  const usable = layout.bodyH - 116;
  const step = Math.max(layout.rowPitch - 8, usable / (count - 1));
  const span = step * (count - 1);
  const startY = layout.midY - span / 2;
  return Math.round(startY + idx * step);
}

function isFlowActive(pipeFlows, key, defaultActive = true) {
  const meta = pipeFlows?.[key];
  if (!meta) return defaultActive;
  const st = String(meta.status || "").toLowerCase();
  if (st === "closed" || st === "standby" || st === "idle") return false;
  return Number(meta.speed_factor ?? 1) > 0.01;
}

/** ISO 5457 engineering drawing sheet border with zone markers (A–D, 1–8). */
function renderIsoSheetFrame(totalW, totalH) {
  const m = 18;
  const out = 5;
  const innerW = totalW - 2 * m;
  const innerH = totalH - 2 * m;
  const cols = 8;
  const rows = 4;
  let marks = "";
  for (let c = 0; c < cols; c++) {
    const cx = m + ((c + 0.5) * innerW) / cols;
    marks += `<text x="${cx.toFixed(1)}" y="${(m - 3.5).toFixed(1)}" fill="#64748b" font-size="6.4" font-family="${PID_FONT}" text-anchor="middle">${c + 1}</text>`;
    marks += `<text x="${cx.toFixed(1)}" y="${(totalH - out - 2).toFixed(1)}" fill="#64748b" font-size="6.4" font-family="${PID_FONT}" text-anchor="middle">${c + 1}</text>`;
    if (c > 0) {
      const tx = m + (c * innerW) / cols;
      marks += `<line x1="${tx.toFixed(1)}" y1="${out}" x2="${tx.toFixed(1)}" y2="${m}" stroke="#334155" stroke-width="0.7" />`;
      marks += `<line x1="${tx.toFixed(1)}" y1="${totalH - m}" x2="${tx.toFixed(1)}" y2="${totalH - out}" stroke="#334155" stroke-width="0.7" />`;
    }
  }
  const letters = ["A", "B", "C", "D"];
  for (let r = 0; r < rows; r++) {
    const ry = m + ((r + 0.5) * innerH) / rows + 2;
    marks += `<text x="${(m - 6.5).toFixed(1)}" y="${ry.toFixed(1)}" fill="#64748b" font-size="6.4" font-family="${PID_FONT}" text-anchor="middle">${letters[r]}</text>`;
    marks += `<text x="${(totalW - out - 6.5).toFixed(1)}" y="${ry.toFixed(1)}" fill="#64748b" font-size="6.4" font-family="${PID_FONT}" text-anchor="middle">${letters[r]}</text>`;
    if (r > 0) {
      const ty = m + (r * innerH) / rows;
      marks += `<line x1="${out}" y1="${ty.toFixed(1)}" x2="${m}" y2="${ty.toFixed(1)}" stroke="#334155" stroke-width="0.7" />`;
      marks += `<line x1="${totalW - m}" y1="${ty.toFixed(1)}" x2="${totalW - out}" y2="${ty.toFixed(1)}" stroke="#334155" stroke-width="0.7" />`;
    }
  }
  return `
    <rect x="0" y="0" width="${totalW}" height="${totalH}" fill="${PID_BG}" />
    <rect x="${out}" y="${out}" width="${totalW - 2 * out}" height="${totalH - 2 * out}" fill="none" stroke="#475569" stroke-width="1.2" />
    <rect x="${m}" y="${m}" width="${innerW}" height="${innerH}" fill="url(#station-grid)" stroke="#64748b" stroke-width="1.1" />
    ${marks}
  `;
}

/** Real vector SVG P&ID legend (no missing Unicode glyphs!). */
function renderVectorLegend(x, y, w, h, isEn) {
  const r1 = y + 30;
  const r2 = y + 52;
  const r3 = y + 72;
  const c1 = x + 22;
  const c2 = x + 150;
  const c3 = x + 286;
  return `
    <rect x="${x}" y="${y}" width="${w}" height="${h}" rx="3" fill="#070e1b" stroke="#475569" stroke-width="1" />
    <text x="${x + 12}" y="${y + 14}" fill="#38bdf8" font-size="6.8" font-weight="700" font-family="${PID_FONT}">${isEn ? "P&amp;ID LEGEND (ISA-5.1 / ISO 10628-2)" : "P&amp;ID SEMBOL LEJANDI (ISA-5.1 / ISO 10628-2)"}</text>
    <line x1="${x}" y1="${y + 19}" x2="${x + w}" y2="${y + 19}" stroke="#334155" stroke-width="0.7" />

    <!-- Row 1: Instrument mounts -->
    <circle cx="${c1}" cy="${r1}" r="6.5" fill="${PID_BG}" stroke="#38bdf8" stroke-width="1.2" />
    <text x="${c1 + 12}" y="${r1 + 2.5}" fill="#cbd5e1" font-size="5.9" font-family="${PID_FONT}">${isEn ? "Field Instr." : "Saha Enstr."}</text>

    <rect x="${c2 - 6.5}" y="${r1 - 6.5}" width="13" height="13" fill="${PID_BG}" stroke="#10b981" stroke-width="1.1" />
    <circle cx="${c2}" cy="${r1}" r="5.2" fill="none" stroke="#10b981" stroke-width="1" />
    <line x1="${c2 - 5}" y1="${r1}" x2="${c2 + 5}" y2="${r1}" stroke="#10b981" stroke-width="0.8" />
    <text x="${c2 + 12}" y="${r1 + 2.5}" fill="#cbd5e1" font-size="5.9" font-family="${PID_FONT}">DCS Shared</text>

    <rect x="${c3 - 6.5}" y="${r1 - 6.5}" width="13" height="13" fill="${PID_BG}" stroke="#ef4444" stroke-width="1.1" />
    <polygon points="${c3},${r1 - 5.5} ${c3 + 5.5},${r1} ${c3},${r1 + 5.5} ${c3 - 5.5},${r1}" fill="none" stroke="#ef4444" stroke-width="1" />
    <text x="${c3 + 12}" y="${r1 + 2.5}" fill="#cbd5e1" font-size="5.9" font-family="${PID_FONT}">SIS / ESD</text>

    <!-- Row 2: Valves & Check -->
    ${renderIsoValve({ cx: c1, cy: r2, type: "ball", actuator: "none", color: "#38bdf8", r: 5.5 })}
    <text x="${c1 + 12}" y="${r2 + 2.5}" fill="#cbd5e1" font-size="5.9" font-family="${PID_FONT}">${isEn ? "Ball Valve" : "Küresel Vana"}</text>

    ${renderIsoValve({ cx: c2, cy: r2, type: "globe", actuator: "pneumatic", color: "#f59e0b", r: 5.2 })}
    <text x="${c2 + 12}" y="${r2 + 2.5}" fill="#cbd5e1" font-size="5.9" font-family="${PID_FONT}">${isEn ? "Control (FO/FC)" : "Kontrol (FO/FC)"}</text>

    ${renderIsoCheckValve({ cx: c3, cy: r2, dir: "right", color: "#ef4444", size: 5 })}
    <text x="${c3 + 12}" y="${r2 + 2.5}" fill="#cbd5e1" font-size="5.9" font-family="${PID_FONT}">${isEn ? "Check Valve" : "Çekvalf"}</text>

    <!-- Row 3: Line styles & Spec break -->
    <line x1="${c1 - 9}" y1="${r3}" x2="${c1 + 9}" y2="${r3}" stroke="#38bdf8" stroke-width="2.4" />
    <text x="${c1 + 14}" y="${r3 + 2.5}" fill="#cbd5e1" font-size="5.8" font-family="${PID_FONT}">${isEn ? "Process Gas" : "Proses Gazı"}</text>

    <line x1="${c2 - 9}" y1="${r3}" x2="${c2 + 9}" y2="${r3}" stroke="#e11d48" stroke-width="1.6" stroke-dasharray="4 2" />
    <text x="${c2 + 14}" y="${r3 + 2.5}" fill="#cbd5e1" font-size="5.8" font-family="${PID_FONT}">Flare / Vent</text>

    <line x1="${c3 - 9}" y1="${r3}" x2="${c3 + 9}" y2="${r3}" stroke="#f97316" stroke-width="1.4" stroke-dasharray="3 2" />
    <text x="${c3 + 14}" y="${r3 + 2.5}" fill="#cbd5e1" font-size="5.8" font-family="${PID_FONT}">${isEn ? "Closed Drain" : "Kapalı Dren"}</text>
  `;
}

/**
 * Render complete parametric ANSI/ISA-5.1 + ISO 10628-2 P&ID SVG.
 */
export function renderStationSvg(data, lang = "tr") {
  const isEn = lang === "en";
  const eq = data?.equipment_sizing || {};
  const sm = data?.station_summary || {};
  const nodes = data?.nodes || [];
  const pLines = data?.station_piping?.lines || {};
  const pipeFlows = data?.pipe_flows || {};
  const topo = data?.pid_topology || {};
  const layout = computePidLayout(data);

  const npsLabel = (key, fallback) => String(pLines[key]?.nominal_size_in || fallback).replace(/"/g, "");
  const suctionNps = npsLabel("suction_header", "48");
  const dischargeNps = npsLabel("discharge_header", suctionNps);
  const recycleNps = npsLabel("station_recycle", suctionNps);
  const bypassNps = npsLabel("station_bypass", suctionNps);
  const compSuctionNps = npsLabel("comp_suction_branch", "30");
  const pigReceiverBarrel = eq.pigging?.receiver || `${parseInt(suctionNps, 10) + 4}"x${suctionNps}"`;
  const pigLauncherBarrel = eq.pigging?.launcher || `${parseInt(dischargeNps, 10) + 4}"x${dischargeNps}"`;

  const suctP = Number(sm.suction_pressure_bar ?? 45).toFixed(1);
  const dischP = Number(sm.discharge_pressure_bar ?? 75).toFixed(1);
  const flowKgs = Number(sm.total_mass_flow_kgs ?? 0).toFixed(1);
  const n1Temp = nodes[0]?.temp_c != null ? Number(nodes[0].temp_c).toFixed(1) : "20.0";
  const n4Pres = nodes[3]?.pressure_bar != null ? Number(nodes[3].pressure_bar).toFixed(1) : suctP;
  const n5Temp = nodes[4]?.temp_c != null ? Number(nodes[4].temp_c).toFixed(1) : "45.0";
  const n8Pres = nodes[7]?.pressure_bar != null ? Number(nodes[7].pressure_bar).toFixed(1) : dischP;
  const coolerOutT = Number(eq.air_coolers?.outlet_temp_c ?? 40).toFixed(1);
  const coolerDuty = Number(eq.air_coolers?.total_heat_duty_mw ?? 0).toFixed(1);
  const cycDp = Number(eq.cyclones?.pressure_drop_bar ?? 0.2).toFixed(2);
  const fltDp = Number(eq.cartridge_filters?.clean_dp_bar ?? 0.15).toFixed(2);
  const craneTons = Number(eq.compressor_building?.crane_capacity_tons ?? 15);
  const psvSet = Number(eq.safety_relief_and_blowdown?.psv_set_pressure_bar ?? 82).toFixed(1);
  const bdvMin = Number(eq.esd_sizing?.depressurization_time_min ?? 15);
  const tankVol = Number(eq.condensate_system?.collection_tank_volume_m3 ?? 15);

  const recycleActive = isFlowActive(pipeFlows, "station_recycle", false);
  const coolerBypassActive = isFlowActive(pipeFlows, "cooler_bypass", false);
  const stationBypassActive = isFlowActive(pipeFlows, "station_bypass", false);
  const lineTag = (key, fallback = "") => String(pLines[key]?.tag || fallback);

  // Side vertical drain gutters (never cut through lower vessels!)
  const cycDrainX = layout.cycX + 27;
  const fltDrainX = layout.fltX + 34;

  // Build MFS Cyclones with inlet/outlet isolation ball valves, flanges & gutter drains
  let cyclonesSvg = `<line x1="${cycDrainX}" y1="${rowCenterY(layout, layout.numCyclones, 0) + 34}" x2="${cycDrainX}" y2="${layout.drainHdrY}" stroke="#b45309" stroke-width="1.3" stroke-dasharray="3 2" />`;
  for (let i = 0; i < layout.numCyclones; i++) {
    const y = rowCenterY(layout, layout.numCyclones, i);
    const isSpare = i === layout.numCyclones - 1;
    const stroke = isSpare ? "#64748b" : "#0ea5e9";
    cyclonesSvg += `
      <line x1="${layout.suctHdrX}" y1="${y}" x2="${layout.cycX - 17}" y2="${y}" stroke="${stroke}" stroke-width="2.8" />
      ${renderTeeDot(layout.suctHdrX, y, "#38bdf8", 3)}
      ${renderIsoValve({ cx: layout.suctHdrX + 36, cy: y, type: "ball", actuator: "manual", color: stroke, r: 5.2, showFlanges: true })}
      ${renderFlange(layout.cycX - 20, y, "h", stroke, 5)}
      ${renderIsoCyclone({ cx: layout.cycX, cy: y, tag: `S-${i + 1}`, bootTag: isSpare ? (isEn ? "SP" : "YD") : "ET", isSpare })}
      ${renderFlange(layout.cycX + 20, y, "h", stroke, 5)}
      <line x1="${layout.cycX + 17}" y1="${y}" x2="${layout.interHdrX}" y2="${y}" stroke="${isSpare ? "#64748b" : "#2563eb"}" stroke-width="2.8" />
      ${renderIsoValve({ cx: layout.cycX + 54, cy: y, type: "ball", actuator: "manual", color: isSpare ? "#64748b" : "#3b82f6", r: 5.2, showFlanges: true })}
      ${renderTeeDot(layout.interHdrX, y, "#60a5fa", 3)}
      <!-- Boot drain leg into side gutter (does NOT cross S-(i+1)) -->
      <path d="M ${layout.cycX} ${y + 28} L ${layout.cycX} ${y + 34} L ${cycDrainX} ${y + 34}" fill="none" stroke="#b45309" stroke-width="1.2" stroke-dasharray="3 2" />
      ${renderTeeDot(cycDrainX, y + 34, "#f97316", 2.2)}
    `;
  }

  // Build CFS Cartridge Filters with isolation valves, flanges & gutter drains
  let filtersSvg = `<line x1="${fltDrainX}" y1="${rowCenterY(layout, layout.numFilters, 0) + 25}" x2="${fltDrainX}" y2="${layout.drainHdrY}" stroke="#b45309" stroke-width="1.3" stroke-dasharray="3 2" />`;
  for (let i = 0; i < layout.numFilters; i++) {
    const y = rowCenterY(layout, layout.numFilters, i);
    const isSpare = i === layout.numFilters - 1;
    const stroke = isSpare ? "#64748b" : "#3b82f6";
    filtersSvg += `
      <line x1="${layout.interHdrX}" y1="${y}" x2="${layout.fltX - 24}" y2="${y}" stroke="${stroke}" stroke-width="2.8" />
      ${renderTeeDot(layout.interHdrX, y, "#60a5fa", 3)}
      ${renderIsoValve({ cx: layout.interHdrX + 36, cy: y, type: "ball", actuator: "manual", color: stroke, r: 5.2, showFlanges: true })}
      ${renderFlange(layout.fltX - 25, y, "h", stroke, 5)}
      ${renderIsoFilter({ cx: layout.fltX, cy: y, tag: `F-${i + 1}`, bootTag: isSpare ? "QOC" : "BF", isSpare })}
      ${renderFlange(layout.fltX + 25, y, "h", stroke, 5)}
      <line x1="${layout.fltX + 24}" y1="${y}" x2="${layout.compSuctHdrX}" y2="${y}" stroke="${isSpare ? "#64748b" : "#2563eb"}" stroke-width="2.8" />
      ${renderIsoValve({ cx: layout.fltX + 58, cy: y, type: "ball", actuator: "manual", color: isSpare ? "#64748b" : "#60a5fa", r: 5.2, showFlanges: true })}
      ${renderTeeDot(layout.compSuctHdrX, y, "#93c5fd", 3)}
      <!-- Boot drain leg into side gutter -->
      <path d="M ${layout.fltX} ${y + 17} L ${layout.fltX} ${y + 25} L ${fltDrainX} ${y + 25}" fill="none" stroke="#b45309" stroke-width="1.2" stroke-dasharray="3 2" />
      ${renderTeeDot(fltDrainX, y + 25, "#f97316", 2.2)}
    `;
  }

  // Build compressor trains + parallel Anti-Surge Header (AS HDR)
  let trainsSvg = "";
  const asHdrTopY = layout.headerTopY + 28;
  // The class changes where a line at discharge pressure ties in to the suction header
  const suctionClass = pLines.comp_suction_header?.flange_class || "N/A";
  const specBreak = (x, y, line) => {
    const lineClass = line?.flange_class || "N/A";
    return lineClass === suctionClass ? "" : renderSpecBreak({ x, y, leftClass: suctionClass, rightClass: lineClass });
  };
  const lastAsvY = rowCenterY(layout, layout.numComps, layout.numComps - 1) + 32;
  let asvGroupSvg = `
    <line x1="${layout.asHdrX}" y1="${asHdrTopY}" x2="${layout.asHdrX}" y2="${lastAsvY + 10}" stroke="#f59e0b" stroke-width="3.6" />
    ${renderBlindFlange(layout.asHdrX, lastAsvY + 10, "v", "#fbbf24", 6.5)}
    <line x1="${layout.asHdrX}" y1="${asHdrTopY}" x2="${layout.compSuctHdrX}" y2="${asHdrTopY}" stroke="#f59e0b" stroke-width="3.4" />
    ${renderFlowArrow(layout.compSuctHdrX + 24, asHdrTopY, "left", "#fbbf24", 4.2)}
    ${renderTeeDot(layout.compSuctHdrX, asHdrTopY, "#f59e0b", 3.4)}
    ${specBreak(layout.compSuctHdrX + 38, asHdrTopY, pLines.anti_surge_loop)}
    ${renderLineTagBadge(layout.asHdrX + 8, layout.headerTopY - 12, "AS HDR", "#fbbf24", 5.4)}
  `;
  const powerPerUnit = Number(eq.turbo_compressors?.power_per_unit_kw ?? 0).toFixed(0);
  const compX = layout.shelterX + 74;
  const gtX = compX + 60;
  const dischTapX = layout.shelterX + 236;
  const asvX = layout.shelterX + 186;

  for (let i = 0; i < layout.numComps; i++) {
    const y = rowCenterY(layout, layout.numComps, i);
    const isSpare = i === layout.numComps - 1;
    const suctCol = isSpare ? "#64748b" : "#38bdf8";
    const dischCol = isSpare ? "#64748b" : "#ef4444";
    const dischY = y - 36;
    const asvY = y + 32;

    trainsSvg += `
      <!-- Suction branch + pipe jump over parallel AS HDR + MOV + Reducer -->
      <line x1="${layout.compSuctHdrX}" y1="${y}" x2="${compX}" y2="${y}" stroke="${suctCol}" stroke-width="3.2" />
      ${renderTeeDot(layout.compSuctHdrX, y, "#93c5fd", 3.2)}
      ${renderPipeJump(layout.asHdrX, y, "h", suctCol, 5.5, 3.2)}
      ${isSpare ? "" : `<line x1="${layout.shelterX}" y1="${y}" x2="${compX}" y2="${y}" stroke="#bae6fd" stroke-width="1" class="station-flow-line" />`}
      ${renderIsoValve({ cx: layout.shelterX + 24, cy: y, type: "ball", actuator: "mov", color: suctCol, r: 5.8, showFlanges: true })}
      ${renderIsoReducer({ cx: compX - 14, cy: y, color: suctCol })}

      <!-- ISO 10628 Centrifugal Compressor + Shaft Coupling + Diverging Gas Turbine -->
      ${renderIsoCompressor({ x: compX, y, width: 46, height: 32, tag: `CMP-${i + 1}`, isSpare })}
      <line x1="${compX + 46}" y1="${y}" x2="${gtX}" y2="${y}" stroke="#cbd5e1" stroke-width="3.4" />
      <rect x="${compX + 51}" y="${y - 4.5}" width="4.5" height="9" fill="#64748b" stroke="#cbd5e1" stroke-width="0.6" />
      ${renderIsoGasTurbine({ x: gtX, y, width: 64, height: 34, tag: `GT-${i + 1}`, powerText: `${powerPerUnit} kW`, statusText: isSpare ? (isEn ? "STANDBY" : "YEDEK") : (isEn ? "DUTY" : "AKTİF"), isSpare })}

      <!-- Discharge branch: UP -> Anti-Surge Tee -> Check -> MOV -> Header -->
      <path d="M ${compX + 38} ${y - 10} L ${compX + 38} ${dischY} L ${layout.dischHdrX} ${dischY}" fill="none" stroke="${dischCol}" stroke-width="3.2" stroke-linejoin="round" />
      ${isSpare ? "" : `<path d="M ${compX + 38} ${y - 10} L ${compX + 38} ${dischY} L ${layout.dischHdrX} ${dischY}" fill="none" stroke="#fecaca" stroke-width="1" class="station-flow-fast" />`}
      ${renderTeeDot(dischTapX, dischY, "#f59e0b", 2.8)}
      ${renderIsoCheckValve({ cx: dischTapX + 40, cy: dischY, dir: "right", color: dischCol, size: 5.8 })}
      ${renderIsoValve({ cx: dischTapX + 132, cy: dischY, type: "ball", actuator: "mov", color: dischCol, r: 5.8, showFlanges: true })}
      ${renderTeeDot(layout.dischHdrX, dischY, "#f87171", 3.2)}
    `;

    asvGroupSvg += `
      <path d="M ${dischTapX} ${dischY} L ${dischTapX} ${asvY} L ${layout.asHdrX} ${asvY}" fill="none" stroke="#f59e0b" stroke-width="2" stroke-linejoin="round" />
      ${renderIsoValve({ cx: asvX, cy: asvY, type: "globe", actuator: "pneumatic", fail: "FO", color: "#f59e0b", tag: `ASV-${i + 1}`, labelPos: "bottom", r: 5.8 })}
      ${renderIsoCheckValve({ cx: layout.shelterX + 108, cy: asvY, dir: "left", color: "#f59e0b", size: 5 })}
      ${renderFlowArrow(layout.shelterX + 48, asvY, "left", "#fbbf24", 3.8)}
      ${renderTeeDot(layout.asHdrX, asvY, "#f59e0b", 3.2)}
    `;
  }

  // Build Fin-Fan Air Coolers (E-101) with vertical inlet/outlet manifolds & bay isolation
  const coolerHeaderTopY = layout.midY - 62;
  const coolerHeaderBotY = layout.midY + 62;
  let coolersSvg = `
    <line x1="${layout.coolerInHdrX}" y1="${coolerHeaderTopY}" x2="${layout.coolerInHdrX}" y2="${coolerHeaderBotY}" stroke="#ef4444" stroke-width="4" />
    ${renderBlindFlange(layout.coolerInHdrX, coolerHeaderTopY, "v", "#f87171", 6)}
    ${renderBlindFlange(layout.coolerInHdrX, coolerHeaderBotY, "v", "#f87171", 6)}
    <line x1="${layout.coolerOutHdrX}" y1="${coolerHeaderTopY}" x2="${layout.coolerOutHdrX}" y2="${coolerHeaderBotY}" stroke="#10b981" stroke-width="4" />
    ${renderBlindFlange(layout.coolerOutHdrX, coolerHeaderTopY, "v", "#34d399", 6)}
    ${renderBlindFlange(layout.coolerOutHdrX, coolerHeaderBotY, "v", "#34d399", 6)}
    <line x1="${layout.coolerInHdrX}" y1="${layout.midY - 46}" x2="${layout.coolerOutHdrX}" y2="${layout.midY - 46}" stroke="#ef4444" stroke-width="1.6" />
    <line x1="${layout.coolerInHdrX}" y1="${layout.midY + 46}" x2="${layout.coolerOutHdrX}" y2="${layout.midY + 46}" stroke="#10b981" stroke-width="1.6" />
  `;
  for (let i = 0; i < layout.numCoolers; i++) {
    const x = layout.coolerX0 + 7 + i * layout.bayStep;
    const fcX = x + layout.bayW / 2;
    coolersSvg += `
      <rect x="${x}" y="${layout.midY - 42}" width="${layout.bayW}" height="84" rx="3" fill="#0f172a" stroke="#10b981" stroke-width="1.35" />
      <line x1="${x + 5}" y1="${layout.midY - 32}" x2="${x + layout.bayW - 5}" y2="${layout.midY - 32}" stroke="#6ee7b7" stroke-width="1.6" />
      <line x1="${x + 5}" y1="${layout.midY - 25}" x2="${x + layout.bayW - 5}" y2="${layout.midY - 25}" stroke="#6ee7b7" stroke-width="1.6" />
      <line x1="${x + 5}" y1="${layout.midY - 18}" x2="${x + layout.bayW - 5}" y2="${layout.midY - 18}" stroke="#6ee7b7" stroke-width="1.6" />
      <circle cx="${fcX}" cy="${layout.midY + 12}" r="13.5" fill="#1e293b" stroke="#10b981" stroke-width="1" />
      <g class="station-fan-blade" style="transform-origin: ${fcX}px ${layout.midY + 12}px;">
        <ellipse cx="${fcX}" cy="${layout.midY + 12}" rx="11.5" ry="2.8" fill="#34d399" opacity="0.82" />
        <ellipse cx="${fcX}" cy="${layout.midY + 12}" rx="2.8" ry="11.5" fill="#34d399" opacity="0.82" />
      </g>
      <circle cx="${fcX}" cy="${layout.midY + 12}" r="2.6" fill="#f8fafc" />
      <text x="${fcX}" y="${layout.midY + 56}" fill="#94a3b8" font-size="6" font-family="${PID_FONT}" text-anchor="middle">B-${i + 1}</text>
    `;
  }

  // Build bottom Line Designation Schedule listing ALL backend line tags (100% coverage)
  const topoLines = topo.lines && topo.lines.length
    ? topo.lines
    : Object.entries(pLines).map(([k, l]) => ({
        line_key: k,
        tag: l?.tag || k.toUpperCase(),
        nominal_size_in: l?.nominal_size_in || "-",
        pressure_class: l?.flange_class || "N/A",
        status: "active",
      }));

  const tbW = 372;
  const schedX = 32;
  const schedW = layout.totalW - tbW - 76;
  const cols = 7;
  const colW = Math.floor(schedW / cols);
  let lineStripSvg = `
    <rect x="${schedX}" y="${layout.lineStripY}" width="${schedW}" height="122" rx="2" fill="#070e1b" stroke="#475569" stroke-width="1" />
    <text x="${schedX + 12}" y="${layout.lineStripY + 15}" fill="#38bdf8" font-size="7.3" font-weight="700" font-family="${PID_FONT}">${isEn ? "LINE DESIGNATION SCHEDULE (ASME B36.10M / API 5L)" : "HAT LİSTESİ &amp; ETİKET ŞEMASI (ASME B36.10M / API 5L)"}</text>
    <line x1="${schedX}" y1="${layout.lineStripY + 21}" x2="${schedX + schedW}" y2="${layout.lineStripY + 21}" stroke="#334155" stroke-width="0.7" />
  `;
  topoLines.slice(0, 28).forEach((ln, idx) => {
    const col = Math.floor(idx / 4);
    const row = idx % 4;
    if (col >= cols) return;
    const lx = schedX + 12 + col * colW;
    const ly = layout.lineStripY + 39 + row * 22;
    const desig = ln.designation || `${String(ln.nominal_size_in).replace(/"/g, "")}"-${ln.tag}-${ln.pressure_class || "N/A"}`;
    lineStripSvg += `<text x="${lx}" y="${ly}" fill="#cbd5e1" font-size="6.1" font-family="${PID_FONT}">${escapeXml(desig)}</text>`;
  });

  // ISO 7200 Engineering Title Block (bottom-right)
  const tbX = layout.totalW - tbW - 28;
  const tbY = layout.lineStripY;
  const tbH = 122;
  const titleBlockSvg = `
    <rect x="${tbX}" y="${tbY}" width="${tbW}" height="${tbH}" rx="1" fill="#070e1b" stroke="#64748b" stroke-width="1.4" />
    <line x1="${tbX}" y1="${tbY + 28}" x2="${tbX + tbW}" y2="${tbY + 28}" stroke="#475569" stroke-width="0.9" />
    <line x1="${tbX}" y1="${tbY + 60}" x2="${tbX + tbW}" y2="${tbY + 60}" stroke="#475569" stroke-width="0.9" />
    <line x1="${tbX}" y1="${tbY + 90}" x2="${tbX + tbW}" y2="${tbY + 90}" stroke="#475569" stroke-width="0.9" />
    <line x1="${tbX + 186}" y1="${tbY + 60}" x2="${tbX + 186}" y2="${tbY + tbH}" stroke="#475569" stroke-width="0.9" />
    <text x="${tbX + 10}" y="${tbY + 18}" fill="#38bdf8" font-size="8.4" font-weight="700" font-family="${PID_FONT}">KASP — COMPRESSOR STATION P&amp;ID</text>
    <text x="${tbX + 10}" y="${tbY + 47}" fill="#f8fafc" font-size="7" font-family="${PID_FONT}">${layout.numComps - 1}+1 ${isEn ? "Trains" : "Ünite"} · ${layout.numCoolers} ${isEn ? "Cooler Bays" : "Soğutucu Bay"} · ${suctP}→${dischP} bar(a)</text>
    <text x="${tbX + 10}" y="${tbY + 78}" fill="#cbd5e1" font-size="6.2" font-family="${PID_FONT}">STD: ISA-5.1 / ISO 10628-2</text>
    <text x="${tbX + 196}" y="${tbY + 78}" fill="#cbd5e1" font-size="6.2" font-family="${PID_FONT}">${isEn ? "DOC: KASP-PID-001" : "DOK: KASP-PID-001"}</text>
    <text x="${tbX + 10}" y="${tbY + 108}" fill="#94a3b8" font-size="6" font-family="${PID_FONT}">${isEn ? "FLOW:" : "DEBİ:"} ${flowKgs} kg/s · ${coolerDuty} MWth · NTS</text>
    <text x="${tbX + 196}" y="${tbY + 108}" fill="#34d399" font-size="6.1" font-weight="700" font-family="${PID_FONT}">REV: 3.0 (CAD P&amp;ID)</text>
  `;

  const coolerCenterX = layout.coolerX0 + layout.coolerW / 2;
  const recycleSrcX = layout.coolerOutHdrX + 54;
  const recycleValveX = Math.round((layout.compSuctHdrX + recycleSrcX) / 2);
  const bpLeftX = recycleValveX - 138;
  const bpRightX = recycleValveX + 138;
  const bdvRiserX = layout.psvX - 54;
  const legendX = layout.coolerX0;
  const legendW = Math.max(410, layout.totalW - legendX - 34);
  const drumX = layout.cycX - 24;
  const drumW = 216;
  const utilX = layout.shelterX + 108;
  const utilW = 250;

  return `
    <svg data-base-w="${layout.totalW}" data-base-h="${layout.totalH}" viewBox="0 0 ${layout.totalW} ${layout.totalH}" style="width: 100%; height: auto; display: block;" xmlns="http://www.w3.org/2000/svg">
      <defs>
        <style>
          .station-equip-group { cursor: pointer; transition: filter 0.2s ease; }
          .station-equip-group:hover rect, .station-equip-group:hover polygon { filter: drop-shadow(0 0 6px rgba(56, 189, 248, 0.75)); }
          .station-equip-group.active-selected rect, .station-equip-group.active-selected polygon { stroke: #fbbf24 !important; stroke-width: 2.8px !important; filter: drop-shadow(0 0 10px rgba(251, 191, 36, 0.9)) !important; }
          .isa-instrument-group { transition: opacity 150ms ease; }
        </style>
        <marker id="pid-arrow-blue" viewBox="0 0 10 10" refX="7" refY="5" markerWidth="5" markerHeight="5" orient="auto"><path d="M 0 0 L 10 5 L 0 10 z" fill="#0ea5e9" /></marker>
        <marker id="pid-arrow-red" viewBox="0 0 10 10" refX="7" refY="5" markerWidth="5" markerHeight="5" orient="auto"><path d="M 0 0 L 10 5 L 0 10 z" fill="#ef4444" /></marker>
        <marker id="pid-arrow-green" viewBox="0 0 10 10" refX="7" refY="5" markerWidth="5" markerHeight="5" orient="auto"><path d="M 0 0 L 10 5 L 0 10 z" fill="#10b981" /></marker>
        <pattern id="station-grid" width="32" height="32" patternUnits="userSpaceOnUse">
          <path d="M 32 0 L 0 0 0 32" fill="none" stroke="#94a3b8" stroke-opacity="0.055" stroke-width="0.8" />
        </pattern>
      </defs>

      ${renderIsoSheetFrame(layout.totalW, layout.totalH)}

      <!-- ═══ PROCESS LAYER ═══ -->
      <g class="pid-layer-process">
        <!-- Mainline Inlet + PIG-R horizontal trap + kicker -->
        <g class="station-equip-group" data-equip-key="pig_receiver">
          <line x1="24" y1="${layout.mainLineY}" x2="${layout.pigRX - 34}" y2="${layout.mainLineY}" stroke="#0ea5e9" stroke-width="4.8" marker-end="url(#pid-arrow-blue)" />
          <line x1="24" y1="${layout.mainLineY}" x2="${layout.pigRX - 34}" y2="${layout.mainLineY}" stroke="#bae6fd" stroke-width="1.3" class="station-flow-fast" />
          ${renderIsoPigTrap({ cx: layout.pigRX, cy: layout.mainLineY, barrelText: pigReceiverBarrel, tag: "PIG-R", dir: "right", color: "#0ea5e9" })}
          <text x="${layout.pigRX}" y="${layout.mainLineY + 30}" fill="#94a3b8" font-size="6.1" font-family="${PID_FONT}" text-anchor="middle">${suctionNps}" ${isEn ? "MAINLINE IN" : "ANA HAT GİRİŞ"}</text>
        </g>

        <!-- PIG-R -> Suction Header + SV-IN + Kicker/Loading -->
        <path d="M ${layout.pigRX + 10} ${layout.mainLineY - 16} L ${layout.pigRX + 10} ${layout.headerTopY + 26} L ${layout.suctHdrX} ${layout.headerTopY + 26}" fill="none" stroke="#0ea5e9" stroke-width="4.2" stroke-linejoin="round" />
        ${renderFlowArrow(layout.pigRX + 10, layout.headerTopY + 120, "up", "#38bdf8", 4.4)}
        <g class="station-equip-group" data-equip-key="station_suction_valve">
          ${renderIsoValve({ cx: Math.round((layout.pigRX + 10 + layout.suctHdrX) / 2), cy: layout.headerTopY + 26, type: "ball", actuator: "hydraulic", fail: "FC", color: "#38bdf8", tag: "SV-IN", labelPos: "bottom", r: 7.2, showFlanges: true })}
        </g>
        <g class="station-equip-group" data-equip-key="station_loading_line">
          <path d="M ${layout.pigRX + 38} ${layout.headerTopY + 26} L ${layout.pigRX + 38} ${layout.headerTopY - 8} L ${layout.suctHdrX - 30} ${layout.headerTopY - 8} L ${layout.suctHdrX - 30} ${layout.headerTopY + 26}" fill="none" stroke="#14b8a6" stroke-width="1.8" stroke-linejoin="round" />
          ${renderTeeDot(layout.pigRX + 38, layout.headerTopY + 26, "#2dd4bf", 2.6)}
          ${renderTeeDot(layout.suctHdrX - 30, layout.headerTopY + 26, "#2dd4bf", 2.6)}
          ${renderIsoValve({ cx: Math.round((layout.pigRX + 10 + layout.suctHdrX) / 2), cy: layout.headerTopY - 8, type: "globe", actuator: "manual", color: "#2dd4bf", r: 4.5 })}
          <text x="${Math.round((layout.pigRX + 10 + layout.suctHdrX) / 2)}" y="${layout.headerTopY - 22}" fill="#2dd4bf" font-size="5.6" font-weight="700" font-family="${PID_FONT}" text-anchor="middle">LOADING LV-101/102</text>
        </g>

        <!-- Single-Line Manifold Headers (SUCT / INTER / COMP SUCT / DISCH) with blind flanges -->
        <line x1="${layout.suctHdrX}" y1="${layout.headerTopY}" x2="${layout.suctHdrX}" y2="${layout.headerBotY}" stroke="#0ea5e9" stroke-width="4.8" />
        ${renderBlindFlange(layout.suctHdrX, layout.headerTopY, "v", "#38bdf8", 7)}
        ${renderBlindFlange(layout.suctHdrX, layout.headerBotY, "v", "#38bdf8", 7)}
        ${renderLineTagBadge(layout.suctHdrX, layout.headerTopY - 12, `${suctionNps}" SUCT`, "#38bdf8", 5.6)}
        <g class="station-equip-group" data-equip-key="cyclones">${cyclonesSvg}</g>
        <text x="${layout.cycX}" y="${layout.headerTopY - 12}" fill="#0ea5e9" font-size="6.4" font-weight="700" font-family="${PID_FONT}" text-anchor="middle">MFS (${layout.numCyclones})</text>

        <line x1="${layout.interHdrX}" y1="${layout.headerTopY + 12}" x2="${layout.interHdrX}" y2="${layout.headerBotY - 10}" stroke="#2563eb" stroke-width="4.4" />
        ${renderBlindFlange(layout.interHdrX, layout.headerTopY + 12, "v", "#60a5fa", 6.5)}
        ${renderBlindFlange(layout.interHdrX, layout.headerBotY - 10, "v", "#60a5fa", 6.5)}
        <g class="station-equip-group" data-equip-key="cartridge_filters">${filtersSvg}</g>
        <text x="${layout.fltX}" y="${layout.headerTopY - 12}" fill="#60a5fa" font-size="6.4" font-weight="700" font-family="${PID_FONT}" text-anchor="middle">CFS (${layout.numFilters})</text>

        <line x1="${layout.compSuctHdrX}" y1="${layout.headerTopY + 12}" x2="${layout.compSuctHdrX}" y2="${layout.headerBotY - 10}" stroke="#1d4ed8" stroke-width="4.4" />
        ${renderBlindFlange(layout.compSuctHdrX, layout.headerBotY - 10, "v", "#93c5fd", 6.5)}
        ${renderLineTagBadge(layout.compSuctHdrX - 18, layout.headerTopY - 12, `${compSuctionNps}" COMP`, "#93c5fd", 5.4)}

        <!-- Compressor Building & Dynamic Trains (preserve pointer-events contract!) -->
        <rect x="${layout.shelterX}" y="${layout.headerTopY - 6}" width="${layout.shelterW}" height="${layout.bodyH + 12}" rx="6" fill="#1e293b" fill-opacity="0.32" pointer-events="none" />
        <g class="station-equip-group" data-equip-key="compressor_building">
          <rect x="${layout.shelterX}" y="${layout.headerTopY - 6}" width="${layout.shelterW}" height="${layout.bodyH + 12}" rx="6" fill="none" stroke="#eab308" stroke-width="1.6" stroke-dasharray="6 3" pointer-events="stroke" />
          <text x="${layout.shelterX + layout.shelterW / 2}" y="${layout.headerTopY - 14}" fill="#fbbf24" font-size="7.4" font-weight="700" font-family="${PID_FONT}" text-anchor="middle">${isEn ? "COMPRESSOR BUILDING" : "ÜNİTE BİNASI"} · ${craneTons}t ${isEn ? "Crane" : "Vinç"} · ${Number(eq.compressor_building?.area_m2 ?? 0).toFixed(0)} m²</text>
        </g>
        <g class="station-equip-group" data-equip-key="turbo_compressors">${trainsSvg}</g>
        <g class="station-equip-group" data-equip-key="anti_surge">${asvGroupSvg}</g>

        <!-- Discharge Manifold Header -->
        <line x1="${layout.dischHdrX}" y1="${layout.headerTopY + 12}" x2="${layout.dischHdrX}" y2="${layout.headerBotY - 10}" stroke="#dc2626" stroke-width="4.8" />
        ${renderBlindFlange(layout.dischHdrX, layout.headerTopY + 12, "v", "#f87171", 7)}
        ${renderBlindFlange(layout.dischHdrX, layout.headerBotY - 10, "v", "#f87171", 7)}
        ${renderLineTagBadge(layout.dischHdrX, layout.headerTopY - 12, `${dischargeNps}" DISCH`, "#f87171", 5.6)}

        <!-- Shared Station Recycle / By-Pass Header (Filter Downstream <-> Gas Cooler Outlet / Pre-USM) -->
        <g class="station-equip-group" data-equip-key="station_recycle">
          <path d="M ${recycleSrcX} ${layout.midY} L ${recycleSrcX} ${layout.recycleY} L ${layout.compSuctHdrX} ${layout.recycleY} L ${layout.compSuctHdrX} ${layout.headerTopY + 12}" fill="none" stroke="#f97316" stroke-width="3.2" stroke-linejoin="round" />
          ${recycleActive ? `<path d="M ${recycleSrcX} ${layout.midY} L ${recycleSrcX} ${layout.recycleY} L ${layout.compSuctHdrX} ${layout.recycleY} L ${layout.compSuctHdrX} ${layout.headerTopY + 12}" fill="none" stroke="#fed7aa" stroke-width="1.2" class="station-flow-line" stroke-linejoin="round" />` : ""}
          ${renderTeeDot(recycleSrcX, layout.midY, "#f97316", 3.4)}
          ${renderTeeDot(layout.compSuctHdrX, layout.headerTopY + 12, "#f97316", 3.2)}
          ${specBreak(layout.compSuctHdrX + 28, layout.recycleY, pLines.station_recycle)}
          ${renderIsoValve({ cx: recycleValveX, cy: layout.recycleY, type: "globe", actuator: "pneumatic", fail: "FC", color: "#f97316", tag: "PCV-101", labelPos: "bottom", r: 7, showFlanges: true })}
          ${renderFlowArrow(recycleSrcX, layout.midY - 90, "up", "#fb923c", 4.2)}
          ${renderFlowArrow(Math.round((layout.compSuctHdrX + bpLeftX) / 2) + 86, layout.recycleY, "left", "#fb923c", 4.2)}
          ${renderFlowArrow(Math.round((bpRightX + recycleSrcX) / 2), layout.recycleY, "left", "#fb923c", 4.2)}
          <text x="${Math.round((layout.compSuctHdrX + bpLeftX) / 2) - 8}" y="${layout.recycleY - 12}" fill="#fdba74" font-size="6" font-weight="700" font-family="${PID_FONT}" text-anchor="middle">${recycleNps}" RECYCLE / BY-PASS HDR (${recycleActive ? "OPEN" : "CLOSED"})</text>
        </g>

        <!-- Station Bypass Local Loop around PCV-101 (BV-BP-1 -> Non-Slam Check NRV-BP-101 -> BV-BP-2) -->
        <g class="station-equip-group" data-equip-key="station_bypass_valve">
          <path d="M ${bpLeftX} ${layout.recycleY} L ${bpLeftX} ${layout.bypassTopY} L ${bpRightX} ${layout.bypassTopY} L ${bpRightX} ${layout.recycleY}" fill="none" stroke="#c084fc" stroke-width="3.4" stroke-linejoin="round" />
          ${stationBypassActive ? `<path d="M ${bpLeftX} ${layout.recycleY} L ${bpLeftX} ${layout.bypassTopY} L ${bpRightX} ${layout.bypassTopY} L ${bpRightX} ${layout.recycleY}" fill="none" stroke="#f3e8ff" stroke-width="1.3" class="station-flow-fast" stroke-linejoin="round" />` : ""}
          ${renderTeeDot(bpLeftX, layout.recycleY, "#c084fc", 3.4)}
          ${renderTeeDot(bpRightX, layout.recycleY, "#c084fc", 3.4)}
          ${renderIsoValve({ cx: recycleValveX - 72, cy: layout.bypassTopY, type: "ball", actuator: "manual", color: "#c084fc", tag: "BV-BP-1", labelPos: "bottom", r: 5.5, showFlanges: true })}
          ${renderIsoCheckValve({ cx: recycleValveX, cy: layout.bypassTopY, dir: "right", color: "#d8b4fe", size: 7.2 })}
          ${renderIsoValve({ cx: recycleValveX + 72, cy: layout.bypassTopY, type: "ball", actuator: "manual", color: "#c084fc", tag: "BV-BP-2", labelPos: "bottom", r: 5.5, showFlanges: true })}
          ${renderFlowArrow(bpLeftX + 26, layout.bypassTopY, "right", "#e9d5ff", 4.4)}
          ${renderFlowArrow(bpRightX - 26, layout.bypassTopY, "right", "#e9d5ff", 4.4)}
          <text x="${recycleValveX}" y="${layout.bypassTopY - 12}" fill="#e9d5ff" font-size="6.2" font-weight="700" font-family="${PID_FONT}" text-anchor="middle">${bypassNps}" NRV-BP-101 (${isEn ? "STATION BY-PASS · PCV-101 PARALLEL" : "İSTASYON BAYPAS · PCV-101 PARALEL"})</text>
        </g>

        <!-- Discharge -> Air Cooler Inlet Manifold -> Bays -> Outlet Manifold -->
        <line x1="${layout.dischHdrX}" y1="${layout.midY}" x2="${layout.coolerInHdrX}" y2="${layout.midY}" stroke="#ef4444" stroke-width="4.6" marker-end="url(#pid-arrow-red)" />
        <line x1="${layout.dischHdrX}" y1="${layout.midY}" x2="${layout.coolerInHdrX}" y2="${layout.midY}" stroke="#fecaca" stroke-width="1.2" class="station-flow-fast" />
        ${renderTeeDot(layout.dischHdrX, layout.midY, "#f87171", 3.4)}

        <g class="station-equip-group" data-equip-key="air_coolers">
          ${coolersSvg}
          <text x="${coolerCenterX}" y="${coolerHeaderTopY - 10}" fill="#10b981" font-size="7.1" font-weight="700" font-family="${PID_FONT}" text-anchor="middle">${isEn ? "GAS AIR COOLERS (E-101)" : "HAVA SOĞUTUCULARI (E-101)"} · ${layout.numCoolers} Bay · ${coolerDuty} MWth</text>
        </g>

        <!-- Cooler Bypass TCV-101 -->
        <g class="station-equip-group" data-equip-key="cooler_bypass">
          <path d="M ${layout.dischHdrX + 30} ${layout.midY} L ${layout.dischHdrX + 30} ${layout.midY + 98} L ${layout.coolerOutHdrX + 12} ${layout.midY + 98} L ${layout.coolerOutHdrX + 12} ${layout.midY}" fill="none" stroke="#f59e0b" stroke-width="2.4" stroke-linejoin="round" />
          ${renderTeeDot(layout.dischHdrX + 30, layout.midY, "#f59e0b", 2.8)}
          ${renderTeeDot(layout.coolerOutHdrX + 12, layout.midY, "#f59e0b", 2.8)}
          ${coolerBypassActive ? `<path d="M ${layout.dischHdrX + 30} ${layout.midY} L ${layout.dischHdrX + 30} ${layout.midY + 98} L ${layout.coolerOutHdrX + 12} ${layout.midY + 98} L ${layout.coolerOutHdrX + 12} ${layout.midY}" fill="none" stroke="#fef08a" stroke-width="1" class="station-flow-line" />` : ""}
          ${renderIsoValve({ cx: coolerCenterX, cy: layout.midY + 98, type: "globe", actuator: "pneumatic", fail: "FO", color: "#f59e0b", tag: "TCV-101", labelPos: "bottom", r: 7 })}
        </g>

        <!-- Post-cooler Outlet -> USM -> SV-OUT -> PIG-L -> Mainline Out -->
        <line x1="${layout.coolerOutHdrX}" y1="${layout.midY}" x2="${layout.usmX - 24}" y2="${layout.midY}" stroke="#10b981" stroke-width="4.6" />
        <line x1="${layout.coolerOutHdrX}" y1="${layout.midY}" x2="${layout.usmX - 24}" y2="${layout.midY}" stroke="#a7f3d0" stroke-width="1.2" class="station-flow-fast" />
        ${renderFlowArrow(layout.coolerOutHdrX + 52, layout.midY, "right", "#34d399", 4.2)}

        <g class="station-equip-group" data-equip-key="ultrasonic_meter">
          ${renderIsoUsmMeter({ cx: layout.usmX, cy: layout.midY, tag: "USM", color: "#38bdf8" })}
          <text x="${layout.usmX}" y="${layout.midY + 24}" fill="#7dd3fc" font-size="5.6" font-family="${PID_FONT}" text-anchor="middle">FE-401</text>
        </g>
        <line x1="${layout.usmX + 24}" y1="${layout.midY}" x2="${layout.svOutX - 8}" y2="${layout.midY}" stroke="#10b981" stroke-width="4.6" />

        <g class="station-equip-group" data-equip-key="station_discharge_valve">
          ${renderIsoValve({ cx: layout.svOutX, cy: layout.midY, type: "ball", actuator: "hydraulic", fail: "FC", color: "#ef4444", tag: "SV-OUT", labelPos: "bottom", r: 7.4, showFlanges: true })}
        </g>
        <line x1="${layout.svOutX + 8}" y1="${layout.midY}" x2="${layout.pigLX - 33}" y2="${layout.midY}" stroke="#10b981" stroke-width="4.6" />

        <g class="station-equip-group" data-equip-key="pig_launcher">
          ${renderIsoPigTrap({ cx: layout.pigLX, cy: layout.midY, barrelText: pigLauncherBarrel, tag: "PIG-L", dir: "left", color: "#10b981" })}
          <line x1="${layout.pigLX + 32}" y1="${layout.midY}" x2="${layout.totalW - 26}" y2="${layout.midY}" stroke="#10b981" stroke-width="4.8" marker-end="url(#pid-arrow-green)" />
          <line x1="${layout.pigLX + 32}" y1="${layout.midY}" x2="${layout.totalW - 26}" y2="${layout.midY}" stroke="#ecfdf5" stroke-width="1.3" class="station-flow-fast" />
          <text x="${layout.totalW - 28}" y="${layout.midY - 14}" fill="#34d399" font-size="6.4" font-weight="700" font-family="${PID_FONT}" text-anchor="end">${dischargeNps}" ${isEn ? "OUT" : "ÇIKIŞ"} · ${coolerOutT}°C</text>
        </g>

        <!-- Mainline Block Valve Bypass MLBV-101 (dedicated bottom corridor!) -->
        <g class="station-equip-group" data-equip-key="mainline_block_valve">
          <path d="M 38 ${layout.mainLineY} L 38 ${layout.mlbvY} L ${layout.totalW - 50} ${layout.mlbvY} L ${layout.totalW - 50} ${layout.mainLineY}" fill="none" stroke="#64748b" stroke-width="2.1" stroke-dasharray="6 4" stroke-linejoin="round" />
          ${renderTeeDot(38, layout.mainLineY, "#94a3b8", 2.8)}
          ${renderTeeDot(layout.totalW - 50, layout.mainLineY, "#94a3b8", 2.8)}
          ${renderIsoValve({ cx: Math.round(layout.totalW / 2), cy: layout.mlbvY, type: "ball", actuator: "hydraulic", fail: "FO", color: "#fbbf24", tag: "MLBV-101", labelPos: "top", r: 6.5, showFlanges: true })}
        </g>
      </g>

      <!-- ═══ SAFETY / RELIEF / FLARE / ESD LAYER ═══ -->
      <g class="pid-layer-safety">
        <!-- Flare / Vent Collection Header + FL-101 Stack -->
        <line x1="${layout.suctHdrX - 18}" y1="${layout.flareHdrY}" x2="${layout.flareStackX}" y2="${layout.flareHdrY}" stroke="#e11d48" stroke-width="2.2" stroke-dasharray="7 3" />
        ${renderLineTagBadge(layout.shelterX + 80, layout.flareHdrY, `FLARE / VENT HDR`, "#fb7185", 5.5)}
        ${renderIsoFlareStack({ cx: layout.flareStackX, topY: 36, botY: layout.flareHdrY + 6, tag: "FL-101" })}

        <g class="station-equip-group" data-equip-key="safety_relief">
          <line x1="${layout.psvX}" y1="${layout.midY}" x2="${layout.psvX}" y2="${layout.midY - 76}" stroke="#ef4444" stroke-width="2.4" />
          ${renderTeeDot(layout.psvX, layout.midY, "#ef4444", 2.8)}
          ${renderIsoPsv({ cx: layout.psvX, cy: layout.midY - 82, color: "#dc2626", tag: "PSV-101A/B", setText: `${psvSet} barg`, showLoValve: true })}
          <!-- PSV discharge routed cleanly up to Flare Header -->
          <path d="M ${layout.psvX + 7} ${layout.midY - 82} L ${layout.psvX + 28} ${layout.midY - 82} L ${layout.psvX + 28} ${layout.flareHdrY}" fill="none" stroke="#e11d48" stroke-width="1.8" stroke-dasharray="5 2.5" stroke-linejoin="round" />
          ${renderTeeDot(layout.psvX + 28, layout.flareHdrY, "#fb7185", 2.4)}
        </g>

        <g class="station-equip-group" data-equip-key="esd_valves">
          <line x1="${layout.psvX}" y1="${layout.midY}" x2="${layout.psvX}" y2="${layout.midY + 90}" stroke="#e11d48" stroke-width="2.4" />
          ${renderIsoValve({ cx: layout.psvX, cy: layout.midY + 90, type: "ball", actuator: "hydraulic", fail: "FO", color: "#e11d48", tag: "BDV-HP", labelPos: "bottom", r: 6.8 })}
          <!-- BDV-HP discharge routed cleanly around left side up to Flare Header -->
          <path d="M ${layout.psvX - 7} ${layout.midY + 90} L ${bdvRiserX} ${layout.midY + 90} L ${bdvRiserX} ${layout.flareHdrY}" fill="none" stroke="#e11d48" stroke-width="1.6" stroke-dasharray="5 2.5" stroke-linejoin="round" />
          ${renderPipeJump(bdvRiserX, layout.midY, "v", "#e11d48", 5.5, 1.6)}
          ${renderTeeDot(bdvRiserX, layout.flareHdrY, "#fb7185", 2.4)}
          <text x="${layout.psvX}" y="${layout.midY + 121}" fill="#fb7185" font-size="5.8" font-weight="700" font-family="${PID_FONT}" text-anchor="middle">ESD / ${bdvMin} dk → FL-101</text>

          <!-- BDV-LP off bottom of suction header -->
          <path d="M ${layout.suctHdrX} ${layout.headerBotY - 26} L ${layout.suctHdrX - 18} ${layout.headerBotY - 26} L ${layout.suctHdrX - 18} ${layout.flareHdrY}" fill="none" stroke="#e11d48" stroke-width="1.5" stroke-dasharray="5 2.5" stroke-linejoin="round" />
          ${renderIsoValve({ cx: layout.suctHdrX - 18, cy: layout.headerBotY - 62, orientation: "v", type: "ball", actuator: "hydraulic", fail: "FO", color: "#e11d48", tag: "BDV-LP", labelPos: "left", r: 5.8 })}
          ${renderTeeDot(layout.suctHdrX - 18, layout.flareHdrY, "#fb7185", 2.4)}
          ${renderPipeJump(layout.suctHdrX - 18, layout.headerTopY + 26, "v", "#e11d48", 5.5, 1.5)}
        </g>
      </g>

      <!-- ═══ UTILITIES & CLOSED DRAIN LAYER ═══ -->
      <g class="pid-layer-utilities">
        <!-- Closed Drain Header feeding V-101 Condensate Drum -->
        <path d="M ${cycDrainX} ${layout.drainHdrY} L ${fltDrainX} ${layout.drainHdrY} L ${fltDrainX} ${layout.bottomBandY}" fill="none" stroke="#b45309" stroke-width="1.6" stroke-dasharray="4 2" stroke-linejoin="round" />
        <line x1="${cycDrainX}" y1="${layout.drainHdrY}" x2="${cycDrainX}" y2="${layout.bottomBandY}" stroke="#b45309" stroke-width="1.6" stroke-dasharray="4 2" />
        ${renderLineTagBadge(Math.round((cycDrainX + fltDrainX) / 2), layout.drainHdrY, "CLOSED DRAIN HDR", "#fdba74", 5.1)}

        <g class="station-equip-group" data-equip-key="condensate_system">
          ${renderIsoCondensateDrum({ x: drumX, y: layout.bottomBandY, w: drumW, h: 42, title: `V-101 ${isEn ? "CONDENSATE DRUM" : "KONDENSAT TANKI"} (${tankVol} m³)`, subtitle: `LIC-101 · LSHH-101 · FA-101` })}
        </g>

        <g class="station-equip-group" data-equip-key="fuel_gas">
          <path d="M ${layout.compSuctHdrX} ${layout.instrBandY} L ${layout.shelterX + 86} ${layout.instrBandY}" fill="none" stroke="#14b8a6" stroke-width="1.8" stroke-dasharray="4 2" stroke-linejoin="round" />
          ${renderTeeDot(layout.compSuctHdrX, layout.instrBandY, "#2dd4bf", 2.8)}
          <rect x="${layout.shelterX + 86}" y="${layout.instrBandY - 14}" width="180" height="28" rx="3" fill="#0f172a" stroke="#14b8a6" stroke-width="1.35" />
          <text x="${layout.shelterX + 176}" y="${layout.instrBandY + 2.5}" fill="#2dd4bf" font-size="6.4" font-weight="700" font-family="${PID_FONT}" text-anchor="middle">FG-101 ${isEn ? "FUEL GAS SKID" : "YAKIT GAZI SKİDİ"}</text>
        </g>

        <g class="station-equip-group" data-equip-key="station_utilities">
          <rect x="${utilX}" y="${layout.bottomBandY}" width="${utilW}" height="44" rx="3" fill="#0f172a" stroke="#14b8a6" stroke-width="1.35" />
          <text x="${utilX + utilW / 2}" y="${layout.bottomBandY + 18}" fill="#2dd4bf" font-size="6.8" font-weight="700" font-family="${PID_FONT}" text-anchor="middle">UTIL-101..401 · DGS / LUBE OIL (OPC)</text>
          <text x="${utilX + utilW / 2}" y="${layout.bottomBandY + 32}" fill="#94a3b8" font-size="5.7" font-family="${PID_FONT}" text-anchor="middle">API 692 Seal Gas · API 614 Lube · Instr. Air</text>
        </g>
      </g>

      <!-- ═══ ANSI/ISA-5.1 INSTRUMENTATION LAYER (strict orthogonal routing!) ═══ -->
      <g class="pid-layer-instruments">
        ${renderIsaInstrument({ cx: 52, cy: layout.mainLineY - 78, tapX: 52, tapY: layout.mainLineY, tagCode: "PT", loopNum: "101", valStr: suctP, unitStr: "bar", color: "#38bdf8", mount: "field", signal: "electric" })}
        ${renderIsaInstrument({ cx: 120, cy: layout.mainLineY - 78, tapX: 120, tapY: layout.mainLineY, tagCode: "TT", loopNum: "101", valStr: n1Temp, unitStr: "°C", color: "#38bdf8", mount: "field", signal: "electric" })}

        <!-- Dual-tap PDTs across MFS and CFS -->
        ${renderIsaInstrument({ cx: layout.cycX, cy: layout.instrBandY, tapX: layout.suctHdrX + 18, tapY: layout.headerTopY + 26, tapX2: layout.interHdrX - 18, tapY2: layout.headerTopY + 26, tagCode: "PDT", loopNum: "101", valStr: cycDp, unitStr: "Δbar", color: "#0ea5e9", mount: "field", signal: "electric" })}
        ${renderIsaInstrument({ cx: layout.fltX, cy: layout.instrBandY, tapX: layout.interHdrX + 18, tapY: layout.headerTopY + 26, tapX2: layout.compSuctHdrX - 18, tapY2: layout.headerTopY + 26, tagCode: "PDT", loopNum: "102", valStr: fltDp, unitStr: "Δbar", color: "#60a5fa", mount: "field", signal: "electric" })}

        ${renderIsaInstrument({ cx: layout.compSuctHdrX, cy: layout.headerBotY + 34, tapX: layout.compSuctHdrX, tapY: layout.headerBotY - 10, tagCode: "PT", loopNum: "201", valStr: n4Pres, unitStr: "bar", color: "#93c5fd", mount: "field", signal: "electric" })}

        <!-- UIC-201 Anti-Surge Controller wired cleanly to ASV-1 -->
        ${renderIsaInstrument({ cx: layout.shelterX + 348, cy: layout.instrBandY, tapX: asvX, tapY: rowCenterY(layout, layout.numComps, 0) + 32, elbowX: layout.shelterX + 348, elbowY: rowCenterY(layout, layout.numComps, 0) + 32, tagCode: "UIC", loopNum: "201", valStr: "ASC", unitStr: "", color: "#f59e0b", mount: "dcs", signal: "software" })}

        ${renderIsaInstrument({ cx: layout.dischHdrX - 38, cy: layout.instrBandY, tapX: layout.dischHdrX - 6, tapY: layout.headerTopY + 18, tagCode: "PT", loopNum: "202", valStr: dischP, unitStr: "bar", color: "#f87171", mount: "field", signal: "electric" })}
        ${renderIsaInstrument({ cx: layout.dischHdrX + 34, cy: layout.instrBandY, tapX: layout.dischHdrX + 4, tapY: layout.midY, tagCode: "TT", loopNum: "202", valStr: n5Temp, unitStr: "°C", color: "#f87171", mount: "field", signal: "electric" })}

        <!-- TIC-301 on Cooler Outlet (well clear of E-101 title & bypass riser) -->
        ${renderIsaInstrument({ cx: layout.coolerOutHdrX + 20, cy: layout.midY - 122, tapX: layout.coolerOutHdrX + 20, tapY: layout.midY, tagCode: "TIC", loopNum: "301", valStr: coolerOutT, unitStr: "°C", color: "#10b981", mount: "dcs", signal: "software" })}

        ${renderIsaInstrument({ cx: layout.usmX, cy: layout.midY - 78, tapX: layout.usmX, tapY: layout.midY - 13, tagCode: "FT", loopNum: "401", valStr: flowKgs, unitStr: "kg/s", color: "#38bdf8", mount: "field", signal: "electric" })}
        ${renderIsaInstrument({ cx: layout.pigLX + 56, cy: layout.midY - 78, tapX: layout.pigLX + 56, tapY: layout.midY, tagCode: "PT", loopNum: "401", valStr: n8Pres, unitStr: "bar", color: "#34d399", mount: "field", signal: "electric" })}

        ${renderIsaInstrument({ cx: drumX - 48, cy: layout.bottomBandY + 21, tapX: drumX - 8, tapY: layout.bottomBandY + 21, tagCode: "LSHH", loopNum: "101", valStr: "SIS", unitStr: "", color: "#ef4444", mount: "sis", signal: "electric", pillSide: "left" })}
        ${renderIsaInstrument({ cx: layout.psvX + 74, cy: layout.midY + 90, tapX: layout.psvX + 7, tapY: layout.midY + 90, tagCode: "ESD", loopNum: "101", valStr: "SIS", unitStr: "", color: "#e11d48", mount: "sis", signal: "electric", pillSide: "right" })}
      </g>

      <!-- ═══ INLINE MASKED LINE TAGS LAYER ═══ -->
      <g class="pid-layer-linetags">
        ${renderLineTagBadge(layout.pigRX - 14, layout.mainLineY + 46, lineTag("mainline_inlet", "L-101"), "#7dd3fc", 5.5)}
        ${renderLineTagBadge(layout.suctHdrX, layout.headerBotY + 18, lineTag("suction_header", "L-102"), "#38bdf8", 5.5)}
        ${renderLineTagBadge(layout.dischHdrX, layout.headerBotY + 18, lineTag("discharge_header", "L-106"), "#f87171", 5.5)}
        ${renderLineTagBadge(layout.pigLX + 56, layout.midY + 22, lineTag("mainline_outlet", "L-110"), "#6ee7b7", 5.5)}
      </g>

      <!-- ═══ VECTOR LEGEND, LINE SCHEDULE & TITLE BLOCK LAYER ═══ -->
      <g class="pid-layer-titleblock">
        ${renderVectorLegend(legendX, layout.bottomBandY, legendW, 88, isEn)}
        ${lineStripSvg}
        ${titleBlockSvg}
      </g>
    </svg>
  `;
}
