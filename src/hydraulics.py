"""
Water supply hydraulics: how tall the staging must be, and the pipe network from the source.

Sources: CPHEEO "Manual on Water Supply and Treatment" (Ministry of Urban Development) for the
residual pressure, peak factor and minimum main size; the Hazen-Williams formula for pipe friction.

1. STAGING HEIGHT FROM THE GROUND LEVELS
   The water must still have a residual pressure head when it reaches the farthest / highest
   zone at peak hour:
       staging >= (ground level of zone - ground level of tank) + residual head + friction loss
   Residual head (CPHEEO): 7 m for single-storey, 12 m for two-storey, 17 m for three-storey houses.
   The staging height is measured to the lowest supply level (the bottom of the container),
   so it is on the safe side.

2. PEAK FLOW (CPHEEO peak factor on the average flow)
       population up to 50,000 -> 3.0;   50,000 to 2,00,000 -> 2.5;   above 2,00,000 -> 2.0

3. FRICTION LOSS: Hazen-Williams
       hf = 10.67 L Q^1.852 / (C^1.852 d^4.87)        (SI units: m, m3/s)
   C = 130 (ductile-iron, slightly aged; taken on the safe side). Pipe sizes are the standard
   nominal diameters below; the smallest size whose velocity is at most 1.5 m/s is chosen,
   but never less than 100 mm for a distribution main (CPHEEO minimum for small towns).
   Pipe routes follow roads, so straight-line distances are multiplied by ROUTE_FACTOR = 1.2.

4. SUPPLY NETWORK FROM THE SOURCE TO THE TANKS: minimum spanning tree (Prim's algorithm)
   The source and all tank sites are joined with the shortest total length of pipe (a tree:
   no loops). Each tank is filled in PUMPING_HOURS, so each pipe carries the sum of the fill
   flows of all tanks beyond it. Pump head = highest (tank top water level - source level
   + friction along the path) over the tanks the pump fills.

5. TANKS IN A CHAIN (source -> tank B -> tank C)
   If B's lowest water level, less the pipe friction at a steady all-day flow, is still above
   C's top water level, B feeds C by GRAVITY all day (no pump needed past B). Then storage can be
   shared along the chain: see regional_planner.share_storage. Otherwise C is pumped on.
"""

import math

from india_locations import distance_km

C_HW = 130.0
ROUTE_FACTOR = 1.2
PUMPING_HOURS = 16.0
MAX_VELOCITY = 1.5                    # m/s, upper limit used to choose the size
MIN_DISTRIBUTION_MM = 100
PIPE_SIZES_MM = [100, 150, 200, 250, 300, 350, 400, 450, 500, 600, 700, 800, 900, 1000]
RESIDUAL_HEAD_M = {1: 7.0, 2: 12.0, 3: 17.0}


def peak_factor(population):
    return 3.0 if population <= 50_000 else (2.5 if population <= 200_000 else 2.0)


def hazen_williams_loss(length_m, flow_m3s, dia_mm, C=C_HW):
    d = dia_mm / 1000
    return 10.67 * length_m * flow_m3s ** 1.852 / (C ** 1.852 * d ** 4.87)


def choose_pipe(flow_m3s, min_mm=MIN_DISTRIBUTION_MM):
    for dia in PIPE_SIZES_MM:
        if dia < min_mm:
            continue
        v = flow_m3s / (math.pi * (dia / 1000) ** 2 / 4)
        if v <= MAX_VELOCITY:
            return dia, v
    dia = PIPE_SIZES_MM[-1]
    return dia, flow_m3s / (math.pi * (dia / 1000) ** 2 / 4)


def staging_needed(tank, zones, storeys=2):
    """tank: dict lat, lon, ground_m. zones: dicts with lat, lon, ground_m, design_pop, demand_kl_day.
    Returns (staging height in m, the governing zone's name, details per zone)."""
    rows = []
    for z in zones:
        L = max(distance_km(tank["lat"], tank["lon"], z["lat"], z["lon"]), 0.5) * 1000 * ROUTE_FACTOR
        q_peak = z["demand_kl_day"] / 86400 * peak_factor(z["design_pop"])          # m3/s
        dia, v = choose_pipe(q_peak)
        hf = hazen_williams_loss(L, q_peak, dia)
        residual = RESIDUAL_HEAD_M.get(int(z.get("storeys") or storeys), 12.0)
        need = (z["ground_m"] - tank["ground_m"]) + residual + hf
        rows.append({"zone": z["name"], "length_m": round(L), "peak_lps": round(q_peak * 1000, 1), "dia_mm": dia,
                     "velocity": round(v, 2), "friction_m": round(hf, 2), "rise_m": round(z["ground_m"] - tank["ground_m"], 1),
                     "residual_m": residual, "need_m": round(need, 2)})
    worst = max(rows, key=lambda r: r["need_m"])
    return worst["need_m"], worst["zone"], rows


def ground_level_at(lat, lon, points):
    """Ground level at a point from nearby known levels: inverse-distance weighting (power 2).
    points: list of (lat, lon, level). Used for a tank placed between zones whose levels are known."""
    num = den = 0.0
    for plat, plon, lev in points:
        d = distance_km(lat, lon, plat, plon)
        if d < 1e-3:
            return lev
        w = 1 / d ** 2
        num, den = num + w * lev, den + w
    return num / den


GRAVITY_MARGIN_M = 1.0      # spare head kept when one tank feeds the next by gravity


