"""
Wind and earthquake loads on an elevated tank.

WIND -- IS 875 (Part 3):2015
  Vz = Vb k1 k2 k3 k4          design wind speed at the tank's height (k2 grows with height)
  pz = 0.6 Vz^2                design wind pressure, N/m2
  pd = Kd Ka Kc pz >= 0.7 pz   design pressure
  Force on the tank body   F = Cf pd (outer diameter x height),       Cf = 0.7
  Force on the columns     F = Cf pd (n x column diameter x staging),  Cf = 1.2
  Base moment = sum of each force x its height above the foundation.

EARTHQUAKE -- IS 1893 (Part 2):2014, two-mass model for an elevated tank
  When the ground shakes, part of the water moves with the tank (IMPULSIVE mass mi)
  and part sloshes slowly (CONVECTIVE mass mc). For a circular container of diameter D
  holding water to depth h (the Intze shape is replaced by a cylinder of the same
  diameter and water volume, as IS 1893 Part 2 allows):
      mi / m = tanh(0.866 D/h) / (0.866 D/h)
      mc / m = 0.23 (D/h) tanh(3.68 h/D)
      hi = 0.375 h (h/D <= 0.75)       hc = h [1 - (cosh(3.68h/D) - 1) / ((3.68h/D) sinh(3.68h/D))]
  Natural periods:
      impulsive   Ti = 2 pi sqrt( (mi + ms) / Ks )
                  ms = container + one-third of the staging; Ks = lateral stiffness of the staging
      convective  Tc = Cc sqrt(D/g),  Cc = 2 pi / sqrt(3.68 tanh(3.68 h/D))
  Staging stiffness Ks: each storey between bracing levels has n columns, each fixed at
  both ends by the bracing: k = n * 12 E I / L^3 (E = 5000 sqrt(fck), IS 456). Storeys act
  in series: Ks = 1 / sum(1/k). (Treats the bracing as rigid, which overestimates the
  stiffness slightly; a common simplification.)
  Seismic coefficient  Ah = (Z/2) (I/R) (Sa/g),  Sa/g from the IS 1893 (Part 1) spectrum
  (5 % damping impulsive; 0.5 % damping convective -> x 1.75).
  Base shear  V = sqrt(Vi^2 + Vc^2)   (square root of sum of squares)
      Vi = Ahi (mi + ms) g,     Vc = Ahc mc g
  Base moment M = sqrt(Mi^2 + Mc^2)
      Mi = Ahi g [ mi (hi + hs) + ms hcg ],     Mc = Ahc g mc (hc + hs)
  Both TANK FULL and TANK EMPTY are checked; the larger governs.
  Sloshing wave height d = Ahc R D / 2 is compared with the free board.

WIND OR EARTHQUAKE: IS 1893 and IS 875 do not require them together; the larger governs.

COLUMN FORCES FROM THE BASE MOMENT M: columns on a circle of radius r act together;
the most loaded column gets an extra axial force  P = 2 M / (n r)  (sum of r^2 cos^2 = n r^2/2).
The base shear is shared equally: each column takes V/n.
"""

import math
import codes

G = 9.81


def wind_effects(D_out, tank_height, staging_height, n_columns, column_dia_m, basic_wind_speed):
    z_top = staging_height + tank_height
    Vz = basic_wind_speed * codes.K1_RISK * codes.k2_terrain_category_2(z_top) * codes.K3_TOPOGRAPHY * codes.K4_CYCLONIC
    pz = 0.6 * Vz ** 2
    area_tank = D_out * tank_height
    pd_tank = max(codes.KD_CIRCULAR * codes.ka_area_averaging(area_tank) * codes.KC_COMBINATION * pz, 0.7 * pz)
    F_tank = codes.CF_TANK * pd_tank * area_tank / 1000                           # kN
    Vz_s = basic_wind_speed * codes.k2_terrain_category_2(staging_height)
    pd_s = 0.6 * Vz_s ** 2
    F_cols = codes.CF_COLUMN * pd_s * n_columns * column_dia_m * staging_height / 1000
    V = F_tank + F_cols
    M = F_tank * (staging_height + tank_height / 2) + F_cols * staging_height / 2
    return {"Vz": Vz, "pz": pz, "pd": pd_tank, "k2": codes.k2_terrain_category_2(z_top),
            "F_tank": F_tank, "F_columns": F_cols, "V": V, "M": M}


