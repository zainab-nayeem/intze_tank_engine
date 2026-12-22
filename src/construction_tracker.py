"""
Construction tracker -- keeps the optimizer working WITH the site team
across the whole project, not just at the start.

The engineer records what actually happens (progress, concrete stock,
site changes). The tracker keeps a saved project state (project_state.json)
and, on request, answers: "given what is already built and what we have
left, what is the SMALLEST change that keeps the project safe and on cost?"

Core ideas
  * Stage progress -> overall % complete (weights below are an editable
    assumption, not a standard).
  * Locks: what is already built cannot change. Column count, tank shape
    and the tank's diameter are locked once foundation work starts (the
    footings fix the column circle); each stage that has started keeps the
    concrete grade it started with, and its as-built dimensions.
  * Demand revision: if the town needs more (or less) water after the
    foundation is built, the diameter stays and the engine finds the new
    wall height; built columns and foundation are then re-checked.
    Refused once the cylindrical wall has started.
  * Material shortage is a QUANTITY: concrete stock per grade (m3). A
    grade is usable only if the stock covers everything still to be cast
    in that grade.
  * Minimal change: options are ranked by how many decisions they change,
    then by cost-to-complete. Dominated options (costlier AND less safe)
    are dropped first.
  * As-built check: if the site changes after columns are built (e.g.
    seismic re-classification), built columns are compared with what the
    new conditions require; a shortfall is flagged with an indicative
    jacketing (strengthening) estimate.

Everything uses the real engineering engine -- no surrogate -- because
at most 4 x 5 x 8 = 160 designs exist, so exact evaluation takes about a second.
"""

import codes
import json
import math
import os
import sys
from datetime import datetime

from models import DesignInputs
from intze_design_engine import design_intze_tank
import cost_model as cm
from optimizer import HD_OPTIONS

STATE_FILE = "project_state.json"
GRADES = list(codes.ALLOWED_GRADES)   # IS 3370 (Part 1):2009: at least M30 for a tank
COLUMN_OPTIONS = [6, 8, 10, 12]

# Weight of each stage in "% complete" (assumption -- editable).
STAGE_WEIGHTS = {
    "foundation": 0.15, "staging": 0.25, "container_bottom": 0.20,
    "wall": 0.20, "top_dome": 0.10, "finishing": 0.10,
}
STAGE_NAMES = {"foundation": "Foundation", "staging": "Staging columns", "container_bottom": "Tank bottom",
               "wall": "Cylindrical wall", "top_dome": "Top dome", "finishing": "Finishing"}
# Stages that cast concrete we can quantify from the engine.
CONCRETE_STAGES = ["foundation", "staging", "container_bottom", "wall", "top_dome"]

DEFAULT_SITE = {
    "capacity_liters": 500_000, "staging_height_m": 16.0, "soil_bearing_kpa": 150.0,
    "wind_speed_m_s": 44.0, "seismic_zone_factor": 0.16,
}


# ------------------------------------------------------------------ engine glue
def _design(site, n, grade, hd=0.4, geometry=None):
    """geometry (once the foundation is built): diameter, bottom ring ratio and dome rise
    are kept as built, so a new capacity changes only the wall height."""
    g = geometry or {}
    inputs = DesignInputs(
        capacity_liters=site["capacity_liters"], staging_height_m=site["staging_height_m"],
        num_columns=n, soil_bearing_capacity_kpa=site["soil_bearing_kpa"],
        concrete_grade_mpa=float(grade), hd_ratio=hd,
        basic_wind_speed_m_s=site["wind_speed_m_s"], seismic_zone_factor=site["seismic_zone_factor"],
        seismic_soil_type=site.get("seismic_soil_type"),
        fixed_diameter_m=g.get("diameter_m"), cone_bottom_ratio=g.get("cone_bottom_ratio"),
        bottom_dome_rise_ratio=g.get("bottom_rise_ratio"),
    )
    return inputs, design_intze_tank(inputs)


