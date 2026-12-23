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


# ------------------------------------------------------------------ WorldPop: people counted on a 100 m grid
# WorldPop (University of Southampton) spreads the census population over a 100 m grid using
# satellite data on buildings, roads and land cover, so a drawn town gets its own people, not the
# district average. The free API gives the total inside a polygon for the years 2000-2020; the 2020
# total is grown to today with the district's growth rate. Needs the internet; if it cannot be
# reached, the district-average estimate above is used.
WORLDPOP_URL = "https://api.worldpop.org/v1/services/stats"
WORLDPOP_TASK = "https://api.worldpop.org/v1/tasks/"
WORLDPOP_YEAR = 2020


def _get_json(url, timeout):
    import urllib.request
    req = urllib.request.Request(url, headers={"User-Agent": "intze-tank-platform/1.0 (student project)"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def worldpop_total(points, timeout=20, get=None):
    """points: [(lat, lon), ...]. Returns the 2020 population inside the polygon, or None."""
    import time
    import urllib.parse
    get = get or _get_json
    ring = [[round(lon, 6), round(lat, 6)] for lat, lon in points]
    if ring[0] != ring[-1]:
        ring.append(ring[0])
    gj = {"type": "FeatureCollection", "features": [{"type": "Feature", "properties": {},
                                                     "geometry": {"type": "Polygon", "coordinates": [ring]}}]}
    url = (WORLDPOP_URL + "?dataset=wpgppop&year=" + str(WORLDPOP_YEAR) + "&runasync=false&geojson="
           + urllib.parse.quote(json.dumps(gj, separators=(",", ":"))))
    try:
        j = get(url, timeout)
        for _ in range(8):                          # an answer may come back as a task still running
            if j.get("status") == "finished" and not j.get("error"):
                return float(j["data"]["total_population"])
            if j.get("error") or not j.get("taskid"):
                return None
            time.sleep(1.5)
            j = get(WORLDPOP_TASK + j["taskid"], timeout)
    except Exception:
        return None
    return None


def estimate_zone(points, area_km2, year=PROJ_YEAR, get=None):
    """Population of a drawn zone: WorldPop 100 m grid if reachable, else the district average."""
    lat = sum(p[0] for p in points) / len(points)
    lon = sum(p[1] for p in points) / len(points)
    base = estimate(lat, lon, area_km2, year)
    wp = worldpop_total(points, get=get)
    if wp is None or wp <= 0:
        if base.get("found"):
            base["note"] += " (WorldPop 100 m population could not be reached, so the district average is used.)"
        return base
    d = district_at(lat, lon)
    if d:
        g = growth_to(d, year) / growth_to(d, WORLDPOP_YEAR)
    else:
        g = 1.015 ** (year - WORLDPOP_YEAR)
    pop = wp * g
    out = dict(base) if base.get("found") else {"found": True}
    out.update({"population": round(pop), "source": "worldpop", "worldpop_2020": round(wp),
                "note": (f"WorldPop 2020 (census population spread on a 100 m grid from satellite data): {wp:,.0f} people "
                         f"inside this zone, x growth {g:.3f} to {year} = {pop:,.0f}. Check against the town's own records if you have them.")})
    return out


if __name__ == "__main__":
    for name, lat, lon in [("SMIT, Majitar", 27.19, 88.50), ("Siliguri", 26.72, 88.43), ("Bengaluru", 12.97, 77.59)]:
        e = estimate(lat, lon, 1.0)
        print(f"{name}: {e['note']}")
