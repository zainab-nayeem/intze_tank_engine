"""
Intze Tank Platform -- web app (stage 1: login, roles, project overview,
site desk, advice).

Run from the src folder:   python app.py      then open http://127.0.0.1:5000

ROLES (checked on the SERVER for every action, not just hidden in menus):
  manager  Project Manager / Design Engineer -- everything, including site
           data, cost cap and approving a changed plan.
  site     Site Engineer -- logs progress and concrete stock, sees advice,
           CANNOT change site data / cost cap or approve a changed plan.
  client   Client / Viewer -- read-only.

DEMO ACCOUNTS ONLY: the three passwords below are for demonstration and
are replaced by environment variables on a server (see DEPLOY.md).
The project data is the same project_state.json the command-line tracker uses.
"""

import os
# One request at a time on one CPU core (as on a free hosting plan): letting NumPy and
# scikit-learn start a thread for every core of the shared machine only slows them down.
for _var in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "LOKY_MAX_CPU_COUNT"):
    os.environ.setdefault(_var, "1")


import io
import json
import math
import os
import secrets
from contextlib import redirect_stdout
from functools import wraps

from flask import (Flask, abort, jsonify, flash, g, redirect, render_template, request,
                   send_file, session, url_for)
from werkzeug.security import check_password_hash, generate_password_hash

import construction_tracker as ct
import optimizer as opt
import regional_planner as rp
import codes
import india_locations as loc
import hydraulics
import bar_substitution as bs
import census_lookup
from location_input import polygon_area_km2
from map_svg import regional_svg
from tank_geometry import build_scene
from cost_model import total_relative_cost
from intze_design_engine import design_intze_tank
from models import DesignInputs

app = Flask(__name__)
app.secret_key = os.environ.get("INTZE_SECRET_KEY", "demo-only-change-me")

ROLE_LABEL = {"manager": "Project Manager", "site": "Site Engineer", "client": "Client"}
ROLE_CAN = {
    "manager": {"view", "log", "site_data", "approve", "start"},
    "site": {"view", "log"},
    "client": {"view"},
}

# Passwords: the demo ones below, unless set on the server as environment variables
# INTZE_PASSWORD_MANAGER, INTZE_PASSWORD_SITE, INTZE_PASSWORD_CLIENT (see DEPLOY.md).
# The login page lists only the accounts that still use their demo password.
DEMO_PASSWORDS = {"manager": "Manager@123", "site": "Site@123", "client": "Client@123"}
_NAMES = {"manager": ("Project Manager", "manager"), "site": ("Site Engineer", "site"), "client": ("Client", "client")}
USERS, DEMO_SHOWN = {}, []
for _u, (_name, _role) in _NAMES.items():
    _pw = os.environ.get(f"INTZE_PASSWORD_{_u.upper()}") or DEMO_PASSWORDS[_u]
    USERS[_u] = {"name": _name, "role": _role, "hash": generate_password_hash(_pw)}
    if _pw == DEMO_PASSWORDS[_u]:
        DEMO_SHOWN.append((_name, _u, _pw))

STAGE_LABEL = {
    "foundation": "Foundation", "staging": "Staging columns",
    "container_bottom": "Container bottom", "wall": "Cylindrical wall",
    "top_dome": "Top dome", "finishing": "Finishing",
}


# ------------------------------------------------------------ helpers
def project_exists():
    return os.path.exists(ct.STATE_FILE)


def get_state():
    with open(ct.STATE_FILE) as f:
        return json.load(f)


def csrf_token():
    if "csrf" not in session:
        session["csrf"] = secrets.token_hex(16)
    return session["csrf"]


app.jinja_env.globals["csrf_token"] = csrf_token
app.jinja_env.globals["STAGE_LABEL"] = STAGE_LABEL


@app.before_request
def load_user():
    g.user = None
    uname = session.get("user")
    if uname in USERS:
        g.user = {"username": uname, **USERS[uname]}
    if request.method == "POST":
        if request.form.get("csrf") != session.get("csrf"):
            abort(400)


@app.context_processor
def inject():
    can = ROLE_CAN.get(g.user["role"], set()) if g.user else set()
    return {"user": g.user, "can": can, "role_label": ROLE_LABEL}