def stage_volumes(inputs, out):
    """Concrete volume (m3) per construction stage, from the engine."""
    return dict(out.stage_volumes_m3)


def plan_design(st, plan=None):
    """Design for a plan (default: the current plan), respecting the built geometry."""
    p = plan or st["plan"]
    return _design(st["site"], p["num_columns"], p["grade"], p.get("hd_ratio", 0.4), st.get("geometry"))


def _factor(grade):
    return cm.GRADE_COST_FACTOR.get(int(grade), 1.0)


def _m3_cost(volume, grade, steel_per_m3):
    """Relative cost of cast concrete with its steel (same units as cost_model.py)."""
    return volume * (_factor(grade) + steel_per_m3 * cm.STEEL_COST_PER_KG_RELATIVE)


def _steel_rate(out):
    return out.estimated_steel_kg / max(out.concrete_volume_m3, 1e-9)       # kg of steel per m3 of concrete


def cost_spent(st):
    """Relative cost of the work already cast (concrete with its steel)."""
    _, out = plan_design(st)
    rate = _steel_rate(out)
    n = (st.get("built") or st["plan"])["num_columns"]
    return sum(_m3_cost(st["stage_volume_m3"][s] * st["progress"][s] / 100, st["stage_grade"][s], rate)
               for s in CONCRETE_STAGES if s in st["stage_grade"]) \
        + n * cm.PER_COLUMN_OVERHEAD_RELATIVE * st["progress"]["staging"] / 100.0


# ------------------------------------------------------------------ state
def _now():
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def new_state(site=None):
    site = dict(site or DEFAULT_SITE)
    # baseline plan = compromise pick of the optimizer for the original site
    from adaptive_reoptimizer import reoptimize
    pick = reoptimize(site, {})["ideal_pick"]
    plan = {"num_columns": pick["num_columns"], "grade": pick["grade"], "hd_ratio": pick["hd_ratio"]}
    st = {
        "site": site,
        "plan": plan,
        "original_plan": dict(plan), "original_site": dict(site),
        "geometry": None,       # diameter etc. as built, set when the foundation starts
        "progress": {s: 0.0 for s in STAGE_WEIGHTS},
        "stage_grade": {}, "stage_volume_m3": {},
        "built": {},            # as-built column data, set when staging starts
        "stock_m3": {},         # grade -> m3 available (absent = unlimited)
        "max_cost": None,       # cost cap in rupees (cost to complete)
        "cap_in_rupees": True,
        "report": {},           # what the engineer reported from site, in site terms
        "last_options": [],
        "log": [],
    }
    log(st, "init", f"Project created. Baseline plan: {pick['num_columns']} columns, "
                    f"M{pick['grade']}, tank shape H/D {pick['hd_ratio']} (compromise pick of the optimizer).")
    return st


def load_state():
    if not os.path.exists(STATE_FILE):
        print("No project yet. Run:  python construction_tracker.py init")
        sys.exit(1)
    with open(STATE_FILE) as f:
        st = json.load(f)
    if st.get("max_cost") is not None and not st.get("cap_in_rupees"):     # older projects kept the cap in M20 units
        st["max_cost"] = cm.rupees(st["max_cost"])
    st["cap_in_rupees"] = True
    st.setdefault("report", {})
    return st


def save_state(st):
    with open(STATE_FILE, "w") as f:
        json.dump(st, f, indent=2)


def log(st, kind, text):
    st["log"].append({"time": _now(), "type": kind, "text": text})


def overall_progress(st):
    return sum(STAGE_WEIGHTS[s] * st["progress"][s] for s in STAGE_WEIGHTS)


def locked_columns(st):
    return st["progress"]["foundation"] > 0 or st["progress"]["staging"] > 0


