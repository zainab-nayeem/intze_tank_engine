# Intze Tank Platform

AI-driven parametric design and multi-tank optimisation of Intze elevated water tanks, built to work **with** the civil
engineer from the first sizing to the as-built check. B.Tech major project, Zainab Nayeem, SMIT (AI&DS).
Credits, libraries and originality statement: see [THIRD_PARTY.md](THIRD_PARTY.md).

## What it does
| Part | File | What it gives |
|---|---|---|
| Design engine | `src/intze_design_engine.py` | Geometry, wall, domes, cone, ring beams, Intze balance, staging columns, foundation, concrete and steel quantities for one tank (working stress method) |
| IS code values | `src/codes.py` | Every permissible stress, factor and table used, each with the IS code it comes from |
| Members | `src/wall_design.py`, `src/shells.py`, `src/staging_design.py`, `src/foundation_design.py` | Wall (IS 3370), domes, cone and ring beams (membrane theory), columns (IS 456 Annex B), footings or raft |
| Wind and earthquake | `src/wind_seismic.py` | IS 875 (Part 3) wind with height factor k2; IS 1893 (Part 2) two-mass model (impulsive + convective water), tank full and empty, sloshing wave |
| Demo project | `src/demo_project.py` | One command runs a whole project: region -> tanks -> options -> choice -> construction -> three problems -> re-planning -> result -> sensitivity; saves tables, maps and 3D pages in `src/demo_output/` |
| VB5 comparison | `src/vb5_compare.py`, `src/vb5_example.csv` | Designs a tank from the original VB5 program (1998) again with the same dimensions and lists every member side by side (the VB5 numbers stay private, see the file) |
| Validation | `src/validate_engine.py` | 143 checks: every main result recalculated independently (IS tables re-typed), direction-of-change checks, published optimum H/D, equilibrium, site look-up and pipe hydraulics |
| ML surrogate | `src/generate_dataset.py`, `src/train_surrogate.py` | Fast predictions trained on 20,000 designs made by the engine itself (synthetic data) |
| Optimiser | `src/optimizer.py` | NSGA-II over columns, grade **and tank shape (H/D)**; candidates are re-computed on the real engine; also one design idea per tank shape |
| Adaptive re-optimiser | `src/adaptive_reoptimizer.py` | Re-plans when stock, budget or site limits change |
| Construction tracker | `src/construction_tracker.py` | Stage locks (columns, tank shape and diameter fixed by the footings), stock, minimal-change options, demand revision (new wall height on the built diameter), as-built check of columns and foundation |
| Bar substitution | `src/bar_substitution.py` | Which bars in store can replace the drawn ones: equal area, IS 456 spacing and count rules, Fe415/Fe500 (IS 1786) |
| Site from a place | `src/india_locations.py` | Seismic zone and basic wind speed from the IS 1893 and IS 875 town lists (76 towns), by town name or by latitude/longitude |
| Map and population | `src/static/mapdraw.js`, `src/census_lookup.py`, `src/data/districts_2011.json` | Our own map (OpenStreetMap pictures): draw zones and the source; population from Census 2011 district density grown to 2026; ground level fetched from Open-Meteo |
| Water supply hydraulics | `src/hydraulics.py` | Staging height from ground levels (CPHEEO residual head + Hazen-Williams friction), pipe sizes, pumping-main network from the source (minimum spanning tree) |
| Regional planner | `src/regional_planner.py` | Demand forecast, storage, best grouping of zones into tanks, staging from ground levels, soil type, supply network |
| 3D and map | `src/tank_geometry.py`, `src/static/tank3d.js`, `src/map_svg.py` | Our own 3D drawing of the designed tank (to scale) and our own SVG map; no outside libraries |
| Web app | `src/app.py` | Roles, project pages, design options, 3D view, printable summary, regional planner |

## Run it (Windows CMD, from the `src` folder)
```
pip install -r ../requirements.txt
python generate_dataset.py
python train_surrogate.py
python validate_engine.py
python optimizer.py
python app.py
```
Open http://127.0.0.1:5000 . Demo accounts (change before any real use):

| User | Password | Role | Can |
|---|---|---|---|
| manager | Manager@123 | Manager | everything, including accepting a design |
| site | Site@123 | Site engineer | daily site report (what is built), concrete in store, bar substitution |
| client | Client@123 | Client | view only |

## Pages
- **Overview / Site desk / Advice**: project state, stage progress, stock, bar substitution, and the tracker's advice when something changes, with the original plan and today's plan side by side in 3D.
- **Design**: pick a town (or latitude/longitude), soil type and ground levels to fill the site values, then get the Pareto options (cost against load on columns) and one idea per tank shape, each with a **Details and 3D** page.
- **Design details**: full engine output, warnings, assumptions, a 3D model and a print / save-as-PDF button.
- **Map**: go to a town, place the water source and draw the zones; area, population, seismic zone, wind and ground level are filled in; then plan the tanks (needs the internet).
- **Regional**: paste a zone list (CSV) with the water source, get the cheapest grouping of zones into tanks, each tank's staging height from the ground levels, the pumping-main network, a map and a sensitivity table.

## Test
```
python test_app.py
```
Checks login, role limits, CSRF, input validation, and that no page links to an outside website.

## Putting it online
See `DEPLOY.md` (PythonAnywhere, free). Passwords for an online copy are set on the server, never in the code.

## Honest limits
- Costs are in rupees from the rates on the Site desk (concrete per m³ by grade, steel per kg, an allowance per column).
  The default rates are typical figures, not a schedule of rates: enter the district's current SOR rates.
- Only M30 and above are offered (IS 3370 Part 1:2009, Table 1). One grade is used for the whole structure, so the
  staging and foundation are not given a cheaper grade than the tank.
- Members are sized by the working stress method; bar sizes, spacing, laps and crack widths are not detailed.
- Earthquake uses the IS 1893 (Part 2) two-mass model with the Intze shape replaced by a cylinder of the same diameter and
  volume (as the code allows); the staging stiffness treats the bracing as rigid.
- The foundation is an isolated footing or a ring/full raft; piles are only flagged, not designed.
- Steel for the girder, bracing and foundation uses typical percentages; the wall, cone, ring beams and domes use designed areas.
- Population from the map is the Census 2011 DISTRICT average density grown to 2026; dense town centres are higher, so
  type the real figure when known. Ground levels come from a 90 m terrain model (Open-Meteo) when online, typed otherwise.
  Site values from the town lists must be checked against the code maps for sites far from a listed town.
- Compared with one 1998 design made with the original VB5 program (kept private). Decision-support only: a licensed
  structural engineer must check and sign off any design.
