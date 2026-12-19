"""
3D view of the Pareto-optimal Intze tank designs, as one HTML file.

Run:   python visualize_tank.py        (opens tank_3d.html in the browser)

Steps:
  1. Run the optimiser for a demo site to get the best designs.
  2. Re-compute each design with the real engine.
  3. Turn each design into a 3D scene (tank_geometry.py).
  4. Write one HTML page with our own viewer (static/tank3d.js) and a
     drop-down to switch between designs.

Everything drawn comes from the engine's numbers: the columns stand on the
bottom ring circle (D0) and the raft is drawn at its designed size.
"""

import json
import os

from models import DesignInputs
from intze_design_engine import design_intze_tank
from cost_model import total_relative_cost
from tank_geometry import build_scene

HERE = os.path.dirname(os.path.abspath(__file__))


def design_scene(site, n, grade, hd=0.6):
    inputs = DesignInputs(
        capacity_liters=site["capacity_liters"], staging_height_m=site["staging_height_m"],
        num_columns=n, soil_bearing_capacity_kpa=site["soil_bearing_kpa"], concrete_grade_mpa=float(grade),
        basic_wind_speed_m_s=site["wind_speed_m_s"], seismic_zone_factor=site["seismic_zone_factor"],
        hd_ratio=hd)
    out = design_intze_tank(inputs)
    cost = total_relative_cost(out.concrete_volume_m3, grade, n, out.estimated_steel_kg)
    note = (f"{n} columns, M{grade}, H/D {hd} | tank {out.internal_diameter_m:.2f} m wide x "
            f"{out.cylindrical_wall_height_m:.2f} m tall | column dia "
            f"{out.staging_column_diameter_mm:.0f} mm | concrete {out.concrete_volume_m3:.0f} m3 | "
            f"relative cost {cost:.0f} | extra load per column {out.staging_extra_axial_per_column_kn:.0f} kN "
            f"({out.governing_lateral_case} governs) | foundation: {out.foundation_type.replace('_', ' ')}")
    return {"label": f"{n} columns, M{grade}, H/D {hd}", "note": note, "scene": build_scene(inputs, out)}


def write_page(designs, path="tank_3d.html"):
    with open(os.path.join(HERE, "static", "tank3d.js"), encoding="utf-8") as f:
        viewer = f.read()
    options = "".join(f'<option value="{i}">{d["label"]}</option>' for i, d in enumerate(designs))
    html = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>Intze tank 3D</title>
<style>
 body {{ font-family: Arial, sans-serif; margin: 16px; color: #222; background: #fff; }}
 canvas {{ width: 100%; height: 72vh; border: 1px solid #ccc; cursor: grab; display: block; }}
 #note {{ margin: 8px 0; font-size: 14px; }}
</style></head><body>
<h2>Intze tank: Pareto-optimal designs</h2>
<label>Design: <select id="pick">{options}</select></label>
<p id="note"></p>
<canvas id="c"></canvas>
<p style="font-size:12px;color:#666">Drag to rotate, scroll to zoom. Drawn to scale from the engine's dimensions (bracing beams shown as lines).</p>
<script>{viewer}</script>
<script>
 var designs = {json.dumps(designs)};
 var v = TankViewer(document.getElementById('c'), designs[0].scene);
 function pick(i) {{ document.getElementById('note').textContent = designs[i].note; v.setScene(designs[i].scene); }}
 document.getElementById('pick').addEventListener('change', function (e) {{ pick(+e.target.value); }});
 pick(0);
</script></body></html>"""
    with open(path, "w", encoding="utf-8") as f:
        f.write(html)
    return os.path.abspath(path)


if __name__ == "__main__":
    import webbrowser
    from optimizer import run_optimization, refine_with_real_engine

    SITE = {"capacity_liters": 500_000, "staging_height_m": 16.0, "soil_bearing_kpa": 150.0,
            "wind_speed_m_s": 44.0, "seismic_zone_factor": 0.16}
    candidates, _ = refine_with_real_engine(run_optimization(SITE), SITE)
    print(f"Drawing {len(candidates)} Pareto-optimal designs...")
    designs = [design_scene(SITE, c["num_columns"], c["concrete_grade_mpa"], c["hd_ratio"]) for c in candidates]
    path = write_page(designs)
    print(f"Saved: {path}")
    webbrowser.open("file:///" + path.replace("\\", "/"))