# ------------------------------------------------------------------ updates
def set_progress(st, stage, pct):
    if stage not in STAGE_WEIGHTS:
        print(f"Unknown stage '{stage}'. Stages: {', '.join(STAGE_WEIGHTS)}")
        return
    pct = max(0.0, min(100.0, float(pct)))
    before = st["progress"][stage]
    first_start = before == 0 and pct > 0
    st["progress"][stage] = pct
    if first_start:
        n, g = st["plan"]["num_columns"], st["plan"]["grade"]
        if stage in CONCRETE_STAGES:
            inputs, out = plan_design(st)
            if st.get("geometry") is None and stage in ("foundation", "staging"):
                st["geometry"] = {"diameter_m": out.internal_diameter_m,
                                  "cone_bottom_ratio": out.cone_bottom_ratio_used,
                                  "bottom_rise_ratio": out.bottom_dome_rise_ratio_used}
                log(st, "lock", f"Tank diameter {out.internal_diameter_m} m and column circle "
                                f"{out.cone_bottom_diameter_m} m are now fixed by the footings.")
            if stage == "foundation":
                st["built_foundation"] = {"area_m2": out.foundation_area_m2, "type": out.foundation_type}
            st["stage_grade"][stage] = g
            st["stage_volume_m3"][stage] = round(stage_volumes(inputs, out)[stage], 3)
            if stage == "staging":
                st["built"] = {"num_columns": n, "grade": g, "hd_ratio": st["plan"].get("hd_ratio", 0.4),
                               "column_dia_mm": out.staging_column_diameter_mm,
                               "staging_height_m": st["site"]["staging_height_m"]}
        log(st, "progress", f"{STAGE_NAMES[stage]} started in M{g} ({n} columns plan): "
                            f"its grade and sizes are now locked.")
    log(st, "progress", f"{STAGE_NAMES[stage]} {pct:.0f}% done. Whole project {overall_progress(st):.0f}% done.")
    # concrete used since the last report comes out of the store by itself
    if stage in st["stage_volume_m3"] and pct > before:
        g = str(st["stage_grade"][stage])
        used = st["stage_volume_m3"][stage] * (pct - before) / 100
        if st["stock_m3"].get(g) is not None:
            st["stock_m3"][g] = round(max(0.0, st["stock_m3"][g] - used), 2)
            log(st, "stock", f"{used:.1f} m³ of M{g} used for {STAGE_NAMES[stage].lower()}; M{g} left in store: {st['stock_m3'][g]:.1f} m³.")


# ------------------------------------------------------------------ site report -> progress
# The engineer reports what is physically done, the way it is written in a daily progress
# report; the percentages are worked out here.
PART_ITEMS = {
    "container_bottom": [("girder", "Bottom ring girder", 0.30), ("cone", "Conical wall", 0.30),
                         ("bottom_dome", "Bottom dome", 0.30), ("ring_beam", "Ring beam", 0.10)],
    "top_dome": [("top_ring", "Top ring beam", 0.30), ("top_dome", "Top dome", 0.70)],
    "finishing": [("plaster", "Inside waterproof plaster", 0.25), ("pipes", "Inlet, outlet, overflow pipes and valves", 0.25),
                  ("ladder", "Ladder, railing, lightning conductor", 0.25), ("leak_test", "Water-tightness test passed (IS 3370)", 0.25)],
}
# names of 3D parts that a ticked item makes solid
PART_3D = {"girder": "Bottom ring girder", "cone": "Conical wall", "bottom_dome": "Bottom dome",
           "ring_beam": "Ring beam", "top_dome": "Top dome"}


def site_measures(st):
    """What the engineer can report for each stage, with today's plan sizes."""
    inputs, out = plan_design(st)
    vol = st["stage_volume_m3"].get("foundation") or stage_volumes(inputs, out)["foundation"]
    return {"foundation_m3": round(vol, 1), "storeys": int(out.staging_num_bracing_tiers),
            "wall_m": round(out.cylindrical_wall_height_m, 2)}


