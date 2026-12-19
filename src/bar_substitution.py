"""
Steel bar substitution: the bar size on the drawing is not in stock -- which bars can replace it?

Rule 1 -- the steel AREA must not go down. A bar of diameter d has area pi d^2 / 4.
Rule 2 -- the bars must still fit the code's spacing and count limits (IS 456:2000, clause 26):
  * slab-like members (wall, dome, cone), per metre, split equally between two faces when 150 mm
    or thicker:  spacing <= 3 x thickness and <= 300 mm
    (main bars, clause 26.3.3); clear gap at least the bar size and about 25 mm more than the
    largest aggregate, taken here as spacing >= 75 mm so concrete can flow round the bars.
  * circular columns: at least 6 bars, at least 12 mm, bars not more than 300 mm apart round
    the circle (clause 26.5.3.1); total steel 0.8 % to 4 % of the column area in practice.
  * ring beams in tension: total area; bars of at least 12 mm.
Rule 3 -- grade (IS 1786 bars): changing Fe415 to Fe500 does NOT reduce the area for members that
  hold water (IS 3370 Part 2 limits the steel stress to 130 N/mm2 for both grades, to control
  cracking) or for column bars in compression (190 N/mm2 for both). It helps only bending
  tension away from water (bracing beams): 230 -> 0.55 x 500 = 275 N/mm2 (IS 456 Table 22),
  so the area can drop by 230/275. Going DOWN from Fe500 to Fe415 needs the area raised by 275/230
  for those members.

Every option is a suggestion for the site engineer; the designer signs off the change.
"""

import math

STANDARD_DIAMETERS_MM = [8, 10, 12, 16, 20, 25, 32]
MEMBER_KINDS = {
    "wall": "Cylindrical wall hoop bars (per metre height)",
    "cone": "Conical slab hoop bars (per metre)",
    "dome": "Dome bars (per metre)",
    "ring": "Ring beam (total area)",
    "column": "Staging column (total area)",
    "bracing": "Bracing beam bending bars (total area, away from water)",
}


def bar_area(d):
    return math.pi * d * d / 4


def grade_factor(kind, grade_from, grade_to):
    """Multiplier on the required area when the steel grade changes."""
    if kind != "bracing" or grade_from == grade_to:
        return 1.0
    s = {415: 230.0, 500: 275.0}
    return s[grade_from] / s[grade_to]


def options(kind, required_mm2, diameters, thickness_mm=None, column_dia_mm=None,
            grade_from=415, grade_to=415, cover_mm=40):
    """All ways to provide the steel with the bar sizes available. Returns (needed area, list)."""
    need = required_mm2 * grade_factor(kind, grade_from, grade_to)
    rows = []
    for d in sorted(diameters):
        a = bar_area(d)
        if kind in ("wall", "cone", "dome"):
            faces = 2 if (thickness_mm or 0) >= 150 else 1            # two layers in members 150 mm and thicker
            max_s = min(300, 3 * thickness_mm) if thickness_mm else 300
            s = math.floor(1000 * a / (need / faces) / 10) * 10      # largest spacing that gives the area
            s = min(s, max_s)
            ok = s >= 75
            provided = faces * 1000 * a / s if s > 0 else 0
            where = "each face" if faces == 2 else "one layer"
            text = f"{d} mm at {s} mm, {where}" if s > 0 else f"{d} mm bars: too small"
            why = "" if ok else "bars too close (spacing under 75 mm): use a bigger bar"
        else:
            n = math.ceil(need / a)
            why = ""
            if kind == "column":
                n_min = max(6, math.ceil(math.pi * (column_dia_mm - 2 * cover_mm) / 300))
                n = max(n, n_min)
                if d < 12:
                    why = "column bars must be at least 12 mm"
                pct = 100 * n * a / (math.pi * column_dia_mm ** 2 / 4)
                if pct > 4.0:
                    why = why or f"{pct:.1f} % steel is too congested (keep under 4 %)"
            elif d < 12:
                why = "main bars of beams should be at least 12 mm"
            provided = n * a
            ok = not why
            text = f"{n} bars of {d} mm"
        rows.append({"dia_mm": d, "text": text, "provided_mm2": round(provided), "ok": ok, "why": why,
                     "excess_pct": round(100 * (provided / need - 1), 1) if need else 0.0})
    good = sorted([r for r in rows if r["ok"]], key=lambda r: r["provided_mm2"])
    return round(need), good + [r for r in rows if not r["ok"]]


def from_design(out, kind):
    """Required steel and member size for a member of an engine design."""
    if kind == "wall":
        return out.cylindrical_wall_hoop_steel_mm2_per_m, {"thickness_mm": out.cylindrical_wall_thickness_mm}
    if kind == "ring":
        return out.ring_beam_steel_mm2, {}
    if kind == "column":
        d = out.staging_column_diameter_mm
        return 0.01 * math.pi * d * d / 4, {"column_dia_mm": d}
    if kind == "cone":
        return out.cone_hoop_steel_mm2_per_m, {"thickness_mm": out.cone_thickness_mm}
    raise ValueError(f"Member '{kind}' is not available from the design; give the area by hand.")


if __name__ == "__main__":
    # Wall needs 1955 mm2/m, 180 mm thick; the store has only 10, 12 and 16 mm bars
    need, rows = options("wall", 1955, [10, 12, 16], thickness_mm=180)
    print(f"Wall hoop steel {need} mm2 per m, bars available 10/12/16 mm:")
    for r in rows:
        print(f"  {'OK ' if r['ok'] else 'NO '} {r['text']:<28} gives {r['provided_mm2']} mm2 "
              f"({r['excess_pct']:+.0f} %) {r['why']}")
    need, rows = options("column", 0.01 * math.pi * 690 ** 2 / 4, [12, 16, 20, 25], column_dia_mm=690)
    print(f"\nColumn 690 mm, 1 % steel = {need} mm2:")
    for r in rows:
        print(f"  {'OK ' if r['ok'] else 'NO '} {r['text']:<28} gives {r['provided_mm2']} mm2 "
              f"({r['excess_pct']:+.0f} %) {r['why']}")
