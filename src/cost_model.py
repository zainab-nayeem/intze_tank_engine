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


# ------------------------------------------------------------------ prices in rupees
# The engineer can type today's local rates (Prices box on the Site desk). All costs are
# kept in "M20 units" inside the program (1 unit = 1 m3 of M20 concrete) and shown in rupees
# as units x price of M20. Changing a price changes the factors above, so every optimiser,
# planner and tracker ranking uses the new rates.
DEFAULT_PRICES = {
    "20": 7000.0, "25": 7840.0, "30": 8960.0, "35": 10150.0, "40": 11550.0,   # Rs per m3 of concrete, placed
    "steel": 70.0,            # Rs per kg of reinforcement, fixed in place
    "column": 21000.0,        # Rs per staging column: footing pit, formwork, bracing joints
    "site": 140000.0,         # Rs per tank site: land preparation, approach, fencing (area planner)
    "pipe": 56000.0,          # Rs per (ML/day x km) of distribution, a proxy (area planner)
}
PRICE_LABELS = {
    "20": "M20 concrete (₹ per m³)", "25": "M25 concrete (₹ per m³)", "30": "M30 concrete (₹ per m³)",
    "35": "M35 concrete (₹ per m³)", "40": "M40 concrete (₹ per m³)", "steel": "Steel (₹ per kg)",
    "column": "Extra per column (₹)", "site": "Per tank site (₹)", "pipe": "Distribution (₹ per ML/day per km)",
}
PRICES = dict(DEFAULT_PRICES)


def set_prices(prices=None):
    """Use these rates (missing ones keep the default). Returns True if anything changed."""
    global STEEL_COST_PER_KG_RELATIVE, PER_COLUMN_OVERHEAD_RELATIVE
    new = dict(DEFAULT_PRICES)
    for k, v in (prices or {}).items():
        if k in new and v is not None and float(v) > 0:
            new[k] = float(v)
    changed = new != PRICES
    PRICES.clear()
    PRICES.update(new)
    unit = PRICES["20"]
    for g in GRADE_COST_FACTOR:
        GRADE_COST_FACTOR[g] = PRICES[str(g)] / unit
    STEEL_COST_PER_KG_RELATIVE = PRICES["steel"] / unit
    PER_COLUMN_OVERHEAD_RELATIVE = PRICES["column"] / unit
    return changed


def rupees(units):
    """Internal cost units -> rupees at today's prices."""
    return float(units) * PRICES["20"]


def to_units(rs):
    return float(rs) / PRICES["20"]


def fmt_rupees(units):
    """Indian style: Rs 12.40 lakh / Rs 1.25 crore."""
    rs = rupees(units)
    sign = "-" if rs < 0 else ""
    rs = abs(rs)
    if rs >= 1e7:
        return f"{sign}₹{rs / 1e7:.2f} crore"
    if rs >= 1e5:
        return f"{sign}₹{rs / 1e5:.2f} lakh"
    return f"{sign}₹{rs:,.0f}"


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
