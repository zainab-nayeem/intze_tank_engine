"""
shells.py -- the container of the Intze tank: domes, cone and ring beams.

Parts, from the top down
  top dome             thin curved roof
  top ring beam        ring at the top of the wall; takes the outward push of the top dome
  cylindrical wall     (designed in wall_design.py)
  middle ring beam     ring where the wall meets the cone
  conical slab         funnel-shaped floor
  bottom dome          a dome that RISES UP into the tank from the bottom ring
  bottom ring girder   the ring at the foot of the cone; the columns stand under it

Why the Intze shape is economical
  At the bottom ring, the cone pushes the ring INWARD and the bottom dome pushes it
  OUTWARD. If the proportions are chosen well, the two pushes nearly cancel, so the
  bottom ring needs very little hoop force. This file computes both pushes and their
  difference ("Intze balance"), and intze_design_engine.py chooses the bottom-ring
  diameter that makes the difference smallest.

Methods (standard textbook procedure for Intze tanks, working stress method)
  Domes: membrane theory of a spherical dome under a load spread over its surface.
    A dome of base radius a and rise h is part of a sphere of radius
        Rs = (a^2 + h^2) / (2 h),     with   sin(phi) = a / Rs
    Total load W on the dome. Meridional thrust (along the curve) at the edge, per metre:
        N = W / (2 pi a sin phi)
    Its horizontal part, which pushes on the ring below it:
        H = N cos(phi)
  Cone (angle alpha to the horizontal), at a point of radius r and water pressure p:
        hoop tension      T = (p + w cos alpha) r / sin alpha          (w = self weight per m2)
        meridional thrust N = W_above / (2 pi r sin alpha)
  Ring beams: hoop force = (horizontal push per metre) x (ring radius).
  Members touching water are sized so the uncracked section stays below sigma_ct
  (IS 3370 Part 2); steel carries all the tension at 130 N/mm2.
  Compression stresses are kept below sigma_cc (IS 456 Annex B, Table 21).
"""

import math
import codes

W = codes.UNIT_WEIGHT_CONCRETE
GW = codes.UNIT_WEIGHT_WATER


def dome_geometry(a, h):
    Rs = (a * a + h * h) / (2 * h)
    phi = math.asin(min(1.0, a / Rs))
    area = 2 * math.pi * Rs * h                    # curved surface area of a spherical cap
    return Rs, phi, area


def tension_member(T_kn, grade, b_mm, min_d_mm):
    """Ring beam in hoop tension T (kN): steel carries all of T; the concrete area is chosen
    so the uncracked stress stays below sigma_ct (IS 3370 Part 2)."""
    m = codes.modular_ratio(grade)
    As = abs(T_kn) * 1000 / codes.SIGMA_ST_LIQUID
    Ac = abs(T_kn) * 1000 / codes.SIGMA_CT[grade] - (m - 1) * As      # mm2
    d = max(min_d_mm, math.ceil(max(Ac, 0) / b_mm / 10) * 10)
    return As, d


def wsm_factors(grade, sigma_st=codes.SIGMA_ST):
    """Neutral-axis factor k, lever-arm factor j and moment factor Q for balanced
    working-stress design (IS 456 Annex B):  k = m sigma_cbc / (m sigma_cbc + sigma_st),
    j = 1 - k/3,  Q = 0.5 sigma_cbc k j   (N/mm2)."""
    m = codes.modular_ratio(grade)
    scbc = codes.SIGMA_CBC[grade]
    k = m * scbc / (m * scbc + sigma_st)
    j = 1 - k / 3
    return k, j, 0.5 * scbc * k * j