def report_to_progress(st, rep):
    """Turn a site report into % per stage. rep keys: foundation_m3, storeys_done, wall_m,
    and a list 'done' of ticked items."""
    m = site_measures(st)
    done = set(rep.get("done", []))
    pct = {
        "foundation": 100 * min(float(rep.get("foundation_m3") or 0) / max(m["foundation_m3"], 1e-9), 1),
        "staging": 100 * min(int(rep.get("storeys_done") or 0) / max(m["storeys"], 1), 1),
        "wall": 100 * min(float(rep.get("wall_m") or 0) / max(m["wall_m"], 1e-9), 1),
    }
    for stage, items in PART_ITEMS.items():
        pct[stage] = 100 * sum(w for key, _, w in items if key in done)
    return {s: round(v, 1) for s, v in pct.items()}


def record_site_report(st, rep):
    """Save the report and update every stage that moved. Returns the stages that changed."""
    new = report_to_progress(st, rep)
    st["report"] = {"foundation_m3": float(rep.get("foundation_m3") or 0), "storeys_done": int(rep.get("storeys_done") or 0),
                    "wall_m": float(rep.get("wall_m") or 0), "done": sorted(set(rep.get("done", [])))}
    changed = []
    for stage in STAGE_WEIGHTS:                       # in building order, so the locks happen in order
        if abs(new[stage] - st["progress"][stage]) > 0.05:
            set_progress(st, stage, new[stage])
            changed.append(stage)
    return changed


def current_report(st):
    """The last site report; for a project whose progress was entered as % (older projects),
    the equivalent report is worked out so the form starts from what is already recorded."""
    if st.get("report"):
        return st["report"]
    m = site_measures(st)
    p = st["progress"]
    done = [key for stage, items in PART_ITEMS.items() for key, _, _ in items if p[stage] >= 100]
    return {"foundation_m3": round(m["foundation_m3"] * p["foundation"] / 100, 1),
            "storeys_done": int(round(m["storeys"] * p["staging"] / 100)),
            "wall_m": round(m["wall_m"] * p["wall"] / 100, 2), "done": done}


def done_parts(st):
    """3D parts the engineer has ticked as finished."""
    return [PART_3D[k] for k in st.get("report", {}).get("done", []) if k in PART_3D]


def set_stock(st, grade, m3):
    g = str(int(grade))
    if m3 is None:
        st["stock_m3"].pop(g, None)
        log(st, "stock", f"M{g} stock set to unlimited.")
    else:
        st["stock_m3"][g] = float(m3)
        log(st, "stock", f"M{g} concrete in store: {float(m3):.1f} m³.")


def set_demand(st, capacity_kl):
    """The town's demand was revised: new tank capacity in kL."""
    cap = float(capacity_kl) * 1000
    if st["progress"]["wall"] > 0:
        msg = (f"REFUSED: capacity cannot change to {capacity_kl} kL -- the cylindrical wall is already being "
               "cast. Extra demand must go to a second tank or a raised wall designed by the engineer.")
        print(msg)
        log(st, "refused", msg)
        return
    old = st["site"]["capacity_liters"] / 1000
    st["site"]["capacity_liters"] = cap
    how = ("the diameter is kept as built, so the wall height changes" if st.get("geometry")
           else "nothing is built yet, so the whole tank is re-proportioned")
    log(st, "demand", f"Demand revised: capacity {old:.0f} kL -> {float(capacity_kl):.0f} kL ({how}).")


def set_site(st, key, value):
    if key == "capacity_liters":                    # a capacity change is a demand revision
        set_demand(st, float(value) / 1000)
        return
    if key not in DEFAULT_SITE:
        print(f"Unknown site field '{key}'. Fields: {', '.join(DEFAULT_SITE)}")
        return
    value = float(value)
    if key == "staging_height_m" and st["progress"]["staging"] > 0:
        msg = (f"REFUSED: staging height cannot change from {st['site'][key]} m to {value} m -- "
               "columns are already being cast. This would need a column-extension design "
               "decision by the project engineer.")
        print(msg)
        log(st, "refused", msg)
        return
    old = st["site"][key]
    st["site"][key] = value
    log(st, "site", f"Site data changed: {key} {old} -> {value}.")


