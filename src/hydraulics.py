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
   + friction along the path) over all tanks.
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


def supply_network(source, tanks):
    """source: dict name, lat, lon, ground_m. tanks: dicts name, lat, lon, ground_m, top_level_m, demand_kl_day.
    Returns pipes (from, to, length, flow, diameter, velocity, friction), total length and pump head."""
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
    # flow in each pipe = fill flows of every tank at or beyond its far end
    children = {i: [k for k, p in parent.items() if p == i] for i in range(n)}

    def downstream(i):
        return nodes[i]["demand_kl_day"] / (PUMPING_HOURS * 3600) + sum(downstream(k) for k in children[i])

    pipes, head_to = [], {0: 0.0}
    order = sorted(parent, key=lambda j: len(_path(parent, j)))
    for j in order:
        i = parent[j]
        L = distance_km(nodes[i]["lat"], nodes[i]["lon"], nodes[j]["lat"], nodes[j]["lon"]) * 1000 * ROUTE_FACTOR
        q = downstream(j)
        dia, v = choose_pipe(q, min_mm=MIN_DISTRIBUTION_MM)
        hf = hazen_williams_loss(L, q, dia)
        head_to[j] = head_to[i] + hf
        pipes.append({"from": nodes[i]["name"], "to": nodes[j]["name"], "from_xy": (nodes[i]["lat"], nodes[i]["lon"]),
                      "to_xy": (nodes[j]["lat"], nodes[j]["lon"]), "length_m": round(L), "flow_lps": round(q * 1000, 1),
                      "dia_mm": dia, "velocity": round(v, 2), "friction_m": round(hf, 2)})
    pump_head = max(t["top_level_m"] - source["ground_m"] + head_to[k + 1] for k, t in enumerate(tanks))
    return {"pipes": pipes, "total_length_m": sum(p["length_m"] for p in pipes), "pump_head_m": round(pump_head, 1)}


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
