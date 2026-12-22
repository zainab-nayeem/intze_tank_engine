"""
Multi-objective optimiser -- NSGA-II over three design choices, using the trained ML
surrogate models for fast scoring, then the real engine for the final answer.

The site fixes the capacity, staging height, soil, wind and earthquake zone. The
designer chooses:
  1. number of columns          6, 8, 10, 12
  2. concrete grade             M20, M25, M30, M35, M40
  3. tank shape (H/D ratio)     0.3 (short and wide) ... 1.0 (tall and narrow)
That is 4 x 5 x 8 = 160 possible designs.

Two goals, both made as small as possible:
  f1 = relative cost   (concrete x grade factor + steel + overhead per column, cost_model.py)
  f2 = extra axial load per column from wind/earthquake (lower = more safety margin)
They pull against each other, so there is no single best design: NSGA-II finds the
PARETO SET, the designs where neither goal can be improved without making the other worse.

Surrogate in the loop
  NSGA-II scores candidates with the fast ML models. Every candidate it returns is
  then re-designed by the real engine, and any design the real numbers show to be
  beaten on both goals is removed (refine_with_real_engine). The real engine decides.

NSGA-II settings: population 40, 40 generations, seed 42 (reproducible). The three
choices are searched as numbers and rounded to the nearest allowed option.
"""

import codes
import numpy as np
import pandas as pd
import joblib
from pymoo.core.problem import Problem
from pymoo.algorithms.moo.nsga2 import NSGA2
from pymoo.optimize import minimize

from models import DesignInputs
from intze_design_engine import design_intze_tank
from cost_model import total_relative_cost
from train_surrogate import INPUT_FEATURES

NUM_COLUMNS_OPTIONS = [6, 8, 10, 12]
CONCRETE_GRADE_OPTIONS = list(codes.ALLOWED_GRADES)     # IS 3370 (Part 1):2009: at least M30 for the tank
HD_OPTIONS = [0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0]

_MODELS = {}


def _models():
    if not _MODELS:
        for k in ("concrete_volume_m3", "estimated_steel_kg", "staging_extra_axial_per_column_kn"):
            _MODELS[k] = joblib.load(f"surrogate_{k}.joblib")
    return _MODELS


def surrogate_score(site, n, grade, hd):
    """Fast estimate of (cost, extra axial load) from the ML models."""
    row = pd.DataFrame([{
        "capacity_liters": site["capacity_liters"], "staging_height_m": site["staging_height_m"],
        "num_columns": n, "soil_bearing_capacity_kpa": site["soil_bearing_kpa"], "concrete_grade_mpa": grade,
        "basic_wind_speed_m_s": site["wind_speed_m_s"], "seismic_zone_factor": site["seismic_zone_factor"],
        "hd_ratio": hd}])[INPUT_FEATURES]
    m = _models()
    volume = m["concrete_volume_m3"].predict(row)[0]
    steel = m["estimated_steel_kg"].predict(row)[0]
    return total_relative_cost(volume, grade, n, steel), m["staging_extra_axial_per_column_kn"].predict(row)[0]


class TankDesignProblem(Problem):
    def __init__(self, site, options):
        self.site, self.options = site, options
        super().__init__(n_var=3, n_obj=2, xl=np.zeros(3), xu=np.array([len(o) - 1 for o in options], dtype=float))
        self._cache = {}

    def pick(self, x):
        return tuple(o[int(round(np.clip(v, 0, len(o) - 1)))] for v, o in zip(x, self.options))

    def _evaluate(self, X, out, *args, **kwargs):
        F = np.zeros((X.shape[0], 2))
        for i, x in enumerate(X):
            key = self.pick(x)
            if key not in self._cache:
                self._cache[key] = surrogate_score(self.site, *key)
            F[i] = self._cache[key]
        out["F"] = F


def _pareto(rows, f1, f2):
    keep = []
    for i, a in enumerate(rows):
        if not any(b[f1] <= a[f1] and b[f2] <= a[f2] and (b[f1] < a[f1] or b[f2] < a[f2])
                   for j, b in enumerate(rows) if j != i):
            keep.append(a)
    return sorted(keep, key=lambda r: r[f1])


def run_optimization(site, pop_size=40, n_gen=40, column_options=None, grade_options=None, hd_options=None):
    """column_options / grade_options / hd_options restrict the search, e.g. columns already
    built or a grade that is no longer supplied. Default: all options."""
    options = (list(column_options or NUM_COLUMNS_OPTIONS), list(grade_options or CONCRETE_GRADE_OPTIONS),
               list(hd_options or HD_OPTIONS))
    problem = TankDesignProblem(site, options)
    size = len(options[0]) * len(options[1]) * len(options[2])
    if size <= 40 or min(len(o) for o in options) == 1:
        # Small or locked search space: score every option directly (exact Pareto set).
        keys = [(n, g, h) for n in options[0] for g in options[1] for h in options[2]]
    else:
        minimize(problem, NSGA2(pop_size=pop_size), ("n_gen", n_gen), seed=42, verbose=False)
        keys = list(problem._cache)                 # every design NSGA-II looked at
    rows = []
    for n, g, h in keys:
        cost, axial = problem._cache.get((n, g, h)) or surrogate_score(site, n, g, h)
        rows.append({"num_columns": n, "concrete_grade_mpa": g, "hd_ratio": h,
                     "surrogate_cost": round(float(cost), 2), "surrogate_extra_axial_kn": round(float(axial), 1)})
    # The ML models are about 2-4 % off, so a design just behind the ML front may really be on it.
    # Keep the first three fronts as candidates; the real engine makes the final cut.
    candidates, rest = [], rows
    for _ in range(3):
        front = _pareto(rest, "surrogate_cost", "surrogate_extra_axial_kn")
        candidates += front
        rest = [r for r in rest if r not in front]
    return sorted(candidates, key=lambda r: r["surrogate_cost"])


