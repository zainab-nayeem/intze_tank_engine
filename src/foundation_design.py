"""
Foundation: isolated footings (one under each column) or an annular (ring) raft.

1. Size from the soil's safe bearing capacity (SBC):
     gravity:            area >= 1.1 P / SBC            (+10 % for the footing's own weight)
     with wind/quake:    area >= 1.1 (P + P_extra) / (1.25 SBC)
   IS 1893 (Part 1) allows the allowable bearing pressure to be raised for earthquake load
   cases; the lower value, +25 %, is used here.
2. Footings or raft:
     Square footings of side B are used if the soil is not weak (SBC >= 100 kN/m2) and
     neighbouring footings do not crowd each other (B < 2/3 of the column spacing).
     Otherwise one ring-shaped raft runs under all the columns along their circle;
     its width is   B = total area / (pi D0). If the ring would be wider than the circle,
     a full circular raft is used.
3. Depth from bending of the part that sticks out beyond the column (a cantilever of
   length a = (B - c)/2 under the soil pressure q):
     M = q a^2 / 2 per metre,   d = sqrt(M / (Q b))           IS 456 Annex B (balanced section)
   minimum 300 mm (footing) or 400 mm (raft), + 50 mm cover.
"""

import math
import codes
from shells import wsm_factors

SELF_WEIGHT = 1.10
SEISMIC_BEARING_INCREASE = 1.25


def design_foundation(total_load_kn, extra_axial_kn, n_columns, sbc_kpa, pitch_diameter_m, column_dia_m, grade, tank_diameter_m=None):
    notes = []
    _, _, Q = wsm_factors(grade)
    P = total_load_kn / n_columns
    area_g = SELF_WEIGHT * P / sbc_kpa
    area_l = SELF_WEIGHT * (P + extra_axial_kn) / (SEISMIC_BEARING_INCREASE * sbc_kpa)
    area = max(area_g, area_l)
    B = math.sqrt(area)
    spacing = math.pi * pitch_diameter_m / n_columns
    governs = "gravity" if area_g >= area_l else "wind/earthquake"

    if sbc_kpa >= 100 and B < spacing * 2 / 3:
        q = SELF_WEIGHT * max(P, (P + extra_axial_kn) / SEISMIC_BEARING_INCREASE) / area      # kN/m2
        a = max((B - column_dia_m) / 2, 0.1)
        M = q * a * a / 2                                                                    # kN m per m width
        d = max(300.0, math.ceil((math.sqrt(M * 1e6 / (Q * 1000)) + 50) / 10) * 10)
        volume = n_columns * B * B * d / 1000
        notes.append(f"Isolated footings {B:.2f} x {B:.2f} m, depth {d:.0f} mm ({governs} governs; soil "
                     f"{sbc_kpa:.0f} kN/m2, column spacing {spacing:.2f} m).")
        return {"type": "isolated_footings", "size_m": B, "depth_mm": d, "volume_m3": volume,
                "area_m2": n_columns * area, "notes": notes}

    total_area = n_columns * area
    ring_width = total_area / (math.pi * pitch_diameter_m)
    if ring_width < pitch_diameter_m:
        a = max((ring_width - column_dia_m) / 2, 0.1)
        kind = f"ring raft {ring_width:.2f} m wide along the column circle"
        size = ring_width
        footprint_d = pitch_diameter_m + ring_width
    else:
        footprint_d = 2 * math.sqrt(total_area / math.pi)
        a = max((footprint_d - pitch_diameter_m) / 2, 0.1)
        kind = f"full circular raft, diameter {footprint_d:.2f} m"
        size = footprint_d
    q = SELF_WEIGHT * total_load_kn / total_area
    M = q * a * a / 2
    d = max(400.0, math.ceil((math.sqrt(M * 1e6 / (Q * 1000)) + 50) / 10) * 10)
    reason = "weak soil (SBC < 100 kN/m2)" if sbc_kpa < 100 else f"footings ({B:.2f} m) would crowd the {spacing:.2f} m spacing"
    notes.append(f"Raft used because of {reason}: {kind}, depth {d:.0f} mm ({governs} governs).")
    limit = 1.3 * (tank_diameter_m or pitch_diameter_m / 0.65)
    if footprint_d > limit:
        notes.append(f"The raft ({footprint_d:.1f} m across) is much wider than the tank itself: the soil is weak for "
                     "this tank; a pile foundation should be considered with a geotechnical engineer.")
    return {"type": "raft", "size_m": size, "depth_mm": d, "volume_m3": total_area * d / 1000,
            "area_m2": total_area, "footprint_d": footprint_d, "notes": notes}
