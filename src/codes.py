"""
codes.py -- every number this project takes from an Indian Standard, in one place.

When someone asks "where does this value come from?", the answer is here,
next to the value, with the code and the clause or table it is taken from.

Codes used
  IS 456:2000          Plain and Reinforced Concrete - Code of Practice
  IS 3370 (Part 2):2009 Concrete Structures for Storage of Liquids - Reinforced Concrete
  IS 875 (Part 3):2015  Design Loads (Other than Earthquake) - Wind Loads
  IS 1893 (Part 1):2016 Criteria for Earthquake Resistant Design - General Provisions
  IS 1893 (Part 2):2014 Criteria for Earthquake Resistant Design - Liquid Retaining Tanks
  CPHEEO Manual on Water Supply and Treatment (1999)  -- water demand

Design method
  Working stress method (IS 456 Annex B, and IS 3370 Part 2 for the water-retaining
  parts). Loads are NOT multiplied by load factors in this method; instead the
  stresses are kept below "permissible" values. When wind or earthquake is
  included, IS 456 Annex B-2.3 allows the permissible stresses to be raised by 33 1/3 %.
"""

import math

# --------------------------------------------------------------------------- materials
CONCRETE_GRADES = [20, 25, 30, 35, 40]           # M20 ... M40 (characteristic cube strength, N/mm2)
# IS 3370 (Part 1):2009, Table 1: reinforced concrete that holds water must be at least M30
# (M20 was allowed by the 1965 code, as in older designs). The platform uses one grade for the
# whole structure, so only M30 and above are offered as options; M20 / M25 can still be checked
# by hand for comparison with older designs.
MIN_GRADE_LIQUID_RETAINING = 30
ALLOWED_GRADES = [g for g in CONCRETE_GRADES if g >= MIN_GRADE_LIQUID_RETAINING]

# Permissible stresses in concrete, N/mm2 -- IS 456:2000, Annex B, Table 21
SIGMA_CBC = {20: 7.0, 25: 8.5, 30: 10.0, 35: 11.5, 40: 13.0}   # compression in bending
SIGMA_CC = {20: 5.0, 25: 6.0, 30: 8.0, 35: 9.0, 40: 10.0}      # direct compression

# Permissible direct TENSION in concrete for water-retaining members (resistance to
# cracking), N/mm2 -- IS 3370 (Part 2):2009, permissible concrete stresses for resistance to cracking
SIGMA_CT = {20: 1.2, 25: 1.3, 30: 1.5, 35: 1.6, 40: 1.7}

# Permissible stress in HYSD (Fe415) steel, N/mm2
SIGMA_ST_LIQUID = 130.0   # HYSD bars, members in direct tension, IS 3370 (Part 2):2009, permissible steel stresses
SIGMA_ST = 230.0          # tension, other members, IS 456:2000, Table 22
SIGMA_SC = 190.0          # compression in column bars, IS 456:2000, Table 22

LATERAL_LOAD_INCREASE = 4.0 / 3.0   # IS 456:2000, Annex B-2.3: +33 1/3 % with wind or earthquake

UNIT_WEIGHT_CONCRETE = 25.0   # kN/m3, IS 875 (Part 1):1987, Table 1 (reinforced concrete)
UNIT_WEIGHT_WATER = 9.81      # kN/m3


def modular_ratio(grade):
    """m = 280 / (3 sigma_cbc) -- IS 456:2000, Annex B-1.3 (d)."""
    return 280.0 / (3.0 * SIGMA_CBC[grade])


def elastic_modulus_mpa(grade):
    """Ec = 5000 sqrt(fck) -- IS 456:2000, clause 6.2.3.1."""
    return 5000.0 * math.sqrt(grade)


def min_steel_fraction(thickness_mm):
    """Minimum reinforcement in each direction for water-retaining members (HYSD bars):
    0.24 % of the cross-section for 100 mm, reducing linearly to 0.16 % for 450 mm and
    thicker -- IS 3370 (Part 2):2009, minimum reinforcement clause."""
    t = min(max(thickness_mm, 100.0), 450.0)
    return (0.24 - (t - 100.0) / 350.0 * 0.08) / 100.0


MIN_COLUMN_STEEL = 0.008      # 0.8 % of column area, IS 456:2000, clause 26.5.3.1 (a)
COLUMN_STEEL_USED = 0.01      # 1 % used in this project (between 0.8 % and 6 %)
MAX_SLENDERNESS = 60          # unsupported length up to 60 x least dimension, IS 456:2000, clause 25.3.1
SHORT_COLUMN_LIMIT = 12       # le/D < 12 = short column, IS 456:2000, clause 25.1.2


def column_reduction_coefficient(le_over_d):
    """Cr = 1.25 - le/(48 d) for long columns -- IS 456:2000, Annex B-3.3."""
    return 1.0 if le_over_d < SHORT_COLUMN_LIMIT else max(1.25 - le_over_d / 48.0, 0.0)


