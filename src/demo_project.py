"""
A complete demonstration project, from the region to the finished tank, using every part
of the platform. Run:   python demo_project.py
Everything it prints and saves comes from the real engine. Files go to the folder demo_output/
(your own project, project_state.json, is not touched).

The story (demonstration data around Siliguri, IS 1893 zone IV; the zones are not a real survey):
  1. REGION     6 zones + a river intake -> population forecast, demand, how many tanks,
                where, how tall the staging must be, and the pumping-main network.
  2. OPTIONS    for the largest tank: the best trade-off designs (NSGA-II + real engine)
                and one idea per tank shape.
  3. CHOICE     the engineer picks one design; its full design is shown.
  4. BUILD      construction starts: the foundation is finished.
  5. PROBLEM 1  before the columns start, the ready-mix plant stops supplying the chosen grade.
  6. PROBLEM 2  with the columns half cast, the municipality adds a colony: the tank must
                hold 20 % more water.
  7. PROBLEM 3  the store has no 16 mm bars for the wall.
  8. RESULT     original plan vs final plan, the cost of the changes, and the cost of
                starting again from scratch (what the minimal-change approach saved).
  9. SENSITIVITY how each input changes the design (one input changed at a time).
"""

import csv
import json
import os
import shutil

for _var in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "LOKY_MAX_CPU_COUNT"):
    os.environ.setdefault(_var, "1")

import regional_planner as rp                      # noqa: E402
import optimizer as opt                            # noqa: E402
import construction_tracker as ct                  # noqa: E402
import bar_substitution as bs                      # noqa: E402
from models import DesignInputs                    # noqa: E402
from intze_design_engine import design_intze_tank  # noqa: E402
from cost_model import total_relative_cost         # noqa: E402
from tank_geometry import build_scene              # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "demo_output")


def head(n, title, what):
    print("\n" + "=" * 78 + f"\nSTEP {n}. {title}\n" + "=" * 78)
    print(f"What this shows: {what}\n")


def cost_of(o, grade, n):
    return total_relative_cost(o.concrete_volume_m3, grade, n, o.estimated_steel_kg)


