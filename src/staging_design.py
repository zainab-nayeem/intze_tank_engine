"""
Staging: the ring of columns and the bracing beams that hold the tank up.
Working stress method, IS 456:2000 Annex B.

Layout
  n columns stand on a circle under the bottom ring girder (diameter D0).
  Bracing beams tie the columns together about every 4 m, which splits each column
  into storeys ("panels") of length L. Effective length is taken as L (conservative).

Checks for each column size (the smallest size that passes all of them is chosen)
  1. Gravity only (dead + live load):
        P <= Cr (sigma_cc Ac + sigma_sc Asc)                        IS 456 Annex B-3.1, B-3.3
        Cr = 1.25 - L/(48 d) for long columns (L/d >= 12)
  2. Gravity + wind or earthquake (whichever governs):
        sigma_cc,cal / sigma_cc  +  sigma_cbc,cal / sigma_cbc  <=  1   IS 456 Annex B-4
     with all permissible stresses raised by 33 1/3 %              IS 456 Annex B-2.3
        sigma_cc,cal  = (P + P_extra) / A_eq       A_eq = Ac + (sigma_sc/sigma_cc) Asc
        sigma_cbc,cal = M_col / Z,                 Z = pi d^3 / 32
     P_extra and M_col come from wind_seismic.column_forces().
  3. Slenderness: L/d <= 60                                       IS 456 cl. 25.3.1
  Column steel: 1 % of the area (IS 456 allows 0.8 % to 6 %).
No load factors are used: this is the working stress method.
"""

import math
import codes
import wind_seismic as ws

TIER_TARGET_M = 4.0
BRACE_WIDTH_M = 0.30


def bracing_layout(staging_height_m):
    n_panels = max(1, math.ceil(staging_height_m / TIER_TARGET_M))
    return n_panels, staging_height_m / n_panels


def design_staging(gravity_kn, live_kn, water_kn, container_kn, D, D_out, water_volume_m3, container_height,
                   d0, staging_height, n_columns, grade, wind_speed, Z, soil="medium"):
    n_panels, L = bracing_layout(staging_height)
    r = d0 / 2
    brace_span = 2 * r * math.sin(math.pi / n_columns)                 # straight beam between neighbouring columns
    brace_depth = max(0.45, brace_span / 12)
    n_brace_levels = max(n_panels - 1, 0)
    brace_volume = n_brace_levels * n_columns * brace_span * BRACE_WIDTH_M * brace_depth
    brace_kn = codes.UNIT_WEIGHT_CONCRETE * brace_volume

    sigma_cc, sigma_cbc, sigma_sc = codes.SIGMA_CC[grade], codes.SIGMA_CBC[grade], codes.SIGMA_SC
    inc = codes.LATERAL_LOAD_INCREASE
    p = codes.COLUMN_STEEL_USED

    def trial(d_mm):
        d = d_mm / 1000
        A = math.pi * d * d / 4
        col_kn = codes.UNIT_WEIGHT_CONCRETE * A * staging_height
        staging_kn = n_columns * col_kn + brace_kn
        Ac, Asc = A * (1 - p), A * p
        # 1. gravity
        P = (gravity_kn + live_kn + brace_kn) / n_columns + col_kn        # at the column base, kN
        Cr = codes.column_reduction_coefficient(L / d)
        P_allow = Cr * (sigma_cc * Ac + sigma_sc * Asc) * 1000           # kN
        if P > P_allow or L / d > codes.MAX_SLENDERNESS:
            return None
        # 2. lateral
        wind = ws.wind_effects(D_out, container_height, staging_height, n_columns, d, wind_speed)
        quake = ws.seismic_effects(water_kn, container_kn, staging_kn, D, water_volume_m3, staging_height,
                                   container_height, n_columns, d, L, n_panels, Z, grade, soil)
        cases = {"wind": (wind["V"], wind["M"]), "seismic (tank full)": (quake["full"]["V"], quake["full"]["M"]),
                 "seismic (tank empty)": (quake["empty"]["V"], quake["empty"]["M"])}
        worst, ratio, details = None, -1, None
        for name, (V, M) in cases.items():
            P_extra, shear, M_col = ws.column_forces(V, M, n_columns, r, L)
            P_case = P if "empty" not in name else P - water_kn / n_columns
            A_eq = Ac + (sigma_sc / sigma_cc) * Asc
            s_cc = (P_case + P_extra) / A_eq / 1000                       # N/mm2
            s_cbc = M_col / (math.pi * d ** 3 / 32) / 1000                # N/mm2
            u = s_cc / (inc * Cr * sigma_cc) + s_cbc / (inc * sigma_cbc)
            if u > ratio:
                worst, ratio, details = name, u, (V, M, P_extra, shear, M_col, s_cc, s_cbc)
        return (ratio, locals())

    # Smallest diameter that passes: step 100 mm to find the range, then 10 mm.
    found = None
    for d_mm in range(300, 2501, 100):
        t = trial(d_mm)
        if t and t[0] <= 1.0:
            found = d_mm
            break
    start = 300 if found is None else max(300, found - 90)
    stop = 2501 if found is None else found + 1
    for d_mm in range(start, stop, 10):
        t = trial(d_mm)
        if t and t[0] <= 1.0:
            break
    if t is None:
        t = trial(2500) or (9.9, None)
    ratio, v = t
    d, Cr, P, P_allow, worst, details = v["d"], v["Cr"], v["P"], v["P_allow"], v["worst"], v["details"]
    staging_kn, wind, quake = v["staging_kn"], v["wind"], v["quake"]
    V, M, P_extra, shear, M_col, s_cc, s_cbc = details
    note = (f"Staging: {n_columns} columns of {d_mm} mm on a {d0:.2f} m circle, {n_panels} storeys of {L:.2f} m "
            f"(L/d = {L / d:.1f}, Cr = {Cr:.2f}), 1 % steel. Gravity load per column {P:.0f} kN <= allowed "
            f"{P_allow:.0f} kN (IS 456 B-3). Governing lateral case: {worst}, base shear {V:.0f} kN, base moment "
            f"{M:.0f} kN m -> extra axial {P_extra:.0f} kN and end moment {M_col:.0f} kN m per column; "
            f"interaction {s_cc:.2f}/({inc:.2f}x{Cr:.2f}x{sigma_cc}) + {s_cbc:.2f}/({inc:.2f}x{sigma_cbc}) = "
            f"{ratio:.2f} <= 1 (IS 456 B-4, stresses +33% for lateral load, B-2.3). Bracing beams "
            f"{BRACE_WIDTH_M * 1000:.0f} x {brace_depth * 1000:.0f} mm at {n_brace_levels} levels.")
    return {
        "column_dia_mm": d_mm, "n_panels": n_panels, "panel_height": L, "Cr": Cr, "slenderness": L / d,
        "gravity_per_column_kn": P, "P_allow_kn": P_allow, "governing_case": worst, "interaction": ratio,
        "base_shear_kn": V, "base_moment_knm": M, "extra_axial_kn": P_extra, "column_moment_knm": M_col,
        "staging_kn": staging_kn, "brace_volume": brace_volume, "brace_section": (BRACE_WIDTH_M, brace_depth),
        "n_brace_levels": n_brace_levels, "wind": wind, "seismic": quake, "note": note,
        "ok": ratio <= 1.0 and L / d <= codes.MAX_SLENDERNESS,
    }
