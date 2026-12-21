"""
Validation of the Intze design engine (v1.0).

Run:  python validate_engine.py        -> prints PASS/FAIL for every check, saves validation_report.csv

Four kinds of checks:

  A. INDEPENDENT RECALCULATION
     The main results are worked out again HERE, by hand-style formulas, from the
     engine's final dimensions. The IS code tables (sigma_ct, sigma_cc, sigma_cbc, Sa/g,
     k2) are typed out again in this file on purpose -- this file does not import
     codes.py, shells.py or wind_seismic.py. If the engine has a coding mistake, the
     two answers disagree.
       A1 capacity      water volume = cylinder + cone frustum - bottom dome cap
       A2 wall          hoop tension, steel stress 130 N/mm2, uncracked concrete stress <= sigma_ct
       A3 domes         sphere radius Rs = (a^2 + h^2) / 2h
       A4 Intze         cone push and bottom-dome push nearly balance at the bottom ring
       A5 earthquake    impulsive/convective masses, periods, base shear, sloshing (IS 1893 Part 2)
       A6 wind          IS 875 Part 3 force and base moment
       A7 columns       extra axial load 2M/(n r), column end moment, slenderness, interaction <= 1
       A8 foundation    bearing pressure <= SBC (x 1.25 with wind/earthquake)

  B. PHYSICAL SENSE -- the engine must move the right way when one input changes
     (bigger tank -> wider; more columns -> less load per column; stronger zone -> more shear ...).

  C. LITERATURE TREND -- the cheapest tank shape (H/D) is compared with published studies
     that found shallow Intze tanks (H/D about 0.3-0.5) most economical:
       - Saxena & Pathak (2024), Indian J. Eng. Mater. Sci. 31, 679-686
       - Tata Consulting Engineers, "Economical design of Intze type elevated service reservoirs"

  D. EQUILIBRIUM -- loads going in must come out: water weight = 9.81 x volume, foundation
     load = tank + water + roof live load + staging.

  E. SITE AND WATER SUPPLY -- town look-ups return the values printed in the IS 875 / IS 1893
     town lists; the Census data adds up to India's 2011 total and finds the right district; Hazen-Williams loss recomputed by hand; the minimum spanning tree is never
     longer than joining every tank straight to the source; staging = rise + residual + friction.

What this does NOT prove: that the engine equals a full design office calculation
(no bar detailing, no crack-width calculation, no pile design). Comparison against a
real project design made with the original VB5 program is the next step.
"""

import csv
import math

from models import DesignInputs
from intze_design_engine import design_intze_tank
from cost_model import total_relative_cost

RESULTS = []

# --- IS code values typed again (NOT imported from codes.py) ---
GAMMA_W = 9.81                                                # kN/m3
SIGMA_CT = {20: 1.2, 25: 1.3, 30: 1.5, 35: 1.6, 40: 1.7}     # IS 3370 Part 2
SIGMA_CBC = {20: 7.0, 25: 8.5, 30: 10.0, 35: 11.5, 40: 13.0}  # IS 456 Table 21
G = 9.81


def sa_g(T, soil="medium"):                                   # IS 1893 Part 1, Fig. 2 (5 % damping)
    corner, tail = {"rock": (0.40, 1.00), "medium": (0.55, 1.36), "soft": (0.67, 1.67)}[soil]
    if T < 0.10:
        return 1 + 15 * T
    if T <= corner:
        return 2.5
    return min(tail / T, 2.5) if T <= 4.0 else tail / 4.0


def k2(z):                                                    # IS 875 Part 3, Table 2, terrain category 2
    rows = [(10, 1.00), (15, 1.05), (20, 1.07), (30, 1.12), (50, 1.17), (100, 1.24), (150, 1.28)]
    if z <= 10:
        return 1.00
    for (z1, k1), (z2, kk) in zip(rows, rows[1:]):
        if z <= z2:
            return k1 + (kk - k1) * (z - z1) / (z2 - z1)
    return 1.28


