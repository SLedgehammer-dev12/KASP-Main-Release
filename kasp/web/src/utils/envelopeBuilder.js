/**
 * Client-side operating envelope illustration.
 * Mirrors chart_data_builder.build_operating_envelope_data. No compressor map is entered
 * anywhere, so the curves are examples and no surge or choke margin is given.
 */

import { t } from "../i18n/locales.js";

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

export function buildUnitOperatingEnvelope(baseEnvelope, unit = null, results = null, lang = "tr") {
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
    : String(baseOp.turbine_model || "—");
  const turbineMfr = activeUnit
    ? String(activeUnit.manufacturer || "")
    : String(baseOp.turbine_manufacturer || "");

  const surgeRatio = 0.68;
  const chokeRatio = 1.34;
  const traces = [];
  const surgeQ = [];
  const surgeH = [];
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

    const hShutoff = 1.0964 * headKj * (s * s); // the 100 % curve passes through the operating point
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
    chokeQ.push(qChokeS);
    chokeH.push(hCurve[hCurve.length - 1]);
  }

  traces.push({
    x: surgeQ,
    y: surgeH,
    mode: "lines+markers",
    name: t("envelope_example_surge", lang),
    line: { color: "#ef4444", width: 3, dash: "solid" },
    marker: { size: 6, color: "#ef4444", symbol: "diamond" },
    hoverinfo: "skip",
  });

  traces.push({
    x: chokeQ,
    y: chokeH,
    mode: "lines+markers",
    name: t("envelope_example_choke", lang),
    line: { color: "#8b5cf6", width: 2, dash: "dot" },
    marker: { size: 5, color: "#8b5cf6", symbol: "circle" },
    hoverinfo: "skip",
  });

  const opQ = Math.round(qAcmh * 10) / 10;
  const opHead = Math.round(headKj * 100) / 100;

  traces.push({
    x: [opQ],
    y: [opHead],
    mode: "markers+text",
    name: "Mevcut Çalışma Noktası (Tasarım)",
    text: ["Çalışma Noktası"],
    textposition: "top right",
    textfont: { color: "#10b981", size: 11, family: "Inter, sans-serif" },
    marker: {
      size: 14,
      color: "#10b981",
      symbol: "circle",
      line: { color: "#FFFFFF", width: 2.5 },
    },
    hovertemplate:
      "<b>ÇALIŞMA NOKTASI (TASARIM)</b><br>" +
      `Debi: ${opQ.toLocaleString("tr-TR", { maximumFractionDigits: 1 })} ACMH<br>` +
      `Head: ${opHead.toFixed(2)} kJ/kg (PR=${pr.toFixed(2)})<br>` +
      `Sürücü Türbin: ${turbineMfr ? `${turbineMfr} ` : ""}${turbineModel}<extra></extra>`,
  });

  return {
    title: t("envelope_example_title", lang),
    x_label: baseEnvelope?.x_label || "Giriş Hacimsel Debisi Q [m³/h - ACMH]",
    y_label: baseEnvelope?.y_label || "Politropik Head H [kJ/kg]",
    operating_point: {
      q_acmh: opQ,
      head_kj_kg: opHead,
      pr: Math.round(pr * 100) / 100,
      surge_margin_pct: null,
      choke_margin_pct: null,
      basis: "illustration",
      status: t("envelope_no_map", lang),
      turbine_model: turbineModel,
      turbine_manufacturer: turbineMfr,
      num_units: numUnits,
    },
    data: traces,
    layout: {
      title: {
        text: `<b>${t("envelope_example_title", lang)}</b>`,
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

/** Saved projects can hold charts with invented turbines (no turbine fitted) or a surge axis. */
export function currentDerateChart(chart, units) {
  if (!chart || (units || []).length > 0) return chart;
  return { ...chart, data: (chart.data || []).slice(-1) };
}

/** An empty turbine list means "no fit" only when the selection really ran. */
export function noTurbineText(results, lang) {
  return t(results?.turbine_selection_failed ? "turbine_selection_failed" : "no_turbine_fits", lang);
}

export function currentRadarChart(chart) {
  const surge = (chart?.categories || []).indexOf("Surge Marjı");
  if (surge < 0) return chart;
  const drop = (list) => list.filter((_, i) => i !== surge);
  return {
    ...chart,
    categories: drop(chart.categories),
    series: (chart.series || []).map((s) => ({ ...s, values: drop(s.values || []) })),
  };
}