def need(permission):
    def deco(fn):
        @wraps(fn)
        def wrapper(*a, **kw):
            if not g.user:
                return redirect(url_for("login"))
            if permission not in ROLE_CAN[g.user["role"]]:
                abort(403)
            return fn(*a, **kw)
        return wrapper
    return deco


def quiet(fn, *a, **kw):
    """Run a tracker function that prints; keep its output out of the server console."""
    with redirect_stdout(io.StringIO()):
        return fn(*a, **kw)


def by(text):
    return f"{text} (by {ROLE_LABEL[g.user['role']]})"


# ------------------------------------------------------------ auth
@app.route("/login", methods=["GET", "POST"])
def login():
    if g.user:
        return redirect(url_for("overview"))
    if request.method == "POST":
        u = USERS.get(request.form.get("username", "").strip().lower())
        if u and check_password_hash(u["hash"], request.form.get("password", "")):
            session.clear()
            session["user"] = request.form["username"].strip().lower()
            return redirect(url_for("overview"))
        flash("That username and password do not match. Check both and try again.", "error")
    return render_template("login.html", demo=DEMO_SHOWN)


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return redirect(url_for("login"))


@app.route("/")
def home():
    return redirect(url_for("overview"))


# ------------------------------------------------------------ pages
@app.route("/overview")
@need("view")
def overview():
    if not project_exists():
        return render_template("empty.html", page="overview")
    st = get_state()
    return render_template(
        "overview.html", page="overview", st=st,
        pct=ct.overall_progress(st), weights=ct.STAGE_WEIGHTS,
        locked=ct.locked_columns(st), recent=list(reversed(st["log"]))[:8])


@app.route("/site-desk")
@need("log")
def site_desk():
    if not project_exists():
        return render_template("empty.html", page="site")
    st = get_state()
    bars = None
    member = request.args.get("member", "")
    dias = [int(d) for d in request.args.getlist("dia") if d.isdigit() and int(d) in bs.STANDARD_DIAMETERS_MM]
    if member:
        if member not in ("wall", "cone", "ring", "column"):
            flash("Choose a member from the list.", "error")
        elif not dias:
            flash("Tick at least one bar size that is in store.", "error")
        else:
            _, out = quiet(ct.plan_design, st)
            area, extra = bs.from_design(out, member)
            need, rows = bs.options(member, area, dias, **extra)
            bars = {"member": member, "label": bs.MEMBER_KINDS[member], "need": need, "rows": rows, "dias": dias}
    return render_template("site_desk.html", page="site", st=st, grades=ct.GRADES, weights=ct.STAGE_WEIGHTS,
                           bars=bars, bar_sizes=bs.STANDARD_DIAMETERS_MM, member=member, dias=dias)


DESIGN_LIMITS = {
    "capacity_kl": (50, 2000, "Capacity (kL)"),
    "staging_height_m": (6, 30, "Staging height (m)"),
    "soil_bearing_kpa": (50, 500, "Soil bearing (kPa)"),
    "wind_speed_m_s": (30, 60, "Basic wind speed (m/s)"),
    "seismic_zone_factor": (0.05, 0.40, "Seismic zone factor"),
}