def design_options(site, shapes=(0.3, 0.5, 0.7, 0.9), column_options=None, grade_options=None):
    """One design idea per tank shape: for each H/D, the cheapest combination of columns and
    grade, designed by the real engine. Gives the client genuinely different-looking options."""
    ideas = []
    for h in shapes:
        best = None
        for n in column_options or NUM_COLUMNS_OPTIONS:
            for g in grade_options or CONCRETE_GRADE_OPTIONS:
                o = design_for(site, n, g, h)
                if any("NOT valid" in w for w in o.warnings):
                    continue
                cost = total_relative_cost(o.concrete_volume_m3, g, n, o.estimated_steel_kg)
                if best is None or cost < best["real_cost"]:
                    best = {"hd_ratio": h, "num_columns": n, "concrete_grade_mpa": g, "real_cost": round(cost, 2),
                            "real_diameter_m": o.internal_diameter_m, "wall_height_m": o.cylindrical_wall_height_m,
                            "real_column_dia_mm": o.staging_column_diameter_mm,
                            "real_extra_axial_kn": o.staging_extra_axial_per_column_kn,
                            "concrete_m3": o.concrete_volume_m3, "steel_kg": o.estimated_steel_kg}
        if best:
            ideas.append(best)
    return ideas


def design_for(site, n, grade, hd):
    return design_intze_tank(DesignInputs(
        capacity_liters=site["capacity_liters"], staging_height_m=site["staging_height_m"], num_columns=n,
        soil_bearing_capacity_kpa=site["soil_bearing_kpa"], concrete_grade_mpa=float(grade),
        basic_wind_speed_m_s=site["wind_speed_m_s"], seismic_zone_factor=site["seismic_zone_factor"],
        hd_ratio=hd, seismic_soil_type=site.get("seismic_soil_type")))


def verify_against_real_engine(candidate, site):
    real = design_for(site, candidate["num_columns"], candidate["concrete_grade_mpa"], candidate["hd_ratio"])
    return {
        "real_cost": round(total_relative_cost(real.concrete_volume_m3, candidate["concrete_grade_mpa"],
                                               candidate["num_columns"], real.estimated_steel_kg), 2),
        "real_extra_axial_kn": real.staging_extra_axial_per_column_kn,
        "real_column_dia_mm": real.staging_column_diameter_mm,
        "real_diameter_m": real.internal_diameter_m,
        "valid": not any("NOT valid" in w for w in real.warnings),
    }


def refine_with_real_engine(candidates, site):
    """Re-design every candidate with the real engine and keep only the designs that are
    still not beaten on both goals. Returns (kept designs, number removed)."""
    rows = [{**c, **verify_against_real_engine(c, site)} for c in candidates]
    rows = [r for r in rows if r["valid"]]
    keep = _pareto(rows, "real_cost", "real_extra_axial_kn")
    return keep, len(candidates) - len(keep)


if __name__ == "__main__":
    SITE = {"capacity_liters": 500_000, "staging_height_m": 16.0, "soil_bearing_kpa": 150.0,
            "wind_speed_m_s": 44.0, "seismic_zone_factor": 0.16}
    print(f"=== Optimising: {SITE} ===\n")
    cands = run_optimization(SITE)
    final, dropped = refine_with_real_engine(cands, SITE)
    print(f"NSGA-II (with the ML models) proposed {len(cands)} designs; the real engine removed {dropped}.")
    print(f"Pareto-optimal designs ({len(final)}), real-engine values:\n")
    print(f"  {'columns':>7} {'grade':>5} {'H/D':>4} {'tank dia':>8} {'col dia':>7} {'cost':>7} {'load/col kN':>11}   (ML guess)")
    for c in final:
        print(f"  {c['num_columns']:>7} {'M' + str(c['concrete_grade_mpa']):>5} {c['hd_ratio']:>4} "
              f"{c['real_diameter_m']:>7.2f}m {c['real_column_dia_mm']:>6.0f} {c['real_cost']:>7.1f} "
              f"{c['real_extra_axial_kn']:>11.0f}   ({c['surrogate_cost']:.0f}, {c['surrogate_extra_axial_kn']:.0f})")
    print("\nOne design idea per tank shape (cheapest for that shape, real engine):")
    for d in design_options(SITE):
        print(f"  H/D {d['hd_ratio']}: tank {d['real_diameter_m']:.2f} m wide x {d['wall_height_m']:.2f} m tall, "
              f"{d['num_columns']} columns of {d['real_column_dia_mm']:.0f} mm, M{d['concrete_grade_mpa']}, "
              f"concrete {d['concrete_m3']:.0f} m3, steel {d['steel_kg'] / 1000:.1f} t, cost {d['real_cost']:.0f}")