# ------------------------------------------------------------------ analysis
def _need_by_grade(st, n, grade_for_free, hd):
    """Concrete still to be cast, grouped by grade, for a candidate plan."""
    need, cost = {}, 0.0
    inputs, out = _design(st["site"], n, grade_for_free, hd, st.get("geometry"))
    free_vol = stage_volumes(inputs, out)
    rate = _steel_rate(out)
    left = {int(k): v for k, v in st["stock_m3"].items() if v is not None}   # store, used up as we go
    for s in CONCRETE_STAGES:
        p = st["progress"][s] / 100.0
        parts = []
        if s in st["stage_grade"]:                       # started: locked grade & volume
            g, v = st["stage_grade"][s], st["stage_volume_m3"][s] * (1 - p)
            if v > 0 and grade_for_free != g and can_finish_with(st, s, grade_for_free, n, hd):
                # use what is left of the started grade first, then switch to the new grade
                keep = v if g not in left else min(v, left[g])
                parts = [(g, keep), (grade_for_free, v - keep)]
            else:
                parts = [(g, v)]
        else:                                            # not started: free to choose
            parts = [(grade_for_free, free_vol[s])]
        for g, v in parts:
            if v <= 1e-9:
                continue
            if g in left:
                left[g] = max(0.0, left[g] - v)
            need[g] = need.get(g, 0.0) + v
            cost += _m3_cost(v, g, rate)
    # formwork, pits and joints of the columns still to be cast (same allowance as the design page)
    cost += n * cm.PER_COLUMN_OVERHEAD_RELATIVE * (1 - st["progress"]["staging"] / 100.0)
    return need, cost, out


def can_finish_with(st, stage, grade, n, hd):
    """May the unfinished part of a started stage be cast in another grade?
    A STRONGER grade is always safe. A WEAKER grade only for the columns, and only if the
    columns already cast are still big enough when designed with that grade."""
    locked = st["stage_grade"][stage]
    if grade >= locked:
        return True
    if stage == "staging" and st["built"]:
        b = st["built"]
        _, out = _design(st["site"], b["num_columns"], grade, hd, st.get("geometry"))
        return out.staging_column_diameter_mm <= b["column_dia_mm"] + 0.5
    return False


def _stock_ok(st, need):
    short = {}
    for g, v in need.items():
        stock = st["stock_m3"].get(str(g))
        if stock is not None and v > stock + 1e-9:
            short[g] = (v, stock)
    return short


