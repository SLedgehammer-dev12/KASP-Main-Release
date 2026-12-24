/**
 * ANSI/ISA-5.1 & ISO 10628-2 SVG Symbol Registry for KASP 2D P&ID Engine.
 * Uses explicit absolute coordinates (no <g transform> around text/primitives)
 * for accurate bounding-box collision checks and standalone CAD/SVG export.
 */

export const PID_FONT = "monospace";
export const PID_BG = "#0b1120";

export function escapeXml(value) {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

/** Weld-neck flange pair (||) perpendicular to pipe axis. */
export function renderFlange(x, y, orientation = "h", color = "#94a3b8", size = 5.5) {
  if (orientation === "v") {
    return `<g class="iso-flange">
      <line x1="${(x - size).toFixed(1)}" y1="${(y - 1.4).toFixed(1)}" x2="${(x + size).toFixed(1)}" y2="${(y - 1.4).toFixed(1)}" stroke="${color}" stroke-width="1.2" />
      <line x1="${(x - size).toFixed(1)}" y1="${(y + 1.4).toFixed(1)}" x2="${(x + size).toFixed(1)}" y2="${(y + 1.4).toFixed(1)}" stroke="${color}" stroke-width="1.2" />
    </g>`;
  }
  return `<g class="iso-flange">
    <line x1="${(x - 1.4).toFixed(1)}" y1="${(y - size).toFixed(1)}" x2="${(x - 1.4).toFixed(1)}" y2="${(y + size).toFixed(1)}" stroke="${color}" stroke-width="1.2" />
    <line x1="${(x + 1.4).toFixed(1)}" y1="${(y - size).toFixed(1)}" x2="${(x + 1.4).toFixed(1)}" y2="${(y + size).toFixed(1)}" stroke="${color}" stroke-width="1.2" />
  </g>`;
}

/** Blind flange end-cap for manifold headers. */
export function renderBlindFlange(x, y, orientation = "h", color = "#94a3b8", size = 7) {
  if (orientation === "v") {
    return `<g class="iso-blind-flange">
      <line x1="${(x - size).toFixed(1)}" y1="${y.toFixed(1)}" x2="${(x + size).toFixed(1)}" y2="${y.toFixed(1)}" stroke="${color}" stroke-width="2" />
      <line x1="${(x - size).toFixed(1)}" y1="${(y - 2.6).toFixed(1)}" x2="${(x + size).toFixed(1)}" y2="${(y - 2.6).toFixed(1)}" stroke="${color}" stroke-width="1.2" />
    </g>`;
  }
  return `<g class="iso-blind-flange">
    <line x1="${x.toFixed(1)}" y1="${(y - size).toFixed(1)}" x2="${x.toFixed(1)}" y2="${(y + size).toFixed(1)}" stroke="${color}" stroke-width="2" />
    <line x1="${(x + 2.6).toFixed(1)}" y1="${(y - size).toFixed(1)}" x2="${(x + 2.6).toFixed(1)}" y2="${(y + size).toFixed(1)}" stroke="${color}" stroke-width="1.2" />
  </g>`;
}

/** Explicit pipe T-junction node dot. */
export function renderTeeDot(cx, cy, color = "#e2e8f0", r = 3.1) {
  return `<circle cx="${Number(cx).toFixed(1)}" cy="${Number(cy).toFixed(1)}" r="${r}" fill="${color}" stroke="${PID_BG}" stroke-width="0.9" />`;
}

/** CAD semicircle pipe-crossing bridge with dark knockout behind arc. */
export function renderPipeJump(cx, cy, orientation = "h", color = "#94a3b8", r = 6, strokeWidth = 2.2) {
  const x = Number(cx);
  const y = Number(cy);
  const ko = strokeWidth + 3.2;
  if (orientation === "v") {
    return `<g class="pid-pipe-jump">
      <line x1="${x}" y1="${y - r - 1}" x2="${x}" y2="${y + r + 1}" stroke="${PID_BG}" stroke-width="${ko}" />
      <path d="M ${x} ${y - r} A ${r} ${r} 0 0 1 ${x} ${y + r}" fill="none" stroke="${color}" stroke-width="${strokeWidth}" />
    </g>`;
  }
  return `<g class="pid-pipe-jump">
    <line x1="${x - r - 1}" y1="${y}" x2="${x + r + 1}" y2="${y}" stroke="${PID_BG}" stroke-width="${ko}" />
    <path d="M ${x - r} ${y} A ${r} ${r} 0 0 1 ${x + r} ${y}" fill="none" stroke="${color}" stroke-width="${strokeWidth}" />
  </g>`;
}

/** Inline directional process flow arrow triangle. */
export function renderFlowArrow(cx, cy, dir = "right", color = "#38bdf8", size = 4.6) {
  const x = Number(cx);
  const y = Number(cy);
  const s = size;
  let pts = "";
  if (dir === "left") pts = `${x - s},${y} ${x + s},${y - s * 0.72} ${x + s},${y + s * 0.72}`;
  else if (dir === "up") pts = `${x},${y - s} ${x - s * 0.72},${y + s} ${x + s * 0.72},${y + s}`;
  else if (dir === "down") pts = `${x},${y + s} ${x - s * 0.72},${y - s} ${x + s * 0.72},${y - s}`;
  else pts = `${x + s},${y} ${x - s},${y - s * 0.72} ${x - s},${y + s * 0.72}`;
  return `<polygon points="${pts}" fill="${color}" stroke="${PID_BG}" stroke-width="0.6" />`;
}

/** Masked inline pipe line-designation badge so pipes never strike through text. */
export function renderLineTagBadge(cx, cy, text, color = "#94a3b8", fontSize = 5.8) {
  const label = String(text || "");
  if (!label) return "";
  const w = Math.max(24, Math.round(label.length * fontSize * 0.62 + 8));
  const h = Math.round(fontSize + 5);
  return `<g class="pid-line-badge">
    <rect x="${(cx - w / 2).toFixed(1)}" y="${(cy - h / 2).toFixed(1)}" width="${w}" height="${h}" rx="2" fill="${PID_BG}" stroke="${color}" stroke-width="0.6" opacity="0.96" />
    <text x="${cx}" y="${(cy + fontSize * 0.34).toFixed(1)}" fill="${color}" font-size="${fontSize}" font-weight="600" font-family="${PID_FONT}" text-anchor="middle">${escapeXml(label)}</text>
  </g>`;
}

/**
 * Render an ANSI/ISA-5.1 instrument bubble with mount-type symbol and strict orthogonal routing.
 * Supports optional secondary tap (`tapX2`, `tapY2`) for differential pressure transmitters (PDT).
 */
export function renderIsaInstrument({
  cx,
  cy,
  tapX,
  tapY,
  tapX2 = null,
  tapY2 = null,
  elbowX = null,
  elbowY = null,
  tagCode,
  loopNum,
  valStr = "",
  unitStr = "",
  color = "#38bdf8",
  mount = "field",
  signal = "process",
  pillSide = "auto",
  r = 13,
}) {
  const dashAttr =
    signal === "electric"
      ? 'stroke-dasharray="3 2"'
      : signal === "software"
      ? 'stroke-dasharray="6 2"'
      : "";

  function orthPath(sx, sy, tx, ty, ex, ey) {
    if (Math.abs(sx - tx) < 0.8 || Math.abs(sy - ty) < 0.8) {
      return `M ${sx.toFixed(1)} ${sy.toFixed(1)} L ${tx.toFixed(1)} ${ty.toFixed(1)}`;
    }
    if (ex !== null && ey !== null) {
      return `M ${sx.toFixed(1)} ${sy.toFixed(1)} L ${ex.toFixed(1)} ${ey.toFixed(1)} L ${tx.toFixed(1)} ${ty.toFixed(1)}`;
    }
    if (Math.abs(tx - sx) >= Math.abs(ty - sy)) {
      return `M ${sx.toFixed(1)} ${sy.toFixed(1)} L ${tx.toFixed(1)} ${sy.toFixed(1)} L ${tx.toFixed(1)} ${ty.toFixed(1)}`;
    }
    return `M ${sx.toFixed(1)} ${sy.toFixed(1)} L ${sx.toFixed(1)} ${ty.toFixed(1)} L ${tx.toFixed(1)} ${ty.toFixed(1)}`;
  }

  function startEdge(tx, ty) {
    const dx = tx - cx;
    const dy = ty - cy;
    if (Math.abs(dy) >= Math.abs(dx)) {
      return [cx, cy + (dy >= 0 ? r : -r)];
    }
    return [cx + (dx >= 0 ? r : -r), cy];
  }

  const [sx1, sy1] = startEdge(tapX, tapY);
  const path1 = orthPath(sx1, sy1, tapX, tapY, elbowX, elbowY);
  const dist1 = Math.hypot(tapX - sx1, tapY - sy1);

  let signalMarks = "";
  if (signal === "pneumatic" && dist1 > 18) {
    const mx = (sx1 + tapX) / 2;
    const my = (sy1 + tapY) / 2;
    signalMarks = `
      <line x1="${(mx - 4).toFixed(1)}" y1="${(my - 2).toFixed(1)}" x2="${(mx + 2).toFixed(1)}" y2="${(my - 6).toFixed(1)}" stroke="${color}" stroke-width="1.1" />
      <line x1="${(mx - 2).toFixed(1)}" y1="${(my + 2).toFixed(1)}" x2="${(mx + 4).toFixed(1)}" y2="${(my - 2).toFixed(1)}" stroke="${color}" stroke-width="1.1" />
    `;
  } else if (signal === "software" && dist1 > 22) {
    const mx = (sx1 + tapX) / 2;
    const my = (sy1 + tapY) / 2;
    signalMarks = `<circle cx="${mx.toFixed(1)}" cy="${my.toFixed(1)}" r="2.2" fill="${PID_BG}" stroke="${color}" stroke-width="1" />`;
  }

  let tap2Svg = "";
  if (tapX2 !== null && tapY2 !== null) {
    // Dual orthogonal impulse tap (high/low pressure legs for PDT)
    const legY = cy + r + 10;
    const path2 = `M ${(cx - 5).toFixed(1)} ${(cy + r - 1).toFixed(1)} L ${(cx - 5).toFixed(1)} ${legY.toFixed(1)} L ${Number(tapX).toFixed(1)} ${legY.toFixed(1)} L ${Number(tapX).toFixed(1)} ${Number(tapY).toFixed(1)}`;
    const path3 = `M ${(cx + 5).toFixed(1)} ${(cy + r - 1).toFixed(1)} L ${(cx + 5).toFixed(1)} ${legY.toFixed(1)} L ${Number(tapX2).toFixed(1)} ${legY.toFixed(1)} L ${Number(tapX2).toFixed(1)} ${Number(tapY2).toFixed(1)}`;
    tap2Svg = `
      <path d="${path2}" fill="none" stroke="${color}" stroke-width="1.05" opacity="0.88" stroke-linejoin="round" />
      <path d="${path3}" fill="none" stroke="${color}" stroke-width="1.05" opacity="0.88" stroke-linejoin="round" />
      <circle cx="${Number(tapX).toFixed(1)}" cy="${Number(tapY).toFixed(1)}" r="2.2" fill="${color}" />
      <circle cx="${Number(tapX2).toFixed(1)}" cy="${Number(tapY2).toFixed(1)}" r="2.2" fill="${color}" />
    `;
  } else {
    tap2Svg = `
      <path d="${path1}" fill="none" stroke="${color}" stroke-width="1.05" ${dashAttr} opacity="0.88" stroke-linejoin="round" />
      ${signalMarks}
      <circle cx="${Number(tapX).toFixed(1)}" cy="${Number(tapY).toFixed(1)}" r="2.1" fill="${color}" />
    `;
  }

  let shapeSvg = "";
  if (mount === "dcs") {
    shapeSvg = `
      <rect x="${cx - r}" y="${cy - r}" width="${r * 2}" height="${r * 2}" fill="${PID_BG}" stroke="${color}" stroke-width="1.35" />
      <circle cx="${cx}" cy="${cy}" r="${r - 1.5}" fill="none" stroke="${color}" stroke-width="1.25" />
      <line x1="${cx - r + 1.5}" y1="${cy}" x2="${cx + r - 1.5}" y2="${cy}" stroke="${color}" stroke-width="0.95" opacity="0.85" />
    `;
  } else if (mount === "sis") {
    shapeSvg = `
      <rect x="${cx - r}" y="${cy - r}" width="${r * 2}" height="${r * 2}" fill="${PID_BG}" stroke="${color}" stroke-width="1.35" />
      <polygon points="${cx},${cy - r + 1.2} ${cx + r - 1.2},${cy} ${cx},${cy + r - 1.2} ${cx - r + 1.2},${cy}" fill="none" stroke="${color}" stroke-width="1.2" />
      <line x1="${cx - r + 2}" y1="${cy}" x2="${cx + r - 2}" y2="${cy}" stroke="${color}" stroke-width="0.9" opacity="0.85" />
    `;
  } else {
    // Field-mounted: ISA-5.1 open circle (no horizontal midline)
    shapeSvg = `<circle cx="${cx}" cy="${cy}" r="${r}" fill="${PID_BG}" stroke="${color}" stroke-width="1.5" />`;
  }

  const labelText = `${valStr}${unitStr ? " " + unitStr : ""}`.trim();
  const pillW = Math.max(44, Math.round(labelText.length * 4.35 + 10));
  const pillH = 11.5;
  let pillX = cx - pillW / 2;
  let pillY = tapY >= cy ? cy - r - pillH - 3 : cy + r + 3;
  if (pillSide === "right") {
    pillX = cx + r + 5;
    pillY = cy - pillH / 2;
  } else if (pillSide === "left") {
    pillX = cx - r - pillW - 5;
    pillY = cy - pillH / 2;
  } else if (pillSide === "bottom") {
    pillX = cx - pillW / 2;
    pillY = cy + r + 3;
  } else if (pillSide === "top") {
    pillX = cx - pillW / 2;
    pillY = cy - r - pillH - 3;
  }

  const pillSvg = labelText
    ? `<rect x="${pillX.toFixed(1)}" y="${pillY.toFixed(1)}" width="${pillW}" height="${pillH}" rx="2.5" fill="#030712" stroke="${color}" stroke-width="0.75" opacity="0.96" />
       <text x="${(pillX + pillW / 2).toFixed(1)}" y="${(pillY + 8.3).toFixed(1)}" fill="#f8fafc" font-size="6.4" font-weight="600" font-family="${PID_FONT}" text-anchor="middle">${escapeXml(labelText)}</text>`
    : "";

  return `
    <g class="isa-instrument-group" data-isa-tag="${escapeXml(tagCode)}-${escapeXml(loopNum)}" data-isa-mount="${mount}">
      <title>${escapeXml(tagCode)}-${escapeXml(loopNum)} (${mount.toUpperCase()}): ${escapeXml(labelText)}</title>
      ${tap2Svg}
      ${shapeSvg}
      <text x="${cx}" y="${cy - 2}" fill="${color}" font-size="6.5" font-weight="700" font-family="${PID_FONT}" text-anchor="middle">${escapeXml(tagCode)}</text>
      <text x="${cx}" y="${cy + 7.2}" fill="#cbd5e1" font-size="5.9" font-weight="600" font-family="${PID_FONT}" text-anchor="middle">${escapeXml(loopNum)}</text>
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
  r = 8,
  showFlanges = false,
}) {
  const h = r * 0.72;
  const body =
    orientation === "v"
      ? `<polygon points="${(cx - h).toFixed(1)},${(cy - r).toFixed(1)} ${(cx + h).toFixed(1)},${(cy - r).toFixed(1)} ${cx},${cy}" fill="${PID_BG}" stroke="${color}" stroke-width="1.35" />
         <polygon points="${(cx - h).toFixed(1)},${(cy + r).toFixed(1)} ${(cx + h).toFixed(1)},${(cy + r).toFixed(1)} ${cx},${cy}" fill="${PID_BG}" stroke="${color}" stroke-width="1.35" />`
      : `<polygon points="${(cx - r).toFixed(1)},${(cy - h).toFixed(1)} ${(cx - r).toFixed(1)},${(cy + h).toFixed(1)} ${cx},${cy}" fill="${PID_BG}" stroke="${color}" stroke-width="1.35" />
         <polygon points="${(cx + r).toFixed(1)},${(cy - h).toFixed(1)} ${(cx + r).toFixed(1)},${(cy + h).toFixed(1)} ${cx},${cy}" fill="${PID_BG}" stroke="${color}" stroke-width="1.35" />`;

  let seat = "";
  if (type === "ball") {
    seat = `<circle cx="${cx}" cy="${cy}" r="${(r * 0.34).toFixed(1)}" fill="${PID_BG}" stroke="${color}" stroke-width="1.2" />`;
  } else if (type === "globe" || type === "control") {
    seat = `<circle cx="${cx}" cy="${cy}" r="${(r * 0.28).toFixed(1)}" fill="${color}" />`;
  }

  let act = "";
  if (orientation === "v") {
    if (actuator === "pneumatic") {
      act = `<line x1="${cx}" y1="${cy}" x2="${cx + r + 3}" y2="${cy}" stroke="${color}" stroke-width="1.2" />
             <path d="M ${cx + r + 3} ${cy - 5.5} A 5 5.5 0 0 1 ${cx + r + 3} ${cy + 5.5} Z" fill="${PID_BG}" stroke="${color}" stroke-width="1.2" />`;
    } else if (actuator === "hydraulic") {
      act = `<line x1="${cx}" y1="${cy}" x2="${cx + r + 2}" y2="${cy}" stroke="${color}" stroke-width="1.2" />
             <rect x="${cx + r + 2}" y="${cy - 4.5}" width="9" height="9" rx="1" fill="${PID_BG}" stroke="${color}" stroke-width="1.1" />
             <text x="${cx + r + 6.5}" y="${cy + 2.1}" fill="${color}" font-size="5.4" font-weight="700" font-family="${PID_FONT}" text-anchor="middle">H</text>`;
    } else if (actuator === "manual") {
      act = `<line x1="${cx}" y1="${cy}" x2="${cx + r + 3}" y2="${cy}" stroke="${color}" stroke-width="1.1" />
             <line x1="${cx + r + 3}" y1="${cy - 4}" x2="${cx + r + 3}" y2="${cy + 4}" stroke="${color}" stroke-width="1.5" />`;
    }
  } else if (actuator === "pneumatic") {
    act = `<line x1="${cx}" y1="${cy}" x2="${cx}" y2="${cy - r - 3}" stroke="${color}" stroke-width="1.25" />
           <path d="M ${cx - 5.5} ${cy - r - 3} A 5.5 4.8 0 0 1 ${cx + 5.5} ${cy - r - 3} Z" fill="${PID_BG}" stroke="${color}" stroke-width="1.25" />`;
  } else if (actuator === "mov") {
    act = `<line x1="${cx}" y1="${cy}" x2="${cx}" y2="${cy - r - 2}" stroke="${color}" stroke-width="1.25" />
           <circle cx="${cx}" cy="${cy - r - 6.5}" r="4.6" fill="${PID_BG}" stroke="${color}" stroke-width="1.15" />
           <text x="${cx}" y="${cy - r - 4.4}" fill="${color}" font-size="5.8" font-weight="700" font-family="${PID_FONT}" text-anchor="middle">M</text>`;
  } else if (actuator === "hydraulic") {
    act = `<line x1="${cx}" y1="${cy}" x2="${cx}" y2="${cy - r - 2}" stroke="${color}" stroke-width="1.25" />
           <rect x="${cx - 5}" y="${cy - r - 10.5}" width="10" height="8.5" rx="1" fill="${PID_BG}" stroke="${color}" stroke-width="1.15" />
           <text x="${cx}" y="${cy - r - 4.2}" fill="${color}" font-size="5.6" font-weight="700" font-family="${PID_FONT}" text-anchor="middle">H</text>`;
  } else if (actuator === "none") {
    act = "";
  } else {
    act = `<line x1="${cx}" y1="${cy}" x2="${cx}" y2="${cy - r - 3}" stroke="${color}" stroke-width="1.1" />
           <line x1="${cx - 4}" y1="${cy - r - 3}" x2="${cx + 4}" y2="${cy - r - 3}" stroke="${color}" stroke-width="1.5" />`;
  }

  const flanges = showFlanges
    ? orientation === "v"
      ? renderFlange(cx, cy - r - 2, "v", color, 4.5) + renderFlange(cx, cy + r + 2, "v", color, 4.5)
      : renderFlange(cx - r - 2, cy, "h", color, 4.5) + renderFlange(cx + r + 2, cy, "h", color, 4.5)
    : "";

  let label = "";
  if (tag) {
    const labelStr = fail ? `${tag} (${fail})` : tag;
    if (labelPos === "right") {
      label = `<text x="${cx + r + 14}" y="${cy + 2.4}" fill="${color}" font-size="6.1" font-weight="700" font-family="${PID_FONT}" text-anchor="start">${escapeXml(labelStr)}</text>`;
    } else if (labelPos === "left") {
      label = `<text x="${cx - r - 6}" y="${cy + 2.4}" fill="${color}" font-size="6.1" font-weight="700" font-family="${PID_FONT}" text-anchor="end">${escapeXml(labelStr)}</text>`;
    } else {
      const ly = labelPos === "top" ? cy - r - 15 : cy + r + 10;
      label = `<text x="${cx}" y="${ly}" fill="${color}" font-size="6.1" font-weight="700" font-family="${PID_FONT}" text-anchor="middle">${escapeXml(labelStr)}</text>`;
    }
  }

  return `<g class="iso-valve">${flanges}${body}${seat}${act}${label}</g>`;
}

/** ISO 10628-2 non-slam check valve (filled triangle + stop bar). */
export function renderIsoCheckValve({ cx, cy, dir = "right", color = "#ef4444", size = 6.2 }) {
  if (dir === "left") {
    return `<g class="iso-check-valve">
      <polygon points="${cx + size},${cy - size} ${cx + size},${cy + size} ${cx - size},${cy}" fill="${PID_BG}" stroke="${color}" stroke-width="1.35" />
      <line x1="${cx - size}" y1="${cy - size}" x2="${cx - size}" y2="${cy + size}" stroke="${color}" stroke-width="2" />
    </g>`;
  }
  return `<g class="iso-check-valve">
    <polygon points="${cx - size},${cy - size} ${cx - size},${cy + size} ${cx + size},${cy}" fill="${PID_BG}" stroke="${color}" stroke-width="1.35" />
    <line x1="${cx + size}" y1="${cy - size}" x2="${cx + size}" y2="${cy + size}" stroke="${color}" stroke-width="2" />
  </g>`;
}

/** 90-degree angle spring-loaded PSV (ISO 10628-2 / API 520) with mandatory LO upstream block valve. */
export function renderIsoPsv({ cx, cy, color = "#dc2626", tag = "PSV-101", setText = "", showLoValve = true }) {
  const loValve = showLoValve
    ? renderIsoValve({ cx, cy: cy + 20, orientation: "v", type: "ball", actuator: "manual", color: "#f87171", r: 5.5 }) +
      `<text x="${cx - 10}" y="${cy + 22}" fill="#fca5a5" font-size="5.3" font-weight="700" font-family="${PID_FONT}" text-anchor="end">LO</text>`
    : "";
  return `<g class="iso-psv">
    ${loValve}
    <polygon points="${cx - 6.5},${cy + 7.5} ${cx + 6.5},${cy + 7.5} ${cx},${cy}" fill="${PID_BG}" stroke="${color}" stroke-width="1.35" />
    <polygon points="${cx + 7.5},${cy - 6.5} ${cx + 7.5},${cy + 6.5} ${cx},${cy}" fill="${PID_BG}" stroke="${color}" stroke-width="1.35" />
    <path d="M ${cx} ${cy} L ${cx} ${cy - 7} L ${cx - 3.8} ${cy - 10} L ${cx + 3.8} ${cy - 13} L ${cx - 3.8} ${cy - 16} L ${cx + 3.8} ${cy - 19} L ${cx} ${cy - 22}" fill="none" stroke="${color}" stroke-width="1.2" />
    <line x1="${cx - 4}" y1="${cy - 22}" x2="${cx + 4}" y2="${cy - 22}" stroke="${color}" stroke-width="1.4" />
    <text x="${cx - 10}" y="${cy - 12}" fill="${color}" font-size="5.9" font-weight="700" font-family="${PID_FONT}" text-anchor="end">${escapeXml(tag)}</text>
    ${setText ? `<text x="${cx - 10}" y="${cy - 3}" fill="#fca5a5" font-size="5.4" font-family="${PID_FONT}" text-anchor="end">${escapeXml(setText)}</text>` : ""}
  </g>`;
}

/** ISO 10628-2 centrifugal compressor: trapezoid tapering from suction (left, wide) to discharge (right, narrow). */
export function renderIsoCompressor({ x, y, width = 44, height = 34, tag = "CMP-1", isSpare = false }) {
  const stroke = isSpare ? "#94a3b8" : "#38bdf8";
  const topY = y - height / 2;
  const botY = y + height / 2;
  const inset = Math.round(height * 0.24);
  return `<g class="iso-compressor">
    <polygon points="${x},${topY} ${x + width},${topY + inset} ${x + width},${botY - inset} ${x},${botY}" fill="#0f2547" stroke="${stroke}" stroke-width="1.7" />
    <line x1="${x + 6}" y1="${topY + 4}" x2="${x + 6}" y2="${botY - 4}" stroke="${stroke}" stroke-width="0.9" opacity="0.5" />
    <line x1="${x + width - 6}" y1="${topY + inset + 2}" x2="${x + width - 6}" y2="${botY - inset - 2}" stroke="${stroke}" stroke-width="0.9" opacity="0.5" />
    <text x="${x + width / 2}" y="${y + 2.4}" fill="#f8fafc" font-size="6.7" font-weight="700" font-family="${PID_FONT}" text-anchor="middle">${escapeXml(tag)}</text>
  </g>`;
}

/** ISO 10628-2 diverging gas turbine driver trapezoid with coupling, intake arrow, and exhaust stack. */
export function renderIsoGasTurbine({ x, y, width = 62, height = 34, tag = "GT-1", powerText = "", statusText = "", isSpare = false }) {
  const stroke = isSpare ? "#94a3b8" : "#f59e0b";
  const inset = 6;
  const topY = y - height / 2;
  const botY = y + height / 2;
  return `<g class="iso-gas-turbine">
    <polygon points="${x},${topY + inset} ${x + width},${topY} ${x + width},${botY} ${x},${botY - inset}" fill="#3b1d06" stroke="${stroke}" stroke-width="1.6" />
    <line x1="${x + width - 10}" y1="${topY}" x2="${x + width - 10}" y2="${topY - 9}" stroke="${stroke}" stroke-width="1.6" />
    <line x1="${x + width - 14}" y1="${topY - 9}" x2="${x + width - 6}" y2="${topY - 9}" stroke="${stroke}" stroke-width="1.4" />
    <text x="${x + width / 2 + 2}" y="${y - 1}" fill="#fef3c7" font-size="6.8" font-weight="700" font-family="${PID_FONT}" text-anchor="middle">${escapeXml(tag)}</text>
    ${powerText ? `<text x="${x + width / 2 + 2}" y="${y + 8.5}" fill="#fde68a" font-size="5.3" font-family="${PID_FONT}" text-anchor="middle">${escapeXml(powerText)}</text>` : ""}
    ${statusText ? `<text x="${x + width / 2 - 4}" y="${topY - 4}" fill="${isSpare ? "#94a3b8" : "#34d399"}" font-size="5.3" font-weight="700" font-family="${PID_FONT}" text-anchor="middle">${escapeXml(statusText)}</text>` : ""}
  </g>`;
}

/** Concentric reducer symbol (ISO 10628-2). */
export function renderIsoReducer({ cx, cy, sizeText = "", color = "#38bdf8" }) {
  return `<g class="iso-reducer">
    <polygon points="${cx - 7},${cy - 6} ${cx + 7},${cy - 3.5} ${cx + 7},${cy + 3.5} ${cx - 7},${cy + 6}" fill="${PID_BG}" stroke="${color}" stroke-width="1.2" />
    ${sizeText ? `<text x="${cx}" y="${cy + 14}" fill="${color}" font-size="5.4" font-family="${PID_FONT}" text-anchor="middle">${escapeXml(sizeText)}</text>` : ""}
  </g>`;
}

/** Horizontal PIG Trap (Receiver/Launcher) with major/minor barrel, QOC door, and XI signaler. */
export function renderIsoPigTrap({ cx, cy, barrelText = "", tag = "PIG-R", dir = "right", color = "#0ea5e9" }) {
  const isR = dir === "right";
  const doorX = isR ? cx + 32 : cx - 32;
  const redX = isR ? cx - 22 : cx + 10;
  const barX = isR ? cx - 10 : cx - 32;
  const body = isR
    ? `<rect x="${cx - 34}" y="${cy - 10}" width="11" height="20" rx="1" fill="#1e293b" stroke="${color}" stroke-width="1.4" />
       <polygon points="${cx - 23},${cy - 10} ${cx - 12},${cy - 16} ${cx - 12},${cy + 16} ${cx - 23},${cy + 10}" fill="#1e293b" stroke="${color}" stroke-width="1.4" />
       <rect x="${cx - 12}" y="${cy - 16}" width="44" height="32" rx="3" fill="#1e293b" stroke="${color}" stroke-width="1.6" />
       <line x1="${cx + 32}" y1="${cy - 18}" x2="${cx + 32}" y2="${cy + 18}" stroke="${color}" stroke-width="2.4" />
       <line x1="${cx + 35}" y1="${cy - 12}" x2="${cx + 35}" y2="${cy + 12}" stroke="#fbbf24" stroke-width="1.6" />`
    : `<rect x="${cx + 23}" y="${cy - 10}" width="11" height="20" rx="1" fill="#1e293b" stroke="${color}" stroke-width="1.4" />
       <polygon points="${cx + 23},${cy - 10} ${cx + 12},${cy - 16} ${cx + 12},${cy + 16} ${cx + 23},${cy + 10}" fill="#1e293b" stroke="${color}" stroke-width="1.4" />
       <rect x="${cx - 32}" y="${cy - 16}" width="44" height="32" rx="3" fill="#1e293b" stroke="${color}" stroke-width="1.6" />
       <line x1="${cx - 32}" y1="${cy - 18}" x2="${cx - 32}" y2="${cy + 18}" stroke="${color}" stroke-width="2.4" />
       <line x1="${cx - 35}" y1="${cy - 12}" x2="${cx - 35}" y2="${cy + 12}" stroke="#fbbf24" stroke-width="1.6" />`;

  const sigX = isR ? cx + 12 : cx - 12;
  const textX = isR ? cx + 10 : cx - 10;
  const shortBarrel = String(barrelText || "").replace(/\s*Class\s*/i, " #");
  return `<g class="iso-pig-trap">
    ${body}
    <line x1="${sigX}" y1="${cy - 16}" x2="${sigX}" y2="${cy - 25}" stroke="${color}" stroke-width="1.1" />
    <polygon points="${sigX},${cy - 25} ${sigX + 8},${cy - 28} ${sigX},${cy - 31}" fill="#fbbf24" stroke="#f59e0b" stroke-width="0.6" />
    <text x="${textX}" y="${cy - 1}" fill="#f8fafc" font-size="6.8" font-weight="700" font-family="${PID_FONT}" text-anchor="middle">${escapeXml(tag)}</text>
    <text x="${textX}" y="${cy + 9}" fill="#cbd5e1" font-size="4.4" font-family="${PID_FONT}" text-anchor="middle">${escapeXml(shortBarrel)}</text>
    <title>${escapeXml(tag)} (${escapeXml(barrelText)}) door=${doorX} red=${redX} bar=${barX}</title>
  </g>`;
}

/** Vertical flanged multi-cyclone separator vessel (MFS) with elliptical head & condensate boot. */
export function renderIsoCyclone({ cx, cy, tag = "S-1", bootTag = "ET", isSpare = false }) {
  const stroke = isSpare ? "#94a3b8" : "#0ea5e9";
  return `<g class="iso-cyclone">
    <path d="M ${cx - 17} ${cy - 19} Q ${cx} ${cy - 31} ${cx + 17} ${cy - 19}" fill="#17253b" stroke="${stroke}" stroke-width="1.5" />
    <rect x="${cx - 17}" y="${cy - 19}" width="34" height="25" fill="#17253b" stroke="${stroke}" stroke-width="1.5" />
    <polygon points="${cx - 17},${cy + 6} ${cx + 17},${cy + 6} ${cx + 7},${cy + 18} ${cx - 7},${cy + 18}" fill="#17253b" stroke="${stroke}" stroke-width="1.5" />
    <line x1="${cx - 14}" y1="${cy - 12}" x2="${cx + 14}" y2="${cy - 12}" stroke="${stroke}" stroke-width="0.8" stroke-dasharray="2 2" opacity="0.7" />
    <rect x="${cx - 9}" y="${cy + 18}" width="18" height="10" rx="2" fill="#0f172a" stroke="#f97316" stroke-width="1.15" />
    <text x="${cx}" y="${cy - 1}" fill="#f8fafc" font-size="6.8" font-weight="700" font-family="${PID_FONT}" text-anchor="middle">${escapeXml(tag)}</text>
    <text x="${cx}" y="${cy + 25.3}" fill="#fdba74" font-size="4.8" font-family="${PID_FONT}" text-anchor="middle">${escapeXml(bootTag)}</text>
  </g>`;
}

/** Horizontal flanged cartridge coalescing filter vessel (CFS) with QOC door & sump boot. */
export function renderIsoFilter({ cx, cy, tag = "F-1", bootTag = "BF", isSpare = false }) {
  const stroke = isSpare ? "#94a3b8" : "#3b82f6";
  return `<g class="iso-filter">
    <path d="M ${cx - 21} ${cy - 14} Q ${cx - 28} ${cy - 3} ${cx - 21} ${cy + 8}" fill="#17253b" stroke="${stroke}" stroke-width="1.5" />
    <path d="M ${cx + 21} ${cy - 14} Q ${cx + 28} ${cy - 3} ${cx + 21} ${cy + 8}" fill="#17253b" stroke="${stroke}" stroke-width="1.5" />
    <rect x="${cx - 21}" y="${cy - 14}" width="42" height="22" fill="#17253b" stroke="${stroke}" stroke-width="1.5" />
    <line x1="${cx - 17}" y1="${cy - 15}" x2="${cx - 17}" y2="${cy + 9}" stroke="#fbbf24" stroke-width="1.7" />
    <line x1="${cx - 10}" y1="${cy - 11}" x2="${cx - 10}" y2="${cy + 5}" stroke="#60a5fa" stroke-width="1" stroke-dasharray="2 2" opacity="0.65" />
    <line x1="${cx + 12}" y1="${cy - 11}" x2="${cx + 12}" y2="${cy + 5}" stroke="#60a5fa" stroke-width="1" stroke-dasharray="2 2" opacity="0.65" />
    <rect x="${cx - 10}" y="${cy + 8}" width="20" height="9" rx="2" fill="#0f172a" stroke="#f97316" stroke-width="1.1" />
    <text x="${cx + 1}" y="${cy - 1}" fill="#f8fafc" font-size="6.7" font-weight="700" font-family="${PID_FONT}" text-anchor="middle">${escapeXml(tag)}</text>
    <text x="${cx}" y="${cy + 14.5}" fill="#fdba74" font-size="4.8" font-family="${PID_FONT}" text-anchor="middle">${escapeXml(bootTag)}</text>
  </g>`;
}

/** Flanged ultrasonic flow meter spool with dual acoustic chords. */
export function renderIsoUsmMeter({ cx, cy, tag = "FE-401", color = "#38bdf8" }) {
  return `<g class="iso-usm">
    ${renderFlange(cx - 24, cy, "h", color, 10)}
    ${renderFlange(cx + 24, cy, "h", color, 10)}
    <rect x="${cx - 22}" y="${cy - 13}" width="44" height="26" rx="2" fill="#0f172a" stroke="${color}" stroke-width="1.6" />
    <line x1="${cx - 14}" y1="${cy - 11}" x2="${cx + 14}" y2="${cy + 11}" stroke="${color}" stroke-width="0.9" stroke-dasharray="2 1.5" opacity="0.85" />
    <line x1="${cx - 14}" y1="${cy + 11}" x2="${cx + 14}" y2="${cy - 11}" stroke="${color}" stroke-width="0.9" stroke-dasharray="2 1.5" opacity="0.85" />
    <rect x="${cx - 14}" y="${cy - 5.5}" width="28" height="11" rx="1.5" fill="#0b1120" />
    <text x="${cx}" y="${cy + 2.4}" fill="${color}" font-size="6.5" font-weight="700" font-family="${PID_FONT}" text-anchor="middle">${escapeXml(tag)}</text>
  </g>`;
}

/** Horizontal condensate knockout drum with dished heads, flame arrestor, and level bridle. */
export function renderIsoCondensateDrum({ x, y, w = 210, h = 42, title = "", subtitle = "" }) {
  const cy = y + h / 2;
  const faX = x + w - 26;
  return `<g class="iso-drum">
    <path d="M ${x + 12} ${y} Q ${x - 6} ${cy} ${x + 12} ${y + h}" fill="#17253b" stroke="#b45309" stroke-width="1.6" />
    <path d="M ${x + w - 12} ${y} Q ${x + w + 6} ${cy} ${x + w - 12} ${y + h}" fill="#17253b" stroke="#b45309" stroke-width="1.6" />
    <rect x="${x + 12}" y="${y}" width="${w - 24}" height="${h}" fill="#17253b" stroke="#b45309" stroke-width="1.6" />
    <!-- Top vent + Flame Arrestor -->
    <line x1="${faX}" y1="${y}" x2="${faX}" y2="${y - 12}" stroke="#fbbf24" stroke-width="1.2" />
    <rect x="${faX - 8}" y="${y - 19}" width="16" height="7" rx="1" fill="#0f172a" stroke="#fbbf24" stroke-width="1.1" />
    <line x1="${faX - 5}" y1="${y - 19}" x2="${faX - 5}" y2="${y - 12}" stroke="#fbbf24" stroke-width="0.9" />
    <line x1="${faX}" y1="${y - 19}" x2="${faX}" y2="${y - 12}" stroke="#fbbf24" stroke-width="0.9" />
    <line x1="${faX + 5}" y1="${y - 19}" x2="${faX + 5}" y2="${y - 12}" stroke="#fbbf24" stroke-width="0.9" />
    <!-- Side Level Bridle (LG-101) -->
    <line x1="${x + 8}" y1="${y + 10}" x2="${x - 8}" y2="${y + 10}" stroke="#38bdf8" stroke-width="1" />
    <line x1="${x + 8}" y1="${y + h - 10}" x2="${x - 8}" y2="${y + h - 10}" stroke="#38bdf8" stroke-width="1" />
    <line x1="${x - 8}" y1="${y + 10}" x2="${x - 8}" y2="${y + h - 10}" stroke="#38bdf8" stroke-width="1.8" />
    <text x="${x + w / 2}" y="${y + 17}" fill="#fef3c7" font-size="7.1" font-weight="700" font-family="${PID_FONT}" text-anchor="middle">${escapeXml(title)}</text>
    <text x="${x + w / 2}" y="${y + 30}" fill="#fbbf24" font-size="5.8" font-family="${PID_FONT}" text-anchor="middle">${escapeXml(subtitle)}</text>
  </g>`;
}

/** Vertical flare / atmospheric vent stack symbol. */
export function renderIsoFlareStack({ cx, topY, botY, tag = "FL-101" }) {
  return `<g class="iso-flare">
    <polygon points="${cx - 5},${botY} ${cx + 5},${botY} ${cx + 3},${topY} ${cx - 3},${topY}" fill="#1e293b" stroke="#fb7185" stroke-width="1.4" />
    <line x1="${cx - 8}" y1="${botY}" x2="${cx + 8}" y2="${botY}" stroke="#fb7185" stroke-width="2" />
    <polygon points="${cx},${topY - 14} ${cx - 5},${topY - 2} ${cx + 5},${topY - 2}" fill="#f97316" stroke="#fde047" stroke-width="0.9" />
    <text x="${cx + 12}" y="${topY + 6}" fill="#fb7185" font-size="6.4" font-weight="700" font-family="${PID_FONT}" text-anchor="start">${escapeXml(tag)}</text>
  </g>`;
}

/** ANSI Piping Class spec-break flag (e.g., CL600 | CL900) seated cleanly on a pipe. */
export function renderSpecBreak({ x, y, leftClass = "CL600", rightClass = "CL900" }) {
  return `<g class="pid-spec-break">
    <line x1="${x}" y1="${y - 9}" x2="${x}" y2="${y + 9}" stroke="#fbbf24" stroke-width="1.6" stroke-dasharray="2.5 1.5" />
    <rect x="${x - 24}" y="${y - 18}" width="21" height="8" rx="1.5" fill="${PID_BG}" />
    <rect x="${x + 3}" y="${y - 18}" width="21" height="8" rx="1.5" fill="${PID_BG}" />
    <text x="${x - 3}" y="${y - 12}" fill="#fbbf24" font-size="5.3" font-weight="700" font-family="${PID_FONT}" text-anchor="end">${escapeXml(leftClass)}</text>
    <text x="${x + 3}" y="${y - 12}" fill="#f87171" font-size="5.3" font-weight="700" font-family="${PID_FONT}" text-anchor="start">${escapeXml(rightClass)}</text>
  </g>`;
}