def min_steel(t_mm):                                          # IS 3370 Part 2 minimum steel
    t = min(max(t_mm, 100), 450)
    return 0.0024 - (0.0024 - 0.0016) * (t - 100) / 350


def check(group, name, engine_value, expected, rel_tol=0.01, abs_tol=0.0, note=""):
    ok = abs(engine_value - expected) <= max(abs_tol, rel_tol * abs(expected))
    RESULTS.append({"group": group, "check": name, "engine": round(engine_value, 3),
                    "independent": round(expected, 3), "result": "PASS" if ok else "FAIL", "note": note})
    return ok


def check_true(group, name, condition, detail=""):
    RESULTS.append({"group": group, "check": name, "engine": "", "independent": "",
                    "result": "PASS" if condition else "FAIL", "note": detail})
    return condition


# ---------------------------------------------------------------------------------------------
def A_independent(cap_l, h_s, n, grade, hd, wind=44.0, zone=0.16, soil="medium", sbc=150.0):
    inp = DesignInputs(capacity_liters=cap_l, staging_height_m=h_s, num_columns=n, concrete_grade_mpa=grade,
                       hd_ratio=hd, basic_wind_speed_m_s=wind, seismic_zone_factor=zone,
                       seismic_soil_type=soil, soil_bearing_capacity_kpa=sbc)
    o = design_intze_tank(inp)
    tag = f"A [{cap_l / 1000:.0f} kL, {h_s} m, {n} col, M{grade}, H/D {hd}, Z {zone}, {soil} soil]"

    D, R = o.internal_diameter_m, o.internal_diameter_m / 2
    H = o.cylindrical_wall_height_m - o.free_board_m          # water depth in the cylinder
    a0 = o.cone_bottom_diameter_m / 2
    hc, f = o.cone_height_m, o.bottom_dome_rise_m

    # A1 capacity
    V = (math.pi * D * D / 4 * H + math.pi * hc / 3 * (R * R + R * a0 + a0 * a0)
         - math.pi * f / 6 * (3 * a0 * a0 + f * f))
    check(tag, "A1 water held = cylinder + cone - bottom dome cap (m3)", o.actual_water_volume_m3, V)
    check(tag, "A1 water held = requested capacity (m3)", V, cap_l / 1000, rel_tol=0.01)
    check(tag, "A1 cone height = (R - a0) tan(angle) (m)", hc, (R - a0) * math.tan(math.radians(inp.cone_angle_deg)))

    # A2 cylindrical wall
    T = GAMMA_W * H * D / 2                                   # kN per m height
    As = o.cylindrical_wall_hoop_steel_mm2_per_m
    t = o.cylindrical_wall_thickness_mm
    m = 280 / (3 * SIGMA_CBC[grade])
    check_true(tag, "A2 wall hoop steel carries all the tension at <= 130 N/mm2",
               T * 1000 / As <= 130.5, f"T = {T:.1f} kN/m, steel stress {T * 1000 / As:.1f} N/mm2")
    check_true(tag, "A2 wall hoop steel >= IS 3370 minimum", As >= min_steel(t) * 1000 * t / 2 - 1,
               f"{As:.0f} >= {min_steel(t) * 1000 * t / 2:.0f} mm2/m (each face)")
    s_ct = T * 1000 / (1000 * t + (m - 1) * As)
    check_true(tag, "A2 uncracked concrete tension <= sigma_ct (no cracking, IS 3370)", s_ct <= SIGMA_CT[grade] + 1e-3,
               f"{s_ct:.3f} <= {SIGMA_CT[grade]} N/mm2")

    # A3 domes
    a_top = R
    check(tag, "A3 top dome sphere radius (a^2+h^2)/2h (m)", o.top_dome_radius_m,
          (a_top ** 2 + o.top_dome_rise_m ** 2) / (2 * o.top_dome_rise_m), rel_tol=0.03)
    check(tag, "A3 bottom dome sphere radius (a0^2+f^2)/2f (m)", o.bottom_dome_radius_m, (a0 * a0 + f * f) / (2 * f))

    # A4 Intze balance
    imb = abs(o.intze_net_push_kn_per_m) / o.intze_cone_push_kn_per_m
    check_true(tag, "A4 Intze principle: cone and bottom dome pushes within 15 % of each other", imb <= 0.15,
               f"cone {o.intze_cone_push_kn_per_m} vs dome {o.intze_dome_push_kn_per_m} kN/m ({100 * imb:.0f} %)")

    # A5 earthquake, IS 1893 Part 2 -- recomputed from the engine's sizes and weights
    water_kn = GAMMA_W * o.actual_water_volume_m3
    container_kn = o.total_dead_load_kn - water_kn
    ms = (container_kn + o.staging_self_weight_kn / 3) / G
    mw = water_kn / G
    h = o.actual_water_volume_m3 / (math.pi * D * D / 4)
    x = h / D
    mi = mw * math.tanh(0.866 / x) / (0.866 / x)
    mc = mw * 0.23 / x * math.tanh(3.68 * x)
    n_pan = o.staging_num_bracing_tiers
    L = h_s / n_pan
    d = o.staging_column_diameter_mm / 1000
    E = 5000 * math.sqrt(grade) * 1000
    Ks = n * 12 * E * (math.pi * d ** 4 / 64) / L ** 3 / n_pan
    Ti = 2 * math.pi * math.sqrt((mi + ms) / Ks)
    Tc = 2 * math.pi / math.sqrt(3.68 * math.tanh(3.68 * x)) * math.sqrt(D / G)
    Rf = 2.5
    Ahi = zone / 2 * 1.5 / Rf * sa_g(Ti, soil)
    Ahc = zone / 2 * 1.5 / Rf * 1.75 * sa_g(Tc, soil)
    Vfull = math.hypot(Ahi * (mi + ms) * G, Ahc * mc * G)
    check(tag, "A5 impulsive period Ti = 2 pi sqrt((mi+ms)/Ks) (s)", o.impulsive_period_s, Ti, rel_tol=0.01)
    check(tag, "A5 convective period Tc = Cc sqrt(D/g) (s)", o.convective_period_s, Tc, rel_tol=0.01)
    check(tag, "A5 sloshing wave = Ahc R D / 2 (m)", o.sloshing_height_m, Ahc * Rf * D / 2, rel_tol=0.01)
    check_true(tag, "A5 free board >= sloshing wave (IS 1893 Part 2)", o.free_board_m >= o.sloshing_height_m - 1e-3,
               f"{o.free_board_m} m >= {o.sloshing_height_m} m")
    if o.governing_lateral_detail == "seismic (tank full)":
        check(tag, "A5 base shear, tank full, SRSS of impulsive + convective (kN)", o.base_shear_kn, Vfull)

    # A6 wind, IS 875 Part 3
    D_out = D + 2 * t / 1000
    tank_h = hc + o.cylindrical_wall_height_m + o.top_dome_rise_m
    Vz = wind * k2(h_s + tank_h)
    pz = 0.6 * Vz * Vz
    area = D_out * tank_h
    if area <= 10:
        Ka = 1.0
    elif area <= 25:
        Ka = 1.0 - 0.1 * (area - 10) / 15
    elif area <= 100:
        Ka = 0.9 - 0.1 * (area - 25) / 75
    else:
        Ka = 0.8
    pd = max(1.0 * Ka * 1.0 * pz, 0.7 * pz)        # Kd = 1.0 (circular), Kc = 1.0 (taken conservatively)
    F_t = 0.7 * pd * area / 1000
    F_c = 1.2 * 0.6 * (wind * k2(h_s)) ** 2 * n * d * h_s / 1000
    Mw = F_t * (h_s + tank_h / 2) + F_c * h_s / 2
    if o.governing_lateral_case == "wind":
        check(tag, "A6 wind base moment (kN m)", o.base_moment_knm, Mw, rel_tol=0.02)
    else:
        check_true(tag, "A6 wind moment is below the governing earthquake moment", Mw <= o.base_moment_knm * 1.02,
                   f"wind {Mw:.0f} vs earthquake {o.base_moment_knm:.0f} kN m")

    # A7 columns
    r = a0
    check(tag, "A7 extra axial load on worst column = 2M/(n r) (kN)", o.staging_extra_axial_per_column_kn,
          2 * o.base_moment_knm / (n * r))
    check(tag, "A7 column end moment = (V/n) x storey height / 2 (kN m)", o.staging_column_moment_knm,
          o.base_shear_kn / n * L / 2, rel_tol=0.01, abs_tol=0.2)
    check_true(tag, "A7 slenderness L/d <= 60 (IS 456)", L / d <= 60, f"{L / d:.1f}")
    check_true(tag, "A7 combined stress ratio <= 1 (IS 456 Annex B-4, +33 % for wind/earthquake)",
               o.column_interaction_ratio <= 1.0, f"{o.column_interaction_ratio}")

    # A8 foundation
    W = o.foundation_load_kn
    q_g = 1.1 * W / o.foundation_area_m2
    q_l = 1.1 * (W + n * o.staging_extra_axial_per_column_kn) / o.foundation_area_m2
    check_true(tag, "A8 bearing pressure under gravity <= SBC", q_g <= sbc * 1.005, f"{q_g:.0f} <= {sbc} kPa")
    check_true(tag, "A8 bearing pressure with wind/earthquake <= 1.25 SBC", q_l <= 1.25 * sbc * 1.005,
               f"{q_l:.0f} <= {1.25 * sbc:.0f} kPa (worst column load on every column: conservative)")

    # D equilibrium
    check(tag, "D foundation load = tank + water + roof live load + staging (kN)", W,
          o.total_dead_load_kn + o.roof_live_load_kn + o.staging_self_weight_kn)
    return o


