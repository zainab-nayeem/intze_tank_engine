"""
Cylindrical wall of the Intze tank -- working stress design for a liquid-retaining wall.

The water pushes outward on the round wall. This puts the wall in HOOP TENSION:
a pull around the ring, like the tension in a barrel's hoop. It is largest at the
bottom of the wall, where the water is deepest.

    Hoop tension per metre height at depth H:   T = gamma_w * H * D / 2        (kN/m)

Two things are designed from T:

1. Hoop steel (the steel must carry all of T):
       As = T / sigma_st                (sigma_st = 130 N/mm2, IS 3370 Part 2)
   but not less than the minimum steel for water-retaining members (IS 3370 Part 2).

2. Wall thickness (the concrete must not crack, so the wall stays watertight):
   the tensile stress in the uncracked section must stay below sigma_ct:
       sigma = T / (1000 t + (m - 1) As)  <=  sigma_ct
   which gives
       t >= ( T / sigma_ct  -  (m - 1) As ) / 1000
   (m = modular ratio = 280 / (3 sigma_cbc), IS 456 Annex B).
   This is the standard "resistance to cracking" check of IS 3370 (Part 2).

The tension at the base is used for the whole wall height, which is safe
(conservative): the wall is not tapered.
"""

import math
import codes

MIN_WALL_THICKNESS_MM = 150.0


def design_cylindrical_wall(diameter_m, water_head_m, grade):
    T = codes.UNIT_WEIGHT_WATER * water_head_m * diameter_m / 2          # kN per m height
    m = codes.modular_ratio(grade)
    sigma_ct = codes.SIGMA_CT[grade]
    sigma_st = codes.SIGMA_ST_LIQUID

    t = MIN_WALL_THICKNESS_MM
    for _ in range(50):                                                   # steel and thickness depend on each other
        As_req = T * 1000 / sigma_st                                      # mm2 per m height
        As_min = codes.min_steel_fraction(t) * 1000 * t
        As = max(As_req, As_min)
        t_need = (T * 1000 / sigma_ct - (m - 1) * As) / 1000              # mm
        t_new = max(MIN_WALL_THICKNESS_MM, math.ceil(t_need / 10.0) * 10.0)
        if t_new == t:
            break
        t = t_new
    stress = T * 1000 / (1000 * t + (m - 1) * As)
    vertical_steel = codes.min_steel_fraction(t) * 1000 * t               # mm2 per m length, minimum steel
    return {
        "hoop_tension_kn_per_m": T, "thickness_mm": t, "hoop_steel_mm2_per_m": As,
        "vertical_steel_mm2_per_m": vertical_steel, "tensile_stress_mpa": stress,
        "sigma_ct": sigma_ct, "sigma_st": sigma_st, "modular_ratio": m,
        "note": (f"Wall: hoop tension at base T = gamma_w H D/2 = {T:.1f} kN/m; steel As = T/{sigma_st:.0f} "
                 f"= {As:.0f} mm2/m (IS 3370 Part 2); thickness {t:.0f} mm keeps the uncracked tensile stress "
                 f"T/(1000t + (m-1)As) = {stress:.2f} <= {sigma_ct} N/mm2 (IS 3370 Part 2, m = {m:.2f})."),
    }