def supply_network(source, tanks):
    """source: dict name, lat, lon, ground_m. tanks: dicts name, lat, lon, ground_m, top_level_m, demand_kl_day,
    and (optional) bottom_level_m, the lowest water level of the tank.
    Returns pipes (from, to, length, flow, diameter, velocity, friction, kind), total length, pump head, and for
    every tank fed through another tank whether it can be fed by GRAVITY (feeder's lowest water level, less the
    friction at a steady 24-hour flow, still above the end tank's top water level) or must be pumped on."""
    nodes = [source] + list(tanks)
    n = len(nodes)
    # Prim's algorithm: grow the tree from the source, each time adding the shortest pipe to a new node.
    in_tree, parent = {0}, {}
    best = {i: (distance_km(source["lat"], source["lon"], nodes[i]["lat"], nodes[i]["lon"]), 0) for i in range(1, n)}
    while len(in_tree) < n:
        j = min((i for i in best if i not in in_tree), key=lambda i: best[i][0])
        parent[j] = best[j][1]
        in_tree.add(j)
        for i in range(1, n):
            if i not in in_tree:
                d = distance_km(nodes[j]["lat"], nodes[j]["lon"], nodes[i]["lat"], nodes[i]["lon"])
                if d < best[i][0]:
                    best[i] = (d, j)
    children = {i: [k for k, p in parent.items() if p == i] for i in range(n)}

    def daily(i):                                     # m3 per day needed at node i and everything beyond it
        return nodes[i]["demand_kl_day"] + sum(daily(k) for k in children[i])

    def length(i, j):
        return distance_km(nodes[i]["lat"], nodes[i]["lon"], nodes[j]["lat"], nodes[j]["lon"]) * 1000 * ROUTE_FACTOR

    # Which tanks can be fed by gravity from the tank before them?
    gravity, links = set(), []
    for j, i in parent.items():
        if i == 0 or "bottom_level_m" not in nodes[i]:
            continue
        q24 = daily(j) / 86400.0
        dia, _ = choose_pipe(q24, min_mm=MIN_DISTRIBUTION_MM)
        hf = hazen_williams_loss(length(i, j), q24, dia)
        spare = nodes[i]["bottom_level_m"] - hf - nodes[j]["top_level_m"]
        ok = spare >= GRAVITY_MARGIN_M
        if ok:
            gravity.add(j)
        links.append({"feeder": i - 1, "end": j - 1, "gravity": ok, "feeder_low_m": round(nodes[i]["bottom_level_m"], 1),
                      "end_top_m": round(nodes[j]["top_level_m"], 1), "friction_m": round(hf, 2), "spare_m": round(spare, 1)})

    pipes, head_to = [], {0: 0.0}
    order = sorted(parent, key=lambda j: len(_path(parent, j)))
    for j in order:
        i = parent[j]
        L = length(i, j)
        if j in gravity:                              # steady flow all day from the feeder tank
            q = daily(j) / 86400.0
        else:                                         # pumped: every tank beyond is filled in PUMPING_HOURS
            q = daily(j) / (PUMPING_HOURS * 3600)
        dia, v = choose_pipe(q, min_mm=MIN_DISTRIBUTION_MM)
        hf = hazen_williams_loss(L, q, dia)
        head_to[j] = head_to[i] + hf
        pipes.append({"from": nodes[i]["name"], "to": nodes[j]["name"], "from_xy": (nodes[i]["lat"], nodes[i]["lon"]),
                      "to_xy": (nodes[j]["lat"], nodes[j]["lon"]), "length_m": round(L), "flow_lps": round(q * 1000, 1),
                      "dia_mm": dia, "velocity": round(v, 2), "friction_m": round(hf, 2),
                      "kind": "gravity" if j in gravity else "pumped"})
    # the pump at the source lifts water to every tank it fills directly (not to tanks fed by gravity,
    # nor past them: a tank beyond a gravity-fed tank needs a booster there)
    def gravity_above(j):                             # is any tank between the source and j fed by gravity?
        return any(k in gravity for k in _path(parent, j)[1:-1])
    pumped = [j for j in range(1, n) if j not in gravity and not gravity_above(j)]
    boosted = [j for j in range(1, n) if j not in gravity and gravity_above(j)]
    pump_head = max(nodes[j]["top_level_m"] - source["ground_m"] + head_to[j] for j in pumped)
    return {"pipes": pipes, "total_length_m": sum(p["length_m"] for p in pipes), "pump_head_m": round(pump_head, 1),
            "parent": {j - 1: (i - 1 if i else None) for j, i in parent.items()}, "links": links,
            "boosted": [nodes[j]["name"] for j in boosted]}


def _path(parent, j):
    p = [j]
    while p[-1] in parent:
        p.append(parent[p[-1]])
    return p


if __name__ == "__main__":
    # worked example: a 1.2 km main carrying the peak flow of 18,000 people at 135 lpcd
    pop = 18_000
    q = pop * 135 / 1000 / 86400 * peak_factor(pop)
    dia, v = choose_pipe(q)
    print(f"Peak flow {q * 1000:.1f} L/s (peak factor {peak_factor(pop)}), pipe {dia} mm, velocity {v:.2f} m/s, "
          f"friction over 1.2 km x {ROUTE_FACTOR} = {hazen_williams_loss(1200 * ROUTE_FACTOR, q, dia):.2f} m")
