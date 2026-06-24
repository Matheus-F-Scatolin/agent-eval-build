#!/usr/bin/env python3
"""
Author the DEMO source documents (.docx / .pptx / .xlsx) from public-domain facts.

These four files are *authored* (not downloaded) so the repo can ship a clean,
redistributable corpus that exercises every ingestion route — Word, PowerPoint,
and Excel — without any sensitive content. The two PDFs in data/raw/ are, by
contrast, *real* public-domain NASA/JPL documents (hybrid corpus).

All facts below are well-established public-domain figures (NASA Planetary Fact
Sheet, NASA Apollo history, NASA/ESA telescope mission pages). This script is the
provenance for the authored docs: re-run it to regenerate them byte-for-byte.

Usage:
  python tools/author_sources/make_sources.py
"""

from pathlib import Path

from docx import Document
from docx.shared import Pt, Inches
from docx.enum.section import WD_ORIENT
from pptx import Presentation
from pptx.util import Inches as PInches, Pt as PPt
import openpyxl

RAW = Path(__file__).resolve().parents[2] / "data" / "raw"
RAW.mkdir(parents=True, exist_ok=True)

PROV = ("Source: public-domain facts (NASA Apollo history, NASA Planetary Fact "
        "Sheet, NASA/ESA telescope mission pages). Authored for the agent-eval-build demo.")


# ---------------------------------------------------------------------------
# 1) Apollo program overview  (.docx)
# ---------------------------------------------------------------------------
def make_apollo() -> Path:
    doc = Document()
    doc.styles["Normal"].font.size = Pt(11)

    doc.add_heading("Apollo Program — Mission Overview", level=0)
    doc.add_paragraph(
        "The Apollo program was NASA's third human spaceflight program. Its goal, set by "
        "President John F. Kennedy in 1961, was to land a human on the Moon and return safely to "
        "Earth before the end of the 1960s. Apollo achieved the first crewed Moon landing with "
        "Apollo 11 on July 20, 1969, and ran through 1972. All crewed Apollo flights launched on "
        "the Saturn V rocket (except the Earth-orbit-only Apollo 7, which used a Saturn IB)."
    )

    doc.add_heading("The Saturn V launch vehicle", level=1)
    doc.add_paragraph(
        "Saturn V was a three-stage, expendable, super heavy-lift launch vehicle. It stood "
        "110.6 meters (363 feet) tall. The first stage (S-IC) was powered by five F-1 engines "
        "producing about 7.6 million pounds of thrust at liftoff. Saturn V could send roughly "
        "48,600 kilograms toward the Moon (trans-lunar injection) and about 140,000 kilograms to "
        "low Earth orbit. It remains the most powerful rocket to have flown successfully to "
        "operational status during the program."
    )

    doc.add_heading("Apollo 1", level=1)
    doc.add_paragraph(
        "Apollo 1 (planned as the first crewed flight) ended in tragedy on January 27, 1967, when "
        "a cabin fire during a ground test killed astronauts Gus Grissom, Ed White, and Roger "
        "Chaffee. The accident led to major redesigns of the Command Module before crewed flights "
        "resumed."
    )

    doc.add_heading("Crewed Apollo missions — summary", level=1)
    rows = [
        ("Mission", "Launch date", "Landing site", "Commander"),
        ("Apollo 7", "Oct 11, 1968", "(Earth orbit — no landing)", "Walter M. Schirra"),
        ("Apollo 8", "Dec 21, 1968", "(first crewed lunar orbit)", "Frank Borman"),
        ("Apollo 9", "Mar 3, 1969", "(Earth orbit — LM test)", "James McDivitt"),
        ("Apollo 10", "May 18, 1969", "(lunar orbit — dress rehearsal)", "Thomas P. Stafford"),
        ("Apollo 11", "Jul 16, 1969", "Sea of Tranquility", "Neil A. Armstrong"),
        ("Apollo 12", "Nov 14, 1969", "Ocean of Storms", "Charles 'Pete' Conrad"),
        ("Apollo 13", "Apr 11, 1970", "(landing aborted — see note)", "James A. Lovell"),
        ("Apollo 14", "Jan 31, 1971", "Fra Mauro", "Alan B. Shepard"),
        ("Apollo 15", "Jul 26, 1971", "Hadley–Apennine", "David R. Scott"),
        ("Apollo 16", "Apr 16, 1972", "Descartes Highlands", "John W. Young"),
        ("Apollo 17", "Dec 7, 1972", "Taurus–Littrow", "Eugene A. Cernan"),
    ]
    table = doc.add_table(rows=len(rows), cols=4)
    table.style = "Light Grid Accent 1"
    for r, row in enumerate(rows):
        for c, val in enumerate(row):
            table.cell(r, c).text = val

    doc.add_heading("Selected mission details", level=1)
    details = [
        ("Apollo 11 (first Moon landing)",
         "Neil Armstrong (Commander), Michael Collins (Command Module Pilot), and Edwin 'Buzz' "
         "Aldrin (Lunar Module Pilot) launched July 16, 1969. The Lunar Module Eagle landed in the "
         "Sea of Tranquility on July 20, 1969, and Armstrong became the first person to walk on the "
         "Moon."),
        ("Apollo 13 (the successful failure)",
         "Launched April 11, 1970, with James Lovell, Jack Swigert, and Fred Haise. An oxygen tank "
         "in the Service Module ruptured about 56 hours into the flight, forcing the Moon landing to "
         "be aborted. The crew used the Lunar Module as a lifeboat and returned safely to Earth."),
        ("Apollo 15 (first lunar rover)",
         "Launched July 26, 1971, with David Scott, Alfred Worden, and James Irwin. It was the first "
         "mission to carry the Lunar Roving Vehicle, allowing astronauts to drive on the Moon's "
         "surface."),
        ("Apollo 17 (last crewed Moon landing)",
         "Launched December 7, 1972, with Eugene Cernan, Ronald Evans, and Harrison Schmitt. Schmitt, "
         "a geologist, was the first scientist to walk on the Moon. Apollo 17 was the final crewed "
         "lunar landing of the program."),
    ]
    for title, body in details:
        doc.add_heading(title, level=2)
        doc.add_paragraph(body)

    doc.add_paragraph()
    p = doc.add_paragraph()
    p.add_run(PROV).italic = True

    out = RAW / "apollo_program_overview.docx"
    doc.save(out)
    return out


