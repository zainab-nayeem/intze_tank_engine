"""
Intze Tank Design Engine -- v1.0

Designs a complete Intze elevated water tank from a few inputs, by the working
stress method of IS 456:2000 and IS 3370 (Part 2):2009, with wind to
IS 875 (Part 3):2015 and earthquake to IS 1893 (Parts 1 and 2).
Every code value is in codes.py with its source.

Order of the calculation (each step uses the results of the one before)
  1. Proportions   capacity + chosen H/D ratio -> tank diameter D and wall height H.
                   The bottom ring diameter D0 is chosen so the cone's inward push and the
                   bottom dome's outward push on the bottom ring nearly cancel (the Intze
                   principle).                                           [this file]
  2. Wall          hoop tension, thickness and steel                    [wall_design.py]
  3. Container     top dome, top ring beam, middle ring beam, cone,
                   bottom dome, bottom ring girder                       [shells.py]
  4. Staging       columns and bracing for gravity + wind/earthquake    [staging_design.py,
                                                                          wind_seismic.py]
  5. Foundation    footings or ring raft from the soil bearing capacity [foundation_design.py]
  6. Quantities    concrete and steel of every member

Every step writes a plain-language line into out.assumptions, so each design can be
checked by hand. out.warnings lists anything that needs an engineer's attention.
"""

import math
import codes
from models import DesignInputs, DesignOutputs
from wall_design import design_cylindrical_wall
from shells import design_container
from staging_design import design_staging
from foundation_design import design_foundation

D0_RATIOS = [0.50, 0.55, 0.60, 0.65, 0.70, 0.75, 0.80]    # bottom ring diameter / tank diameter, searched for balance
BOTTOM_RISE_RATIOS = [0.125, 0.15, 0.175, 0.20]   # bottom dome rise / D0 (textbook range about 1/8 to 1/5)


def water_volume(D, hd, cone_angle_deg, d0_ratio, bottom_rise_ratio):
    """Water held = cylinder + conical part - space taken by the bottom dome (which rises into the tank)."""
    R, a0 = D / 2, d0_ratio * D / 2
    H = hd * D
    h_cone = (R - a0) * math.tan(math.radians(cone_angle_deg))
    rise = bottom_rise_ratio * d0_ratio * D
    return (math.pi * R * R * H + math.pi * h_cone / 3 * (R * R + R * a0 + a0 * a0)
            - math.pi * rise / 6 * (3 * a0 * a0 + rise * rise))


def solve_diameter(capacity_m3, hd, cone_angle_deg, d0_ratio, bottom_rise_ratio):
    lo, hi = 0.5, 80.0
    for _ in range(60):                                       # bisection: volume grows with D
        mid = 0.5 * (lo + hi)
        if water_volume(mid, hd, cone_angle_deg, d0_ratio, bottom_rise_ratio) < capacity_m3:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


def _proportioned_container(inputs, grade, ratio, free_board, rise_ratio):
    cap = inputs.capacity_liters / 1000.0
    if inputs.fixed_diameter_m:
        # Diameter already fixed on site (foundation and columns built): the capacity is met
        # by the wall height alone. Volume with H = 0 is the cone minus the dome cap.
        D = inputs.fixed_diameter_m
        H = (cap - water_volume(D, 0.0, inputs.cone_angle_deg, ratio, rise_ratio)) / (math.pi * D * D / 4)
        if H < 1.0:
            raise ValueError(f"A {D:.2f} m tank is too wide for {cap:.0f} m3 (wall height {H:.2f} m).")
    else:
        D = solve_diameter(cap, inputs.hd_ratio, inputs.cone_angle_deg, ratio, rise_ratio)
        H = inputs.hd_ratio * D
    wall = design_cylindrical_wall(D, H, grade)
    cont = design_container(D, H, wall["thickness_mm"], inputs.cone_angle_deg, ratio * D,
                            rise_ratio * ratio * D, inputs.top_dome_rise_ratio * D,
                            grade, inputs.num_columns, free_board)
    return D, H, wall, cont