# ---------------------------------------------------------------------------------------------
def B_sanity():
    base = dict(capacity_liters=500_000, staging_height_m=16, num_columns=8, concrete_grade_mpa=25)

    def run(**kw):
        return design_intze_tank(DesignInputs(**{**base, **kw}))

    o = run()
    g = "B physical sense"
    check_true(g, "bigger tank -> wider tank", run(capacity_liters=1_000_000).internal_diameter_m > o.internal_diameter_m)
    check_true(g, "taller shape (H/D up) -> narrower tank", run(hd_ratio=0.9).internal_diameter_m < o.internal_diameter_m)
    check_true(g, "more columns -> less extra load per column",
               run(num_columns=12).staging_extra_axial_per_column_kn < o.staging_extra_axial_per_column_kn)
    check_true(g, "stronger earthquake zone -> larger base shear", run(seismic_zone_factor=0.36).base_shear_kn > o.base_shear_kn)
    check_true(g, "softer soil -> base shear not smaller",
               run(seismic_soil_type="soft").base_shear_kn >= o.base_shear_kn - 1e-6)
    check_true(g, "taller staging -> longer impulsive period (more flexible)",
               run(staging_height_m=22).impulsive_period_s > o.impulsive_period_s)
    check_true(g, "higher concrete grade -> wall not thicker",
               run(concrete_grade_mpa=35).cylindrical_wall_thickness_mm <= o.cylindrical_wall_thickness_mm)
    check_true(g, "weaker soil -> bigger foundation area",
               run(soil_bearing_capacity_kpa=80).foundation_area_m2 > o.foundation_area_m2)
    check_true(g, "higher wind speed -> base moment not smaller",
               run(basic_wind_speed_m_s=55).base_moment_knm >= o.base_moment_knm - 1e-6)


