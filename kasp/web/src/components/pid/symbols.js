/**
 * ANSI/ISA-5.1 & ISO 10628-2 SVG Symbol Registry for KASP 2D P&ID Engine.
 * Uses explicit absolute coordinates (no <g transform> around text) for accurate
 * bounding-box collision checks and standalone CAD/SVG export.
 */

export function escapeXml(value) {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

/**
 * Render an ANSI/ISA-5.1 instrument bubble with mount-type symbol and signal line.
 * mount: "field" (open circle), "dcs" (circle-in-square + midline), "sis" (diamond-in-square + midline)
 * signal: "process" (solid), "electric" (dashed), "pneumatic" (double slash), "software" (-o-o-)
 */
export function renderIsaInstrument({
  cx,
  cy,
  tapX,
  tapY,
  tagCode,
  loopNum,
  valStr = "",
  unitStr = "",
  color = "#38bdf8",
  mount = "field",
  signal = "process",
  pillSide = "auto",
}) {
  const r = 13;
  const dx = tapX - cx;
  const dy = tapY - cy;
  const dist = Math.hypot(dx, dy) || 1;
  const startX = Math.abs(dy) >= Math.abs(dx) ? cx : cx + (dx > 0 ? r : -r);
  const startY = Math.abs(dy) >= Math.abs(dx) ? cy + (dy > 0 ? r : -r) : cy;

  const dashAttr =
    signal === "electric"
      ? 'stroke-dasharray="3 2"'
      : signal === "software"
      ? 'stroke-dasharray="6 2"'
      : "";

  let signalMarks = "";
  if (signal === "pneumatic" && dist > 18) {
    const mx = (startX + tapX) / 2;
    const my = (startY + tapY) / 2;
    signalMarks = `
      <line x1="${(mx - 4).toFixed(1)}" y1="${(my - 2).toFixed(1)}" x2="${(mx + 2).toFixed(1)}" y2="${(my - 6).toFixed(1)}" stroke="${color}" stroke-width="1.1" />
      <line x1="${(mx - 2).toFixed(1)}" y1="${(my + 2).toFixed(1)}" x2="${(mx + 4).toFixed(1)}" y2="${(my - 2).toFixed(1)}" stroke="${color}" stroke-width="1.1" />
    `;
  } else if (signal === "software" && dist > 22) {
    const mx = (startX + tapX) / 2;
    const my = (startY + tapY) / 2;
    signalMarks = `<circle cx="${mx.toFixed(1)}" cy="${my.toFixed(1)}" r="2.2" fill="#0b1120" stroke="${color}" stroke-width="1" />`;
  }

  let shapeSvg = "";
  if (mount === "dcs") {
    shapeSvg = `
      <rect x="${cx - r}" y="${cy - r}" width="${r * 2}" height="${r * 2}" fill="#0b1120" stroke="${color}" stroke-width="1.3" />
      <circle cx="${cx}" cy="${cy}" r="${r - 1.5}" fill="none" stroke="${color}" stroke-width="1.3" />
      <line x1="${cx - r + 1.5}" y1="${cy}" x2="${cx + r - 1.5}" y2="${cy}" stroke="${color}" stroke-width="1" opacity="0.85" />
    `;
  } else if (mount === "sis") {
    shapeSvg = `
      <rect x="${cx - r}" y="${cy - r}" width="${r * 2}" height="${r * 2}" fill="#0b1120" stroke="${color}" stroke-width="1.3" />
      <polygon points="${cx},${cy - r + 1} ${cx + r - 1},${cy} ${cx},${cy + r - 1} ${cx - r + 1},${cy}" fill="none" stroke="${color}" stroke-width="1.2" />
      <line x1="${cx - r + 2}" y1="${cy}" x2="${cx + r - 2}" y2="${cy}" stroke="${color}" stroke-width="0.9" opacity="0.8" />
    `;
  } else {
    // Field-mounted: ISA-5.1 open circle (no horizontal midline)
    shapeSvg = `<circle cx="${cx}" cy="${cy}" r="${r}" fill="#0b1120" stroke="${color}" stroke-width="1.5" />`;
  }

  const labelText = `${valStr}${unitStr ? " " + unitStr : ""}`.trim();
  const pillW = Math.max(46, Math.round(labelText.length * 4.5 + 10));
  const pillH = 12;
  let pillX = cx - pillW / 2;
  let pillY = tapY >= cy ? cy - r - pillH - 3 : cy + r + 3;
  if (pillSide === "right") {
    pillX = cx + r + 4;
    pillY = cy - pillH / 2;
  } else if (pillSide === "left") {
    pillX = cx - r - pillW - 4;
    pillY = cy - pillH / 2;
  }

  const pillSvg = labelText
    ? `<rect x="${pillX.toFixed(1)}" y="${pillY.toFixed(1)}" width="${pillW}" height="${pillH}" rx="2.5" fill="#030712" stroke="${color}" stroke-width="0.75" opacity="0.95" />
       <text x="${(pillX + pillW / 2).toFixed(1)}" y="${(pillY + 8.6).toFixed(1)}" fill="#f8fafc" font-size="6.8" font-weight="600" font-family="ui-monospace, monospace" text-anchor="middle">${escapeXml(labelText)}</text>`
    : "";

  return `
    <g class="isa-instrument-group" data-isa-tag="${escapeXml(tagCode)}-${escapeXml(loopNum)}" data-isa-mount="${mount}">
      <title>${escapeXml(tagCode)}-${escapeXml(loopNum)} (${mount.toUpperCase()}): ${escapeXml(labelText)}</title>
      <line x1="${startX.toFixed(1)}" y1="${startY.toFixed(1)}" x2="${tapX.toFixed(1)}" y2="${tapY.toFixed(1)}" stroke="${color}" stroke-width="1.05" ${dashAttr} opacity="0.85" />
      ${signalMarks}
      <circle cx="${tapX.toFixed(1)}" cy="${tapY.toFixed(1)}" r="2" fill="${color}" />
      ${shapeSvg}
      <text x="${cx}" y="${cy - 2.2}" fill="${color}" font-size="6.9" font-weight="700" font-family="ui-monospace, monospace" text-anchor="middle">${escapeXml(tagCode)}</text>
      <text x="${cx}" y="${cy + 7.2}" fill="#cbd5e1" font-size="6.2" font-weight="600" font-family="ui-monospace, monospace" text-anchor="middle">${escapeXml(loopNum)}</text>
      ${pillSvg}
    </g>
  `;
}

/**
 * Render an ISO 10628-2 / ASME Y32.11 bowtie valve symbol with actuator & fail-safe marker.
 */
export function renderIsoValve({
  cx,
  cy,
  orientation = "h",
  type = "ball",
  actuator = "manual",
  fail = "",
  color = "#38bdf8",
  tag = "",
  labelPos = "bottom",
  r = 9,
}) {
  const h = r * 0.72;
  const body =
    orientation === "v"
      ? `<polygon points="${cx - h},${cy - r} ${cx + h},${cy - r} ${cx},${cy}" fill="#0f172a" stroke="${color}" stroke-width="1.4" />
         <polygon points="${cx - h},${cy + r} ${cx + h},${cy + r} ${cx},${cy}" fill="#0f172a" stroke="${color}" stroke-width="1.4" />`
      : `<polygon points="${cx - r},${cy - h} ${cx - r},${cy + h} ${cx},${cy}" fill="#0f172a" stroke="${color}" stroke-width="1.4" />
         <polygon points="${cx + r},${cy - h} ${cx + r},${cy + h} ${cx},${cy}" fill="#0f172a" stroke="${color}" stroke-width="1.4" />`;

  let seat = "";
  if (type === "ball") {
    seat = `<circle cx="${cx}" cy="${cy}" r="${(r * 0.34).toFixed(1)}" fill="#0f172a" stroke="${color}" stroke-width="1.2" />`;
  } else if (type === "globe" || type === "control") {
    seat = `<circle cx="${cx}" cy="${cy}" r="${(r * 0.28).toFixed(1)}" fill="${color}" />`;
  }

  let act = "";
  if (actuator === "pneumatic") {
    act = `<line x1="${cx}" y1="${cy}" x2="${cx}" y2="${cy - r - 3}" stroke="${color}" stroke-width="1.3" />
           <path d="M ${cx - 6} ${cy - r - 3} A 6 5 0 0 1 ${cx + 6} ${cy - r - 3} Z" fill="#0f172a" stroke="${color}" stroke-width="1.3" />`;
  } else if (actuator === "mov") {
    act = `<line x1="${cx}" y1="${cy}" x2="${cx}" y2="${cy - r - 2}" stroke="${color}" stroke-width="1.3" />
           <circle cx="${cx}" cy="${cy - r - 7}" r="5" fill="#0f172a" stroke="${color}" stroke-width="1.2" />
           <text x="${cx}" y="${cy - r - 4.7}" fill="${color}" font-size="6.2" font-weight="700" text-anchor="middle">M</text>`;
  } else if (actuator === "hydraulic") {
    act = `<line x1="${cx}" y1="${cy}" x2="${cx}" y2="${cy - r - 2}" stroke="${color}" stroke-width="1.3" />
           <rect x="${cx - 5.5}" y="${cy - r - 11}" width="11" height="9" rx="1" fill="#0f172a" stroke="${color}" stroke-width="1.2" />
           <text x="${cx}" y="${cy - r - 4.2}" fill="${color}" font-size="6" font-weight="700" text-anchor="middle">H</text>`;
  } else {
    act = `<line x1="${cx}" y1="${cy}" x2="${cx}" y2="${cy - r - 3}" stroke="${color}" stroke-width="1.2" />
           <line x1="${cx - 4.5}" y1="${cy - r - 3}" x2="${cx + 4.5}" y2="${cy - r - 3}" stroke="${color}" stroke-width="1.6" />`;
  }

  let label = "";
  if (tag) {
    const labelStr = fail ? `${tag} (${fail})` : tag;
    const ly = labelPos === "top" ? cy - r - 16 : cy + r + 10;
    label = `<text x="${cx}" y="${ly}" fill="${color}" font-size="6.8" font-weight="700" font-family="ui-monospace, monospace" text-anchor="middle">${escapeXml(labelStr)}</text>`;
  }

  return `<g class="iso-valve">${body}${seat}${act}${label}</g>`;
}

/** ISO 10628-2 non-slam check valve (filled triangle + stop bar). */
export function renderIsoCheckValve({ cx, cy, dir = "right", color = "#ef4444", size = 7 }) {
  if (dir === "left") {
    return `<g class="iso-check-valve">
      <polygon points="${cx + size},${cy - size} ${cx + size},${cy + size} ${cx - size},${cy}" fill="#0f172a" stroke="${color}" stroke-width="1.4" />
      <line x1="${cx - size}" y1="${cy - size}" x2="${cx - size}" y2="${cy + size}" stroke="${color}" stroke-width="2" />
    </g>`;
  }
  return `<g class="iso-check-valve">
    <polygon points="${cx - size},${cy - size} ${cx - size},${cy + size} ${cx + size},${cy}" fill="#0f172a" stroke="${color}" stroke-width="1.4" />
    <line x1="${cx + size}" y1="${cy - size}" x2="${cx + size}" y2="${cy + size}" stroke="${color}" stroke-width="2" />
  </g>`;
}

/** 90-degree angle spring-loaded PSV (ISO 10628-2 / API 520) with locked-open block valve. */
export function renderIsoPsv({ cx, cy, color = "#dc2626", tag = "PSV-101", setText = "" }) {
  return `<g class="iso-psv">
    <polygon points="${cx - 7},${cy + 8} ${cx + 7},${cy + 8} ${cx},${cy}" fill="#0f172a" stroke="${color}" stroke-width="1.4" />
    <polygon points="${cx + 8},${cy - 7} ${cx + 8},${cy + 7} ${cx},${cy}" fill="#0f172a" stroke="${color}" stroke-width="1.4" />
    <path d="M ${cx} ${cy} L ${cx} ${cy - 7} L ${cx - 4} ${cy - 10} L ${cx + 4} ${cy - 13} L ${cx - 4} ${cy - 16} L ${cx + 4} ${cy - 19} L ${cx} ${cy - 22}" fill="none" stroke="${color}" stroke-width="1.2" />
    <line x1="${cx + 8}" y1="${cy}" x2="${cx + 22}" y2="${cy}" stroke="${color}" stroke-width="1.8" />
    <text x="${cx}" y="${cy - 26}" fill="${color}" font-size="6.8" font-weight="700" font-family="ui-monospace, monospace" text-anchor="middle">${escapeXml(tag)}</text>
    ${setText ? `<text x="${cx + 24}" y="${cy + 3}" fill="#fca5a5" font-size="6.3" font-family="ui-monospace, monospace">${escapeXml(setText)}</text>` : ""}
  </g>`;
}

/** ISO 10628-2 centrifugal compressor: trapezoid tapering from suction (left, wide) to discharge (right, narrow). */
export function renderIsoCompressor({ x, y, width = 42, height = 34, tag = "CMP-1", isSpare = false }) {
  const stroke = isSpare ? "#94a3b8" : "#3b82f6";
  const topY = y - height / 2;
  const botY = y + height / 2;
  const inset = Math.round(height * 0.22);
  return `<g class="iso-compressor">
    <polygon points="${x},${topY} ${x + width},${topY + inset} ${x + width},${botY - inset} ${x},${botY}" fill="#1e3a8a" stroke="${stroke}" stroke-width="1.8" />
    <text x="${x + width / 2}" y="${y + 2.5}" fill="#ffffff" font-size="7.2" font-weight="700" font-family="ui-monospace, monospace" text-anchor="middle">${escapeXml(tag)}</text>
  </g>`;
}

/** Concentric reducer symbol (ISO 10628-2). */
export function renderIsoReducer({ cx, cy, sizeText = "", color = "#38bdf8" }) {
  return `<g class="iso-reducer">
    <polygon points="${cx - 7},${cy - 6} ${cx + 7},${cy - 3.5} ${cx + 7},${cy + 3.5} ${cx - 7},${cy + 6}" fill="#0f172a" stroke="${color}" stroke-width="1.2" />
    ${sizeText ? `<text x="${cx}" y="${cy + 14}" fill="${color}" font-size="5.6" font-family="ui-monospace, monospace" text-anchor="middle">${escapeXml(sizeText)}</text>` : ""}
  </g>`;
}

/** ANSI Piping Class spec-break flag (e.g., CL600 | CL900). */
export function renderSpecBreak({ x, y, leftClass = "CL600", rightClass = "CL900" }) {
  return `<g class="pid-spec-break">
    <line x1="${x}" y1="${y - 11}" x2="${x}" y2="${y + 11}" stroke="#fbbf24" stroke-width="1.4" stroke-dasharray="2 1" />
    <text x="${x - 3}" y="${y - 13}" fill="#fbbf24" font-size="5.8" font-weight="700" font-family="ui-monospace, monospace" text-anchor="end">${escapeXml(leftClass)}</text>
    <text x="${x + 3}" y="${y - 13}" fill="#f87171" font-size="5.8" font-weight="700" font-family="ui-monospace, monospace" text-anchor="start">${escapeXml(rightClass)}</text>
  </g>`;
}