def _fill_from_place(args, form):
    """Site values from a town or lat/lon, a soil type and ground levels (GET form on the design page)."""
    place = {"town": args.get("town", ""), "lat": args.get("lat", ""), "lon": args.get("lon", ""),
             "soil_type": args.get("soil_type", ""), "storeys": int(args.get("storeys") or 2),
             "ground_tank": args.get("ground_tank", ""), "ground_zone": args.get("ground_zone", ""),
             "dist_km": args.get("dist_km", "")}
    notes = []
    if args.get("capacity_kl"):
        form["capacity_kl"] = args.get("capacity_kl")
    try:
        site = None
        if place["town"]:
            site = loc.site_from_town(place["town"])
        elif place["lat"] and place["lon"]:
            lat, lon = float(place["lat"]), float(place["lon"])
            if not (6 <= lat <= 38 and 68 <= lon <= 98):
                raise ValueError("That point is outside India.")
            site = loc.site_from_point(lat, lon)
        if site:
            form["wind_speed_m_s"], form["seismic_zone_factor"] = site["wind_speed_m_s"], site["seismic_zone_factor"]
            notes.append(f"Seismic zone {site['seismic_zone']} (Z = {site['seismic_zone_factor']}), basic wind speed "
                         f"{site['wind_speed_m_s']:.0f} m/s. {site['note']}")
            if site["warning"]:
                notes.append(site["warning"])
        if place["soil_type"]:
            if place["soil_type"] not in codes.TYPICAL_SBC_KPA:
                raise ValueError("Unknown soil type.")
            form["soil_bearing_kpa"] = codes.TYPICAL_SBC_KPA[place["soil_type"]]
            form["seismic_soil_type"] = codes.SEISMIC_SOIL_TYPE[place["soil_type"]]
            notes.append(f"Soil '{place['soil_type']}': typical bearing {form['soil_bearing_kpa']} kPa and "
                         f"'{form['seismic_soil_type']}' soil for the earthquake spectrum. Typical values only: "
                         "confirm with a soil investigation.")
        if place["ground_tank"] and place["ground_zone"] and place["dist_km"]:
            cap = float(form["capacity_kl"])
            demand = cap * 3                                    # storage is 1/3 of the daily demand
            pop = demand * 1000 / 135
            zone = {"name": "the farthest area", "lat": 0.0, "lon": float(place["dist_km"]) / 111.32,
                    "ground_m": float(place["ground_zone"]), "design_pop": pop, "demand_kl_day": demand,
                    "storeys": place["storeys"]}
            need, _, rows = hydraulics.staging_needed({"lat": 0.0, "lon": 0.0, "ground_m": float(place["ground_tank"])},
                                                      [zone])
            h = rows[0]
            form["staging_height_m"] = max(10, math.ceil(need))
            notes.append(f"Staging height {form['staging_height_m']} m: rise {h['rise_m']} m + residual head "
                         f"{h['residual_m']:.0f} m ({place['storeys']}-storey houses, CPHEEO) + friction {h['friction_m']} m "
                         f"in {h['length_m']} m of {h['dia_mm']} mm pipe at the peak flow {h['peak_lps']} L/s "
                         f"(Hazen-Williams, C = 130); at least 10 m.")
    except ValueError as e:
        flash(str(e), "error")
    return place, notes


@app.route("/design", methods=["GET", "POST"])
@need("view")
def design():
    form = {"capacity_kl": 500, "staging_height_m": 16, "soil_bearing_kpa": 150,
            "wind_speed_m_s": 44, "seismic_zone_factor": 0.16, "seismic_soil_type": "medium"}
    place, place_notes = _fill_from_place(request.args, form) if request.method == "GET" and request.args else (
        {"storeys": 2}, [])
    results = None
    ideas = None
    dropped = 0
    if request.method == "POST":
        soil_kind = request.form.get("seismic_soil_type", "medium")
        form["seismic_soil_type"] = soil_kind if soil_kind in ("rock", "medium", "soft") else "medium"
        vals = {}
        for key, (lo, hi, label) in DESIGN_LIMITS.items():
            raw = request.form.get(key, "").strip()
            form[key] = raw
            try:
                v = float(raw)
            except ValueError:
                flash(f"{label}: enter a number.", "error")
                return render_template("design.html", page="design", form=form, results=None, dropped=0,
                                       limits=DESIGN_LIMITS, **_design_page_extras(place, place_notes))
            if not lo <= v <= hi:
                flash(f"{label} must be between {lo} and {hi}.", "error")
                return render_template("design.html", page="design", form=form, results=None, dropped=0,
                                       limits=DESIGN_LIMITS, **_design_page_extras(place, place_notes))
            vals[key] = v
        site = {"capacity_liters": vals["capacity_kl"] * 1000,
                "staging_height_m": vals["staging_height_m"],
                "soil_bearing_kpa": vals["soil_bearing_kpa"],
                "wind_speed_m_s": vals["wind_speed_m_s"],
                "seismic_zone_factor": vals["seismic_zone_factor"],
                "seismic_soil_type": form["seismic_soil_type"]}
        try:
            cands = quiet(opt.run_optimization, site)
            results, dropped = quiet(opt.refine_with_real_engine, cands, site)
            ideas = quiet(opt.design_options, site)
        except Exception:
            flash("The design could not be computed for these inputs. Check them and try again.", "error")
    return render_template("design.html", page="design", form=form, results=results, ideas=ideas,
                           dropped=dropped, limits=DESIGN_LIMITS, **_design_page_extras(place, place_notes))


