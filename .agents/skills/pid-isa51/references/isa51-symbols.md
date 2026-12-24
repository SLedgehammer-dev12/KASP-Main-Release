# ANSI/ISA-5.1 & ISO 10628-2 Hızlı Referans

## 1. Enstrüman Balonları (ISA-5.1)

| Montaj Tipi | Sembol | Örnek Etiketler |
|---|---|---|
| Saha montajlı (Field) | Orta çizgisiz daire | `PT-101`, `TT-101`, `FT-101`, `PDT-101`, `LG` |
| Kontrol odası / DCS paylaşımlı | Kare içinde orta çizgili daire | `PIC-101`, `TIC-301`, `UIC-201`, `LIC-101` |
| Emniyet / SIS / ESD mantığı | Kare içinde eşkenar dörtgen | `PSHH`, `LSHH`, `VSHH`, `ESD` |

## 2. Sinyal ve Bağlantı Çizgileri

| Hat Tipi | Çizgi Stili |
|---|---|
| Proses bağlantısı (impulse) | İnce düz çizgi |
| Elektrik sinyali (4–20 mA) | Kesikli çizgi (`stroke-dasharray`) |
| Pnömatik sinyal | Çift eğik çizgili (`//`) |
| Yazılım / DCS veri bağı | Daireli çizgi (`-o-o-`) |

## 3. ISO 10628-2 Vana ve Ekipman Sembolleri

- Vanalar: karşılıklı iki üçgen (bowtie); küresel vanada merkezde daire, globe vanada dolu nokta, kontrol vanasında üstte pnömatik diyafram veya `M` (MOV) / `H` (hidrolik) aktüatör + `FO`/`FC`/`FL` etiketi.
- Çekvalf: üçgen + dik durdurma çubuğu.
- PSV: 90° açılı yaylı/pilotlu emniyet ventili + kilitli-açık (`LO`) kesme vanası.
- Santrifüj kompresör: emmeden basmaya daralan yamuk.
- Hat etiket formatı: `<NPS>"-<SERVİS>-<LINE_TAG>-<SINIF>` (ör. `48"-PG-L102-CL600`).
- Basınç sınıfı geçişlerinde (`CL600` ↔ `CL900`) **spec break** bayrağı kullanılır.
