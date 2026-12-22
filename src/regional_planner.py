"""
Regional planner -- from a service area to a set of designed Intze tanks.

Input: zones (manual, GPS point, drawn polygon, or an uploaded CSV).
For each zone: population (typed, or area x density, or polygon area x
density), growth rate, litres per head per day, and site data (soil
bearing capacity, wind speed, seismic zone factor).

Steps
  1. Forecast each zone's population to the design year and compute its
     daily demand and the storage it needs.
  2. Try every way of grouping zones so that each group is served by ONE
     tank (placed at the demand-weighted centre of the group). Groups that
     break the service-radius limit or the maximum tank size are rejected.
  3. Design each group's tank with the real engineering engine: the
     tank capacity is rounded up to a standard size, site data is the
     most demanding of the group (lowest soil bearing, highest wind and
     seismic), and the design is the compromise pick of the cost-versus-
     lateral-load trade-off (same rule as the optimizer).
  4. Total system cost = tank structures + a fixed overhead per tank site
     + a distribution proxy (daily demand x distance, summed over zones).
  5. Report the cheapest arrangement, the best arrangement for each number
     of tanks, and how sensitive the answer is to the per-tank overhead.

ASSUMPTIONS TO CONFIRM (all values below are editable, none are standards
unless stated):
  - Storage = 1/3 of daily demand (typical balancing storage guidance for
    intermittent supply); fire/emergency reserve NOT included.
  - Design period 30 years, geometric population growth.
  - Staging height from the ground levels (hydraulics.py): high enough that
    the farthest/highest zone still gets the CPHEEO residual head at peak
    flow after Hazen-Williams pipe friction. Without ground levels the ground
    is taken as flat. Minimum staging 10 m.
  - Wind speed and seismic zone: typed per zone, or (if left blank) looked up
    from the IS 875 / IS 1893 town lists (india_locations.py).
  - Soil: a bearing capacity typed per zone, or a soil description that gives
    a TYPICAL value (codes.py) -- must be confirmed by a soil test.
  - A row with kind = source is the water source (intake / treatment plant);
    the tanks are joined to it by a minimum spanning tree of pumping mains.
  - Per-tank site overhead and the distribution cost per (ML/day x km) are
    ILLUSTRATIVE relative-cost numbers, not rate-card values; the
    sensitivity table shows how much the answer depends on them.
  - Tank at the weighted centre of its group; straight-line distances, with
    a 0.5 km minimum (local distribution inside a zone).
  - Tank structure cost scales almost linearly with capacity in the engine,
    so merging zones saves little structure cost; consolidation is driven
    by the per-tank overhead -- read the sensitivity table, not one number.
"""

import csv
import math
import sys
import time

from models import DesignInputs
from intze_design_engine import design_intze_tank
from cost_model import total_relative_cost
from location_input import polygon_area_km2, gps_distance_km
import codes
from india_locations import site_from_point
from hydraulics import staging_needed, ground_level_at, supply_network

# ---- editable assumptions ----
DESIGN_YEARS = 30
STORAGE_FRACTION = 1.0 / 3.0
STANDARD_CAPACITIES_KL = [50, 100, 150, 200, 250, 300, 400, 500, 600, 750, 1000, 1250, 1500, 2000]
MAX_SERVICE_RADIUS_KM = 2.5
SITE_OVERHEAD = 20.0          # relative cost units per tank site
DIST_COST_PER_ML_KM = 8.0     # relative cost units per (ML/day x km)
INTRA_ZONE_KM = 0.5           # minimum effective distribution distance (local mains inside a zone)
HD_RATIO = 0.4                # shallow tank: the cheapest shape found in validate_engine.py (check C)
MIN_STAGING_M = 10
MAX_STAGING_M = 30
MAX_ZONES_EXACT = 8

COLUMN_OPTIONS = [6, 8, 10, 12]
GRADE_OPTIONS = list(codes.ALLOWED_GRADES)     # IS 3370 (Part 1):2009: at least M30


# ------------------------------------------------------------------ zones
def _f(v, default=None):
    v = (v or "").strip()
    return float(v) if v else default