def analyse(st):
    plan_n, plan_g = st["plan"]["num_columns"], st["plan"]["grade"]
    plan_h = st["plan"].get("hd_ratio", 0.4)
    col_opts = [st["built"]["num_columns"]] if locked_columns(st) and st["built"] else \
               ([plan_n] if locked_columns(st) else COLUMN_OPTIONS)
    hd_opts = [plan_h] if locked_columns(st) else HD_OPTIONS

    options = []
    for n in col_opts:
      for h in hd_opts:
        for g in GRADES:
            need, cost, out = _need_by_grade(st, n, g, h)
            if any("NOT valid" in w for w in out.warnings):
                continue
            short = _stock_ok(st, need)
            if short:
                continue
            total_cost = cost
            if st["max_cost"] is not None and cm.rupees(total_cost) > st["max_cost"]:
                continue
            changes = (0 if g == plan_g else 1) + (0 if n == plan_n else 1) + (0 if h == plan_h else 1)
            options.append({"num_columns": n, "grade": g, "hd_ratio": h, "cost_to_complete": round(total_cost, 2),
                            "lateral_kn": out.staging_extra_axial_per_column_kn,
                            "required_column_dia_mm": out.staging_column_diameter_mm,
                            "changes": changes, "need": {str(k): round(v, 2) for k, v in need.items()}})

    # drop dominated options (costlier AND less safe)
    def dominated(a):
        return any(b["cost_to_complete"] <= a["cost_to_complete"] and b["lateral_kn"] <= a["lateral_kn"]
                   and (b["cost_to_complete"] < a["cost_to_complete"] or b["lateral_kn"] < a["lateral_kn"])
                   for b in options if b is not a)
    options = [o for o in options if not dominated(o)]
    options.sort(key=lambda o: (o["changes"], o["cost_to_complete"]))

    # what the CURRENT plan would need
    cur_need, cur_cost, cur_out = _need_by_grade(st, plan_n, plan_g, plan_h)
    cur_short = _stock_ok(st, cur_need)

    # as-built check on columns
    shortfall = None
    if st["built"]:
        b = st["built"]
        _, req_out = _design(st["site"], b["num_columns"], b["grade"], b.get("hd_ratio", plan_h), st.get("geometry"))
        req = req_out.staging_column_diameter_mm
        if req > b["column_dia_mm"] + 0.5:
            extra = b["num_columns"] * math.pi / 4 * ((req / 1000) ** 2 - (b["column_dia_mm"] / 1000) ** 2) \
                    * b["staging_height_m"]
            shortfall = {"built_mm": b["column_dia_mm"], "required_mm": req,
                         "jacket_m3": round(extra, 2),
                         "jacket_cost": round(_m3_cost(extra, b["grade"], 78.5), 2)}     # 1 % steel = 78.5 kg/m3
    found_short = None
    if st.get("built_foundation"):
        bf = st["built_foundation"]
        if cur_out.foundation_area_m2 > bf["area_m2"] * 1.001:
            extra = (cur_out.foundation_area_m2 - bf["area_m2"]) * cur_out.foundation_depth_mm / 1000
            fg = st["stage_grade"].get("foundation", plan_g)
            found_short = {"built_m2": bf["area_m2"], "required_m2": cur_out.foundation_area_m2,
                           "extra_m3": round(extra, 2), "extra_cost": round(_m3_cost(extra, fg, _steel_rate(cur_out)), 2)}
    return {"options": options, "current_cost": round(cur_cost, 2), "current_short": cur_short,
            "shortfall": shortfall, "foundation_short": found_short, "current_need": cur_need,
            "current_out": cur_out}


# ------------------------------------------------------------------ reporting
def show_status(st):
    print("=" * 70)
    print(f"PROJECT STATUS   {overall_progress(st):.0f}% complete")
    print("=" * 70)
    for s, w in STAGE_WEIGHTS.items():
        bar = "#" * int(st["progress"][s] / 5) + "." * (20 - int(st["progress"][s] / 5))
        g = f"  [M{st['stage_grade'][s]} locked]" if s in st["stage_grade"] else ""
        print(f"  {s:<17} {bar} {st['progress'][s]:>4.0f}%  (weight {w*100:.0f}%){g}")
    site = st["site"]
    print(f"\nSite: staging {site['staging_height_m']:.0f} m | seismic factor {site['seismic_zone_factor']} | "
          f"wind {site['wind_speed_m_s']} m/s | soil {site['soil_bearing_kpa']:.0f} kPa")
    print(f"Capacity {site['capacity_liters'] / 1000:.0f} kL | Plan: {st['plan']['num_columns']} columns, "
          f"M{st['plan']['grade']}, tank shape H/D {st['plan'].get('hd_ratio', 0.4)}"
          + ("   (columns, shape and diameter LOCKED)" if locked_columns(st) else ""))
    if st["stock_m3"]:
        print("Concrete stock: " + ", ".join(f"M{g}: {v:.0f} m3" for g, v in sorted(st["stock_m3"].items())))
    if st["max_cost"]:
        print(f"Cost cap: Rs {st['max_cost']:,.0f}")