def C_literature():
    rows = []
    print("\nCheapest tank shape (H/D) -- our engine, M25, 16 m staging, best column count per shape:")
    print(f"  {'capacity':>9} | best H/D | cost at best | cost at H/D 0.9 | saving")
    for cap in (400, 800, 1200):
        costs = []
        for hd in (0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0):
            best = min(total_relative_cost(o.concrete_volume_m3, 25, n, o.estimated_steel_kg)
                       for n in (6, 8, 10, 12)
                       for o in [design_intze_tank(DesignInputs(capacity_liters=cap * 1000, staging_height_m=16,
                                                                num_columns=n, concrete_grade_mpa=25, hd_ratio=hd))])
            costs.append((hd, best))
        hd_best, c_best = min(costs, key=lambda t: t[1])
        c09 = dict(costs)[0.9]
        print(f"  {cap:>6} kL | {hd_best:>8} | {c_best:>12.0f} | {c09:>15.0f} | {100 * (c09 - c_best) / c09:>5.0f}%")
        check_true("C literature", f"{cap} kL: cheapest H/D lies in the published 0.3-0.6 band", 0.3 <= hd_best <= 0.6,
                   f"best H/D {hd_best}")
        rows.append((cap, hd_best))
    return rows


def E_site_and_supply():
    import india_locations as loc
    import hydraulics as hy
    g = "E site and supply"
    for town, zone, wind in [("Gangtok", "IV", 47), ("Chennai", "III", 50), ("Bengaluru", "II", 33),
                             ("Bhuj", "V", 50), ("Darbhanga", "V", 55)]:
        s = loc.site_from_town(town)
        check_true(g, f"{town}: zone {zone}, wind {wind} m/s (code town lists)",
                   s["seismic_zone"] == zone and s["wind_speed_m_s"] == wind, f"{s['seismic_zone']}, {s['wind_speed_m_s']}")
    s = loc.site_from_point(27.19, 88.50)          # SMIT, between Gangtok and Darjeeling
    check_true(g, "point near two towns takes the higher zone", s["seismic_zone"] == "IV", s["note"])
    # Hazen-Williams by hand: 100 L/s in 300 mm, 1000 m, C 130
    q, d, L, C = 0.100, 0.300, 1000.0, 130.0
    hf = 10.67 * L * q ** 1.852 / (C ** 1.852 * d ** 4.87)
    check(g, "Hazen-Williams friction, 100 L/s, 300 mm, 1 km (m)", hy.hazen_williams_loss(1000, 0.1, 300), hf)
    dia, v = hy.choose_pipe(0.1)
    check_true(g, "chosen pipe keeps velocity <= 1.5 m/s and Q = A v", v <= 1.5 and abs(v - 0.1 / (math.pi * (dia / 1000) ** 2 / 4)) < 1e-9,
               f"{dia} mm, {v:.2f} m/s")
    src = {"name": "S", "lat": 26.748, "lon": 88.415, "ground_m": 118}
    tanks = [{"name": f"T{i}", "lat": la, "lon": lo, "ground_m": 120, "top_level_m": 150, "demand_kl_day": 2000}
             for i, (la, lo) in enumerate([(26.720, 88.430), (26.729, 88.438), (26.711, 88.438), (26.740, 88.450)])]
    net = hy.supply_network(src, tanks)
    star = sum(loc.distance_km(src["lat"], src["lon"], t["lat"], t["lon"]) for t in tanks) * 1000 * hy.ROUTE_FACTOR
    check_true(g, "spanning tree is not longer than a star from the source", net["total_length_m"] <= star + 1,
               f"{net['total_length_m']} m vs {star:.0f} m")
    check_true(g, "every tank is connected exactly once", len(net["pipes"]) == len(tanks))
    import census_lookup as cl
    check(g, "Census data adds up to India's 2011 population", sum(d["pop2011"] for d in cl._data()), 1210854977, rel_tol=0)
    for city, lat, lon, district in [("Kolkata", 22.57, 88.36, "Kolkata"), ("Bengaluru", 12.97, 77.59, "Bangalore"),
                                     ("Gangtok", 27.33, 88.61, "East District"), ("Patna", 25.59, 85.14, "Patna")]:
        d = cl.district_at(lat, lon)
        check_true(g, f"point in {city} falls in {district} district", d is not None and d["district"] == district,
                   d["district"] if d else "none")
    e = cl.estimate(25.59, 85.14, 2.0)
    d = cl.district_at(25.59, 85.14)
    check(g, "population = area x district density x growth", e["population"],
          2.0 * d["pop2011"] / d["area_km2"] * d["growth_2011_2026"], rel_tol=0.001)
    z = {"name": "Z", "lat": 0.0, "lon": 0.01, "ground_m": 130, "design_pop": 20000, "demand_kl_day": 2700, "storeys": 2}
    need, _, rows = hy.staging_needed({"lat": 0.0, "lon": 0.0, "ground_m": 124}, [z])
    check(g, "staging = rise + residual head + friction (m)", need, 6 + 12 + rows[0]["friction_m"], abs_tol=0.02)