def save_csv(name, rows):
    with open(os.path.join(OUT, name), "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)


def page_3d(name, title, designs):
    """Stand-alone page with our own 3D viewer: designs = [(label, inputs, outputs)]."""
    with open(os.path.join(HERE, "static", "tank3d.js"), encoding="utf-8") as f:
        viewer = f.read()
    scenes = [build_scene(i, o) for _, i, o in designs]
    cells = "".join(f'<div class="c"><h3>{lab}</h3><canvas id="v{k}"></canvas></div>' for k, (lab, _, _) in enumerate(designs))
    starts = "".join(f"TankViewer(document.getElementById('v{k}'), S[{k}]);" for k in range(len(designs)))
    html = f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>{title}</title>
<style>body{{font-family:Arial,sans-serif;margin:16px}} .g{{display:flex;gap:16px;flex-wrap:wrap}}
.c{{flex:1;min-width:380px}} canvas{{width:100%;height:520px;border:1px solid #ccc;display:block}}</style></head>
<body><h2>{title}</h2><p>Drag to rotate, scroll to zoom. Drawn to scale from the engine's dimensions.</p>
<div class="g">{cells}</div><script>{viewer}</script><script>var S={json.dumps(scenes)};
window.addEventListener('load',function(){{{starts}}});</script></body></html>"""
    with open(os.path.join(OUT, name), "w", encoding="utf-8") as f:
        f.write(html)


def main():
    if os.path.isdir(OUT):
        shutil.rmtree(OUT)
    os.makedirs(OUT)
    ct.STATE_FILE = os.path.join(OUT, "demo_state.json")

    # ------------------------------------------------------------------ 1. region
    head(1, "THE REGION: how many tanks, where, how tall, and the pipes",
         "population forecast -> demand -> storage; every grouping of zones tried; staging from "
         "ground levels; Census-style zones; pumping mains from the river intake.")
    zones = rp.load_zones(os.path.join(HERE, "zones_demo.csv"))
    arrangements = rp.plan(zones)
    rp.report(zones, arrangements)
    best = min(arrangements, key=rp.total)
    rp.save_outputs(zones, best)
    for f in ("regional_plan.csv", "regional_map.html"):
        if os.path.exists(os.path.join(HERE, f)):
            shutil.copy(os.path.join(HERE, f), OUT)

    # the largest tank of the chosen arrangement becomes the demo construction project
    g = max(best["groups"], key=lambda x: x["capacity_kl"])
    members = [zones[k] for k in g["zones"]]
    site = {"capacity_liters": g["capacity_kl"] * 1000, "staging_height_m": float(g["staging_m"]),
            "soil_bearing_kpa": min(z["soil"] for z in members),
            "wind_speed_m_s": max(z["wind"] for z in members),
            "seismic_zone_factor": max(z["seismic"] for z in members),
            "seismic_soil_type": max((z["seismic_soil"] for z in members), key=rp._SOIL_RANK.get)}
    print(f"\n-> The demo builds the largest tank: {g['capacity_kl']:.0f} kL on {g['staging_m']} m staging for "
          f"{', '.join(z['name'] for z in members)} (soil {site['soil_bearing_kpa']:.0f} kPa, wind {site['wind_speed_m_s']:.0f} m/s, "
          f"zone factor {site['seismic_zone_factor']}, {site['seismic_soil_type']} soil).")

    # ------------------------------------------------------------------ 2. options
    head(2, "DESIGN OPTIONS for that tank",
         "NSGA-II searches columns x grade x tank shape with the ML models; the real engine re-designs "
         "every candidate and keeps the best trade-offs (cost against load per column).")
    cands = opt.run_optimization(site)
    pareto, dropped = opt.refine_with_real_engine(cands, site)
    print(f"NSGA-II proposed {len(cands)}; the real engine removed {dropped}. Best trade-offs:")
    print(f"  {'#':>2} {'columns':>7} {'grade':>5} {'H/D':>4} {'tank dia':>8} {'col dia':>7} {'cost':>7} {'load/col kN':>11}")
    for k, c in enumerate(pareto, 1):
        print(f"  {k:>2} {c['num_columns']:>7} {'M' + str(c['concrete_grade_mpa']):>5} {c['hd_ratio']:>4} "
              f"{c['real_diameter_m']:>7.2f}m {c['real_column_dia_mm']:>6.0f} {c['real_cost']:>7.1f} {c['real_extra_axial_kn']:>11.0f}")
    save_csv("step2_pareto_options.csv", pareto)
    ideas = opt.design_options(site)
    print("\nOne idea per tank shape (what the client can compare by eye):")
    for d in ideas:
        print(f"  H/D {d['hd_ratio']}: {d['real_diameter_m']:.2f} m wide x {d['wall_height_m']:.2f} m tall, "
              f"{d['num_columns']} x {d['real_column_dia_mm']:.0f} mm columns, M{d['concrete_grade_mpa']}, cost {d['real_cost']:.0f}")
    save_csv("step2_one_idea_per_shape.csv", ideas)
    shapes = []
    for d in ideas:
        i = DesignInputs(capacity_liters=site["capacity_liters"], staging_height_m=site["staging_height_m"],
                         num_columns=d["num_columns"], concrete_grade_mpa=d["concrete_grade_mpa"], hd_ratio=d["hd_ratio"],
                         soil_bearing_capacity_kpa=site["soil_bearing_kpa"], basic_wind_speed_m_s=site["wind_speed_m_s"],
                         seismic_zone_factor=site["seismic_zone_factor"], seismic_soil_type=site["seismic_soil_type"])
        shapes.append((f"H/D {d['hd_ratio']}", i, design_intze_tank(i)))
    page_3d("step2_shapes_3d.html", "One design idea per tank shape", shapes)

    # ------------------------------------------------------------------ 3. choice
    head(3, "THE ENGINEER CHOOSES",
         "a balanced pick: within 5 % of the cheapest cost, the one with the least load per column "
         "(more safety margin for little money). Its full design follows.")
    cheapest = min(c["real_cost"] for c in pareto)
    pick = min((c for c in pareto if c["real_cost"] <= 1.05 * cheapest), key=lambda c: c["real_extra_axial_kn"])
    n0, g0, h0 = pick["num_columns"], pick["concrete_grade_mpa"], pick["hd_ratio"]
    i0, o0 = ct._design(site, n0, g0, h0)
    c0 = cost_of(o0, g0, n0)
    print(f"Chosen: {n0} columns, M{g0}, tank shape H/D {h0} -- cost {c0:.1f} "
          f"(cheapest option {cheapest:.1f}, +{100 * (c0 / cheapest - 1):.1f} %).\n")
    print(f"  Tank {o0.internal_diameter_m:.2f} m wide, wall {o0.cylindrical_wall_height_m:.2f} m "
          f"(free board {o0.free_board_m:.2f} m), water held {o0.actual_water_volume_m3:.0f} m3")
    print(f"  Wall {o0.cylindrical_wall_thickness_mm:.0f} mm, hoop steel {o0.cylindrical_wall_hoop_steel_mm2_per_m:.0f} mm2/m; "
          f"cone {o0.cone_thickness_mm:.0f} mm; domes {o0.top_dome_thickness_mm:.0f} / {o0.bottom_dome_thickness_mm:.0f} mm")
    print(f"  Intze balance: cone pushes in {o0.intze_cone_push_kn_per_m} kN/m, bottom dome pushes out "
          f"{o0.intze_dome_push_kn_per_m} kN/m")
    print(f"  Earthquake: Ti {o0.impulsive_period_s} s, Tc {o0.convective_period_s} s, base shear {o0.base_shear_kn:.0f} kN, "
          f"sloshing wave {o0.sloshing_height_m} m ({o0.governing_lateral_detail} governs)")
    print(f"  Columns {o0.staging_column_diameter_mm:.0f} mm (combined stress ratio {o0.column_interaction_ratio}), "
          f"{o0.staging_num_bracing_tiers - 1} bracing levels")
    print(f"  Foundation: {o0.foundation_type}, {o0.foundation_area_m2} m2, {o0.foundation_depth_mm:.0f} mm deep")
    print(f"  Quantities: concrete {o0.concrete_volume_m3:.0f} m3, steel {o0.estimated_steel_kg / 1000:.1f} t")

    # ------------------------------------------------------------------ 4. build
    head(4, "CONSTRUCTION STARTS",
         "the tracker records progress; once the footings are cast the column count, tank shape and "
         "diameter are locked, because the footings fix the column circle.")
    st = ct.new_state(site)
    st["plan"] = {"num_columns": n0, "grade": g0, "hd_ratio": h0}
    st["original_plan"] = dict(st["plan"])
    ct.log(st, "decision", f"Engineer chose {n0} columns, M{g0}, H/D {h0} from the options.")
    ct.set_progress(st, "foundation", 100)
    ct.save_state(st)
    ct.show_status(st)

    # ------------------------------------------------------------------ 5. problem 1
    head(5, f"PROBLEM 1: before the columns start, the plant stops supplying M{g0}",
         "stock of the chosen grade set to zero; the tracker re-designs everything not yet built and "
         "lists the options, smallest change first. The column count stays (footings are cast).")
    ct.set_stock(st, g0, 0)
    ct.advise(st)
    ct.accept(st, 1)
    ct.set_progress(st, "staging", 50)
    ct.save_state(st)

    # ------------------------------------------------------------------ 6. problem 2
    head(6, "PROBLEM 2: a new colony is added -- the tank must hold 20 % more",
         "the diameter is already fixed by the footings, so the engine finds a taller wall, then "
         "re-checks the built columns and the built foundation.")
    a_pre = ct.analyse(st)                     # cost to finish the 1500 kL tank as now planned
    finish_as_planned = ct.cost_spent(st) + a_pre["current_cost"] + 3 * st["plan"]["num_columns"]
    new_cap = round(site["capacity_liters"] / 1000 * 1.2)
    ct.set_demand(st, new_cap)
    ct.advise(st)
    if st.get("last_options"):
        ct.accept(st, 1)
    ct.save_state(st)

    # ------------------------------------------------------------------ 7. problem 3
    head(7, "PROBLEM 3: no 16 mm bars in the store for the wall",
         "bar substitution: same steel area or more, IS 456 spacing rules, from the sizes in stock.")
    _, o_now = ct.plan_design(st)
    area, extra = bs.from_design(o_now, "wall")
    need, rows = bs.options("wall", area, [10, 12, 20], **extra)
    print(f"Wall hoop steel needed: {need} mm2 per m (wall {extra['thickness_mm']:.0f} mm). In store: 10, 12, 20 mm.")
    for r in rows:
        print(f"  {'OK' if r['ok'] else 'NO'}  {r['text']:<26} gives {r['provided_mm2']} mm2 ({r['excess_pct']:+.0f} %) {r['why']}")
    ct.log(st, "bars", f"Wall bars substituted: {rows[0]['text']}.")
    ct.save_state(st)

    # ------------------------------------------------------------------ 8. result
    head(8, "RESULT: original plan vs final plan",
         "what the problems cost with the minimal-change approach, against throwing the design away "
         "and starting again for the new demand.")
    i1, o1 = ct.plan_design(st)
    n1, g1 = st["plan"]["num_columns"], st["plan"]["grade"]
    a_end = ct.analyse(st)
    spent = ct.cost_spent(st)
    repairs = (a_end["shortfall"] or {}).get("jacket_cost", 0) + (a_end["foundation_short"] or {}).get("extra_cost", 0)
    route_a = spent + a_end["current_cost"] + repairs + 3 * n1          # 3 per column: cost_model overhead
    site_new = dict(st["site"])

    def best_fresh(s):
        c = min(opt.refine_with_real_engine(opt.run_optimization(s), s)[0], key=lambda r: r["real_cost"])
        return c["real_cost"], c

    fresh_cost, fresh = best_fresh(site_new)
    route_b = spent + fresh_cost                                         # cast work is wasted
    extra_site = {**site, "capacity_liters": site_new["capacity_liters"] - site["capacity_liters"]}
    small_cost, small = best_fresh(extra_site)
    route_c = finish_as_planned + small_cost                             # finish as planned + a small 2nd tank
    rows = [
        {"": "Capacity (kL)", "original": round(site["capacity_liters"] / 1000), "final": round(site_new["capacity_liters"] / 1000)},
        {"": "Plan", "original": f"{n0} col, M{g0}, H/D {h0}", "final": f"{n1} col, M{g1}"},
        {"": "Tank (m)", "original": f"{o0.internal_diameter_m:.2f} x {o0.cylindrical_wall_height_m:.2f}",
         "final": f"{o1.internal_diameter_m:.2f} x {o1.cylindrical_wall_height_m:.2f}"},
        {"": "Column diameter needed (mm)", "original": o0.staging_column_diameter_mm, "final": o1.staging_column_diameter_mm},
        {"": "Concrete (m3)", "original": round(o0.concrete_volume_m3), "final": round(o1.concrete_volume_m3)},
        {"": "Steel (t)", "original": round(o0.estimated_steel_kg / 1000, 1), "final": round(o1.estimated_steel_kg / 1000, 1)},
    ]
    for r in rows:
        print(f"  {r['']:<28} {str(r['original']):>22}  ->  {r['final']}")
    print(f"\n  Original plan, 1500 kL ............................................. {c0:8.1f}")
    print(f"  Three ways to deliver {site_new['capacity_liters'] / 1000:.0f} kL now (work already cast: {spent:.1f}):")
    print(f"   A. Keep building, raise the wall, strengthen columns and foundation  {route_a:8.1f}"
          f"   (spent {spent:.0f} + to finish {a_end['current_cost']:.0f} + repairs {repairs:.0f} + columns {3 * n1})")
    print(f"   B. Demolish and start again with the best new design ............... {route_b:8.1f}"
          f"   (wasted {spent:.0f} + new {fresh_cost:.0f}: {fresh['num_columns']} col, M{fresh['concrete_grade_mpa']})")
    print(f"   C. Finish the tank as planned + a second small tank of {extra_site['capacity_liters'] / 1000:.0f} kL ..... {route_c:8.1f}"
          f"   ({finish_as_planned:.0f} + {small_cost:.0f}: {small['num_columns']} col, M{small['concrete_grade_mpa']})")
    best_route = min((route_a, "A"), (route_b, "B"), (route_c, "C"))
    print("  (Route C also needs land, a foundation survey and a pipe connection for the second tank, not counted here.)")
    print(f"\n  Cheapest: route {best_route[1]}. The platform shows the engineer all three with their numbers; "
          "the decision stays with the engineer.")
    rows += [{"": "Route A cost", "original": "", "final": round(route_a, 1)},
             {"": "Route B cost", "original": "", "final": round(route_b, 1)},
             {"": "Route C cost", "original": "", "final": round(route_c, 1)}]
    save_csv("step8_before_after.csv", rows)
    page_3d("step8_before_after_3d.html", "Original plan (left) and final plan (right)",
            [("Original plan", i0, o0), ("Final plan", i1, o1)])
    with open(os.path.join(OUT, "step8_decision_log.txt"), "w", encoding="utf-8") as f:
        for e in st["log"]:
            f.write(f"{e['time']}  [{e['type']}]  {e['text']}\n")
    print("\n  Decision log:")
    for e in st["log"]:
        print(f"   - [{e['type']}] {e['text']}")

    # ------------------------------------------------------------------ 9. sensitivity
    head(9, "SENSITIVITY: what each input does to the design",
         "one input changed at a time (others as chosen in step 3); the change in column size, "
         "concrete, steel and cost.")
    base = dict(capacity_liters=site["capacity_liters"], staging_height_m=site["staging_height_m"], num_columns=n0,
                concrete_grade_mpa=float(g0), hd_ratio=h0, soil_bearing_capacity_kpa=site["soil_bearing_kpa"],
                basic_wind_speed_m_s=site["wind_speed_m_s"], seismic_zone_factor=site["seismic_zone_factor"],
                seismic_soil_type=site["seismic_soil_type"])
    ob = design_intze_tank(DesignInputs(**base))
    cb = cost_of(ob, g0, n0)
    cases = [("Capacity +20 %", "capacity_liters", base["capacity_liters"] * 1.2),
             ("Staging +4 m", "staging_height_m", base["staging_height_m"] + 4),
             ("Seismic zone one higher", "seismic_zone_factor", {0.10: 0.16, 0.16: 0.24, 0.24: 0.36}.get(base["seismic_zone_factor"], 0.36)),
             ("Wind +5 m/s", "basic_wind_speed_m_s", base["basic_wind_speed_m_s"] + 5),
             ("Soil bearing -30 %", "soil_bearing_capacity_kpa", base["soil_bearing_capacity_kpa"] * 0.7),
             ("Soft soil (spectrum)", "seismic_soil_type", "soft"),
             ("Tank shape H/D 0.8", "hd_ratio", 0.8)]
    out_rows = []
    print(f"  {'change':<24} {'column mm':>10} {'concrete m3':>12} {'steel t':>8} {'cost':>8} {'cost %':>7}")
    print(f"  {'(as chosen)':<24} {ob.staging_column_diameter_mm:>10.0f} {ob.concrete_volume_m3:>12.0f} "
          f"{ob.estimated_steel_kg / 1000:>8.1f} {cb:>8.1f} {'':>7}")
    for label, key, val in cases:
        o = design_intze_tank(DesignInputs(**{**base, key: val}))
        c = cost_of(o, g0, n0)
        out_rows.append({"change": label, "column_mm": o.staging_column_diameter_mm, "concrete_m3": round(o.concrete_volume_m3, 1),
                         "steel_t": round(o.estimated_steel_kg / 1000, 2), "cost": round(c, 1), "cost_change_pct": round(100 * (c / cb - 1), 1)})
        print(f"  {label:<24} {o.staging_column_diameter_mm:>10.0f} {o.concrete_volume_m3:>12.0f} "
              f"{o.estimated_steel_kg / 1000:>8.1f} {c:>8.1f} {100 * (c / cb - 1):>+6.1f}%")
    save_csv("step9_sensitivity.csv", out_rows)

    print("\n" + "=" * 78)
    print(f"Done. Tables, maps and 3D pages saved in: {OUT}")
    print("Open regional_map.html, step2_shapes_3d.html and step8_before_after_3d.html in a browser.")


if __name__ == "__main__":
    main()
