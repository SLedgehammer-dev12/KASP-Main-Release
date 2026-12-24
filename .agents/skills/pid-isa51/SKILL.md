---
name: pid-isa51
description: >-
  KASP 2D P&ID şemaları için ANSI/ISA-5.1 ve ISO 10628-2 standart rehberi ile
  başsız Node.js SVG doğrulayıcısı. XML geçerliliği, viewBox taşması, metin
  çakışması ve backend hat/enstrüman kapsamını denetler.
---

# KASP 2D P&ID (ANSI/ISA-5.1 & ISO 10628-2)

`kasp/web/src/components/stationTab.js` içindeki `renderStationSvg()` (ve
gelecekteki `kasp/web/src/components/pid/` alt modülleri) için mühendislik
standartları ve otomatik SVG kalite kapısıdır.

## Kullanım

```bash
# Temel ölçüm raporu (exit 0, tüm ünite/bay düzenleri için JSON)
node .agents/skills/pid-isa51/scripts/audit_pid_svg.mjs --report-only

# Kalite kapısı (XML veya viewBox taşması varsa exit 1)
node .agents/skills/pid-isa51/scripts/audit_pid_svg.mjs
```

## Referanslar

- `references/isa51-symbols.md` — Enstrüman balon tipleri, sinyal çizgileri, vana/ekipman sembolleri ve hat etiketleme formatı.

## Denetim Kontrolleri

1. `<svg viewBox="0 0 W H">` varlığı ve dengeli etiket yapısı (well-formed XML).
2. `viewBox` dışı eleman taşması (`x`, `x2`, `cx`, `x+width`, `y`, `y2`, `cy`, `y+height`).
3. `<text>` etiket kutusu 2D AABB çakışma kestirimi.
4. Temel ekipman/enstrüman etiketleri (`MFS`, `CFS`, `ASV`, `PSV`, `BDV`, `USM`, `TCV`, `PIG-R`, `PIG-L`) ve `station_piping.lines` hat etiketi (`L-101..L-115`) kapsama oranı.
