"""
One-time builder for data/districts_2011.json (already built and saved in the repository;
you do NOT need to run this). Kept so anyone can see exactly where the numbers came from.

Inputs (downloaded once, not stored in the repository):
  * District boundaries, Census 2011: DataMeet India community, github.com/datameet/maps,
    Districts/Census_2011/2011_Dist.shp  (CC BY 4.0)
  * District population, Census 2011 (Primary Census Abstract, ORGI), and district population
    projections 2011-2031 (Report of the Technical Group on Population Projections, National
    Commission on Population, 2019) as packaged in the 'censusindia' R package (MIT licence),
    data/census_2011_pca.rda and data/population_projections_district.rda
What it does
  1. Matches each boundary to its Census 2011 population by the national district census code.
  2. Area of each district from its boundary (spherical polygon area, Earth radius 6371 km).
  3. Growth factor 2011 -> 2026 from the projections (matched by district name; state total if
     the name does not match).
  4. Simplifies each boundary to about 1 km so the file stays small, and saves it.
Run (needs: pip install pyshp shapely pyreadr):  python build_census_data.py <folder with the inputs>
"""
import json
import math
import re
import sys

import pyreadr
import shapefile
from shapely.geometry import shape, mapping


def ring_area_km2(ring):
    """Area of a lat/lon ring on a sphere (same approach as many GIS tools), km2."""
    R = 6371.0
    total = 0.0
    for (lon1, lat1), (lon2, lat2) in zip(ring, ring[1:] + ring[:1]):
        total += math.radians(lon2 - lon1) * (2 + math.sin(math.radians(lat1)) + math.sin(math.radians(lat2)))
    return abs(total * R * R / 2)


def geom_area_km2(geom):
    polys = [geom] if geom.geom_type == "Polygon" else list(geom.geoms)
    a = 0.0
    for p in polys:
        a += ring_area_km2(list(p.exterior.coords)[:-1])
        for h in p.interiors:
            a -= ring_area_km2(list(h.coords)[:-1])
    return a


def norm(s):
    return re.sub(r"[^a-z]", "", str(s).lower())


def main(folder):
    pca = pyreadr.read_r(f"{folder}/census_2011_pca.rda")["census_2011_pca"]
    proj = pyreadr.read_r(f"{folder}/population_projections_district.rda")["population_projections_district"]
    pop = {int(r.district_code): (r.district, r.state_name_harmonized, float(r.population))
           for r in pca.itertuples()}               # district_code here is the national Census 2011 code
    p11 = {(norm(r.state_name_harmonized), norm(r.district)): r.population for r in proj[proj.year == 2011].itertuples()}
    p26 = {(norm(r.state_name_harmonized), norm(r.district)): r.population for r in proj[proj.year == 2026].itertuples()}
    st11, st26 = {}, {}
    for (s, _), v in p11.items():
        st11[s] = st11.get(s, 0) + v
    for (s, _), v in p26.items():
        st26[s] = st26.get(s, 0) + v

    sf = shapefile.Reader(f"{folder}/2011_Dist")
    out, missing = [], 0
    for sr in sf.iterShapeRecords():
        name, state, st_cd, dt_cd, census_code = sr.record
        key = int(census_code)
        if key not in pop:
            missing += 1
            continue
        dname, sname, p = pop[key]
        geom = shape(sr.shape.__geo_interface__)
        area = geom_area_km2(geom)
        k = (norm(sname), norm(dname))
        if k in p11 and k in p26:
            growth, how = p26[k] / p11[k], "district projection"
        else:
            growth, how = st26.get(norm(sname), 1) / st11.get(norm(sname), 1), "state projection"
        simple = geom.simplify(0.01, preserve_topology=True)
        polys = [simple] if simple.geom_type == "Polygon" else list(simple.geoms)
        rings = [[[round(x, 3), round(y, 3)] for x, y in p.exterior.coords] for p in polys]
        out.append({"district": dname, "state": sname, "pop2011": int(p), "area_km2": round(area, 1),
                    "growth_2011_2026": round(growth, 4), "growth_source": how, "rings": rings})
    with open("districts_2011.json", "w", encoding="utf-8") as f:
        json.dump({"source": "Census of India 2011 (ORGI); boundaries DataMeet (CC BY 4.0); projections "
                             "National Commission on Population (2019)", "districts": out}, f, separators=(",", ":"))
    print(f"{len(out)} districts saved, {missing} boundaries without a census match")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else ".")