def design_intze_tank(inputs: DesignInputs) -> DesignOutputs:
    grade = int(inputs.concrete_grade_mpa)
    soil = inputs.seismic_soil_type or "medium"
    grade_note = None
    if grade < codes.MIN_GRADE_LIQUID_RETAINING:
        grade_note = (f"M{grade} is below the M{codes.MIN_GRADE_LIQUID_RETAINING} that IS 3370 (Part 1):2009 Table 1 asks for "
                      f"in reinforced concrete holding water; shown only to compare with designs made under the 1965 code.")

    free_board = inputs.free_board_m
    for attempt in range(5):        # repeat only if the sloshing wave needs a higher free board
        out = _design(inputs, grade, soil, free_board)
        if out.sloshing_height_m <= free_board + 1e-9:
            break
        out.assumptions.append(f"Pass {attempt + 1}: sloshing wave {out.sloshing_height_m:.2f} m > free board {free_board:.2f} m.")
        free_board = math.ceil(out.sloshing_height_m / 0.05) * 0.05
    if attempt >= 1:
        out.assumptions.insert(0, f"Free board raised to {free_board:.2f} m so the sloshing wave stays inside the tank "
                                  "(IS 1893 Part 2 asks for free board at least equal to the sloshing wave height).")
    if out.sloshing_height_m > out.free_board_m + 1e-9:
        out.warnings.append(f"Sloshing wave {out.sloshing_height_m:.2f} m is more than the free board "
                            f"{out.free_board_m:.2f} m: the roof must be designed for the wave.")
    if grade_note:
        out.warnings.append(grade_note)
    return out


