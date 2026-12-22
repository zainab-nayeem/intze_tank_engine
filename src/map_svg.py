"""
Regional plan map, drawn as a plain SVG picture by our own code (no map
library, no internet map tiles).

Longitude goes left-right and latitude goes up-down. Because a degree of
longitude is shorter than a degree of latitude away from the equator, the
east-west distances are multiplied by cos(latitude) so the map is not stretched.

    blue circles : zones (circle area grows with the zone's daily demand)
    red diamonds : proposed tanks, labelled with their capacity
    grey lines   : which tank serves which zone
"""

import math
from html import escape


def regional_svg(zones, best, width=640, height=480, pad=60, network=None):
    src = network["source"] if network else None
    lats = [z["lat"] for z in zones] + [g["lat"] for g in best["groups"]] + ([src["lat"]] if src else [])
    lons = [z["lon"] for z in zones] + [g["lon"] for g in best["groups"]] + ([src["lon"]] if src else [])
    for z in zones:
        for la, lo in z.get("polygon") or []:
            lats.append(la)
            lons.append(lo)
    lat0 = sum(lats) / len(lats)
    k = math.cos(math.radians(lat0))                     # shrink longitude to true ground distance

    xs = [lo * k for lo in lons]
    x_min, x_max = min(xs), max(xs)
    y_min, y_max = min(lats), max(lats)
    span = max(x_max - x_min, y_max - y_min, 1e-6)
    s = min((width - 2 * pad), (height - 2 * pad)) / span

    def xy(lat, lon):
        x = pad + (lon * k - x_min) * s + ((width - 2 * pad) - (x_max - x_min) * s) / 2
        y = height - pad - (lat - y_min) * s - ((height - 2 * pad) - (y_max - y_min) * s) / 2
        return x, y

    # 1 km scale bar (1 degree of latitude is about 111 km)
    km = s / 111.0

    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height + 34}" width="100%" '
           f'role="img" aria-label="Map of zones and proposed tanks" style="max-width:{width}px;background:#fff">']
    for g in best["groups"]:
        gx, gy = xy(g["lat"], g["lon"])
        for j in g["zones"]:
            zx, zy = xy(zones[j]["lat"], zones[j]["lon"])
            out.append(f'<line x1="{zx:.1f}" y1="{zy:.1f}" x2="{gx:.1f}" y2="{gy:.1f}" stroke="#9aa0a6" stroke-width="2"/>')
    if network:                                          # pumping mains: dashed dark lines
        for p in network["pipes"]:
            x1, y1 = xy(*p["from_xy"])
            x2, y2 = xy(*p["to_xy"])
            if p.get("kind") == "gravity":              # gravity main from a feeder tank: solid blue
                out.append(f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" stroke="#2b6cb0" '
                           f'stroke-width="3"/>')
            else:
                out.append(f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" stroke="#2f3d4a" '
                           f'stroke-width="3" stroke-dasharray="8 5"/>')
            lx, ly = x1 + 0.4 * (x2 - x1), y1 + 0.4 * (y2 - y1)        # label 40 % along, beside the line
            nx, ny = -(y2 - y1), (x2 - x1)
            nl = math.hypot(nx, ny) or 1
            lx, ly = lx + 12 * nx / nl, ly + 12 * ny / nl
            out.append(f'<text x="{lx:.1f}" y="{ly:.1f}" text-anchor="middle" font-size="11" fill="#2f3d4a" '
                       f'stroke="#fff" stroke-width="3" paint-order="stroke">{p["dia_mm"]} mm</text>')
        sx, sy = xy(src["lat"], src["lon"])
        out.append(f'<rect x="{sx - 8:.1f}" y="{sy - 8:.1f}" width="16" height="16" fill="#1f8a4c" stroke="#fff"/>')
        out.append(f'<text x="{sx:.1f}" y="{sy - 14:.1f}" text-anchor="middle" font-size="12" font-weight="bold" '
                   f'fill="#1f8a4c">{escape(src["name"])}</text>')

    def zone_r(z):
        return max(8.0, min(30.0, math.sqrt(z["demand_kl_day"]) / 2.2))

    for z in zones:
        zx, zy = xy(z["lat"], z["lon"])
        r = zone_r(z)
        if z.get("polygon"):                                 # drawn zone: show its outline
            pts = " ".join(f"{px:.1f},{py:.1f}" for px, py in (xy(a, b) for a, b in z["polygon"]))
            out.append(f'<polygon points="{pts}" fill="#2b7de9" fill-opacity="0.15" stroke="#2b7de9" stroke-width="1.5"/>')
        out.append(f'<circle cx="{zx:.1f}" cy="{zy:.1f}" r="{r:.1f}" fill="#2b7de9" fill-opacity="0.25" stroke="#2b7de9"/>')
        out.append(f'<text x="{zx:.1f}" y="{zy + r + 14:.1f}" text-anchor="middle" font-size="12" fill="#333" stroke="#fff" stroke-width="3" paint-order="stroke">'
                   f'{escape(z["name"].replace("DEMO ", ""))}</text>')
    for g in best["groups"]:
        gx, gy = xy(g["lat"], g["lon"])
        lift = max(zone_r(zones[j]) for j in g["zones"]) + 6
        out.append(f'<path d="M{gx:.1f},{gy - 9:.1f} L{gx + 9:.1f},{gy:.1f} L{gx:.1f},{gy + 9:.1f} '
                   f'L{gx - 9:.1f},{gy:.1f} Z" fill="#d93b3b" stroke="#fff" stroke-width="1.5"/>')
        out.append(f'<text x="{gx:.1f}" y="{gy - lift:.1f}" text-anchor="middle" font-size="12" font-weight="bold" '
                   f'fill="#222" stroke="#fff" stroke-width="3" paint-order="stroke">{g["capacity_kl"]} kL</text>')
    out.append(f'<line x1="{pad}" y1="{height + 14}" x2="{pad + km:.1f}" y2="{height + 14}" stroke="#333" stroke-width="2"/>')
    out.append(f'<text x="{pad + km / 2:.1f}" y="{height + 8}" text-anchor="middle" font-size="11" fill="#333">1 km</text>')
    out.append(f'<text x="{width - pad}" y="{height + 10}" text-anchor="end" font-size="11" fill="#666">'
               f'blue = zones (size = demand), red = tanks{", green = source" if network else ""}</text>')
    if network:
        out.append(f'<text x="{width - pad}" y="{height + 24}" text-anchor="end" font-size="11" fill="#666">'
                   f'dashed = pumping main, solid blue = gravity main</text>')
    out.append('</svg>')
    return "".join(out)
