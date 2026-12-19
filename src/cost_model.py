"""
Relative cost model.

cost = concrete volume x grade factor + steel (kg) x steel factor + number of columns x overhead

  * Grade factor: higher grades need more cement and quality control, so a m3 of M30 costs more
    than a m3 of M20. Without this, "always use M40" would look free to the optimiser.
  * Steel factor: 1 kg of steel is taken as 0.01 of a m3 of M20 concrete (about Rs 70 per kg
    against about Rs 7,000 per m3).
  * Column overhead: every extra column means another footing pit, more formwork and more
    column-to-bracing joints. This is a real site cost that concrete volume does not show, so a
    flat amount per column is added; it makes "more columns for more safety" a real trade-off.

All three numbers are ILLUSTRATIVE relative values (M20 concrete = 1.0), not a schedule of
rates. A real project would put in current local rates; the optimiser's method does not change.
"""

GRADE_COST_FACTOR = {
    20: 1.00,
    25: 1.12,
    30: 1.28,
    35: 1.45,
    40: 1.65,
}

# Relative overhead per staging column (excavation, formwork, bracing
# junctions), in the same relative-cost units as concrete volume x
# grade factor. Illustrative value -- stated in the assumptions
# wherever this is used.
PER_COLUMN_OVERHEAD_RELATIVE = 3.0


# Reinforcement steel price in the same relative units (1.0 = one m3 of M20
# concrete). Illustrative: roughly Rs 65-75 per kg of steel against roughly
# Rs 6,500-7,500 per m3 of M20 concrete, i.e. 1 kg steel ~ 0.01 m3 concrete.
# Replace with current local rates before real use.
STEEL_COST_PER_KG_RELATIVE = 0.01


def total_relative_cost(concrete_volume_m3: float, concrete_grade_mpa: float,
                         num_columns: int = None, steel_kg: float = None) -> float:
    grade_key = int(concrete_grade_mpa)
    factor = GRADE_COST_FACTOR.get(grade_key, 1.0)
    cost = concrete_volume_m3 * factor
    if steel_kg is not None:
        cost += steel_kg * STEEL_COST_PER_KG_RELATIVE
    if num_columns is not None:
        cost += num_columns * PER_COLUMN_OVERHEAD_RELATIVE
    return cost