def advise(st):
    a = analyse(st)
    show_status(st)
    print("\n" + "-" * 70 + "\nADVICE\n" + "-" * 70)
    problems = False

    if a["shortfall"]:
        problems = True
        s = a["shortfall"]
        print(f"! BUILT COLUMNS UNDER-SIZED for current site data: built {s['built_mm']:.0f} mm, "
              f"now required {s['required_mm']:.0f} mm.")
        print(f"  Indicative fix: jacket (thicken) the columns -- about {s['jacket_m3']} m3 extra "
              f"concrete, relative cost +{s['jacket_cost']}. A structural engineer must design this.")
    if a["foundation_short"]:
        problems = True
        f = a["foundation_short"]
        print(f"! BUILT FOUNDATION TOO SMALL: built {f['built_m2']:.1f} m2, now required {f['required_m2']:.1f} m2. "
              f"Indicative fix: extend it -- about {f['extra_m3']} m3 extra concrete, relative cost +{f['extra_cost']}. "
              "A structural engineer must design this.")
    if a["current_short"]:
        problems = True
        for g, (need, have) in a["current_short"].items():
            print(f"! MATERIAL SHORTFALL: current plan needs {need:.1f} m3 of M{g} but only {have:.1f} m3 is available.")
    if not problems:
        print("No problems with the current plan.")

    opts = a["options"]
    st["last_options"] = opts
    plan_n, plan_g = st["plan"]["num_columns"], st["plan"]["grade"]
    if not opts:
        print("\nNO FEASIBLE OPTION with current stock / cap / locks.")
        print("Relax one of: concrete stock, cost cap, or an already-built element (needs engineer decision).")
        log(st, "advice", "No feasible option.")
        return
    print(f"\nOptions, smallest change first (cost-to-complete of current plan: {a['current_cost']}):")
    for i, o in enumerate(opts[:4], 1):
        tag = "KEEP CURRENT PLAN" if o["changes"] == 0 else f"{o['changes']} change(s)"
        delta = o["cost_to_complete"] - a["current_cost"]
        print(f"  {i}. {o['num_columns']} columns, M{o['grade']}, H/D {o['hd_ratio']}  [{tag}]  "
              f"cost-to-complete {o['cost_to_complete']} ({delta:+.1f}), "
              f"lateral load {o['lateral_kn']:.0f} kN/column")
        print(f"     concrete still needed: " + ", ".join(f"M{g}: {v} m3" for g, v in o["need"].items()))
    best = opts[0]
    if best["changes"] == 0:
        print("\nRECOMMENDATION: the remaining (not yet built) work can continue as planned"
              + (", BUT the built columns must be strengthened first -- see the warning above."
                 if a["shortfall"] else "."))
    else:
        print(f"\nRECOMMENDATION: switch remaining work to M{best['grade']}"
              + (f" and {best['num_columns']} columns" if best["num_columns"] != plan_n else "")
              + (f", tank shape H/D {best['hd_ratio']}" if best["hd_ratio"] != st["plan"].get("hd_ratio") else "")
              + " -- the smallest change that keeps the project feasible.")
    print("To adopt an option:  python construction_tracker.py accept <number>")
    log(st, "advice", f"Recommended: {best['num_columns']} columns M{best['grade']} H/D {best['hd_ratio']} "
                      f"({best['changes']} change(s)); {len(opts)} option(s) found."
                      + (" Column shortfall flagged." if a["shortfall"] else ""))


def accept(st, number):
    opts = st.get("last_options") or []
    i = int(number) - 1
    if i < 0 or i >= len(opts):
        print("No such option. Run 'advise' first.")
        return
    o = opts[i]
    for s in CONCRETE_STAGES:                         # started, unfinished stages that switch grade
        if s in st["stage_grade"] and st["progress"][s] < 100 and st["stage_grade"][s] != o["grade"] \
                and can_finish_with(st, s, o["grade"], o["num_columns"], o["hd_ratio"]):
            old = st["stage_grade"][s]
            left_old = st["stock_m3"].get(str(old))
            rest = st["stage_volume_m3"][s] * (1 - st["progress"][s] / 100)
            if left_old is None or left_old >= rest - 1e-6:
                continue                              # enough of the started grade: finish the stage as it is
            first = f"use the {left_old:.1f} m³ of M{old} still in store, then " if left_old else ""
            log(st, "decision", f"{STAGE_NAMES[s]}: {first}finish in M{o['grade']} instead of M{old}" + (" (a stronger grade is always safe)." if o["grade"] > old else "."))
            if s == "staging" and st["built"]:
                st["built"]["grade"] = min(st["built"]["grade"], o["grade"])   # check the columns with the weaker grade
            st["stage_grade"][s] = o["grade"]
    st["plan"] = {"num_columns": o["num_columns"], "grade": o["grade"], "hd_ratio": o["hd_ratio"]}
    log(st, "decision", f"Engineer accepted option {number}: plan is now "
                        f"{o['num_columns']} columns, M{o['grade']}, H/D {o['hd_ratio']} for all work not yet started.")
    print(f"Plan updated: {o['num_columns']} columns, M{o['grade']}, H/D {o['hd_ratio']} for remaining stages.")


