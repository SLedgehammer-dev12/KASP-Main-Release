---
name: thermo-benchmark
description: >-
  KASP termodinamik ve istasyon hesaplama motorları için altın referans
  benchmark seti ve P0 doğruluk probu çalıştırıcısı. EOS, politropik yöntem,
  süperkritik faz, türbin saha derating ve adaptör sözleşmelerini denetler.
---

# KASP Thermo Benchmark

Termodinamik çekirdek (`kasp/core/`) ve istasyon/adaptör katmanındaki
(`kasp/services/`, `kasp/integrations/`) doğruluk değişikliklerinden önce ve
sonra çalıştırılan deterministik altın referans paketidir.

## Kullanım

```bash
# Temel ölçüm raporu (exit 0, tüm bulgular JSON olarak döner)
python3 .agents/skills/thermo-benchmark/scripts/run_benchmarks.py --report-only

# Kalite kapısı (başarısız vaka varsa exit 1)
python3 .agents/skills/thermo-benchmark/scripts/run_benchmarks.py

# Tek bir vaka çalıştır
python3 .agents/skills/thermo-benchmark/scripts/run_benchmarks.py --case lean_ng_pipeline
```

## Referans Vakalar (`references/golden_cases.json`)

1. `lean_ng_pipeline` — Fakir iletim doğal gazı (`45→75 bar(a)`, `20 °C`, `80 kg/s`, `η_p = 0.82`). CoolProp HEOS, PR, SRK, AGA8 ve Schultz vs RK45 tutarlılık eşiği.
2. `dense_high_p_ng` — Yoğun faz süperkritik doğal gaz (`110→180 bar(a)`, `35 °C`). Süperkritik tek fazın yanlış `CRITICAL` bayrağı üretmediğini ve yöntemler arası farkı denetler.
3. `sour_gas_co2_h2s` — Ekşi gaz (`CO2 %12`, `H2S %5`, `30→90 bar(a)`, `30 °C`). ISO 6976 LHV/Wobbe ve EOS yakınsamasını denetler.
4. `hydrogen_blend_15` — Hidrojen katkılı doğal gaz (`CH4 %85`, `H2 %15`, `40→70 bar(a)`, `20 °C`). ISO 6976 standart yoğunluk ve Wobbe indeksini doğrular.
5. `p0_coupling_probes` — Bilinen P0 hata probları:
   - `control_valve_nm3_sm3`: `ControlValveAdapter` referans sıcaklık (273.15 K Nm³ vs 288.15 K Sm³) ve `k_s` kullanımı.
   - `station_service_keys`: `wobbe_index_mj_sm3`, `standard_density_kg_sm3`, `head_kj_kg` ve EOS viskozite (`mu`) eşleşmeleri.
   - `turbine_altitude_hr`: 1500 m rakımda heat-rate sapması `< %2` ve 45 °C sıcak ortam güç düşümü `%15–28`.
   - `ccp_poly_eff_honored`: `CCPAdapter` mevcutsa `poly_eff` değerinin korunması.
   - `mech_loss_no_double_count`: `motor_kw / shaft_kw` çifte mekanik kayıp kontrolü.

## Kabul Kapısı

- Hiçbir altın vaka `silent_fallbacks` sayacını beklenmedik şekilde artırmaz.
- `kasp/core/` veya `kasp/integrations/` değişikliklerinde ilgili vaka `--report-only` olmadan yeşil geçmelidir.