def load_zones(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        return load_zones_from_reader(f)


def load_zones_from_text(text):
    """Same as load_zones but from CSV text (used by the web app)."""
    import io
    return load_zones_from_reader(io.StringIO(text.lstrip("\ufeff")))


SOURCES = []      # filled by load_zones_*: rows with kind = source


def load_zones_from_reader(f):
    zones = []
    SOURCES.clear()
    if True:
        for row in csv.DictReader(f):
            if (row.get("kind") or "").strip().lower() == "source":
                SOURCES.append({"name": row["name"].strip(), "lat": float(row["lat"]), "lon": float(row["lon"]),
                                "ground_m": _f(row.get("ground_m"), 0.0)})
                continue
            z = {"name": row["name"].strip(), "notes": []}
            lat, lon = _f(row.get("lat")), _f(row.get("lon"))
            area = _f(row.get("area_km2"))
            poly = (row.get("polygon") or "").strip()
            if poly:
                pts = [tuple(float(x) for x in p.split()) for p in poly.split(";")]
                area = polygon_area_km2(pts)
                z["polygon"] = pts
                lat = sum(p[0] for p in pts) / len(pts)
                lon = sum(p[1] for p in pts) / len(pts)
                z["notes"].append(f"area {area:.2f} km2 from drawn polygon")
            if lat is None or lon is None:
                raise ValueError(f"Zone '{z['name']}' needs lat/lon or a polygon.")
            pop = _f(row.get("population"))
            if pop is None:
                dens = _f(row.get("density_per_km2"))
                if area is None or dens is None:
                    raise ValueError(f"Zone '{z['name']}' needs a population, or area and density.")
                pop = area * dens
                z["notes"].append(f"population = {area:.2f} km2 x {dens:.0f}/km2")
            wind, seismic = _f(row.get("wind_speed_m_s")), _f(row.get("seismic_zone_factor"))
            if wind is None or seismic is None:
                site = site_from_point(lat, lon)
                if wind is None:
                    wind = site["wind_speed_m_s"]
                if seismic is None:
                    seismic = site["seismic_zone_factor"]
                z["notes"].append(f"wind {wind:.0f} m/s, zone factor {seismic} from the code town lists "
                                  f"({', '.join(site['towns_used'])})")
                if site["warning"]:
                    z["notes"].append(site["warning"])
            soil_type = (row.get("soil_type") or "").strip().lower()
            if soil_type and soil_type not in codes.TYPICAL_SBC_KPA:
                raise ValueError(f"Zone '{z['name']}': soil_type must be one of {list(codes.TYPICAL_SBC_KPA)}.")
            soil = _f(row.get("soil_bearing_kpa"))
            if soil is None:
                soil = codes.TYPICAL_SBC_KPA.get(soil_type, 150.0)
                z["notes"].append(f"soil bearing {soil:.0f} kPa is a TYPICAL value for "
                                  f"'{soil_type or 'unknown soil'}' -- confirm with a soil test")
            ground = _f(row.get("ground_m"))
            z.update({
                "lat": lat, "lon": lon, "population": pop,
                "soil": soil, "soil_type": soil_type,
                "seismic_soil": codes.SEISMIC_SOIL_TYPE.get(soil_type, "medium"),
                "wind": wind, "seismic": seismic,
                "ground_m": ground if ground is not None else 0.0, "has_ground": ground is not None,
                "storeys": int(_f(row.get("storeys"), 2)),
                "growth": _f(row.get("growth_rate_pct"), 1.5),
                "lpcd": _f(row.get("lpcd"), 135.0),
            })
            z["design_pop"] = pop * (1 + z["growth"] / 100) ** DESIGN_YEARS
            z["demand_kl_day"] = z["design_pop"] * z["lpcd"] / 1000
            z["storage_kl"] = z["demand_kl_day"] * STORAGE_FRACTION
            zones.append(z)
    return zones


# ------------------------------------------------------------------ one tank
_design_cache = {}


_SOIL_RANK = {"rock": 0, "medium": 1, "soft": 2}


def design_tank(capacity_kl, staging_m, soil, wind, seismic, seismic_soil="medium"):
    """Compromise-pick design over (columns x grade) with the real engine."""
    key = (capacity_kl, staging_m, round(soil), round(wind, 1), round(seismic, 3), seismic_soil)
    if key in _design_cache:
        return _design_cache[key]
    cands = []
    for n in COLUMN_OPTIONS:
        for g in GRADE_OPTIONS:
            o = design_intze_tank(DesignInputs(
                capacity_liters=capacity_kl * 1000, staging_height_m=staging_m, num_columns=n,
                soil_bearing_capacity_kpa=soil, concrete_grade_mpa=float(g),
                basic_wind_speed_m_s=wind, seismic_zone_factor=seismic, hd_ratio=HD_RATIO,
                seismic_soil_type=seismic_soil))
            cands.append({"n": n, "grade": g,
                          "cost": total_relative_cost(o.concrete_volume_m3, g, n, o.estimated_steel_kg),
                          "axial": o.staging_extra_axial_per_column_kn,
                          "col_dia": o.staging_column_diameter_mm, "foundation": o.foundation_type,
                          "diameter": o.internal_diameter_m, "volume": o.concrete_volume_m3,
                          "height": o.cone_height_m + o.cylindrical_wall_height_m,
                          "case": o.governing_lateral_case,
                          "slender_warn": any("NOT valid" in w for w in o.warnings)})
    front = [a for a in cands if not any(
        b["cost"] <= a["cost"] and b["axial"] <= a["axial"] and (b["cost"] < a["cost"] or b["axial"] < a["axial"])
        for b in cands if b is not a)]
    cmin, cmax = min(a["cost"] for a in front), max(a["cost"] for a in front)
    amin, amax = min(a["axial"] for a in front), max(a["axial"] for a in front)
    def dist(a):
        return math.hypot((a["cost"] - cmin) / ((cmax - cmin) or 1), (a["axial"] - amin) / ((amax - amin) or 1))
    best = min(front, key=dist)
    _design_cache[key] = best
    return best


# ------------------------------------------------------------------ groups
def set_partitions(items):
    if not items:
        yield []
        return
    first, rest = items[0], items[1:]
    for part in set_partitions(rest):
        for i in range(len(part)):
            yield part[:i] + [[first] + part[i]] + part[i + 1:]
        yield [[first]] + part


_group_cache = {}


def evaluate_group(zones, idx):
    """Cost and design of one tank serving the zones in idx (tuple of indices)."""
    if idx in _group_cache:
        return _group_cache[idx]
    members = [zones[i] for i in idx]
    w = sum(z["demand_kl_day"] for z in members)
    lat = sum(z["lat"] * z["demand_kl_day"] for z in members) / w
    lon = sum(z["lon"] * z["demand_kl_day"] for z in members) / w
    dists = [gps_distance_km(lat, lon, z["lat"], z["lon"]) for z in members]
    need = sum(z["storage_kl"] for z in members)
    cap = next((c for c in STANDARD_CAPACITIES_KL if c >= need), None)
    result = {"zones": idx, "lat": lat, "lon": lon, "need_kl": need, "dists": dists}
    if cap is None:
        result["infeasible"] = f"needs {need:.0f} kL, above the largest standard tank ({STANDARD_CAPACITIES_KL[-1]} kL)"
    elif max(dists) > MAX_SERVICE_RADIUS_KM:
        result["infeasible"] = f"farthest zone is {max(dists):.1f} km away (limit {MAX_SERVICE_RADIUS_KM} km)"
    else:
        known = [(z["lat"], z["lon"], z["ground_m"]) for z in members if z["has_ground"]]
        ground = ground_level_at(lat, lon, known) if known else 0.0
        need, governs, hyd = staging_needed({"lat": lat, "lon": lon, "ground_m": ground}, members)
        staging = max(MIN_STAGING_M, math.ceil(need))
        result.update({"ground_m": ground, "staging_need_m": need, "staging_governs": governs, "hydraulics": hyd})
        if staging > MAX_STAGING_M:
            result["infeasible"] = (f"needs {staging} m of staging to reach {governs} (limit {MAX_STAGING_M} m): "
                                    "use a higher site or a booster")
            _group_cache[idx] = result
            return result
        site_args = (min(z["soil"] for z in members), max(z["wind"] for z in members),
                     max(z["seismic"] for z in members), max((z["seismic_soil"] for z in members), key=_SOIL_RANK.get))
        d = design_tank(cap, staging, *site_args)
        result.update({"capacity_kl": cap, "staging_m": staging, "design": d, "site_args": site_args,
                       "tank_cost": d["cost"],
                       "dist_cost": DIST_COST_PER_ML_KM * sum(z["demand_kl_day"] / 1000 * max(dd, INTRA_ZONE_KM)
                                                              for z, dd in zip(members, dists))})
    _group_cache[idx] = result
    return result


def plan(zones):
    _group_cache.clear()      # the cache is keyed by zone numbers only, so it must be reset for every new set of zones
    if len(zones) > MAX_ZONES_EXACT:
        raise SystemExit(f"{len(zones)} zones is too many for exact search (max {MAX_ZONES_EXACT}). "
                         "Merge neighbouring zones and try again.")
    arrangements = []
    for part in set_partitions(list(range(len(zones)))):
        groups = [evaluate_group(zones, tuple(sorted(g))) for g in part]
        if any("infeasible" in g for g in groups):
            continue
        arrangements.append({"groups": groups, "k": len(groups),
                             "tank_cost": sum(g["tank_cost"] for g in groups),
                             "dist_cost": sum(g["dist_cost"] for g in groups)})
    return arrangements


def total(a, overhead=None):
    oh = SITE_OVERHEAD if overhead is None else overhead
    return a["tank_cost"] + a["dist_cost"] + oh * a["k"]


# ------------------------------------------------------------------ report
def report(zones, arrangements):
    print("=" * 74 + "\nREGIONAL PLAN\n" + "=" * 74)
    print(f"Design year: +{DESIGN_YEARS} years | storage = {STORAGE_FRACTION:.2f} x daily demand | "
          f"max service radius {MAX_SERVICE_RADIUS_KM} km")
    print(f"\n{'zone':<14}{'pop now':>9}{'pop design':>11}{'lpcd':>6}{'demand kL/d':>12}{'storage kL':>11}")
    for z in zones:
        print(f"{z['name']:<14}{z['population']:>9.0f}{z['design_pop']:>11.0f}{z['lpcd']:>6.0f}"
              f"{z['demand_kl_day']:>12.0f}{z['storage_kl']:>11.0f}")
        for n in z["notes"]:
            print(f"{'':<14}({n})")
    tot_storage = sum(z["storage_kl"] for z in zones)
    print(f"{'TOTAL':<14}{'':>9}{sum(z['design_pop'] for z in zones):>11.0f}{'':>6}"
          f"{sum(z['demand_kl_day'] for z in zones):>12.0f}{tot_storage:>11.0f}")

    if not arrangements:
        print("\nNO FEASIBLE ARRANGEMENT: no grouping satisfies the radius and tank-size limits. "
              "Increase the service radius, allow bigger tanks, or add zones.")
        return None

    best = min(arrangements, key=total)
    print(f"\n--- Cheapest arrangement: {best['k']} tank(s), total relative cost {total(best):.0f} ---")
    print(f"    (tank structures {best['tank_cost']:.0f} + site overhead {SITE_OVERHEAD * best['k']:.0f} "
          f"+ distribution proxy {best['dist_cost']:.0f})")
    for i, g in enumerate(sorted(best["groups"], key=lambda g: g["zones"]), 1):
        d = g["design"]
        names = ", ".join(zones[j]["name"] for j in g["zones"])
        print(f"\n  Tank {i}: {g['capacity_kl']} kL at {g['lat']:.4f}, {g['lon']:.4f}   serves: {names}")
        print(f"    needs {g['need_kl']:.0f} kL | ground {g['ground_m']:.1f} m | staging {g['staging_m']} m "
              f"(needed {g['staging_need_m']:.1f} m to reach {g['staging_governs']}) | farthest zone "
              f"{max(g['dists']):.2f} km")
        for h in g["hydraulics"]:
            print(f"      to {h['zone']:<12} {h['length_m']:>5} m of {h['dia_mm']} mm pipe, peak {h['peak_lps']} L/s, "
                  f"friction {h['friction_m']} m + rise {h['rise_m']} m + residual {h['residual_m']:.0f} m "
                  f"= {h['need_m']} m")
        print(f"    design: {d['n']} columns, M{d['grade']}, column dia {d['col_dia']:.0f} mm, "
              f"tank dia {d['diameter']:.1f} m, {d['foundation']}, lateral load {d['axial']:.0f} kN/column "
              f"({d['case']} governs), concrete {d['volume']:.0f} m3")
        if d["slender_warn"]:
            print("    WARNING: no column size passed all checks -- see the design details")
    net = network_for(best)
    if net:
        print(f"\nSupply network from {SOURCES[0]['name']} (minimum spanning tree, pumping {net['hours']:.0f} h/day):")
        for p in net["pipes"]:
            print(f"  {p['from']:<14} -> {p['to']:<8} {p['length_m']:>5} m, {p['dia_mm']} mm, {p['flow_lps']} L/s, "
                  f"v {p['velocity']} m/s, friction {p['friction_m']} m")
        print(f"  total pipe {net['total_length_m'] / 1000:.2f} km | pump head needed {net['pump_head_m']} m")
    for c in best.get("chains", []):
        how = "by gravity" if c["gravity"] else "pumped on (no sharing without a booster)"
        print(f"  Chain: Tank {c['feeder']} -> Tank {c['end']} {how}; sizes {c['before']} -> {c['after']} kL "
              f"(end tank keeps {100 * c['keep_frac']:.0f} % of a day)")

    print("\nBest arrangement for each number of tanks:")
    print(f"  {'tanks':>5} {'total':>8} {'structures':>11} {'overhead':>9} {'distribution':>13}")
    for k in sorted({a["k"] for a in arrangements}):
        a = min((x for x in arrangements if x["k"] == k), key=total)
        mark = "  <-- cheapest" if a is best else ""
        print(f"  {k:>5} {total(a):>8.0f} {a['tank_cost']:>11.0f} {SITE_OVERHEAD * k:>9.0f} {a['dist_cost']:>13.0f}{mark}")

    print("\nSensitivity: how many tanks are cheapest as the per-tank site overhead changes")
    print("  (overhead is an illustrative number -- this shows how much the answer depends on it)")
    prev = None
    for oh in [0, 10, 20, 40, 80, 160, 320]:
        b = min(arrangements, key=lambda a: total(a, oh))
        print(f"  overhead {oh:>4}: {b['k']} tank(s), total {total(b, oh):.0f}")
    return best


def network_for(best):
    """Pumping mains from the source (first kind=source row) to every tank of an arrangement."""
    if not SOURCES:
        return None
    from hydraulics import PUMPING_HOURS
    tanks = []
    for i, g in enumerate(sorted(best["groups"], key=lambda g: g["zones"]), 1):
        tanks.append({"name": f"Tank {i}", "lat": g["lat"], "lon": g["lon"], "ground_m": g["ground_m"],
                      "demand_kl_day": g["need_kl"] / STORAGE_FRACTION,
                      "top_level_m": g["ground_m"] + g["staging_m"] + g["design"]["height"],
                      "bottom_level_m": g["ground_m"] + g["staging_m"]})      # lowest water level, on the safe side
    net = supply_network(SOURCES[0], tanks)
    net["hours"] = PUMPING_HOURS
    net["source"] = SOURCES[0]
    return net


# ------------------------------------------------------------------ tanks in a chain: sharing storage
# When tank B feeds tank C by gravity all day (hydraulics.supply_network), C does not have to hold its
# whole one-third-day storage itself: B keeps refilling it. C must still hold enough to balance its own
# hourly peaks against a steady inflow; the rest of C's storage can be held in B instead. The planner tries
# several splits and keeps the cheapest. The total storage of the chain never goes down.
FED_TANK_MIN_FRACTION = 0.20     # least storage an end tank keeps, as a fraction of its daily demand
                                 # (balancing a steady 24-hour inflow against the daily demand pattern;
                                 # an assumption to confirm with a mass-curve check for the real demand)
SPLIT_STEPS = [1.0 / 3.0, 0.31, 0.29, 0.27, 0.25, 0.23, 0.20]   # fractions of a day the end tank may keep
SHARE_TOP = 10                   # how many of the cheapest arrangements are re-checked with sharing


def _cap(need):
    return next((c for c in STANDARD_CAPACITIES_KL if c >= need - 1e-9), None)


def share_storage(arr):
    """Return a copy of an arrangement with storage shared along gravity chains (if that is cheaper),
    plus a plain-words account of every chain in arr["chains"]."""
    a = dict(arr)
    groups = [dict(g) for g in sorted(arr["groups"], key=lambda g: g["zones"])]
    a["groups"] = groups
    a["chains"] = []
    net = network_for(a)
    if not net:
        return a
    links = net["links"]
    fed = [l for l in links if l["gravity"]]
    demand = [g["need_kl"] / STORAGE_FRACTION for g in groups]
    import itertools
    steps = [s for s in SPLIT_STEPS if s >= FED_TANK_MIN_FRACTION - 1e-9]
    if len(fed) > 3:                                  # keep the search small for long chains
        steps = [steps[0], steps[len(steps) // 2], steps[-1]]
    best_combo, best_cost = None, None
    for combo in itertools.product(steps, repeat=len(fed)):
        need = [g["need_kl"] for g in groups]
        for l, keep in zip(fed, combo):
            moved = (STORAGE_FRACTION - keep) * demand[l["end"]]
            need[l["end"]] -= moved
            need[l["feeder"]] += moved
        caps = [_cap(x) for x in need]
        if None in caps:
            continue
        cost = sum(design_tank(c, g["staging_m"], *g["site_args"])["cost"] for c, g in zip(caps, groups))
        if best_cost is None or cost < best_cost - 1e-9:
            best_combo, best_cost, best_caps, best_need = combo, cost, caps, need
    before = [g["capacity_kl"] for g in groups]
    if best_combo is not None and best_caps != before:
        for g, c, x in zip(groups, best_caps, best_need):
            if abs(x - g["need_kl"]) > 0.5:
                g["need_kl_shared"] = x
            if c != g["capacity_kl"]:
                g["capacity_kl"] = c
                g["design"] = design_tank(c, g["staging_m"], *g["site_args"])
                g["tank_cost"] = g["design"]["cost"]
        a["tank_cost"] = sum(g["tank_cost"] for g in groups)
    keep_of = dict(zip([l["end"] for l in fed], best_combo or ()))
    for l in links:
        e, f = l["end"], l["feeder"]
        a["chains"].append({
            "feeder": f + 1, "end": e + 1, "gravity": l["gravity"], "feeder_low_m": l["feeder_low_m"],
            "end_top_m": l["end_top_m"], "friction_m": l["friction_m"], "spare_m": l["spare_m"],
            "keep_frac": keep_of.get(e, STORAGE_FRACTION),
            "before": (before[f], before[e]), "after": (groups[f]["capacity_kl"], groups[e]["capacity_kl"])})
    a["saving"] = arr["tank_cost"] - a["tank_cost"]
    return a


def with_sharing(arrangements):
    """Re-check the cheapest arrangements with storage shared along gravity chains."""
    if not SOURCES or not arrangements:
        return arrangements
    ranked = sorted(arrangements, key=total)
    return [share_storage(x) for x in ranked[:SHARE_TOP]] + ranked[SHARE_TOP:]


def save_outputs(zones, best):
    with open("regional_plan.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["tank", "capacity_kl", "lat", "lon", "serves", "staging_m", "columns", "grade_M",
                    "column_dia_mm", "foundation", "lateral_kn_per_column", "concrete_m3", "relative_cost"])
        for i, g in enumerate(sorted(best["groups"], key=lambda g: g["zones"]), 1):
            d = g["design"]
            w.writerow([i, g["capacity_kl"], round(g["lat"], 5), round(g["lon"], 5),
                        "; ".join(zones[j]["name"] for j in g["zones"]), g["staging_m"], d["n"], d["grade"],
                        round(d["col_dia"]), d["foundation"], round(d["axial"]), round(d["volume"], 1),
                        round(d["cost"], 1)])
    from map_svg import regional_svg
    with open("regional_map.html", "w", encoding="utf-8") as f:
        f.write("<!DOCTYPE html><html><head><meta charset='utf-8'><title>Regional plan</title></head>"
                f"<body style='font-family:Arial,sans-serif;margin:16px'><h2>Regional plan: {best['k']} tank(s)</h2>"
                + regional_svg(zones, best, width=800, height=600, network=network_for(best)) + "</body></html>")
    print("\nSaved: regional_plan.csv, regional_map.html")


if __name__ == "__main__":
    path = sys.argv[1] if len(sys.argv) > 1 else "zones_demo.csv"
    t0 = time.time()
    zones = load_zones(path)
    arrangements = with_sharing(plan(zones))
    best = report(zones, arrangements)
    if best:
        save_outputs(zones, best)
    print(f"\n(computed in {time.time() - t0:.0f} s)")