# ---------------------------------------------------------------------------
# 2) Space telescopes fact sheet  (.docx)
# ---------------------------------------------------------------------------
def make_telescopes() -> Path:
    doc = Document()
    doc.styles["Normal"].font.size = Pt(11)
    # landscape so the comparison table is not fragmented when rendered to PDF
    sec = doc.sections[0]
    sec.orientation = WD_ORIENT.LANDSCAPE
    sec.page_width, sec.page_height = sec.page_height, sec.page_width

    doc.add_heading("NASA Space Telescopes — Fact Sheet", level=0)
    doc.add_paragraph(
        "This fact sheet summarizes several major space telescopes operated or co-operated by NASA. "
        "Space telescopes orbit above Earth's atmosphere, which blurs and blocks much of the light "
        "that ground-based observatories must contend with."
    )

    doc.add_heading("Hubble Space Telescope (HST)", level=1)
    doc.add_paragraph(
        "Launched April 24, 1990, aboard Space Shuttle Discovery (mission STS-31). Hubble has a "
        "primary mirror 2.4 meters in diameter and orbits Earth at an altitude of about 547 "
        "kilometers. It observes ultraviolet, visible, and near-infrared light. It is named after "
        "astronomer Edwin Hubble and was serviced by five Space Shuttle missions."
    )

    doc.add_heading("James Webb Space Telescope (JWST)", level=1)
    doc.add_paragraph(
        "Launched December 25, 2021, on an Ariane 5 rocket. JWST has a 6.5-meter primary mirror made "
        "of 18 hexagonal gold-coated beryllium segments. It operates in infrared light and is "
        "stationed at the Sun–Earth Lagrange point L2, about 1.5 million kilometers from Earth. Its "
        "five-layer sunshield is roughly the size of a tennis court (about 21 by 14 meters). It is "
        "named after former NASA Administrator James E. Webb."
    )

    doc.add_heading("Chandra X-ray Observatory", level=1)
    doc.add_paragraph(
        "Launched July 23, 1999, aboard Space Shuttle Columbia (mission STS-93). Chandra observes "
        "X-rays from high-energy regions of the universe and travels in a highly elliptical orbit. "
        "It is named after astrophysicist Subrahmanyan Chandrasekhar."
    )

    doc.add_heading("Spitzer Space Telescope", level=1)
    doc.add_paragraph(
        "Launched August 25, 2003. Spitzer was an infrared observatory and was retired on January "
        "30, 2020, after more than 16 years of operation."
    )

    doc.add_heading("Kepler Space Telescope", level=1)
    doc.add_paragraph(
        "Launched March 7, 2009. Kepler hunted for exoplanets using the transit method — detecting "
        "the tiny dip in a star's brightness when a planet passes in front of it. It discovered "
        "thousands of exoplanets before being retired in 2018."
    )

    doc.add_heading("Comparison", level=1)
    rows = [
        ("Telescope", "Launch date", "Primary mirror / aperture", "Wavelength", "Location"),
        ("Hubble", "Apr 24, 1990", "2.4 m", "UV / visible / near-IR", "Low Earth orbit (~547 km)"),
        ("James Webb", "Dec 25, 2021", "6.5 m", "Infrared", "Sun–Earth L2 (~1.5 million km)"),
        ("Chandra", "Jul 23, 1999", "1.2 m (X-ray optics)", "X-ray", "Highly elliptical Earth orbit"),
        ("Spitzer", "Aug 25, 2003", "0.85 m", "Infrared", "Earth-trailing solar orbit"),
        ("Kepler", "Mar 7, 2009", "0.95 m", "Visible (photometry)", "Earth-trailing solar orbit"),
    ]
    table = doc.add_table(rows=len(rows), cols=5)
    table.style = "Light Grid Accent 1"
    for r, row in enumerate(rows):
        for c, val in enumerate(row):
            table.cell(r, c).text = val

    doc.add_paragraph()
    p = doc.add_paragraph()
    p.add_run(PROV).italic = True

    out = RAW / "space_telescopes_fact_sheet.docx"
    doc.save(out)
    return out


