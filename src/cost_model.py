"""
Relative cost model.

Concrete grade isn't cost-neutral -- higher grades (more cement, more
quality control) cost more per m3 even though they need less total
volume. Without this, "always use M30" looks free in the optimizer,
which isn't true in practice. Factors below are illustrative relative
multipliers (M20 = baseline 1.0), not sourced from a live price index
-- flagged as such; a real deployment would pull current local rates.
"""

GRADE_COST_FACTOR = {
    20: 1.00,
    25: 1.12,
    30: 1.28,
    35: 1.45,
    40: 1.65,
}


def total_relative_cost(concrete_volume_m3: float, concrete_grade_mpa: float) -> float:
    grade_key = int(concrete_grade_mpa)
    factor = GRADE_COST_FACTOR.get(grade_key, 1.0)
    return concrete_volume_m3 * factor