def _design_page_extras(place, notes):
    return {"place": place, "place_notes": notes, "towns": loc.town_names(), "soil_types": list(codes.TYPICAL_SBC_KPA)}


# ------------------------------------------------------------ design detail (3D + printable summary)
OUTPUT_ROWS = [
    ("Geometry", [
        ("Internal diameter", "internal_diameter_m", "m"), ("Cylinder height (with free board)", "cylindrical_wall_height_m", "m"),
        ("Water held (cylinder + cone + bottom dome)", "actual_water_volume_m3", "m³"),
        ("Free board (at least the sloshing wave)", "free_board_m", "m"),
        ("Bottom ring diameter D0 (columns stand on it)", "cone_bottom_diameter_m", "m"), ("Cone height", "cone_height_m", "m"),
        ("Top dome rise", "top_dome_rise_m", "m"), ("Bottom dome rise (rises into the tank)", "bottom_dome_rise_m", "m")]),
    ("Intze balance at the bottom ring", [
        ("Inward push of the cone", "intze_cone_push_kn_per_m", "kN/m"), ("Outward push of the bottom dome", "intze_dome_push_kn_per_m", "kN/m"),
        ("Net (left for the ring girder)", "intze_net_push_kn_per_m", "kN/m")]),
    ("Shell members", [
        ("Wall thickness", "cylindrical_wall_thickness_mm", "mm"), ("Hoop steel in wall", "cylindrical_wall_hoop_steel_mm2_per_m", "mm² per m"),
        ("Top dome thickness", "top_dome_thickness_mm", "mm"), ("Cone thickness", "cone_thickness_mm", "mm"),
        ("Bottom dome thickness", "bottom_dome_thickness_mm", "mm"),
        ("Middle ring beam hoop tension", "ring_beam_hoop_tension_kn", "kN"), ("Middle ring beam size", None, "mm")]),
    ("Earthquake (IS 1893 Part 2)", [
        ("Impulsive period Ti", "impulsive_period_s", "s"), ("Convective (sloshing) period Tc", "convective_period_s", "s"),
        ("Sloshing wave height", "sloshing_height_m", "m"), ("Base shear (governing case)", "base_shear_kn", "kN"),
        ("Base moment (governing case)", "base_moment_knm", "kN m")]),
    ("Staging and foundation", [
        ("Column diameter (at base)", "staging_column_diameter_mm", "mm"), ("Bracing tiers", "staging_num_bracing_tiers", ""),
        ("Governing lateral case", "governing_lateral_detail", ""), ("Extra axial load per column", "staging_extra_axial_per_column_kn", "kN"),
        ("Column end moment", "staging_column_moment_knm", "kN m"), ("Combined stress ratio (must be ≤ 1)", "column_interaction_ratio", ""),
        ("Tank + water at column tops", "total_dead_load_kn", "kN"), ("Staging self weight", "staging_self_weight_kn", "kN"),
        ("Load on foundation", "foundation_load_kn", "kN"), ("Foundation type", "foundation_type", ""), ("Foundation size (footing side / raft ring width)", "foundation_size_m", "m"),
        ("Foundation depth", "foundation_depth_mm", "mm"), ("Foundation area", "foundation_area_m2", "m²")]),
    ("Quantities", [
        ("Concrete in total", "concrete_volume_m3", "m³"), ("of which cone", "cone_volume_m3", "m³"),
        ("of which columns", "columns_volume_m3", "m³"), ("of which bracing beams", "bracing_volume_m3", "m³"), ("of which foundation", "foundation_volume_m3", "m³"),
        ("Steel (designed areas + minimum steel)", "estimated_steel_kg", "kg")]),
]


