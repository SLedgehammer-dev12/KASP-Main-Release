/**
 * Station tab inputs: defaults taken from the design inputs, and the copy kept in the project
 * under `inputs.station_inputs`, so that a reopened project is calculated as it was saved.
 */

import {
  projectStore,
  computeInputsSignature,
  convertFlowWithMW,
  convertPressureToBarA,
  convertTempToC,
  sanitizeActiveGasComp,
  siteAmbientPressureKpa,
} from "./projectStore.js";

// Same unit menus as the design sidebar so station inputs stay familiar.
export const STATION_FLOW_UNITS = ["kg/s", "Sm³/h", "Nm³/h", "kg/h", "MMSCFD", "MMSCMD"];
export const STATION_PRESSURE_UNITS = ["bar(a)", "bar(g)", "kPa", "psi"];

export function stationProcessSignature(inputs) {
  return computeInputsSignature({
    flow: Number(inputs?.flow ?? inputs?.mass_flow),
    flow_unit: inputs?.flow_unit,
    p_in: Number(inputs?.p_in),
    p_in_unit: inputs?.p_in_unit,
    p_out: Number(inputs?.p_out),
    p_out_unit: inputs?.p_out_unit,
    t_in: Number(inputs?.t_in),
    t_in_unit: inputs?.t_in_unit,
    num_units: Number(inputs?.num_units),
    gas_comp: sanitizeActiveGasComp(inputs?.gas_comp),
    ambient_temp: Number(inputs?.ambient_temp),
    ambient_pressure: Number(inputs?.ambient_pressure),
    altitude: Number(inputs?.altitude),
  });
}

/** Flow, pressures, temperature and unit count of the design inputs in the units of the station tab. */
export function stationProcessValues(inputs) {
  const inp = inputs || {};
  const pAtm = siteAmbientPressureKpa(inp);
  const flow = Number(inp.flow ?? inp.mass_flow ?? 120.0) || 0;
  const kgs = flow > 0 ? convertFlowWithMW(flow, inp.flow_unit || "kg/s", "kg/s", inp.gas_comp) : 0;
  const round4 = (value) => Math.round(Number(value) * 10000) / 10000;
  return {
    mass_flow: Math.round(kgs * 1e6) / 1e6,
    p_in: round4(convertPressureToBarA(inp.p_in ?? 45.0, inp.p_in_unit || "bar(a)", pAtm) || 45.0),
    p_out: round4(convertPressureToBarA(inp.p_out ?? 75.0, inp.p_out_unit || "bar(a)", pAtm) || 75.0),
    t_in: Math.round(convertTempToC(inp.t_in ?? 25.0, inp.t_in_unit || "°C") * 10) / 10,
    comp_op_count: Number(inp.num_units || 0),
  };
}

export function defaultStationInputs(inputs) {
  const flowUnit = String(inputs?.flow_unit || "kg/s");
  const pinUnit = String(inputs?.p_in_unit || "bar(a)");
  const poutUnit = String(inputs?.p_out_unit || "bar(a)");
  return {
    ...stationProcessValues(inputs),
    mass_flow_unit: STATION_FLOW_UNITS.includes(flowUnit) ? flowUnit : "kg/s",
    p_in_unit: STATION_PRESSURE_UNITS.includes(pinUnit) ? pinUnit : "bar(a)",
    // Station panel shows discharge pressure in bar(g) by default (design keeps bar(a)).
    p_out_unit: STATION_PRESSURE_UNITS.includes(poutUnit) && poutUnit !== "bar(a)" ? poutUnit : "bar(g)",
    cyclone_op_count: 0,
    filter_op_count: 0,
    cooler_bays_count: 0,
    pipe_material: "API 5L X70",
    design_factor_F: 0.50,
    pipe_standard: "BOTAŞ",
    psl_level: "PSL2",
    max_velocity_ms: 20.0,
    suction_equiv_length_m: 120.0,
    discharge_equiv_length_m: 150.0,
    common_header_pipe_size: "",
    cyclone_inlet_pipe_size: "",
    cyclone_outlet_pipe_size: "",
    filter_inlet_pipe_size: "",
    filter_outlet_pipe_size: "",
    cooler_air_temp_c: "",
    cooler_max_outlet_temp_c: 45.0,
    // Safety valve sizing overrides; empty strings let the engine derive values from Design Tab.
    psv_set_pressure_bar: "",
    suction_design_pressure_bar: "",
    discharge_design_pressure_bar: "",
    psv_overpressure_pct: 10,
    psv_back_pressure_bar: "",
    psv_valve_type: "conventional",
    psv_count: 2,
    psv_duty_count: 1,
    esd_count: 2,
    esd_duty_count: 1,
    bdv_depressurization_time_min: 15,
    esd_hp_volume_m3: 50.0,
    esd_lp_volume_m3: 40.0,
  };
}

/** Station inputs of an opened project; a project saved without them gets the defaults. */
export function restoreStationInputs(inputs) {
  const restored = defaultStationInputs(inputs);
  const saved = inputs?.station_inputs;
  if (!saved || typeof saved !== "object") return restored;
  for (const [key, fallback] of Object.entries(restored)) {
    const value = saved[key];
    // The file can come from anyone and these values are written into form fields.
    const isNumber = typeof value === "number" && Number.isFinite(value);
    const isText = typeof value === "string" && !/[<>"'&]/.test(value);
    if (isNumber ? typeof fallback === "number" || fallback === "" : isText && typeof fallback === "string") {
      restored[key] = value;
    }
  }
  // Process values follow the design inputs when those were changed elsewhere, e.g. in the desktop app.
  if (saved.design_signature !== stationProcessSignature(inputs)) Object.assign(restored, stationProcessValues(inputs));
  return restored;
}

/** Keep the station inputs with the project; only a later change marks the project as unsaved. */
export function saveStationInputs(stationInputs) {
  const { inputs } = projectStore.getState();
  const next = { ...stationInputs, design_signature: stationProcessSignature(inputs) };
  const previous = inputs.station_inputs;
  if (previous && computeInputsSignature(previous) === computeInputsSignature(next)) return;
  projectStore.setState((s) => ({
    inputs: { ...s.inputs, station_inputs: next },
    hasUnsavedChanges: previous ? true : s.hasUnsavedChanges,
  }));
}
