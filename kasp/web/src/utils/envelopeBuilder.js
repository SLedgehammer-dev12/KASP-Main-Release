/**
 * Client-side API 617 / ASME PTC-10 Operating Envelope & Anti-Surge Curve Builder.
 * Mirrors chart_data_builder.build_operating_envelope_data so switching selected
 * turbine units updates both KPI tables and Plotly charts instantaneously.
 */

const SPEEDS = [
  { ratio: 1.05, label: "105% N (MCS / Maksimum Sürekli)", color: "#0369a1", width: 2 },
  { ratio: 1.00, label: "100% N (Tasarım / Nominal Devir)", color: "#0284c7", width: 3 },
  { ratio: 0.90, label: "90% N (Kısmi Yük)", color: "#0ea5e9", width: 1.5 },
  { ratio: 0.80, label: "80% N (Düşük Devir)", color: "#38bdf8", width: 1.5 },
  { ratio: 0.70, label: "70% N (Minimum Devir)", color: "#7dd3fc", width: 1.5 },
];

export function getTurbineUnitKey(unit) {
  if (!unit || typeof unit !== "object") return "";
  const mfr = String(unit.manufacturer || "Genel").trim();
  const model = String(unit.model || unit.name || "Türbin").trim();
  return `${mfr}::${model}`;
}

