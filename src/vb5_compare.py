"""
Comparison with the original VB5 Intze design program (1998 project report).

1. Copy vb5_example.csv to vb5_private.csv and fill the copy with ONE design from the VB5
   program / its report: the inputs (capacity, columns, grade, and the dimensions it chose)
   and the results it printed. Leave a result blank if it is not given.
   vb5_private.csv and vb5_comparison.csv are listed in .gitignore: the VB5 numbers stay on
   your computer and never go to GitHub.
2. Run:  python vb5_compare.py
3. Our engine designs the same tank WITH THE SAME DIMENSIONS (diameter, bottom ring, dome
   rises, cone angle), so every member is compared like for like. The table shows both values
   and the difference in %; it is saved as vb5_comparison.csv.

Where the two differ, the usual reasons are the code and load changes since 1998:
  * steel stress in water-retaining members 150 N/mm2 (IS 3370:1965) -> 130 N/mm2 (IS 3370:2009)
  * water 10 kN/m3 -> 9.81 kN/m3; roof live load 0.75 -> 1.5 kN/m2 (IS 875 Part 2)
  * the 1998 wall is tapered and its steel uses the average tension of the bottom 1 m; ours uses
    one thickness and the full tension at the base
"""

import csv
import os

from models import DesignInputs
from intze_design_engine import design_intze_tank

RESULTS = [  # csv name, label, value from our design
    ("water_depth_m", "Water depth in the cylinder (m)", lambda o: o.cylindrical_wall_height_m - o.free_board_m),
    ("top_dome_radius_m", "Top dome sphere radius (m)", lambda o: o.top_dome_radius_m),
    ("top_dome_thickness_mm", "Top dome thickness (mm)", lambda o: o.top_dome_thickness_mm),
    ("top_dome_thrust_kn_per_m", "Top dome meridional thrust (kN/m)", lambda o: o.top_dome_thrust_kn_per_m),
    ("top_ring_tension_kn", "Top ring beam hoop tension (kN)", lambda o: o.top_ring_hoop_tension_kn),
    ("wall_hoop_tension_kn_per_m", "Wall hoop tension at the base (kN/m)", lambda o: o.wall_hoop_tension_kn_per_m),
    ("wall_thickness_mm", "Wall thickness at the base (mm)", lambda o: o.cylindrical_wall_thickness_mm),
    ("wall_hoop_steel_mm2_per_m", "Wall hoop steel at the base (mm2/m)", lambda o: o.cylindrical_wall_hoop_steel_mm2_per_m),
    ("middle_ring_tension_kn", "Middle ring beam hoop tension (kN)", lambda o: o.ring_beam_hoop_tension_kn),
    ("middle_ring_steel_mm2", "Middle ring beam steel (mm2)", lambda o: o.ring_beam_steel_mm2),
    ("cone_thickness_mm", "Cone thickness (mm)", lambda o: o.cone_thickness_mm),
    ("cone_push_kn_per_m", "Cone inward push at bottom ring (kN/m)", lambda o: o.intze_cone_push_kn_per_m),
    ("bottom_dome_radius_m", "Bottom dome sphere radius (m)", lambda o: o.bottom_dome_radius_m),
    ("bottom_dome_thickness_mm", "Bottom dome thickness (mm)", lambda o: o.bottom_dome_thickness_mm),
    ("bottom_dome_thrust_kn_per_m", "Bottom dome meridional thrust (kN/m)", lambda o: o.bottom_dome_thrust_kn_per_m),
    ("dome_push_kn_per_m", "Bottom dome outward push (kN/m)", lambda o: o.intze_dome_push_kn_per_m),
    ("net_push_kn_per_m", "Net push on bottom ring, out + / in - (kN/m)", lambda o: o.intze_net_push_kn_per_m),
    ("girder_support_moment_knm", "Bottom girder moment at a column (kN m)", lambda o: o.girder_support_moment_knm),
    ("girder_depth_mm", "Bottom girder depth (mm)", lambda o: o.bottom_ring_girder_mm[1]),
]


def read(path=None):
    path = path or ("vb5_private.csv" if os.path.exists("vb5_private.csv") else "vb5_example.csv")
    vals = {}
    with open(path, encoding="utf-8") as f:
        for row in csv.DictReader(f):
            v = (row.get("vb5_value") or "").strip()
            if v:
                vals[row["item"].strip()] = float(v)
    return vals


def design_same_tank(v):
    D = v["diameter_m"]
    d0 = v["bottom_ring_diameter_m"]
    return design_intze_tank(DesignInputs(
        capacity_liters=v["capacity_kl"] * 1000, num_columns=int(v.get("num_columns", 6)),
        concrete_grade_mpa=v.get("concrete_grade_mpa", 20), staging_height_m=v.get("staging_height_m", 16),
        fixed_diameter_m=D, cone_bottom_ratio=d0 / D, bottom_dome_rise_ratio=v["bottom_dome_rise_m"] / d0,
        top_dome_rise_ratio=v["top_dome_rise_m"] / D, cone_angle_deg=v.get("cone_angle_deg", 45.0)))


def compare(v):
    o = design_same_tank(v)
    rows = []
    for key, label, get in RESULTS:
        ours = get(o)
        old = v.get(key)
        rows.append({"result": label, "VB5 (1998)": "" if old is None else old, "ours (2026)": round(ours, 2),
                     "difference %": "" if not old else round(100 * (ours - old) / abs(old), 1)})
    return rows, o


def main():
    v = read()
    need = ("capacity_kl", "diameter_m", "bottom_ring_diameter_m", "top_dome_rise_m", "bottom_dome_rise_m")
    if any(k not in v for k in need):
        print("Fill vb5_private.csv first (a copy of vb5_example.csv): at least " + ", ".join(need) + ".")
        return
    rows, o = compare(v)
    w = max(len(r["result"]) for r in rows)
    print(f"Same tank, same dimensions: {v['capacity_kl']:.0f} kL, D {v['diameter_m']} m, bottom ring "
          f"{v['bottom_ring_diameter_m']} m, {int(v.get('num_columns', 6))} columns, M{v.get('concrete_grade_mpa', 20):.0f}\n")
    print(f"{'result':<{w}}  {'VB5 (1998)':>11}  {'ours (2026)':>11}  {'diff %':>7}")
    for r in rows:
        print(f"{r['result']:<{w}}  {str(r['VB5 (1998)']):>11}  {r['ours (2026)']:>11}  {str(r['difference %']):>7}")
    with open("vb5_comparison.csv", "w", newline="", encoding="utf-8") as f:
        wr = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        wr.writeheader()
        wr.writerows(rows)
    print("\nSaved vb5_comparison.csv")


if __name__ == "__main__":
    main()
