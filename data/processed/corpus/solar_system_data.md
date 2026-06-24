---
source_file: "data/raw/solar_system_data.xlsx"
doc_title: "solar_system_data"
source_format: "xlsx"
sheets_total: 3
sheets_extracted: 3
as_of: null
as_of_source: filename-heuristic
extraction_method: "openpyxl cell-read -> markdown tables (no render/OCR/VLM); cached formula results; row linkage preserved by construction"
model: null
extracted_at: "2026-06-24T19:17:25.266323+00:00"
---

# solar_system_data

## Sheet: Planets

| row | A | B | C | D | E | F | G | H |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | Planet | Mass (10^24 kg) | Diameter (km) | Gravity (m/s^2) | Mean distance from Sun (10^6 km) | Orbital period (days) | Length of day (hours) | Number of moons |
| 2 | Mercury | 0.33 | 4879 | 3.7 | 57.9 | 88 | 4222.6 | 0 |
| 3 | Venus | 4.87 | 12104 | 8.9 | 108.2 | 224.7 | 2802 | 0 |
| 4 | Earth | 5.97 | 12756 | 9.8 | 149.6 | 365.2 | 24 | 1 |
| 5 | Mars | 0.642 | 6792 | 3.7 | 228 | 687 | 24.7 | 2 |
| 6 | Jupiter | 1898 | 142984 | 23.1 | 778.5 | 4331 | 9.9 | 95 |
| 7 | Saturn | 568 | 120536 | 9 | 1432 | 10747 | 10.7 | 146 |
| 8 | Uranus | 86.8 | 51118 | 8.7 | 2867 | 30589 | 17.2 | 28 |
| 9 | Neptune | 102 | 49528 | 11 | 4515 | 59800 | 16.1 | 16 |
| 10 | Pluto (dwarf) | 0.013 | 2376 | 0.7 | 5906.4 | 90560 | 153.3 | 5 |

## Sheet: Largest Moons

| row | A | B | C | D |
| --- | --- | --- | --- | --- |
| 1 | Moon | Parent planet | Mean radius (km) | Notable feature |
| 2 | Ganymede | Jupiter | 2634 | Largest moon in the solar system; larger than Mercury |
| 3 | Titan | Saturn | 2575 | Thick nitrogen atmosphere; lakes of liquid methane |
| 4 | Callisto | Jupiter | 2410 | Heavily cratered surface |
| 5 | Io | Jupiter | 1822 | Most volcanically active body in the solar system |
| 6 | Earth's Moon | Earth | 1737 | The only place beyond Earth humans have walked |
| 7 | Europa | Jupiter | 1561 | Likely subsurface liquid-water ocean |
| 8 | Triton | Neptune | 1353 | Orbits Neptune backwards (retrograde) |
| 9 | Titania | Uranus | 789 | Largest moon of Uranus |
| 10 | Phobos | Mars | 11 | Larger of Mars's two tiny moons |
| 11 | Deimos | Mars | 6 | Smaller, outer moon of Mars |

## Sheet: Notes

| row | A | B |
| --- | --- | --- |
| 1 | Field | Value |
| 2 | Data source | NASA Planetary Fact Sheet (public domain) |
| 3 | Units | Mass in 10^24 kg; distances in 10^6 km; periods in days; day length in hours |
| 4 | Moon counts as of | 2024 |
| 5 | Note | Pluto is classified as a dwarf planet (since 2006) |
