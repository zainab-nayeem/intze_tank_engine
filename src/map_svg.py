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


def regional_svg(zones, best, width=640, height=480, pad=60):
    lats = [z["lat"] for z in zones] + [g["lat"] for g in best["groups"]]
    lons = [z["lon"] for z in zones] + [g["lon"] for g in best["groups"]]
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

    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="100%" '
           f'role="img" aria-label="Map of zones and proposed tanks" style="max-width:{width}px;background:#fff">']
    for g in best["groups"]:
        gx, gy = xy(g["lat"], g["lon"])
        for j in g["zones"]:
            zx, zy = xy(zones[j]["lat"], zones[j]["lon"])
            out.append(f'<line x1="{zx:.1f}" y1="{zy:.1f}" x2="{gx:.1f}" y2="{gy:.1f}" stroke="#9aa0a6" stroke-width="2"/>')
    def zone_r(z):
        return max(8.0, min(30.0, math.sqrt(z["demand_kl_day"]) / 2.2))

    for z in zones:
        zx, zy = xy(z["lat"], z["lon"])
        r = zone_r(z)
        out.append(f'<circle cx="{zx:.1f}" cy="{zy:.1f}" r="{r:.1f}" fill="#2b7de9" fill-opacity="0.25" stroke="#2b7de9"/>')
        out.append(f'<text x="{zx:.1f}" y="{zy + r + 14:.1f}" text-anchor="middle" font-size="12" fill="#333">'
                   f'{escape(z["name"].replace("DEMO ", ""))}</text>')
    for g in best["groups"]:
        gx, gy = xy(g["lat"], g["lon"])
        lift = max(zone_r(zones[j]) for j in g["zones"]) + 6
        out.append(f'<path d="M{gx:.1f},{gy - 9:.1f} L{gx + 9:.1f},{gy:.1f} L{gx:.1f},{gy + 9:.1f} '
                   f'L{gx - 9:.1f},{gy:.1f} Z" fill="#d93b3b" stroke="#fff" stroke-width="1.5"/>')
        out.append(f'<text x="{gx:.1f}" y="{gy - lift:.1f}" text-anchor="middle" font-size="12" font-weight="bold" '
                   f'fill="#222">{g["capacity_kl"]} kL</text>')
    out.append(f'<line x1="{pad}" y1="{height - 20}" x2="{pad + km:.1f}" y2="{height - 20}" stroke="#333" stroke-width="2"/>')
    out.append(f'<text x="{pad + km / 2:.1f}" y="{height - 26}" text-anchor="middle" font-size="11" fill="#333">1 km</text>')
    out.append(f'<text x="{width - pad}" y="{height - 16}" text-anchor="end" font-size="11" fill="#666">'
               f'blue = zones (size = demand), red = tanks</text>')
    out.append('</svg>')
    return "".join(out)