def _num(name, lo, hi, label, source):
    raw = (source.get(name) or "").strip()
    try:
        v = float(raw)
    except ValueError:
        raise ValueError(f"{label}: enter a number.")
    if not lo <= v <= hi:
        raise ValueError(f"{label} must be between {lo} and {hi}.")
    return v


@app.route("/design/detail")
@need("view")
def design_detail():
    src = request.args
    try:
        vals = {k: _num(k, lo, hi, label, src) for k, (lo, hi, label) in DESIGN_LIMITS.items()}
        n = int(_num("num_columns", 6, 16, "Columns", src))
        grade = int(_num("grade", 20, 40, "Concrete grade", src))
        if grade not in (20, 25, 30, 35, 40):
            raise ValueError("Concrete grade must be 20, 25, 30, 35 or 40.")
        hd = round(_num("hd_ratio", 0.3, 1.0, "Tank shape H/D", src), 2) if src.get("hd_ratio") else 0.6
        soil_kind = src.get("seismic_soil_type") or "medium"
        if soil_kind not in ("rock", "medium", "soft"):
            raise ValueError("Soil type for the earthquake spectrum must be rock, medium or soft.")
    except ValueError as e:
        flash(str(e), "error")
        return redirect(url_for("design"))
    inputs = DesignInputs(
        capacity_liters=vals["capacity_kl"] * 1000, staging_height_m=vals["staging_height_m"], num_columns=n,
        soil_bearing_capacity_kpa=vals["soil_bearing_kpa"], concrete_grade_mpa=float(grade),
        basic_wind_speed_m_s=vals["wind_speed_m_s"], seismic_zone_factor=vals["seismic_zone_factor"], hd_ratio=hd,
        seismic_soil_type=soil_kind)
    out = design_intze_tank(inputs)
    cost = total_relative_cost(out.concrete_volume_m3, grade, n, out.estimated_steel_kg)
    scene = build_scene(inputs, out)
    sections = []
    for title, rows in OUTPUT_ROWS:
        items = []
        for label, field, unit in rows:
            if field is None:
                val = f"{out.ring_beam_width_mm:.0f} × {out.ring_beam_depth_mm:.0f}"
            else:
                v = getattr(out, field)
                val = f"{v:,.2f}".rstrip("0").rstrip(".") if isinstance(v, float) else str(v)
            items.append((label, val, unit))
        sections.append((title, items))
    slender = [w for w in out.warnings if "NOT valid" in w]
    return render_template("detail.html", page="design", inputs=inputs, out=out, cost=cost,
                           sections=sections, scene_json=json.dumps(scene), vals=vals, n=n, grade=grade,
                           slender=slender)


# ------------------------------------------------------------ map: draw zones, auto population and ground level
@app.route("/map")
@need("view")
def map_page():
    return render_template("map.html", page="map", towns=[(t[0], t[2], t[3]) for t in loc.TOWNS],
                           soil_types=list(codes.TYPICAL_SBC_KPA))


@app.route("/api/zone")
@need("view")
def api_zone():
    """Area, centre, Census population estimate and code site values for a drawn zone.
    polygon = 'lat lon;lat lon;...' (the same format as the zone CSV)."""
    try:
        pts = [tuple(float(v) for v in p.split()) for p in request.args.get("polygon", "").split(";") if p.strip()]
        if len(pts) < 3 or len(pts) > 200 or any(len(p) != 2 for p in pts):
            raise ValueError
        area = polygon_area_km2(pts)
        lat = sum(p[0] for p in pts) / len(pts)
        lon = sum(p[1] for p in pts) / len(pts)
    except ValueError:
        return jsonify({"error": "Give at least 3 corners as 'lat lon;lat lon;...'."}), 400
    est = census_lookup.estimate(lat, lon, area)
    site = loc.site_from_point(lat, lon)
    return jsonify({"area_km2": round(area, 4), "lat": round(lat, 5), "lon": round(lon, 5), "census": est,
                    "site": {"zone": site["seismic_zone"], "Z": site["seismic_zone_factor"],
                             "wind": site["wind_speed_m_s"], "note": site["note"], "warning": site["warning"]}})


# ------------------------------------------------------------ regional planner
DEMO_ZONES_CSV = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "zones_demo.csv"), encoding="utf-8").read()


