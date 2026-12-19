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


def build_scene(inputs, out):
    """Everything needed to draw one design. Returns a plain dict that can be
    turned into JSON for the browser."""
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

    def add(name, color, alpha, polys, info):
        parts.append({"name": name, "color": color, "alpha": alpha, "info": info,
                      "polys": [[[round(c, 3) for c in p] for p in poly] for poly in polys]})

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

    # Staging columns, on the bottom ring circle
    polys = []
    for k in range(n):
        a = 2 * math.pi * k / n
        polys += column(r_b * math.cos(a), r_b * math.sin(a), col_r, 0.0, h_s)
    add("Staging columns", CONCRETE_DARK, 1.0, polys, f"{n} columns, diameter {out.staging_column_diameter_mm:.0f} mm")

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
    add("Water", WATER, 0.35, revolve([(r_b, z_cone_bottom), (R * 0.99, z0), (R * 0.99, z0 + water_h)])
        + revolve([(0, z0 + water_h), (R * 0.99, z0 + water_h)]), f"water depth in cylinder {water_h:.2f} m")
    add("Cylindrical wall", CONCRETE, 0.45, revolve([(R, z0), (R, z_top)]),
        f"thickness {out.cylindrical_wall_thickness_mm:.0f} mm, hoop steel {out.cylindrical_wall_hoop_steel_mm2_per_m:.0f} mm2/m")
    add("Top dome", CONCRETE, 1.0, revolve(dome_outline(R, out.top_dome_rise_m, z_top, upward=True)),
        f"thickness {out.top_dome_thickness_mm:.0f} mm")

    # Bracing rings: straight beams between neighbouring columns at each tier
    lines = []
    tiers = out.staging_num_bracing_tiers
    for t in range(1, tiers + 1):
        z = h_s * t / tiers
        pts = [(r_b * math.cos(2 * math.pi * k / n), r_b * math.sin(2 * math.pi * k / n), z) for k in range(n + 1)]
        lines.append({"name": f"Bracing tier {t}", "color": LINE, "pts": [[round(c, 3) for c in p] for p in pts]})

    return {"parts": parts, "lines": lines, "height": round(z_top + out.top_dome_rise_m, 2),
            "radius": round(R + 1.0, 2)}