def show_log(st):
    print("DECISION LOG")
    for e in st["log"]:
        print(f"  {e['time']}  [{e['type']}]  {e['text']}")


# ------------------------------------------------------------------ demo + CLI
def demo():
    print("\n##### DEMO: a project over time #####\n")
    st = new_state()
    show_status(st)

    print("\n>>> Site engineer: foundation done, columns 60% cast")
    set_progress(st, "foundation", 100)
    set_progress(st, "staging", 60)

    g = st["plan"]["grade"]
    print(f"\n>>> Store: only 40 m3 of M{g} left until next delivery")
    set_stock(st, g, 40)
    advise(st)
    accept(st, 1)

    print("\n>>> Authority: site re-classified to Seismic Zone V")
    set_site(st, "seismic_zone_factor", 0.36)
    advise(st)

    print("\n>>> Municipality revises the demand: the town now needs 600 kL")
    set_demand(st, 600)
    advise(st)

    print("\n>>> Designer tries to raise staging height after columns started")
    set_site(st, "staging_height_m", 20)

    print()
    show_log(st)
    return st


def main():
    args = sys.argv[1:]
    if not args:
        print(__doc__)
        print("Commands: init | status | progress <stage> <pct> | stock <grade> <m3|none> | "
              "site <field> <value> | demand <capacity_kl> | bars <wall|cone|ring|column> <dias e.g. 12,16> | "
              "cap <cost|none> | advise | accept <n> | log | demo")
        return
    cmd = args[0]
    if cmd == "demo":
        demo()
        return
    if cmd == "init":
        st = new_state()
        save_state(st)
        show_status(st)
        return
    st = load_state()
    if cmd == "status":
        show_status(st)
    elif cmd == "progress":
        set_progress(st, args[1], args[2]); show_status(st)
    elif cmd == "stock":
        set_stock(st, args[1], None if args[2].lower() == "none" else args[2]); show_status(st)
    elif cmd == "site":
        set_site(st, args[1], args[2]); show_status(st)
    elif cmd == "bars":
        import bar_substitution as bs
        _, out = plan_design(st)
        kind = args[1]
        dias = [int(x) for x in args[2].split(",")]
        area, extra = bs.from_design(out, kind)
        need, rows = bs.options(kind, area, dias, **extra)
        print(f"{bs.MEMBER_KINDS[kind]}: needs {need} mm2. Bars in store: {dias}")
        for r in rows:
            print(f"  {'OK' if r['ok'] else 'NO'}  {r['text']:<28} gives {r['provided_mm2']} mm2 ({r['excess_pct']:+.0f} %) {r['why']}")
        log(st, "bars", f"Bar substitution checked for {kind} with {dias} mm bars.")
    elif cmd == "demand":
        set_demand(st, args[1]); show_status(st)
    elif cmd == "cap":
        st["max_cost"] = None if args[1].lower() == "none" else float(args[1])
        log(st, "cap", f"Cost cap set to Rs {st['max_cost']}."); show_status(st)
    elif cmd == "advise":
        advise(st)
    elif cmd == "accept":
        accept(st, args[1])
    elif cmd == "log":
        show_log(st)
    else:
        print(f"Unknown command '{cmd}'.")
    save_state(st)


if __name__ == "__main__":
    main()