def design_container(D, H, wall_t_mm, cone_angle_deg, d0, bottom_rise, top_rise, grade, n_columns,
                     free_board=codes.FREE_BOARD_M):
    """Designs every container member for given proportions. Returns a dict of sizes,
    weights (kN) and the Intze balance."""
    R, a0 = D / 2, d0 / 2
    alpha = math.radians(cone_angle_deg)
    h_cone = (R - a0) * math.tan(alpha)
    slant = (R - a0) / math.cos(alpha)
    sigma_cc = codes.SIGMA_CC[grade]
    m = codes.modular_ratio(grade)
    notes = []

    # ---- top dome: self weight + roof live load ----
    Rs1, phi1, area1 = dome_geometry(R, top_rise)
    t1 = 100.0                                                      # usual minimum for a dome roof
    w1 = W * t1 / 1000 + codes.ROOF_LIVE_LOAD_KN_M2
    W1 = w1 * area1
    N1 = W1 / (2 * math.pi * R * math.sin(phi1))
    while N1 / t1 > sigma_cc:                                       # N (kN/m) / t (mm) = N/mm2
        t1 += 10
        w1 = W * t1 / 1000 + codes.ROOF_LIVE_LOAD_KN_M2
        W1 = w1 * area1
        N1 = W1 / (2 * math.pi * R * math.sin(phi1))
    top_dome_weight = W * t1 / 1000 * area1
    H1 = N1 * math.cos(phi1)                                        # outward push on the top ring, kN/m
    T_top = H1 * R
    As_top, d_top = tension_member(T_top, grade, max(250, wall_t_mm), 250)
    b_top = max(250, wall_t_mm)
    top_ring_weight = W * (b_top / 1000) * (d_top / 1000) * math.pi * D
    notes.append(f"Top dome: rise {top_rise:.2f} m, sphere radius {Rs1:.2f} m, thickness {t1:.0f} mm; meridional "
                 f"thrust N = W/(2 pi a sin phi) = {N1:.1f} kN/m (stress {N1 / t1:.2f} <= {sigma_cc} N/mm2). "
                 f"Top ring beam: hoop tension N cos(phi) x R = {T_top:.0f} kN -> {b_top:.0f} x {d_top:.0f} mm, "
                 f"steel {As_top:.0f} mm2.")

    # ---- cylindrical wall weight ----
    wall_h = H + free_board
    wall_weight = W * math.pi * (D + wall_t_mm / 1000) * (wall_t_mm / 1000) * wall_h

    # ---- middle ring beam (wall / cone junction) ----
    W_above = top_dome_weight + codes.ROOF_LIVE_LOAD_KN_M2 * area1 + top_ring_weight + wall_weight
    w_line = W_above / (math.pi * D)                                # kN per metre of ring
    # The ring is sized as a section about 1.5 times as wide as it is deep. Its depth also
    # catches water pressure, so the size is found by repeating until it stops changing.
    m = codes.modular_ratio(grade)
    b_mid, d_mid = 450.0, 450.0
    for _ in range(60):
        T_mid = (w_line / math.tan(alpha) + GW * H * d_mid / 1000) * R
        As_mid = T_mid * 1000 / codes.SIGMA_ST_LIQUID
        Ac = T_mid * 1000 / codes.SIGMA_CT[grade] - (m - 1) * As_mid
        d_new = max(450.0, math.ceil(math.sqrt(max(Ac, 0) / 1.5) / 10) * 10)
        b_new = max(450.0, math.ceil(max(Ac, 0) / d_new / 10) * 10)
        if d_new == d_mid and b_new == b_mid:
            break
        d_mid, b_mid = d_new, b_new
    mid_ring_weight = W * (b_mid / 1000) * (d_mid / 1000) * math.pi * D
    notes.append(f"Middle ring beam: cone push (W/cot) {w_line / math.tan(alpha):.1f} kN/m + water on its face; hoop "
                 f"tension {T_mid:.0f} kN -> {b_mid:.0f} x {d_mid:.0f} mm, steel {As_mid:.0f} mm2.")

    # ---- water volumes ----
    cap = math.pi * bottom_rise / 6 * (3 * a0 * a0 + bottom_rise ** 2)          # space taken by the bottom dome
    frustum = math.pi * h_cone / 3 * (R * R + R * a0 + a0 * a0)
    water_total = math.pi * R * R * H + frustum - cap
    water_on_dome = math.pi * a0 * a0 * (H + h_cone) - cap
    water_on_cone = water_total - water_on_dome

    # ---- conical slab ----
    tc = 200.0
    for _ in range(40):
        wc = W * tc / 1000
        As_c, t_need = 0.0, 0.0
        for r, p in ((R, GW * H), (a0, GW * (H + h_cone))):
            T = (p + wc * math.cos(alpha)) * r / math.sin(alpha)            # hoop tension, kN per m of slant
            As = T * 1000 / codes.SIGMA_ST_LIQUID
            As_c = max(As_c, As)
            t_need = max(t_need, (T * 1000 / codes.SIGMA_CT[grade] - (m - 1) * As) / 1000)
        t_new = max(200.0, math.ceil(t_need / 10) * 10)
        if t_new == tc:
            break
        tc = t_new
    cone_area = math.pi * (R + a0) * slant
    cone_weight = W * tc / 1000 * cone_area
    W_cone_bottom = W_above + mid_ring_weight + cone_weight + GW * water_on_cone
    N_cone = W_cone_bottom / (2 * math.pi * a0 * math.sin(alpha))      # compression along the cone at its foot
    if N_cone / tc > sigma_cc:
        notes.append(f"Cone meridional stress {N_cone / tc:.2f} N/mm2 exceeds {sigma_cc}; thicken the cone.")
    notes.append(f"Cone: angle {cone_angle_deg:.0f} deg, height {h_cone:.2f} m, thickness {tc:.0f} mm from the hoop "
                 f"tension (p + w cos a) r / sin a with the crack check; meridional thrust at foot {N_cone:.0f} kN/m.")

    # ---- bottom dome (rises into the tank) ----
    Rs2, phi2, area2 = dome_geometry(a0, bottom_rise)
    tb = 150.0
    for _ in range(40):
        Wd = GW * water_on_dome + W * tb / 1000 * area2
        N2 = Wd / (2 * math.pi * a0 * math.sin(phi2))
        t_new = max(150.0, math.ceil(N2 / sigma_cc / 10) * 10)
        if t_new == tb:
            break
        tb = t_new
    bottom_dome_weight = W * tb / 1000 * area2
    notes.append(f"Bottom dome: rise {bottom_rise:.2f} m, thickness {tb:.0f} mm, meridional thrust {N2:.0f} kN/m "
                 f"(stress {N2 / tb:.2f} <= {sigma_cc} N/mm2).")

    # ---- Intze balance at the bottom ring ----
    H_cone_in = N_cone * math.cos(alpha)                    # inward push of the cone, kN/m
    H_dome_out = N2 * math.cos(phi2)                        # outward push of the bottom dome, kN/m
    net_out = H_dome_out - H_cone_in
    T_bottom = net_out * a0                                 # hoop force in the bottom ring: + tension, - compression

    # ---- bottom ring girder: carries everything to the columns ----
    # A circular beam on n equally spaced columns (half-angle a = pi/n between a column and mid-span)
    # under a uniform load w per metre of ring, radius r. Exact results for a circular beam
    # (the same values as the coefficient tables in RCC textbooks, e.g. M = K1 w r^2 theta):
    #   moment at a column   M1 = w r^2 (1 - a cot a)          (hogging)
    #   moment at mid-span   M2 = w r^2 (a / sin a - 1)        (sagging)
    #   largest torsion      Tm = w r^2 (a sin p / sin a - p),  at p = acos(sin a / a) from mid-span
    # Torsion is turned into an equivalent bending moment Me = M + Tm (1 + D/b) / 1.7 (IS 456, 41.4.2).
    load_on_girder = W_cone_bottom + Wd                     # kN, total container load
    b_g = 600.0
    k, j, Q = wsm_factors(grade)
    d_g = 600.0
    al = math.pi / n_columns
    p_t = math.acos(math.sin(al) / al)
    for _ in range(30):
        girder_self = W * (b_g / 1000) * (d_g / 1000)       # kN/m
        w_g = load_on_girder / (2 * math.pi * a0) + girder_self
        span = 2 * math.pi * a0 / n_columns
        M_sup = w_g * a0 ** 2 * (1 - al / math.tan(al))
        M_mid = w_g * a0 ** 2 * (al / math.sin(al) - 1)
        T_tor = w_g * a0 ** 2 * (al * math.sin(p_t) / math.sin(al) - p_t)
        M_g = M_sup + T_tor * (1 + d_g / b_g) / 1.7         # kN m, equivalent moment at the column
        d_need = math.sqrt(M_g * 1e6 / (Q * b_g)) + 50      # + cover
        d_new = max(600.0, math.ceil(d_need / 10) * 10)
        if d_new == d_g:
            break
        d_g = d_new
    girder_weight = W * (b_g / 1000) * (d_g / 1000) * math.pi * d0
    notes.append(f"Intze balance at the bottom ring: cone pushes in {H_cone_in:.1f} kN/m, dome pushes out "
                 f"{H_dome_out:.1f} kN/m, difference {net_out:+.1f} kN/m -> ring hoop force {T_bottom:+.0f} kN. "
                 f"Bottom ring girder (circular beam on {n_columns} columns, span {span:.2f} m): moment at a column "
                 f"{M_sup:.0f} kN m, at mid-span {M_mid:.0f} kN m, torsion {T_tor:.0f} kN m -> equivalent moment "
                 f"{M_g:.0f} kN m (IS 456 41.4.2) -> {b_g:.0f} x {d_g:.0f} mm.")

    concrete = {
        "top_dome": t1 / 1000 * area1, "top_ring": top_ring_weight / W, "wall": wall_weight / W,
        "mid_ring": mid_ring_weight / W, "cone": tc / 1000 * cone_area, "bottom_dome": tb / 1000 * area2,
        "bottom_girder": girder_weight / W,
    }
    return {
        "R": R, "a0": a0, "h_cone": h_cone, "slant": slant, "water_total": water_total,
        "top_dome": {"rise": top_rise, "radius": Rs1, "t": t1}, "top_ring": (b_top, d_top),
        "mid_ring": (b_mid, d_mid), "cone_t": tc, "bottom_dome": {"rise": bottom_rise, "radius": Rs2, "t": tb},
        "bottom_girder": (b_g, d_g), "T_mid": T_mid, "T_bottom": T_bottom, "H_cone_in": H_cone_in,
        "H_dome_out": H_dome_out, "net_out": net_out,
        "shell_weight": top_dome_weight + top_ring_weight + wall_weight + mid_ring_weight + cone_weight
        + bottom_dome_weight + girder_weight,
        "live_load": codes.ROOF_LIVE_LOAD_KN_M2 * area1, "concrete_m3": concrete,
        "steel_kg": {"top_ring": As_top * 1e-6 * math.pi * D * 7850, "mid_ring": As_mid * 1e-6 * math.pi * D * 7850,
                     "cone": As_c * 1e-6 * slant * math.pi * (R + a0) * 7850},
        "As_mid": As_mid, "As_cone": As_c,
        "T_top": T_top, "N_top": N1, "N_bottom_dome": N2,
        "girder": {"M_support": M_sup, "M_mid": M_mid, "torsion": T_tor, "load_kn": load_on_girder},
        "notes": notes,
    }
