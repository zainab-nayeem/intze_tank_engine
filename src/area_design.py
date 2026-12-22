"""
Area design: the recommended design for every tank of an area plan, the engineer's own changes,
and one 3D scene with all the tanks side by side.

RECOMMENDATION RULE (the same idea the planner uses)
  Every combination of 6 / 8 / 10 / 12 columns, M30 / M35 / M40 (IS 3370 Part 1:2009 minimum M30)
  and tank shape H/D 0.3 ... 1.0 is designed with the real engine (96 designs, about half a second).
  Designs that fail a check are dropped. Two things are compared: the cost, and the extra load each
  column carries from wind or earthquake. A design is kept only if no other design is both cheaper
  and lighter on the columns (the trade-off curve). The recommended design is the point on that
  curve closest to the ideal corner (cheapest AND lightest), after scaling both to 0..1.
  The cheapest design is shown next to it, so the engineer sees what the balance costs.
"""

import math

from models import DesignInputs
from intze_design_engine import design_intze_tank
from cost_model import total_relative_cost
import codes
from tank_geometry import build_scene

COLUMNS = [6, 8, 10, 12]
GRADES = list(codes.ALLOWED_GRADES)
SHAPES = [0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0]

_cache = {}


def _inputs(site, n, g, hd):
    return DesignInputs(capacity_liters=site["capacity_kl"] * 1000, staging_height_m=site["staging_height_m"],
                        num_columns=n, soil_bearing_capacity_kpa=site["soil_bearing_kpa"],
                        concrete_grade_mpa=float(g), basic_wind_speed_m_s=site["wind_speed_m_s"],
                        seismic_zone_factor=site["seismic_zone_factor"], hd_ratio=hd,
                        seismic_soil_type=site.get("seismic_soil_type") or "medium")


def _key(site, n, g, hd):
    return (tuple(sorted((k, round(float(v), 3) if isinstance(v, (int, float)) else v) for k, v in site.items())), n, g, hd)


def design(site, n, g, hd):
    """One design, summarised. Cached, because the area page asks for the same designs again."""
    k = _key(site, n, g, hd)
    if k not in _cache:
        inp = _inputs(site, n, g, hd)
        out = design_intze_tank(inp)
        _cache[k] = (inp, out, summary(inp, out, n, g, hd))
    return _cache[k]


def summary(inp, out, n, g, hd):
    return {
        "num_columns": n, "grade": g, "hd_ratio": hd,
        "cost": total_relative_cost(out.concrete_volume_m3, g, n, out.estimated_steel_kg),
        "lateral_kn": out.staging_extra_axial_per_column_kn,
        "diameter_m": out.internal_diameter_m,
        "tank_height_m": out.cone_height_m + out.cylindrical_wall_height_m + out.top_dome_rise_m,
        "total_height_m": inp.staging_height_m + out.cone_height_m + out.cylindrical_wall_height_m + out.top_dome_rise_m,
        "column_dia_mm": out.staging_column_diameter_mm, "wall_mm": out.cylindrical_wall_thickness_mm,
        "foundation": out.foundation_type.replace("_", " "), "foundation_m2": out.foundation_area_m2,
        "concrete_m3": out.concrete_volume_m3, "steel_t": out.estimated_steel_kg / 1000,
        "case": out.governing_lateral_case,
        "valid": not any("NOT valid" in w for w in out.warnings),
    }


def recommend(site):
    """Recommended and cheapest designs for one tank site."""
    cands = []
    for n in COLUMNS:
        for g in GRADES:
            for hd in SHAPES:
                s = design(site, n, g, hd)[2]
                if s["valid"]:
                    cands.append(s)
    if not cands:
        return None
    front = [a for a in cands if not any(
        b["cost"] <= a["cost"] and b["lateral_kn"] <= a["lateral_kn"] and (b["cost"] < a["cost"] or b["lateral_kn"] < a["lateral_kn"])
        for b in cands if b is not a)]
    c0, c1 = min(a["cost"] for a in front), max(a["cost"] for a in front)
    l0, l1 = min(a["lateral_kn"] for a in front), max(a["lateral_kn"] for a in front)
    pick = min(front, key=lambda a: math.hypot((a["cost"] - c0) / ((c1 - c0) or 1), (a["lateral_kn"] - l0) / ((l1 - l0) or 1)))
    cheapest = min(cands, key=lambda a: a["cost"])
    if pick is cheapest:
        why = "It is also the cheapest design that passes every check."
    else:
        why = (f"It costs {100 * (pick['cost'] / cheapest['cost'] - 1):.1f} % more than the cheapest design "
               f"({cheapest['num_columns']} columns, M{cheapest['grade']}, H/D {cheapest['hd_ratio']}), and each column "
               f"carries {100 * (1 - pick['lateral_kn'] / cheapest['lateral_kn']):.0f} % less extra load from "
               f"{pick['case'].split()[0]}: the best balance between cost and safety margin.")
    return {"pick": pick, "cheapest": cheapest, "why": why, "front": len(front), "tried": len(cands)}