@app.route("/regional", methods=["GET", "POST"])
@need("view")
def regional():
    text = DEMO_ZONES_CSV
    result = None
    if request.method == "POST":
        text = (request.form.get("zones") or "").strip() + "\n"
        if len(text) > 20000:
            flash("That is too much text for a zone list (limit 20,000 characters).", "error")
            return render_template("regional.html", page="regional", text=text, result=None,
                                   soil_types=list(codes.TYPICAL_SBC_KPA))
        try:
            zones = rp.load_zones_from_text(text)
            if not zones:
                raise ValueError("No zones found. The first line must be the column names.")
            arrangements = quiet(rp.plan, zones)
            if not arrangements:
                flash("No arrangement satisfies the service-radius and tank-size limits. "
                      "Increase the radius, allow bigger tanks or add zones.", "error")
            else:
                best = min(arrangements, key=rp.total)
                net = rp.network_for(best)
                map_svg = regional_svg(zones, best, network=net)
                tanks = []
                for i, grp in enumerate(sorted(best["groups"], key=lambda g_: g_["zones"]), 1):
                    d = grp["design"]
                    tanks.append({"no": i, "cap": grp["capacity_kl"], "need": grp["need_kl"],
                                  "serves": ", ".join(zones[j]["name"] for j in grp["zones"]),
                                  "staging": grp["staging_m"], "far": max(grp["dists"]), "d": d,
                                  "ground": grp["ground_m"], "staging_need": grp["staging_need_m"],
                                  "governs": grp["staging_governs"], "hyd": grp["hydraulics"]})
                by_k = []
                for k in sorted({a_["k"] for a_ in arrangements}):
                    a2 = min((x for x in arrangements if x["k"] == k), key=rp.total)
                    by_k.append({"k": k, "total": rp.total(a2), "tank": a2["tank_cost"],
                                 "oh": rp.SITE_OVERHEAD * k, "dist": a2["dist_cost"], "best": a2 is best})
                sens = []
                for oh in (0, 10, 20, 40, 80, 160, 320):
                    b2 = min(arrangements, key=lambda a_: rp.total(a_, oh))
                    sens.append({"oh": oh, "k": b2["k"], "total": rp.total(b2, oh)})
                result = {"zones": zones, "tanks": tanks, "best": best, "total": rp.total(best),
                          "by_k": by_k, "sens": sens, "map_svg": map_svg, "net": net,
                          "years": rp.DESIGN_YEARS, "frac": rp.STORAGE_FRACTION,
                          "radius": rp.MAX_SERVICE_RADIUS_KM, "overhead": rp.SITE_OVERHEAD}
        except SystemExit as e:
            flash(str(e), "error")
        except Exception as e:
            flash(f"Could not read the zone list: {e}", "error")
    return render_template("regional.html", page="regional", text=text, result=result,
                           soil_types=list(codes.TYPICAL_SBC_KPA))


@app.route("/advice")
@need("view")
def advice():
    if not project_exists():
        return render_template("empty.html", page="advice")
    st = get_state()
    a = ct.analyse(st)
    st["last_options"] = a["options"]
    ct.save_state(st)
    # before / after: the plan the project started with, and today's plan on today's site data
    orig_plan = st.get("original_plan") or st["plan"]
    orig_site = st.get("original_site") or st["site"]
    i0, o0 = ct._design(orig_site, orig_plan["num_columns"], orig_plan["grade"], orig_plan.get("hd_ratio", 0.4))
    i1, o1 = ct.plan_design(st)
    compare = {"before": {"plan": orig_plan, "site": orig_site, "out": o0, "scene": json.dumps(build_scene(i0, o0))},
               "after": {"plan": st["plan"], "site": st["site"], "out": o1, "scene": json.dumps(build_scene(i1, o1))}}
    return render_template("advice.html", page="advice", st=st, a=a, compare=compare,
                           plan=st["plan"], locked=ct.locked_columns(st))


# ------------------------------------------------------------ actions
@app.route("/project/start", methods=["POST"])
@need("start")
def start_project():
    if not project_exists():
        st = quiet(ct.new_state)
        ct.save_state(st)
        flash("Project created with the optimiser's balanced pick as the starting plan.", "ok")
    return redirect(url_for("overview"))