export function buildUnitOperatingEnvelope(baseEnvelope, unit = null, results = null) {
  const baseOp = baseEnvelope?.operating_point || {};
  const res = results || {};

  let qAcmh = Number(baseOp.q_acmh || res.inlet_vol_flow_acmh_per_unit || 0);
  const rhoIn = Number(res.rho_in || res.inlet_properties?.rho || 0);
  if (!(qAcmh > 0)) {
    const rhoEff = rhoIn > 0 ? rhoIn : 35.0;
    const massFlow = Number(res.mass_flow_per_unit_kgs || 25.0);
    qAcmh = massFlow > 0 ? (massFlow / rhoEff) * 3600.0 : 25000.0;
  }
  if (!(qAcmh > 0)) qAcmh = 25000.0;

  let headKj = Number(baseOp.head_kj_kg || res.head_kj_kg || res.head_total_kj_kg || 65.0);
  if (!(headKj > 0)) headKj = 65.0;

  let pr = Number(baseOp.pr || res.compression_ratio || res.pr || 1.65);
  if (!(pr > 0)) pr = 1.65;

  const numUnits = Math.max(1, parseInt(baseOp.num_units || res.num_units || 1, 10) || 1);
  const activeUnit = unit && typeof unit === "object" ? unit : null;
  const turbineModel = activeUnit
    ? String(activeUnit.model || activeUnit.name || "Gaz Türbini")
    : String(baseOp.turbine_model || "Standart Sürücü");
  const turbineMfr = activeUnit
    ? String(activeUnit.manufacturer || "")
    : String(baseOp.turbine_manufacturer || "");

  let surgeRatio = 0.68;
  let chokeRatio = 1.34;
  let basis = "parametric";

  if (activeUnit) {
    let sfAcmh = Number(activeUnit.surge_flow_acmh || 0);
    let swAcmh = Number(activeUnit.stonewall_flow_acmh || 0);
    if (!(sfAcmh > 0) && Number(activeUnit.surge_flow_kgs || 0) > 0 && rhoIn > 0) {
      sfAcmh = (Number(activeUnit.surge_flow_kgs) / rhoIn) * 3600.0;
    }
    if (!(swAcmh > 0) && Number(activeUnit.stonewall_flow_kgs || 0) > 0 && rhoIn > 0) {
      swAcmh = (Number(activeUnit.stonewall_flow_kgs) / rhoIn) * 3600.0;
    }
    if (!(sfAcmh > 0) && activeUnit.surge_margin_pct !== null && activeUnit.surge_margin_pct !== undefined) {
      const smRaw = Number(activeUnit.surge_margin_pct);
      if (Number.isFinite(smRaw) && smRaw > -90) {
        sfAcmh = qAcmh / (1.0 + smRaw / 100.0);
      }
    }
    if (!(swAcmh > 0) && activeUnit.stonewall_margin_pct !== null && activeUnit.stonewall_margin_pct !== undefined) {
      const swRaw = Number(activeUnit.stonewall_margin_pct);
      if (Number.isFinite(swRaw) && swRaw > -90) {
        swAcmh = qAcmh * (1.0 + swRaw / 100.0);
      }
    }

    if (sfAcmh > 0 && swAcmh > sfAcmh && qAcmh > 0) {
      const candSr = sfAcmh / qAcmh;
      const candCr = swAcmh / qAcmh;
      if (candSr >= 0.05 && candSr <= 1.50 && candCr > candSr + 0.10) {
        surgeRatio = candSr;
        chokeRatio = candCr;
        basis = "oem";
      }
    }
  }

  const traces = [];
  const surgeQ = [];
  const surgeH = [];
  const asclQ = [];
  const asclH = [];
  const chokeQ = [];
  const chokeH = [];

  for (const sp of SPEEDS) {
    const s = sp.ratio;
    const qSurgeS = Math.round(surgeRatio * qAcmh * s * 10) / 10;
    const qChokeS = Math.round(chokeRatio * qAcmh * s * 10) / 10;
    const qCurve = [];
    for (let i = 0; i < 25; i++) {
      qCurve.push(Math.round((qSurgeS + (qChokeS - qSurgeS) * (i / 24.0)) * 10) / 10);
    }

    const hShutoff = 1.18 * headKj * (s * s);
    const hDrop = 0.36 * headKj * (s * s);
    const span = Math.max(1.0, qChokeS - qSurgeS);
    const hCurve = qCurve.map((q) => {
      const frac = Math.max(0.0, (q - qSurgeS) / span);
      return Math.round((hShutoff - hDrop * Math.pow(frac, 1.82)) * 100) / 100;
    });

    traces.push({
      x: qCurve,
      y: hCurve,
      mode: "lines",
      name: sp.label,
      line: { color: sp.color, width: sp.width },
      hovertemplate: `${sp.label}<br>Debi: %{x:,.0f} ACMH<br>Head: %{y:.2f} kJ/kg<extra></extra>`,
    });

    surgeQ.push(qSurgeS);
    surgeH.push(hCurve[0]);
    asclQ.push(Math.round(qSurgeS * 1.10 * 10) / 10);
    asclH.push(hCurve[0]);
    chokeQ.push(qChokeS);
    chokeH.push(hCurve[hCurve.length - 1]);
  }

  traces.push({
    x: surgeQ,
    y: surgeH,
    mode: "lines+markers",
    name: "Surge Sınır Hattı (SLL - Dalgalanma Sınırı)",
    line: { color: "#ef4444", width: 3, dash: "solid" },
    marker: { size: 6, color: "#ef4444", symbol: "diamond" },
    hovertemplate: "<b>SURGE SINIR HATTI (SLL)</b><br>Kritik Minimum Debi: %{x:,.0f} ACMH<br>Head: %{y:.2f} kJ/kg<extra></extra>",
  });

  traces.push({
    x: asclQ,
    y: asclH,
    mode: "lines",
    name: "Anti-Surge Kontrol Hattı (ASCL - +%10 Marj)",
    line: { color: "#f59e0b", width: 2.5, dash: "dash" },
    hovertemplate: "<b>ANTİ-SURGE KONTROL HATTI (ASCL)</b><br>Vana Modülasyon Başlangıcı: %{x:,.0f} ACMH<br>Head: %{y:.2f} kJ/kg<extra></extra>",
  });

  traces.push({
    x: chokeQ,
    y: chokeH,
    mode: "lines+markers",
    name: "Boğulma / Choke Hattı (Stonewall Sınırı)",
    line: { color: "#8b5cf6", width: 2, dash: "dot" },
    marker: { size: 5, color: "#8b5cf6", symbol: "circle" },
    hovertemplate: "<b>BOĞULMA HATTI (STONEWALL)</b><br>Maksimum Boğulma Debisi: %{x:,.0f} ACMH<br>Head: %{y:.2f} kJ/kg<extra></extra>",
  });

  const surgeFlowAcmh = Math.round(surgeRatio * qAcmh * 10) / 10;
  const asclFlowAcmh = Math.round(surgeFlowAcmh * 1.10 * 10) / 10;
  const stonewallFlowAcmh = Math.round(chokeRatio * qAcmh * 10) / 10;
  const surgeMarginPct = Math.round((((qAcmh - surgeRatio * qAcmh) / (surgeRatio * qAcmh)) * 100.0) * 10) / 10;
  const chokeMarginPct = Math.round((((chokeRatio * qAcmh - qAcmh) / qAcmh) * 100.0) * 10) / 10;
  const opQ = Math.round(qAcmh * 10) / 10;
  const opHead = Math.round(headKj * 100) / 100;
  const isSafe = surgeMarginPct >= 10.0 && chokeMarginPct >= 5.0;

  traces.push({
    x: [opQ],
    y: [opHead],
    mode: "markers+text",
    name: "Mevcut Çalışma Noktası (Tasarım)",
    text: ["Çalışma Noktası"],
    textposition: "top right",
    textfont: { color: isSafe ? "#10b981" : "#ef4444", size: 11, family: "Inter, sans-serif" },
    marker: {
      size: 14,
      color: isSafe ? "#10b981" : "#ef4444",
      symbol: "circle",
      line: { color: "#FFFFFF", width: 2.5 },
    },
    hovertemplate:
      "<b>ÇALIŞMA NOKTASI (TASARIM)</b><br>" +
      `Debi: ${opQ.toLocaleString("tr-TR", { maximumFractionDigits: 1 })} ACMH<br>` +
      `Head: ${opHead.toFixed(2)} kJ/kg (PR=${pr.toFixed(2)})<br>` +
      `Surge Emniyet Marjı: ${surgeMarginPct >= 0 ? "+" : ""}%${surgeMarginPct.toFixed(1)}<br>` +
      `Choke Marjı: ${chokeMarginPct >= 0 ? "+" : ""}%${chokeMarginPct.toFixed(1)}<br>` +
      `Sürücü Türbin: ${turbineMfr ? `${turbineMfr} ` : ""}${turbineModel}<extra></extra>`,
  });

  return {
    title: baseEnvelope?.title || "Kompresör Aerodinamik Çalışma Zarfı & Anti-Surge Haritası (API 617)",
    x_label: baseEnvelope?.x_label || "Giriş Hacimsel Debisi Q [m³/h - ACMH]",
    y_label: baseEnvelope?.y_label || "Politropik Head H [kJ/kg]",
    operating_point: {
      q_acmh: opQ,
      head_kj_kg: opHead,
      pr: Math.round(pr * 100) / 100,
      surge_margin_pct: surgeMarginPct,
      choke_margin_pct: chokeMarginPct,
      surge_flow_acmh: surgeFlowAcmh,
      ascl_flow_acmh: asclFlowAcmh,
      stonewall_flow_acmh: stonewallFlowAcmh,
      basis,
      status: isSafe
        ? "Güvenli Çalışma Bölgesi (API 617 Uyumlu)"
        : "Zarf Sınır İhlali / Riskli Bölge (API 617)",
      turbine_model: turbineModel,
      turbine_manufacturer: turbineMfr,
      num_units: numUnits,
    },
    data: traces,
    layout: baseEnvelope?.layout || {
      title: {
        text: "<b>Kompresör Çalışma Zarfı & Anti-Surge Haritası</b> (API 617 / ASME PTC 10)",
        font: { size: 13 },
        x: 0.05,
      },
      xaxis: { title: "Giriş Hacimsel Debisi Q [m³/h - ACMH]", hoverformat: ",.0f" },
      yaxis: { title: "Politropik Head H [kJ/kg]", hoverformat: ".2f" },
      legend: { orientation: "h", yanchor: "bottom", y: 1.02, xanchor: "right", x: 1, font: { size: 9 } },
      hovermode: "closest",
    },
  };
}