# ------------------------------------------------------------------ all tanks side by side, in 3D
GAP_M = 8.0


def lineup_scene(tanks, flat=False):
    """tanks: list of {"label", "site", "num_columns", "grade", "hd_ratio", "ground_m"}.
    Each tank is drawn to the same scale, standing on its own ground level (so a tank that can feed
    another by gravity is seen standing higher), side by side along one line. Heights and ground
    differences are to true scale. flat=True stands every tank on the same level, to compare sizes."""
    built = []
    for t in tanks:
        inp, out, s = design(t["site"], t["num_columns"], t["grade"], t["hd_ratio"])
        built.append((t, inp, out, s, build_scene(inp, out)))
    widths = [max(o.internal_diameter_m / 2, o.cone_bottom_diameter_m / 2 + o.foundation_size_m / 2) + 1.0
              for _, _, o, _, _ in built]
    total_w = sum(2 * w for w in widths) + GAP_M * (len(built) - 1)
    base = min(t["ground_m"] for t, *_ in built) - 2.0
    x = -total_w / 2
    parts, lines, labels = [], [], []
    top = 0.0
    for (t, inp, out, s, sc), w in zip(built, widths):
        cx = x + w
        dz = 2.0 if flat else t["ground_m"] - base

        def move(p):
            return [round(p[0] + cx, 3), round(p[1], 3), round(p[2] + dz, 3)]
        for p in sc["parts"]:
            parts.append({**p, "polys": [[move(q) for q in poly] for poly in p["polys"]]})
        for ln in sc["lines"]:
            lines.append({**ln, "pts": [move(q) for q in ln["pts"]]})
        # the ground this tank stands on, as a block from the lowest ground up to its own level
        r = w + 1.0
        parts.append({"name": "Ground", "color": "#cbbf9f", "alpha": 1.0, "info": f"ground {t['ground_m']:.1f} m",
                      "polys": _block(cx, r, 0.0, dz - 0.5)})
        h = sc["height"] + dz
        top = max(top, h)
        labels.append({"p": [round(cx, 2), 0, round(h + 1.5, 2)],
                       "text": f"{t['label']}: {t['site']['capacity_kl']:.0f} kL, Ø{out.internal_diameter_m:.1f} m, "
                               f"{s['total_height_m']:.1f} m tall, top at {t['ground_m'] + s['total_height_m']:.0f} m"})
        labels.append({"p": [round(cx + r, 2), 0, round(dz - 0.5, 2)],
                       "text": f"ground level {t['ground_m']:.0f} m above sea level"})
        x = cx + w + GAP_M
    return {"parts": parts, "lines": lines, "labels": labels, "height": round(top + 3, 2),
            "radius": round(total_w / 2 + 2, 2)}


def _block(cx, r, z0, z1):
    """A square block (four sides and a top) centred at (cx, 0), from z0 to z1."""
    if z1 <= z0 + 1e-6:
        z1 = z0 + 0.3
    c = [(cx - r, -r), (cx + r, -r), (cx + r, r), (cx - r, r)]
    polys = [[[c[i][0], c[i][1], z0], [c[(i + 1) % 4][0], c[(i + 1) % 4][1], z0],
              [c[(i + 1) % 4][0], c[(i + 1) % 4][1], z1], [c[i][0], c[i][1], z1]] for i in range(4)]
    k = 8                                             # top in small tiles, so the painter's sort stays right
    for i in range(k):
        for j in range(k):
            x0, x1 = cx - r + 2 * r * i / k, cx - r + 2 * r * (i + 1) / k
            y0, y1 = -r + 2 * r * j / k, -r + 2 * r * (j + 1) / k
            polys.append([[x0, y0, z1], [x1, y0, z1], [x1, y1, z1], [x0, y1, z1]])
    return [[[round(v, 3) for v in q] for q in poly] for poly in polys]