# --------------------------------------------------------------------------- loads
ROOF_LIVE_LOAD_KN_M2 = 1.5    # access roof (top dome), IS 875 (Part 2):1987, Table 2
FREE_BOARD_M = 0.30

# --------------------------------------------------------------------------- wind, IS 875 (Part 3):2015
# Design wind speed      Vz = Vb k1 k2 k3 k4
# Design wind pressure   pz = 0.6 Vz^2   (N/m2)
# Design pressure        pd = Kd Ka Kc pz, but not less than 0.7 pz
K1_RISK = 1.0          # probability (risk) factor, general structures, 50-year design life
K3_TOPOGRAPHY = 1.0    # topography factor, flat site
K4_CYCLONIC = 1.0      # importance factor for cyclonic regions, non-cyclonic site
KD_CIRCULAR = 1.0      # wind directionality factor, taken 1.0 for circular shapes
KC_COMBINATION = 1.0   # combination factor, taken 1.0 (conservative)
CF_TANK = 0.7          # force coefficient, circular tank body (smooth cylinder)
CF_COLUMN = 1.2        # force coefficient, circular column of small diameter

# k2, terrain category 2 (open terrain with scattered obstructions), IS 875 (Part 3):2015, Table 2
_K2_TC2 = [(10, 1.00), (15, 1.05), (20, 1.07), (30, 1.12), (50, 1.17), (100, 1.24), (150, 1.28)]


def k2_terrain_category_2(height_m):
    """Height factor k2 for terrain category 2, linear between table rows (IS 875-3, Table 2)."""
    if height_m <= _K2_TC2[0][0]:
        return _K2_TC2[0][1]
    for (h1, k1), (h2, k2) in zip(_K2_TC2, _K2_TC2[1:]):
        if height_m <= h2:
            return k1 + (k2 - k1) * (height_m - h1) / (h2 - h1)
    return _K2_TC2[-1][1]


def ka_area_averaging(area_m2):
    """Area averaging factor Ka -- IS 875 (Part 3):2015, Table 4 (10 m2: 1.0, 25 m2: 0.9, 100 m2: 0.8)."""
    pts = [(10, 1.0), (25, 0.9), (100, 0.8)]
    if area_m2 <= 10:
        return 1.0
    if area_m2 >= 100:
        return 0.8
    for (a1, k1), (a2, k2) in zip(pts, pts[1:]):
        if area_m2 <= a2:
            return k1 + (k2 - k1) * (area_m2 - a1) / (a2 - a1)


# --------------------------------------------------------------------------- earthquake
# Ah = (Z/2) (I/R) (Sa/g)              IS 1893 (Part 1):2016, clause 6.4.2, used by IS 1893 (Part 2):2014
SEISMIC_ZONES = {"II": 0.10, "III": 0.16, "IV": 0.24, "V": 0.36}   # IS 1893 (Part 1):2016, Table 3
IMPORTANCE_FACTOR_TANK = 1.5    # drinking-water tanks, IS 1893 (Part 2):2014
R_RC_FRAME_STAGING_SMRF = 2.5   # RC frame staging with ductile detailing, IS 1893 (Part 2):2014
R_RC_FRAME_STAGING_OMRF = 1.8   # RC frame staging without ductile detailing, IS 1893 (Part 2):2014
CONVECTIVE_DAMPING_FACTOR = 1.75  # Sa/g multiplier for 0.5 % damping (convective mode), IS 1893 (Part 2):2014


def sa_over_g(T, soil="medium"):
    """Design spectrum Sa/g for 5 % damping -- IS 1893 (Part 1):2016, clause 6.4.2, Figure 2.
    soil: 'rock' (Type I), 'medium' (Type II), 'soft' (Type III)."""
    corner, tail = {"rock": (0.40, 1.00), "medium": (0.55, 1.36), "soft": (0.67, 1.67)}[soil]
    if T < 0.10:
        return 1.0 + 15.0 * T
    if T <= corner:
        return 2.5
    if T <= 4.0:
        return tail / T
    return tail / 4.0


# --------------------------------------------------------------------------- foundation
# Typical safe bearing capacity by soil description (kN/m2): presumptive values of the
# kind quoted in foundation-engineering textbooks, for PLANNING ONLY. The design value
# must come from a site soil investigation (bore holes, SPT or plate load test).
TYPICAL_SBC_KPA = {
    "soft clay": 75, "medium clay / silt": 100, "stiff clay": 150, "loose sand": 100,
    "medium dense sand": 200, "dense sand / gravel": 300, "soft rock": 450,
}
SEISMIC_SOIL_TYPE = {   # soil type for the IS 1893 (Part 1):2016 spectrum (simplified mapping)
    "soft clay": "soft", "medium clay / silt": "medium", "stiff clay": "medium", "loose sand": "soft",
    "medium dense sand": "medium", "dense sand / gravel": "medium", "soft rock": "rock",
}