def staging_stiffness(n_columns, column_dia_m, panel_height_m, n_panels, grade):
    E = codes.elastic_modulus_mpa(grade) * 1000                       # kN/m2
    I = math.pi * column_dia_m ** 4 / 64
    k_panel = n_columns * 12 * E * I / panel_height_m ** 3
    return k_panel / n_panels                                         # equal storeys in series


def seismic_effects(water_kn, container_kn, staging_kn, D, water_volume_m3, staging_height, container_height,
                    n_columns, column_dia_m, panel_height_m, n_panels, Z, grade, soil="medium",
                    R_factor=codes.R_RC_FRAME_STAGING_SMRF):
    I_f = codes.IMPORTANCE_FACTOR_TANK
    Ks = staging_stiffness(n_columns, column_dia_m, panel_height_m, n_panels, grade)
    h = water_volume_m3 / (math.pi * D * D / 4)                        # equivalent water depth
    hd = h / D
    hcg = staging_height + container_height / 2                        # centre of the container mass (approx.)
    ms = (container_kn + staging_kn / 3) / G                           # tonnes (kN / g)

    def Ah(sa):
        return (Z / 2) * (I_f / R_factor) * sa

    results = {}
    # --- tank full ---
    m = water_kn / G
    mi = m * math.tanh(0.866 / hd) / (0.866 / hd)
    mc = m * 0.23 / hd * math.tanh(3.68 * hd)
    hi = 0.375 * h if hd <= 0.75 else (0.5 - 0.09375 / hd) * h
    x = 3.68 * hd
    hc = h * (1 - (math.cosh(x) - 1) / (x * math.sinh(x)))
    Ti = 2 * math.pi * math.sqrt((mi + ms) / Ks)
    Cc = 2 * math.pi / math.sqrt(3.68 * math.tanh(3.68 * hd))
    Tc = Cc * math.sqrt(D / G)
    Ahi = Ah(codes.sa_over_g(Ti, soil))
    Ahc = Ah(codes.CONVECTIVE_DAMPING_FACTOR * codes.sa_over_g(Tc, soil))
    Vi, Vc = Ahi * (mi + ms) * G, Ahc * mc * G
    Mi = Ahi * G * (mi * (hi + staging_height) + ms * hcg)
    Mc = Ahc * G * mc * (hc + staging_height)
    results["full"] = {"mi_t": mi, "mc_t": mc, "ms_t": ms, "hi": hi, "hc": hc, "Ti": Ti, "Tc": Tc,
                       "Ahi": Ahi, "Ahc": Ahc, "Vi": Vi, "Vc": Vc, "V": math.hypot(Vi, Vc),
                       "M": math.hypot(Mi, Mc), "slosh_m": Ahc * R_factor * D / 2, "h_equiv": h}
    # --- tank empty ---
    Te = 2 * math.pi * math.sqrt(ms / Ks)
    Ahe = Ah(codes.sa_over_g(Te, soil))
    Ve = Ahe * ms * G
    results["empty"] = {"T": Te, "Ah": Ahe, "V": Ve, "M": Ve * hcg}
    results["Ks_kn_per_m"] = Ks
    return results


def column_forces(V, M, n_columns, pitch_radius, panel_height):
    """Extra axial force on the most loaded column, shear and end moment per column."""
    P_extra = 2 * M / (n_columns * pitch_radius)
    shear = V / n_columns
    M_col = shear * panel_height / 2            # point of zero moment at mid-height of the storey
    return P_extra, shear, M_col