# ---------------------------------------------------------------------------
# 3) Solar system overview deck  (.pptx)
# ---------------------------------------------------------------------------
def _bullets(slide, lines):
    body = slide.placeholders[1].text_frame
    body.clear()
    for i, line in enumerate(lines):
        p = body.paragraphs[0] if i == 0 else body.add_paragraph()
        p.text = line
        p.font.size = PPt(18)


def make_deck() -> Path:
    prs = Presentation()
    title_layout = prs.slide_layouts[0]
    bullet_layout = prs.slide_layouts[1]

    s = prs.slides.add_slide(title_layout)
    s.shapes.title.text = "Our Solar System — Overview"
    s.placeholders[1].text = "A short reference deck of qualitative facts and records"

    s = prs.slides.add_slide(bullet_layout)
    s.shapes.title.text = "The Solar System at a Glance"
    _bullets(s, [
        "The Sun is the only star in the solar system and holds about 99.8% of its total mass.",
        "There are eight planets: Mercury, Venus, Earth, Mars, Jupiter, Saturn, Uranus, Neptune.",
        "The four inner planets are terrestrial (rocky): Mercury, Venus, Earth, Mars.",
        "The four outer planets are giants: Jupiter and Saturn (gas giants); Uranus and Neptune (ice giants).",
        "Pluto was reclassified as a dwarf planet in 2006.",
    ])

    s = prs.slides.add_slide(bullet_layout)
    s.shapes.title.text = "Terrestrial Planets"
    _bullets(s, [
        "Mercury is the smallest planet and the closest to the Sun.",
        "Venus is the hottest planet, with a mean surface temperature of about 465 °C caused by a thick carbon-dioxide atmosphere.",
        "Earth is the only planet known to support life and has one moon.",
        "Mars, the 'Red Planet', has two small moons, Phobos and Deimos, and Olympus Mons — the tallest volcano in the solar system at about 22 km high.",
    ])

    s = prs.slides.add_slide(bullet_layout)
    s.shapes.title.text = "Giant Planets"
    _bullets(s, [
        "Jupiter is the largest planet and hosts the Great Red Spot, a storm larger than Earth.",
        "Saturn is famous for its prominent ring system and is the least dense planet.",
        "Uranus is tipped on its side, rotating at an axial tilt of about 98 degrees.",
        "Neptune has the fastest winds in the solar system, reaching roughly 2,100 km/h.",
    ])

    s = prs.slides.add_slide(bullet_layout)
    s.shapes.title.text = "Notable Records"
    _bullets(s, [
        "Hottest planet: Venus (~465 °C surface).",
        "Largest planet: Jupiter.",
        "Smallest planet: Mercury.",
        "Most moons: Saturn (146 known moons).",
        "Fastest winds: Neptune (~2,100 km/h).",
        "Tallest volcano: Olympus Mons on Mars (~22 km).",
    ])

    out = RAW / "solar_system_overview.pptx"
    prs.save(out)
    return out


