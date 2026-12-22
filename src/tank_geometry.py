"""
3D geometry of an Intze tank, built from the design engine's output.

This file turns the engine's numbers (diameter, wall height, dome rises,
cone size, column count and diameter, bracing tiers, foundation) into a
"scene": a list of flat polygons and lines in 3D. The browser draws the
scene with our own small viewer (static/tank3d.js). No chart library is used.

How the round parts are made
----------------------------
Most of an Intze tank is round. Each round part is described by its
outline seen from the side: a list of (radius, height) points. That
outline is rotated around the vertical axis in SEGMENTS small steps,
and each step between two neighbouring outline points becomes one
four-cornered panel. This is called a "surface of revolution".

    wall        : outline (R, z0) -> (R, z_top)          -> a cylinder
    cone        : outline (r_b, h_s) -> (R, z0)          -> a funnel
    domes       : points on a circular arc               -> a cap

The bottom dome of an Intze tank RISES UP into the tank from the bottom ring
(it works like an arch under the water's weight).

Dome geometry: a dome of base radius a and rise h is part of a sphere of
radius Rs = (a^2 + h^2) / (2h). A point at angle phi from the top sits at
radius Rs*sin(phi) and height Rs*cos(phi) - (Rs - h) above the dome's base.

Units: metres. Height z is measured from ground level (z = 0).
"""

import math

SEGMENTS = 36          # steps around the circle for round parts
COLUMN_SIDES = 12      # columns are drawn as 12-sided prisms

CONCRETE = "#9aa0a6"
CONCRETE_DARK = "#6b7177"
WATER = "#3b82f6"
GROUND = "#c8b89a"
LINE = "#4a4f55"


def _ring(radius, z, n=SEGMENTS):
    """Points of a horizontal circle of the given radius at height z."""
    return [(radius * math.cos(2 * math.pi * k / n), radius * math.sin(2 * math.pi * k / n), z)
            for k in range(n)]


def revolve(outline, n=SEGMENTS):
    """Rotate a side outline [(radius, z), ...] around the vertical axis.
    Returns a list of polygons (each a list of 3D points)."""
    polys = []
    rings = [_ring(r, z, n) for r, z in outline]
    for a, b in zip(rings, rings[1:]):
        for k in range(n):
            k2 = (k + 1) % n
            polys.append([a[k], a[k2], b[k2], b[k]])
    return polys


def dome_outline(base_radius, rise, z_base, upward=True, steps=10):
    """Side outline of a spherical dome (see the note at the top of the file)."""
    Rs = (base_radius ** 2 + rise ** 2) / (2 * rise)
    phi_max = math.asin(min(1.0, base_radius / Rs))
    pts = []
    for i in range(steps + 1):
        phi = phi_max * i / steps
        r = Rs * math.sin(phi)
        dz = Rs * math.cos(phi) - (Rs - rise)
        pts.append((r, z_base + dz if upward else z_base - dz))
    return pts


def column(cx, cy, radius, z_bottom, z_top, sides=COLUMN_SIDES):
    """A column as a prism with `sides` flat faces."""
    polys = []
    for k in range(sides):
        a1 = 2 * math.pi * k / sides
        a2 = 2 * math.pi * (k + 1) / sides
        p1 = (cx + radius * math.cos(a1), cy + radius * math.sin(a1))
        p2 = (cx + radius * math.cos(a2), cy + radius * math.sin(a2))
        polys.append([(p1[0], p1[1], z_bottom), (p2[0], p2[1], z_bottom),
                      (p2[0], p2[1], z_top), (p1[0], p1[1], z_top)])
    return polys


def box(cx, cy, side, z_bottom, z_top):
    """A square footing: four sides and a top."""
    h = side / 2
    c = [(cx - h, cy - h), (cx + h, cy - h), (cx + h, cy + h), (cx - h, cy + h)]
    polys = [[(*c[i], z_bottom), (*c[(i + 1) % 4], z_bottom), (*c[(i + 1) % 4], z_top), (*c[i], z_top)]
             for i in range(4)]
    polys.append([(*p, z_top) for p in c])
    return polys


GHOST = "#b8c4d0"          # not built yet: faint outline
WORKING = "#e3a33b"        # being built now
GHOST_LINE = "rgba(150,160,175,0.35)"


