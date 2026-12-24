---
name: station-3d-cad
description: >-
  KASP 3D dijital ikiz için endüstriyel CAD gerçekçilik standartları ve başsız
  (headless) Node.js + Three.js çakışma, zemin kotu ve draw-call bütçe
  denetimi. station3dView.js ve equipmentTeardown.js değişikliklerinde kullanılır.
---

# KASP Station 3D CAD

`kasp/web/src/components/station3dView.js` ve `equipmentTeardown.js` için
uzaysal kalite kapısı ve endüstriyel gerçekçilik rehberidir.

## Kullanım

```bash
# Temel ölçüm raporu (exit 0, tüm ünite düzenleri için JSON)
node .agents/skills/station-3d-cad/scripts/audit_3d_scene.mjs --units 2,3,4 --report-only

# Kalite kapısı (boru çakışması, zemin ihlali veya <30 rota varsa exit 1)
node .agents/skills/station-3d-cad/scripts/audit_3d_scene.mjs --units 2,3,4
```

## `window.__KASP_3D__` Denetim Köprüsü

- `.audit()` — tüm `pipeRoutes` geometrilerini ve sınır bilgilerini döndürür.
- `.clashAudit({ minClearance })` — boru-boru 3D segment çakışması ve zemin altı ihlallerini raporlar.
- `.sceneStats()` — `meshCount`, `instancedMeshCount`, `geometryCount`, `materialCount`, `triangleCount` döndürür.
- `.setCameraPreset(name)` — deterministik kamera önayarı uygular (`iso`, `top`, `manifold`, `filtration`, `cooler`, `tiein`, `control`).
- `.capture()` — WebGL canvas PNG veri URL'i üretir.

## CAD Gerçekçilik Standartları

1. **IBL & Renk Yönetimi**: `PMREMGenerator` ile prosedürel `scene.environment`, `HemisphereLight`, `ACESFilmicToneMapping` ve `sRGBEncoding`.
2. **PBR Yüzey Dokuları**: Çakıl, beton derzi, asfalt, trapez sac, platform ızgarası ve kanatçıklı boru için çevrimdışı `CanvasTexture` `bumpMap`/`roughnessMap`.
3. **Destek & Ekipman Silueti**: Havada yüzen ana hat yok; çelik boru rafları, pabuçlar, U-cıvata kılavuzları, vana aktüatör/el volanı/platform merdiveni, GT emiş kanalı ve egzoz susturucusu.
4. **Veri Tekilliği**: Çaplar `od_mm`'den, kap/bina ölçüleri `equipment_sizing`'den, yakıt tüketimi ISO 6976 `fuel_gas.total_fuel_kgh`'den, `N+1` yedek üniteler gerçek çalışma durumundan sürülür.
5. **GPU Bütçesi**: Tekrarlanan çit direği, flanş, cıvata, akış oku ve yol işaretlerinde `THREE.InstancedMesh` kullanılır; ara `BoxGeometry` (`EdgesGeometry` sonrası) mutlaka `.dispose()` edilir.