@app.route("/progress", methods=["POST"])
@need("log")
def post_progress():
    st = get_state()
    stage = request.form.get("stage", "")
    try:
        pct = float(request.form.get("percent", ""))
    except ValueError:
        flash("Enter the completed percentage as a number from 0 to 100.", "error")
        return redirect(url_for("site_desk"))
    if stage not in ct.STAGE_WEIGHTS:
        abort(400)
    quiet(ct.set_progress, st, stage, pct)
    st["log"][-1]["text"] = by(st["log"][-1]["text"])
    ct.save_state(st)
    flash(f"{STAGE_LABEL[stage]} is now {max(0, min(100, pct)):.0f}% complete.", "ok")
    return redirect(url_for("site_desk"))


@app.route("/stock", methods=["POST"])
@need("log")
def post_stock():
    st = get_state()
    grade = request.form.get("grade", "")
    raw = request.form.get("m3", "").strip().lower()
    if grade not in {str(x) for x in ct.GRADES}:
        abort(400)
    if raw in ("", "none", "unlimited"):
        quiet(ct.set_stock, st, grade, None)
        msg = f"M{grade} stock set to unlimited."
    else:
        try:
            val = float(raw)
            if val < 0:
                raise ValueError
        except ValueError:
            flash("Enter the available concrete in cubic metres, or leave it empty for unlimited.", "error")
            return redirect(url_for("site_desk"))
        quiet(ct.set_stock, st, grade, val)
        msg = f"M{grade} stock set to {val:.1f} m3."
    st["log"][-1]["text"] = by(st["log"][-1]["text"])
    ct.save_state(st)
    flash(msg, "ok")
    return redirect(url_for("site_desk"))


@app.route("/site-data", methods=["POST"])
@need("site_data")
def post_site_data():
    st = get_state()
    changed = []
    refused = []
    for key in ct.DEFAULT_SITE:
        raw = request.form.get(key, "").strip()
        if not raw:
            continue
        try:
            value = float(raw)
        except ValueError:
            flash(f"'{raw}' is not a valid number for {key.replace('_', ' ')}.", "error")
            return redirect(url_for("site_desk"))
        if value == float(st["site"][key]):
            continue
        quiet(ct.set_site, st, key, raw)
        last = st["log"][-1] if st["log"] else None
        if last and last["type"] == "refused":
            refused.append(last["text"])
            continue
        st["log"][-1]["text"] = by(st["log"][-1]["text"])
        changed.append(key)
    cap = request.form.get("max_cost", "").strip().lower()
    try:
        new_cap = None if cap in ("", "none") else float(cap)
    except ValueError:
        flash("Enter the cost cap as a number, or leave it empty for none.", "error")
        return redirect(url_for("site_desk"))
    if new_cap != st["max_cost"]:
        st["max_cost"] = new_cap
        ct.log(st, "cap", by(f"Cost cap set to {new_cap}."))
        changed.append("cost cap")
    ct.save_state(st)
    for text in refused:
        flash(text, "error")
    if changed:
        flash("Saved. Changed: " + ", ".join(c.replace("_", " ") for c in changed)
              + ". Open Advice to see what it means for the plan.", "ok")
    elif not refused:
        flash("Nothing changed.", "ok")
    return redirect(url_for("site_desk"))


@app.route("/accept", methods=["POST"])
@need("approve")
def post_accept():
    st = get_state()
    quiet(ct.accept, st, request.form.get("option", "0"))
    if st["log"] and st["log"][-1]["type"] == "decision":
        st["log"][-1]["text"] = by(st["log"][-1]["text"])
    ct.save_state(st)
    flash("Plan updated for all work not yet started.", "ok")
    return redirect(url_for("advice"))


# ------------------------------------------------------------ errors
@app.errorhandler(403)
def forbidden(e):
    return render_template("denied.html", page=""), 403


@app.errorhandler(400)
def bad(e):
    return render_template("denied.html", page="", bad=True), 400


if __name__ == "__main__":
    print("Intze Tank Platform running at  http://127.0.0.1:5000   (Ctrl+C to stop)")
    app.run(host="127.0.0.1", port=5000, debug=False)