# ---------------------------------------------------------------------------
# 4) Planetary data workbook  (.xlsx)  — exercises the openpyxl cell-read route
# ---------------------------------------------------------------------------
# Canonical NASA Planetary Fact Sheet values (metric). Moon counts as of 2024.
PLANETS = [
    # name, mass(1e24 kg), diameter(km), gravity(m/s2), dist_sun(1e6 km), orbit(days), day(hours), moons
    ("Mercury", 0.330, 4879, 3.7, 57.9, 88.0, 4222.6, 0),
    ("Venus", 4.87, 12104, 8.9, 108.2, 224.7, 2802.0, 0),
    ("Earth", 5.97, 12756, 9.8, 149.6, 365.2, 24.0, 1),
    ("Mars", 0.642, 6792, 3.7, 228.0, 687.0, 24.7, 2),
    ("Jupiter", 1898, 142984, 23.1, 778.5, 4331, 9.9, 95),
    ("Saturn", 568, 120536, 9.0, 1432.0, 10747, 10.7, 146),
    ("Uranus", 86.8, 51118, 8.7, 2867.0, 30589, 17.2, 28),
    ("Neptune", 102, 49528, 11.0, 4515.0, 59800, 16.1, 16),
    ("Pluto (dwarf)", 0.0130, 2376, 0.7, 5906.4, 90560, 153.3, 5),
]

# name, parent, mean radius (km), note
MOONS = [
    ("Ganymede", "Jupiter", 2634, "Largest moon in the solar system; larger than Mercury"),
    ("Titan", "Saturn", 2575, "Thick nitrogen atmosphere; lakes of liquid methane"),
    ("Callisto", "Jupiter", 2410, "Heavily cratered surface"),
    ("Io", "Jupiter", 1822, "Most volcanically active body in the solar system"),
    ("Earth's Moon", "Earth", 1737, "The only place beyond Earth humans have walked"),
    ("Europa", "Jupiter", 1561, "Likely subsurface liquid-water ocean"),
    ("Triton", "Neptune", 1353, "Orbits Neptune backwards (retrograde)"),
    ("Titania", "Uranus", 789, "Largest moon of Uranus"),
    ("Phobos", "Mars", 11, "Larger of Mars's two tiny moons"),
    ("Deimos", "Mars", 6, "Smaller, outer moon of Mars"),
]


def make_xlsx() -> Path:
    wb = openpyxl.Workbook()

    ws = wb.active
    ws.title = "Planets"
    headers = ["Planet", "Mass (10^24 kg)", "Diameter (km)", "Gravity (m/s^2)",
               "Mean distance from Sun (10^6 km)", "Orbital period (days)",
               "Length of day (hours)", "Number of moons"]
    ws.append(headers)
    for row in PLANETS:
        ws.append(list(row))

    ws2 = wb.create_sheet("Largest Moons")
    ws2.append(["Moon", "Parent planet", "Mean radius (km)", "Notable feature"])
    for row in MOONS:
        ws2.append(list(row))

    ws3 = wb.create_sheet("Notes")
    ws3.append(["Field", "Value"])
    ws3.append(["Data source", "NASA Planetary Fact Sheet (public domain)"])
    ws3.append(["Units", "Mass in 10^24 kg; distances in 10^6 km; periods in days; day length in hours"])
    ws3.append(["Moon counts as of", "2024"])
    ws3.append(["Note", "Pluto is classified as a dwarf planet (since 2006)"])

    out = RAW / "solar_system_data.xlsx"
    wb.save(out)
    return out


if __name__ == "__main__":
    for fn in (make_apollo, make_telescopes, make_deck, make_xlsx):
        path = fn()
        print(f"OK -> {path}  ({path.stat().st_size} bytes)")
