"""
Population of a drawn area from Census 2011, brought forward to today.

Data: data/districts_2011.json (built once by data/build_census_data.py) holds, for each of the
640 Census 2011 districts: its boundary (simplified to about 1 km), its 2011 population, its area
and its projected growth 2011 -> 2026.
  Sources: Census of India 2011, Primary Census Abstract (Office of the Registrar General);
  district boundaries by DataMeet India (CC BY 4.0); projections from the Report of the Technical
  Group on Population Projections (National Commission on Population, 2019).

How the population of a drawn zone is estimated
  1. Find the district that contains the zone's centre (point-in-polygon, ray casting).
  2. District density = 2011 population / district area.
  3. Population today = zone area x density x growth factor (2011 -> 2026; years in between
     are interpolated, later years extrapolated at the same yearly rate).
This is the AVERAGE density of the whole district. A dense town centre can be 5-20 times the
district average, so the engineer should type the real figure when it is known (ward or town
census table, municipal records). The page says so next to every estimate.
"""

import json
import math
import os

_DATA = None
BASE_YEAR, PROJ_YEAR = 2011, 2026


def _data():
    global _DATA
    if _DATA is None:
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "districts_2011.json")
        with open(path, encoding="utf-8") as f:
            _DATA = json.load(f)["districts"]
    return _DATA


def _inside(lon, lat, ring):
    """Ray casting: count how many edges a line going right from the point crosses."""
    inside = False
    j = len(ring) - 1
    for i in range(len(ring)):
        xi, yi = ring[i]
        xj, yj = ring[j]
        if (yi > lat) != (yj > lat) and lon < (xj - xi) * (lat - yi) / (yj - yi) + xi:
            inside = not inside
        j = i
    return inside


def district_at(lat, lon):
    for d in _data():
        if any(_inside(lon, lat, r) for r in d["rings"]):
            return d
    return None


def growth_to(d, year):
    """Growth factor from 2011 to `year`, using the constant yearly rate of the projection."""
    yearly = d["growth_2011_2026"] ** (1 / (PROJ_YEAR - BASE_YEAR))
    return yearly ** (year - BASE_YEAR)


def estimate(lat, lon, area_km2, year=2026):
    d = district_at(lat, lon)
    if d is None:
        return {"found": False, "note": "This point is not inside any Census 2011 district (sea or outside India)."}
    density = d["pop2011"] / d["area_km2"]
    g = growth_to(d, year)
    pop = area_km2 * density * g
    return {"found": True, "district": d["district"], "state": d["state"], "density_2011": round(density, 1),
            "growth": round(g, 4), "year": year, "population": round(pop),
            "note": (f"{d['district']} ({d['state']}): Census 2011 district density {density:,.0f} per km2 "
                     f"x {area_km2:.2f} km2 x growth {g:.3f} to {year} ({d['growth_source']}) = {pop:,.0f} people. "
                     "District average: a dense town centre can be 5-20 times higher; type the real figure if known.")}


if __name__ == "__main__":
    for name, lat, lon in [("SMIT, Majitar", 27.19, 88.50), ("Siliguri", 26.72, 88.43), ("Bengaluru", 12.97, 77.59)]:
        e = estimate(lat, lon, 1.0)
        print(f"{name}: {e['note']}")