def _design(inputs, grade, soil, free_board):
    out = DesignOutputs()
    out.assumptions, out.warnings = [], []
    out.free_board_m = free_board
    # ---- 1-3. proportions, wall and container ----
    ratios = [inputs.cone_bottom_ratio] if inputs.cone_bottom_ratio else D0_RATIOS
    rises = [inputs.bottom_dome_rise_ratio] if inputs.bottom_dome_rise_ratio else BOTTOM_RISE_RATIOS
    best = None
    for ratio in ratios:
        for rise_ratio in rises:
            D, H, wall, cont = _proportioned_container(inputs, grade, ratio, free_board, rise_ratio)
            score = abs(cont["net_out"]) / max(cont["H_cone_in"], 1e-6)
            if best is None or score < best[0] - 1e-9:
                best = (score, ratio, rise_ratio, D, H, wall, cont)
    _, ratio, rise_ratio, D, H, wall, cont = best
    out.bottom_dome_rise_ratio_used = rise_ratio
    d0 = ratio * D

    out.internal_diameter_m = round(D, 3)
    out.hd_ratio_used = round(H / D, 3)
    out.cylindrical_wall_height_m = round(H + free_board, 3)
    out.actual_water_volume_m3 = round(cont["water_total"], 2)
    out.cone_bottom_diameter_m = round(d0, 3)
    out.cone_bottom_ratio_used = ratio
    out.cone_slant_height_m = round(cont["slant"], 3)
    out.cone_height_m = round(cont["h_cone"], 3)
    out.cone_thickness_mm = cont["cone_t"]
    out.cylindrical_wall_thickness_mm = wall["thickness_mm"]
    out.cylindrical_wall_hoop_steel_mm2_per_m = round(wall["hoop_steel_mm2_per_m"], 1)
    out.top_dome_radius_m = round(cont["top_dome"]["radius"], 3)
    out.top_dome_rise_m = round(cont["top_dome"]["rise"], 3)
    out.top_dome_thickness_mm = cont["top_dome"]["t"]
    out.bottom_dome_radius_m = round(cont["bottom_dome"]["radius"], 3)
    out.bottom_dome_rise_m = round(cont["bottom_dome"]["rise"], 3)
    out.bottom_dome_thickness_mm = cont["bottom_dome"]["t"]
    out.ring_beam_width_mm, out.ring_beam_depth_mm = cont["mid_ring"]
    out.ring_beam_hoop_tension_kn = round(cont["T_mid"], 1)
    out.ring_beam_steel_mm2 = round(cont["As_mid"], 1)
    out.top_ring_hoop_tension_kn = round(cont["T_top"], 1)
    out.top_dome_thrust_kn_per_m = round(cont["N_top"], 2)
    out.bottom_dome_thrust_kn_per_m = round(cont["N_bottom_dome"], 2)
    out.wall_hoop_tension_kn_per_m = round(codes.UNIT_WEIGHT_WATER * H * D / 2, 2)
    out.girder_support_moment_knm = round(cont["girder"]["M_support"], 1)
    out.girder_midspan_moment_knm = round(cont["girder"]["M_mid"], 1)
    out.girder_torsion_knm = round(cont["girder"]["torsion"], 1)
    out.cone_hoop_steel_mm2_per_m = round(max(cont["As_cone"], codes.min_steel_fraction(cont["cone_t"]) * cont["cone_t"] * 1000 / 2), 1)
    out.bottom_ring_girder_mm = cont["bottom_girder"]
    out.intze_cone_push_kn_per_m = round(cont["H_cone_in"], 1)
    out.intze_dome_push_kn_per_m = round(cont["H_dome_out"], 1)
    out.intze_net_push_kn_per_m = round(cont["net_out"], 1)

    out.assumptions.append(
        f"Proportions: capacity {inputs.capacity_liters / 1000:.0f} m3, H/D = {H / D:.3f}"
        f"{' (diameter fixed on site)' if inputs.fixed_diameter_m else ''}. Water held = cylinder + "
        f"cone - bottom dome (the bottom dome rises into the tank). Diameter D = {D:.2f} m "
        f"{'(as built); wall height chosen' if inputs.fixed_diameter_m else 'found by bisection'} so the "
        f"tank holds exactly the capacity; wall height H = {H:.2f} m + {free_board} m free board.")
    out.assumptions.append(
        f"Bottom ring diameter D0 = {ratio:.2f} D = {d0:.2f} m and bottom dome rise = {rise_ratio} D0, chosen from "
        f"D0/D in {ratios} and rise/D0 in {rises} as the pair where the cone's "
        f"inward push ({cont['H_cone_in']:.1f} kN/m) and the bottom dome's outward push ({cont['H_dome_out']:.1f} kN/m) "
        f"are closest (Intze principle).")
    out.assumptions.append(wall["note"])
    out.assumptions.extend(cont["notes"])

    # ---- 4. staging ----
    container_kn = cont["shell_weight"]
    water_kn = codes.UNIT_WEIGHT_WATER * cont["water_total"]
    gravity_kn = container_kn + water_kn
    container_height = cont["h_cone"] + H + free_board + cont["top_dome"]["rise"]
    D_out = D + 2 * wall["thickness_mm"] / 1000
    st = design_staging(gravity_kn, cont["live_load"], water_kn, container_kn, D, D_out, cont["water_total"],
                        container_height, d0, inputs.staging_height_m, inputs.num_columns, grade,
                        inputs.basic_wind_speed_m_s, inputs.seismic_zone_factor, soil)
    out.staging_column_diameter_mm = float(st["column_dia_mm"])
    out.staging_num_bracing_tiers = st["n_panels"]
    out.staging_extra_axial_per_column_kn = round(st["extra_axial_kn"], 2)
    out.staging_column_moment_knm = round(st["column_moment_knm"], 1)
    out.column_interaction_ratio = round(st["interaction"], 3)
    out.governing_lateral_case = "wind" if st["governing_case"] == "wind" else "seismic"
    out.governing_lateral_detail = st["governing_case"]
    out.base_shear_kn = round(st["base_shear_kn"], 1)
    out.base_moment_knm = round(st["base_moment_knm"], 1)
    out.staging_self_weight_kn = round(st["staging_kn"], 1)
    out.total_dead_load_kn = round(gravity_kn, 1)
    out.roof_live_load_kn = round(cont["live_load"], 1)
    out.seismic_weight_kn = round(container_kn + water_kn + st["staging_kn"] / 3, 1)
    q = st["seismic"]["full"]
    out.impulsive_period_s = round(q["Ti"], 3)
    out.convective_period_s = round(q["Tc"], 2)
    out.sloshing_height_m = round(q["slosh_m"], 3)
    out.assumptions.append(st["note"])
    out.assumptions.append(
        f"Earthquake (IS 1893 Part 2, tank full): water split into impulsive {q['mi_t']:.0f} t and convective "
        f"{q['mc_t']:.0f} t; container + 1/3 staging {q['ms_t']:.0f} t. Staging stiffness "
        f"{st['seismic']['Ks_kn_per_m']:.0f} kN/m. Periods Ti = {q['Ti']:.2f} s, Tc = {q['Tc']:.2f} s; "
        f"Ah impulsive {q['Ahi']:.4f}, convective {q['Ahc']:.4f} (Z = {inputs.seismic_zone_factor}, I = "
        f"{codes.IMPORTANCE_FACTOR_TANK}, R = {codes.R_RC_FRAME_STAGING_SMRF}, {soil} soil). Base shear "
        f"{q['V']:.0f} kN (tank empty: {st['seismic']['empty']['V']:.0f} kN).")
    w = st["wind"]
    out.assumptions.append(
        f"Wind (IS 875 Part 3): Vb = {inputs.basic_wind_speed_m_s} m/s, k2 = {w['k2']:.2f} at the tank top "
        f"(terrain category 2), Vz = {w['Vz']:.1f} m/s, pz = 0.6 Vz^2 = {w['pz']:.0f} N/m2; force on tank "
        f"{w['F_tank']:.0f} kN, on columns {w['F_columns']:.0f} kN, base moment {w['M']:.0f} kN m.")
    if not st["ok"]:
        out.warnings.append("No column size up to 2.5 m passes all checks; increase the number of columns, "
                            "the concrete grade or add bracing levels. The design as shown is NOT valid.")
    if inputs.soil_source == "auto_map":
        out.warnings.append("The soil bearing capacity is a typical value for the chosen soil description, not a "
                            "site soil test. Confirm it with a soil investigation before this design is used.")

    # ---- 5. foundation ----
    foundation_load = gravity_kn + cont["live_load"] + st["staging_kn"]
    out.foundation_load_kn = round(foundation_load, 1)
    sbc = inputs.permissible_bearing_kpa or inputs.soil_bearing_capacity_kpa
    f = design_foundation(foundation_load, st["extra_axial_kn"], inputs.num_columns, sbc, d0,
                          st["column_dia_mm"] / 1000, grade, D_out)
    out.foundation_type = f["type"]
    out.foundation_size_m = round(f["size_m"], 2)
    out.foundation_depth_mm = f["depth_mm"]
    out.foundation_area_m2 = round(f["area_m2"], 2)
    out.assumptions.extend(f["notes"])
    if len(f["notes"]) > 1:
        out.warnings.append(f["notes"][-1])

    # ---- 6. quantities ----
    c = cont["concrete_m3"]
    col_vol = inputs.num_columns * math.pi * (st["column_dia_mm"] / 1000) ** 2 / 4 * inputs.staging_height_m
    tank_body = c["top_dome"] + c["top_ring"] + c["wall"] + c["mid_ring"] + c["bottom_dome"] + c["bottom_girder"]
    out.cone_volume_m3 = round(c["cone"], 2)
    out.bracing_volume_m3 = round(st["brace_volume"], 2)
    out.foundation_volume_m3 = round(f["volume_m3"], 2)
    out.columns_volume_m3 = round(col_vol, 2)
    out.concrete_volume_m3 = round(tank_body + c["cone"] + col_vol + st["brace_volume"] + f["volume_m3"], 2)
    # by construction stage (used by the construction tracker)
    out.stage_volumes_m3 = {
        "foundation": round(f["volume_m3"], 3),
        "staging": round(col_vol + st["brace_volume"], 3),
        "container_bottom": round(c["bottom_girder"] + c["bottom_dome"] + c["cone"] + c["mid_ring"], 3),
        "wall": round(c["wall"], 3),
        "top_dome": round(c["top_dome"] + c["top_ring"], 3),
    }

    rho = 7850.0
    wall_h = H + free_board
    steel = {
        "wall": (wall["hoop_steel_mm2_per_m"] * wall_h + wall["vertical_steel_mm2_per_m"] * wall_h) * 1e-6 * math.pi * D * rho,
        "domes": 2 * (codes.min_steel_fraction(cont["top_dome"]["t"]) * c["top_dome"]
                      + codes.min_steel_fraction(cont["bottom_dome"]["t"]) * c["bottom_dome"]) * rho,
        "cone": cont["steel_kg"]["cone"] + codes.min_steel_fraction(cont["cone_t"]) * c["cone"] * rho,
        "ring_beams": cont["steel_kg"]["top_ring"] + cont["steel_kg"]["mid_ring"] + 0.015 * c["bottom_girder"] * rho,
        "columns": 1.10 * codes.COLUMN_STEEL_USED * col_vol * rho,            # 1 % main bars + 10 % for ties
        "bracing": 0.012 * st["brace_volume"] * rho,                          # about 1.2 % (top + bottom bars)
        "foundation": 2 * 0.0012 * f["volume_m3"] * rho * 2,                  # two-way mats, not less than 0.12 % each
    }
    out.estimated_steel_kg = round(sum(steel.values()), 1)
    out.assumptions.append(
        f"Concrete {out.concrete_volume_m3} m3 (tank body {tank_body:.1f}, cone {c['cone']:.1f}, columns {col_vol:.1f}, "
        f"bracing {st['brace_volume']:.1f}, foundation {f['volume_m3']:.1f}). Steel {out.estimated_steel_kg:.0f} kg from "
        f"the designed bar areas of the wall, cone and ring beams, minimum steel in the domes (IS 3370 Part 2), 1 % in the "
        f"columns, and typical percentages for the girder (1.5 %), bracing (1.2 %) and foundation mats (2 x 0.12 % each way).")
    return out


if __name__ == "__main__":
    sample = DesignInputs(capacity_liters=500_000, staging_height_m=16.0, num_columns=8,
                          soil_bearing_capacity_kpa=150.0, concrete_grade_mpa=25.0)
    r = design_intze_tank(sample)
    print("=== Intze tank design, v1.0 (500 kL, 16 m staging, 8 columns, M25) ===")
    for k, v in r.__dict__.items():
        if k not in ("assumptions", "warnings"):
            print(f"{k}: {v}")
    print("\nHow each value was found:")
    for a in r.assumptions:
        print(" -", a)
    for w in r.warnings:
        print(" !", w)