def F_circular_girder():
    """The bottom ring girder uses the exact circular-beam results. They must reproduce the
    coefficient table of RCC textbooks (also printed in the 1998 VB5 project report, Table 3):
    M = K1 w R^2 theta at a column, K2 w R^2 theta at mid-span, K3 w R^2 theta torsion."""
    g = "F circular girder vs textbook table"
    table = {4: (90, 0.137, 0.070, 0.021), 5: (72, 0.108, 0.054, 0.014), 6: (60, 0.089, 0.045, 0.009),
             8: (45, 0.066, 0.030, 0.005), 10: (36, 0.054, 0.023, 0.003)}
    for n, (theta, k1, k2, k3) in table.items():
        a = math.pi / n
        t = math.radians(theta)
        p = math.acos(math.sin(a) / a)
        ok = (abs((1 - a / math.tan(a)) - k1 * t) <= 0.002 and abs((a / math.sin(a) - 1) - k2 * t) <= 0.003
              and abs((a * math.sin(p) / math.sin(a) - p) - k3 * t) <= 0.0015)
        check_true(g, f"{n} columns: moment and torsion coefficients match the table", ok,
                   f"K1 theta {1 - a / math.tan(a):.4f} vs {k1 * t:.4f}")


def main():
    A_independent(500_000, 16, 8, 25, 0.6)
    A_independent(1_000_000, 20, 12, 30, 0.5, wind=50, zone=0.24, soil="soft", sbc=120)
    A_independent(200_000, 12, 6, 20, 0.8, wind=39, zone=0.10, soil="rock", sbc=200)
    A_independent(1_500_000, 18, 12, 35, 0.4, wind=47, zone=0.36, soil="medium", sbc=180)
    A_independent(100_000, 10, 6, 25, 0.7, wind=55, zone=0.10, soil="rock", sbc=250)   # wind can govern a small tank
    B_sanity()
    C_literature()
    E_site_and_supply()
    F_circular_girder()

    total = len(RESULTS)
    fails = [r for r in RESULTS if r["result"] == "FAIL"]
    print(f"\n{'=' * 70}\nVALIDATION SUMMARY: {total - len(fails)} / {total} checks passed\n{'=' * 70}")
    for r in fails:
        print(f"FAIL  {r['group']}\n      {r['check']}: engine {r['engine']} vs independent {r['independent']}  {r['note']}")
    with open("validation_report.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(RESULTS[0].keys()))
        w.writeheader()
        w.writerows(RESULTS)
    print("\nFull table saved to validation_report.csv")
    return len(fails) == 0


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)