def build_scene(inputs, out, progress=None, done=None):
    """Everything needed to draw one design. Returns a plain dict that can be
    turned into JSON for the browser.
    progress (optional): % complete of each construction stage, as kept by the construction
    tracker. Then built parts are drawn solid, parts being built in amber (columns and the wall
    up to the height reached), and parts not yet built as a faint ghost."""
    D = out.internal_diameter_m
    R = D / 2
    h_s = inputs.staging_height_m
    n = inputs.num_columns
    col_r = out.staging_column_diameter_mm / 2000.0
    r_b = out.cone_bottom_diameter_m / 2        # bottom ring radius; the columns stand on this circle
    g_w, g_d = [v / 1000 for v in out.bottom_ring_girder_mm]

    # Heights, stacked from the ground up, exactly as the engine assumes:
    cone_height = out.cone_height_m
    z_cone_bottom = h_s + g_d                   # columns carry the bottom ring girder; the cone starts on it
    z0 = z_cone_bottom + cone_height            # cylinder starts on top of the cone
    wall_h = out.cylindrical_wall_height_m      # includes free board
    water_h = wall_h - out.free_board_m
    z_top = z0 + wall_h

    parts = []

    def raw_add(name, color, alpha, polys, info):
        parts.append({"name": name, "color": color, "alpha": alpha, "info": info,
                      "polys": [[[round(c, 3) for c in p] for p in poly] for poly in polys]})

    STAGE_OF = {"Isolated footings": "foundation", "Raft foundation": "foundation",
                "Bottom ring girder": "container_bottom", "Bottom dome": "container_bottom",
                "Conical wall": "container_bottom", "Ring beam": "container_bottom",
                "Top dome": "top_dome"}

    def pct(stage):
        return 100.0 if progress is None else float(progress.get(stage, 0))

    def add(name, color, alpha, polys, info):
        stage = STAGE_OF.get(name)
        if progress is None or stage is None:
            raw_add(name, color, alpha, polys, info)
        elif pct(stage) >= 100 or name in (done or ()):
            raw_add(name, color, alpha, polys, info + " · built")
        elif pct(stage) > 0:
            raw_add(name, WORKING, 0.85, polys, info + f" · being built ({pct(stage):.0f} %)")
        else:
            raw_add(name, GHOST, 0.12, polys, info + " · not built yet")

    # Foundation
    if out.foundation_type == "isolated_footings":
        side = out.foundation_size_m
        polys = []
        for k in range(n):
            a = 2 * math.pi * k / n
            polys += box(r_b * math.cos(a), r_b * math.sin(a), side, -0.5, 0.0)
        add("Isolated footings", GROUND, 1.0, polys, f"{n} footings, side {side:.2f} m")
    else:
        if out.foundation_size_m < 2 * r_b:     # ring raft along the column circle
            r_in, r_out = max(r_b - out.foundation_size_m / 2, 0.0), r_b + out.foundation_size_m / 2
        else:                                   # full circular raft
            r_in, r_out = 0.0, out.foundation_size_m / 2
        add("Raft foundation", GROUND, 1.0, revolve([(r_in, 0.0), (r_out, 0.0)]) + revolve([(r_out, 0.0), (r_out, -0.5)]),
            f"Raft, {out.foundation_size_m:.2f} m")

    # Staging columns, on the bottom ring circle (with progress: cast up to the height reached)
    h_built = h_s * min(pct("staging"), 100) / 100
    built, ghost = [], []
    for k in range(n):
        a = 2 * math.pi * k / n
        x, y = r_b * math.cos(a), r_b * math.sin(a)
        if h_built > 0:
            built += column(x, y, col_r, 0.0, h_built)
        if h_built < h_s:
            ghost += column(x, y, col_r, h_built, h_s)
    info = f"{n} columns, diameter {out.staging_column_diameter_mm:.0f} mm"
    if built:
        raw_add("Staging columns", CONCRETE_DARK if h_built >= h_s else WORKING, 1.0 if h_built >= h_s else 0.9, built,
                info + ("" if progress is None else f" · cast to {h_built:.1f} m of {h_s:.1f} m"))
    if ghost:
        raw_add("Staging columns (not cast yet)", GHOST, 0.12, ghost, info + " · not cast yet")

    # Bottom dome, cone, ring beam, wall, top dome
    add("Bottom ring girder", CONCRETE_DARK, 1.0, revolve([(r_b - g_w / 2, h_s), (r_b + g_w / 2, h_s)])
        + revolve([(r_b + g_w / 2, h_s), (r_b + g_w / 2, h_s + g_d)]) + revolve([(r_b - g_w / 2, h_s), (r_b - g_w / 2, h_s + g_d)]),
        f"{g_w * 1000:.0f} x {g_d * 1000:.0f} mm")
    add("Bottom dome", CONCRETE, 1.0, revolve(dome_outline(r_b, out.bottom_dome_rise_m, z_cone_bottom, upward=True)),
        f"thickness {out.bottom_dome_thickness_mm:.0f} mm (rises into the tank)")
    add("Conical wall", CONCRETE, 1.0, revolve([(r_b, z_cone_bottom), (R, z0)]),
        f"thickness {out.cone_thickness_mm:.0f} mm, height {out.cone_height_m:.2f} m")
    depth = out.ring_beam_depth_mm / 1000
    add("Ring beam", CONCRETE_DARK, 1.0, revolve([(R + 0.15, z0 - depth), (R + 0.15, z0)]),
        f"{out.ring_beam_width_mm:.0f} x {out.ring_beam_depth_mm:.0f} mm")
    if progress is None or all(float(v) >= 100 for v in progress.values()):     # water only in a finished tank
        raw_add("Water", WATER, 0.35, revolve([(r_b, z_cone_bottom), (R * 0.99, z0), (R * 0.99, z0 + water_h)])
                + revolve([(0, z0 + water_h), (R * 0.99, z0 + water_h)]), f"water depth in cylinder {water_h:.2f} m")
    wall_info = (f"thickness {out.cylindrical_wall_thickness_mm:.0f} mm, hoop steel "
                 f"{out.cylindrical_wall_hoop_steel_mm2_per_m:.0f} mm2/m")
    z_wall = z0 + wall_h * min(pct("wall"), 100) / 100
    if z_wall > z0:
        wall_done = z_wall >= z_top - 1e-9
        raw_add("Cylindrical wall", CONCRETE if wall_done else WORKING, 0.45 if wall_done else 0.85, revolve([(R, z0), (R, z_wall)]),
                wall_info + ("" if progress is None else f" · cast to {z_wall - z0:.1f} m of {wall_h:.1f} m"))
    if z_wall < z_top:
        raw_add("Cylindrical wall (not cast yet)", GHOST, 0.12, revolve([(R, z_wall), (R, z_top)]), wall_info + " · not cast yet")
    add("Top dome", CONCRETE, 1.0, revolve(dome_outline(R, out.top_dome_rise_m, z_top, upward=True)),
        f"thickness {out.top_dome_thickness_mm:.0f} mm")

    # Bracing rings: straight beams between neighbouring columns at each tier
    lines = []
    tiers = out.staging_num_bracing_tiers
    for t in range(1, tiers + 1):
        z = h_s * t / tiers
        pts = [(r_b * math.cos(2 * math.pi * k / n), r_b * math.sin(2 * math.pi * k / n), z) for k in range(n + 1)]
        lines.append({"name": f"Bracing tier {t}", "color": LINE if z <= h_built + 1e-9 else GHOST_LINE,
                      "pts": [[round(c, 3) for c in p] for p in pts]})

    # Measurements drawn on the 3D view. Vertical ones stand at a sideways offset r from the axis
    # (the viewer keeps them facing the screen); "dia" is a horizontal line across the tank.
    z_roof = z_top + out.top_dome_rise_m
    off = R + 0.9
    if out.foundation_type == "isolated_footings":
        found = f"{n} footings {out.foundation_size_m:.2f} m square, {out.foundation_depth_mm:.0f} mm deep"
    else:
        found = f"raft {out.foundation_size_m:.2f} m wide, {out.foundation_depth_mm:.0f} mm deep"
    dims = [
        {"dia": round(z_top, 2), "r": round(R, 2), "text": f"inside diameter {D:.2f} m"},
        {"z": [round(z0, 2), round(z_top, 2)], "r": round(off, 2), "text": f"wall {wall_h:.2f} m"},
        {"z": [round(z_cone_bottom, 2), round(z0, 2)], "r": round(off, 2), "text": f"cone {cone_height:.2f} m"},
        {"z": [0.0, round(h_s, 2)], "r": round(-off, 2), "text": f"staging {h_s:.1f} m"},
        {"z": [0.0, round(z_roof, 2)], "r": round(-(off + 2.2), 2), "text": f"total {z_roof:.1f} m"},
    ]
    labels = [
        {"r": round(r_b, 2), "z": round(h_s * 0.45, 2),
         "text": f"{n} columns Ø{out.staging_column_diameter_mm:.0f} mm on a {2 * r_b:.2f} m circle, {tiers} storeys"},
        {"r": round(r_b, 2), "z": -0.5, "text": found},
    ]
    return {"parts": parts, "lines": lines, "height": round(z_roof, 2),
            "radius": round(R + 3.2, 2), "dims": dims, "labels": labels}
