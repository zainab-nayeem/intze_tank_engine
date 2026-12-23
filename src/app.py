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
import time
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
import cost_model as cm
import area_design as ad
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

STAGE_LABEL = ct.STAGE_NAMES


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


# ------------------------------------------------------------ the project's area, plan and chosen design
# Saved on the server so nothing is lost when moving between pages:
#   map      the drawn source and zones (with their values) and the map position
#   zones    the zone list that was planned (text, same format as the Regional page)
#   design   the last design inputs (and which planned tank they belong to)
AREA_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "area_state.json")


def load_area():
    try:
        with open(AREA_FILE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_area(area):
    with open(AREA_FILE, "w", encoding="utf-8") as f:
        json.dump(area, f)


@app.before_request
def use_project_prices():
    """Today's rates from the project (Prices box) are used by every page."""
    if cm.set_prices(load_area().get("prices")):
        rp.SITE_OVERHEAD = cm.PRICES["site"] / cm.PRICES["20"]
        rp.DIST_COST_PER_ML_KM = cm.PRICES["pipe"] / cm.PRICES["20"]
        rp._design_cache.clear()
        rp._group_cache.clear()


app.jinja_env.filters["rs"] = cm.fmt_rupees


@app.context_processor
def project_path():
    """The four steps of a project and how far each has got (shown on every page)."""
    if not g.get("user"):
        return {}
    area = load_area()
    zones = (area.get("map") or {}).get("zones") or []
    planned = area.get("plan_summary")
    d = area.get("design")
    built = None
    if project_exists():
        try:
            st = get_state()
            built = {"pct": ct.overall_progress(st), "plan": st["plan"], "cap": st["site"]["capacity_liters"] / 1000}
        except Exception:
            built = None
    return {"path": {"zones": len(zones), "plan": planned, "design": d, "built": built}}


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
    inputs, out = quiet(ct.plan_design, st)
    scene = build_scene(inputs, out, progress=st["progress"], done=ct.done_parts(st))
    return render_template(
        "overview.html", page="overview", st=st, progress_scene=json.dumps(scene), spent=quiet(ct.cost_spent, st),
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
    measures = quiet(ct.site_measures, st)
    return render_template("site_desk.html", page="site", st=st, grades=ct.GRADES, weights=ct.STAGE_WEIGHTS,
                           measures=measures, rep=quiet(ct.current_report, st), part_items=ct.PART_ITEMS,
                           prices=cm.PRICES, price_labels=cm.PRICE_LABELS, defaults=cm.DEFAULT_PRICES,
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
    for k in ("capacity_kl", "staging_height_m", "soil_bearing_kpa", "wind_speed_m_s", "seismic_zone_factor"):
        if args.get(k):
            try:
                form[k] = float(args.get(k))
            except ValueError:
                pass
    if args.get("seismic_soil_type") in ("rock", "medium", "soft"):
        form["seismic_soil_type"] = args.get("seismic_soil_type")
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


def _read_design_values(src):
    vals = {}
    for key, (lo, hi, label) in DESIGN_LIMITS.items():
        raw = str(src.get(key, "")).strip()
        try:
            v = float(raw)
        except ValueError:
            raise ValueError(f"{label}: enter a number.")
        if not lo <= v <= hi:
            raise ValueError(f"{label} must be between {lo} and {hi}.")
        vals[key] = v
    return vals


@app.route("/design", methods=["GET", "POST"])
@need("view")
def design():
    form = {"capacity_kl": 500, "staging_height_m": 16, "soil_bearing_kpa": 150,
            "wind_speed_m_s": 44, "seismic_zone_factor": 0.16, "seismic_soil_type": "medium"}
    area = load_area()
    src, tank = None, None
    if request.method == "POST":
        src, tank = request.form, area.get("design", {}).get("tank")
    elif request.args.get("run"):
        src, tank = request.args, ({"no": request.args.get("tank"), "serves": request.args.get("serves", "")}
                                   if request.args.get("tank") else None)
    elif not request.args and area.get("design"):
        src, tank = area["design"]["values"], area["design"].get("tank")
    place, place_notes = _fill_from_place(request.args, form) if request.method == "GET" and request.args \
        and not request.args.get("run") else ({"storeys": 2}, [])
    results = None
    ideas = None
    rec = None
    dropped = 0
    if src is not None:
        soil_kind = src.get("seismic_soil_type", "medium")
        form["seismic_soil_type"] = soil_kind if soil_kind in ("rock", "medium", "soft") else "medium"
        for key in DESIGN_LIMITS:
            form[key] = src.get(key, form[key])
        try:
            vals = _read_design_values(src)
        except ValueError as e:
            flash(str(e), "error")
            return render_template("design.html", page="design", form=form, results=None, dropped=0, tank=tank,
                                   limits=DESIGN_LIMITS, **_design_page_extras(place, place_notes))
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
            rec = quiet(ad.recommend, {"capacity_kl": vals["capacity_kl"], **{k: site[k] for k in site if k != "capacity_liters"}})
            if "start" in ROLE_CAN.get(g.user["role"], set()):    # only the manager's designs become the project's
                area = load_area()
                area["design"] = {"values": {**vals, "seismic_soil_type": form["seismic_soil_type"]}, "tank": tank}
                save_area(area)
        except Exception:
            flash("The design could not be computed for these inputs. Check them and try again.", "error")
    return render_template("design.html", page="design", form=form, results=results, ideas=ideas, tank=tank,
                           dropped=dropped, rec=rec, limits=DESIGN_LIMITS, **_design_page_extras(place, place_notes))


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
        ("Column diameter (at base)", "staging_column_diameter_mm", "mm"), ("Column storeys (bracing beams between)", "staging_num_bracing_tiers", ""),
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
    tank_no = src.get("tank") if (src.get("tank") or "").isdigit() else None
    return render_template("detail.html", page="design", inputs=inputs, out=out, cost=cost,
                           sections=sections, scene_json=json.dumps(scene), vals=vals, n=n, grade=grade,
                           slender=slender, tank_no=tank_no)


# ------------------------------------------------------------ map: draw zones, auto population and ground level
@app.route("/map")
@need("view")
def map_page():
    return render_template("map.html", page="map", towns=[(t[0], t[2], t[3]) for t in loc.TOWNS],
                           soil_types=list(codes.TYPICAL_SBC_KPA), saved=load_area().get("map") or {})


@app.route("/api/area", methods=["POST"])
@need("start")
def api_area():
    """Save the map drawing (source, zones and their values, map position). Called by the Map page."""
    raw = request.form.get("data", "")
    if len(raw) > 300_000:
        return jsonify({"error": "too much data"}), 400
    try:
        data = json.loads(raw)
        if not isinstance(data, dict) or not isinstance(data.get("zones", []), list):
            raise ValueError
    except ValueError:
        return jsonify({"error": "bad data"}), 400
    area = load_area()
    area["map"] = data
    save_area(area)
    return jsonify({"saved": True})


@app.route("/area/new", methods=["POST"])
@need("start")
def area_new():
    """Start a new area: the saved map, plan and design are kept as a dated backup file."""
    if os.path.exists(AREA_FILE):
        os.replace(AREA_FILE, AREA_FILE.replace(".json", time.strftime("_%Y%m%d_%H%M%S.json")))
    flash("New area started. The previous one is kept as a backup file.", "ok")
    return redirect(url_for("map_page"))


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
    est = census_lookup.estimate_zone(pts, area)        # WorldPop 100 m grid, else the district average
    site = loc.site_from_point(lat, lon)
    return jsonify({"area_km2": round(area, 4), "lat": round(lat, 5), "lon": round(lon, 5), "census": est,
                    "site": {"zone": site["seismic_zone"], "Z": site["seismic_zone_factor"],
                             "wind": site["wind_speed_m_s"], "note": site["note"], "warning": site["warning"]}})


@app.route("/api/suggest-source", methods=["POST"])
@need("start")
def api_suggest_source():
    """Best place for the water treatment plant (its clear-water sump), when the real plant is not known.
    The browser sends the zones and a grid of candidate points with their ground levels; each candidate
    is scored by the pipe length of the shortest network to all zones and by the total lift: raw water is
    taken as coming from the lowest point of the area (the valley, where rivers and streams run), so a plant
    on a hill must first lift raw water up to it and is not favoured just for standing high. Both are scaled
    0..1 over the candidates and added with equal weight; the lowest score wins."""
    try:
        data = json.loads(request.form.get("data") or "{}")
        zones = data["zones"][:8]
        cands = data["candidates"][:120]
        if not zones or not cands:
            raise ValueError
        tanks = []
        for z in zones:
            pop = float(z["pop"]) * (1.015 ** rp.DESIGN_YEARS)          # design population, 1.5 %/year
            ground = float(z["ground"])
            staging = 12.0 + 5.0 * int(z.get("storeys") or 2)           # typical staging for the storeys
            tanks.append({"name": str(z["name"])[:40], "lat": float(z["lat"]), "lon": float(z["lon"]), "ground_m": ground,
                          "demand_kl_day": pop * 135 / 1000.0, "top_level_m": ground + staging + 8.0,
                          "bottom_level_m": ground + staging})
        scored = []
        for c in cands:
            src = {"name": "candidate", "lat": float(c["lat"]), "lon": float(c["lon"]), "ground_m": float(c["ground"])}
            net = hydraulics.supply_network(src, tanks)
            scored.append({"lat": src["lat"], "lon": src["lon"], "ground": src["ground_m"],
                           "length_km": net["total_length_m"] / 1000.0, "head_m": net["pump_head_m"]})
        low = min(s["ground"] for s in scored)
        for s in scored:
            s["lift_m"] = (s["ground"] - low) + s["head_m"]       # raw water up to the plant + treated water to the tanks
    except (KeyError, TypeError, ValueError, json.JSONDecodeError):
        return jsonify({"error": "Draw the zones (with population and ground level) first."}), 400
    lo_l, hi_l = min(s["length_km"] for s in scored), max(s["length_km"] for s in scored)
    lo_h, hi_h = min(s["lift_m"] for s in scored), max(s["lift_m"] for s in scored)
    for s in scored:
        s["score"] = (s["length_km"] - lo_l) / ((hi_l - lo_l) or 1) + (s["lift_m"] - lo_h) / ((hi_h - lo_h) or 1)
    best = sorted(scored, key=lambda s: s["score"])
    picks = []
    for s in best:                       # three suggestions that are not on top of each other
        if all(loc.distance_km(s["lat"], s["lon"], p["lat"], p["lon"]) > 0.4 for p in picks):
            picks.append(s)
        if len(picks) == 3:
            break
    return jsonify({"picks": [{k: (round(v, 5) if k in ("lat", "lon") else round(v, 2)) for k, v in p.items()} for p in picks],
                    "tried": len(scored)})


# ------------------------------------------------------------ regional planner
DEMO_ZONES_CSV = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "zones_demo.csv"), encoding="utf-8").read()


# ------------------------------------------------------------ area design: every tank of the plan together
def _area_tanks(area):
    """The tanks of the saved plan with their recommended and chosen designs."""
    ps = area.get("plan_summary") or {}
    choices = area.get("choices") or {}
    rows = []
    for it in ps.get("items") or []:
        rec = it.get("rec")
        ch = choices.get(str(it["no"]))
        use = ch or rec
        if not use:
            continue
        _, out, s = ad.design(it["site"], use["num_columns"], use["grade"], use["hd_ratio"])
        rec_s = ad.design(it["site"], rec["num_columns"], rec["grade"], rec["hd_ratio"])[2] if rec else None
        rows.append({**it, "use": use, "chosen_by": "engineer" if ch else "recommended", "s": s, "rec_s": rec_s,
                     "warnings": [w for w in out.warnings if "NOT valid" not in w]})
    return ps, rows


@app.route("/area-design")
@need("view")
def area_design():
    area = load_area()
    ps, rows = _area_tanks(area)
    if not rows:
        flash("Plan the tanks first: the area design is made from the plan.", "error")
        return redirect(url_for("regional"))
    lineup = [{"label": f"Tank {r['no']} ({r['serves']})", "site": r["site"], "ground_m": r["ground_m"], **r["use"]}
              for r in rows]
    scene = ad.lineup_scene(lineup)
    scene_flat = ad.lineup_scene(lineup, flat=True)
    grounds = [r["ground_m"] for r in rows]
    total = sum(r["s"]["cost"] for r in rows)
    rec_total = sum(r["rec_s"]["cost"] for r in rows if r["rec_s"])
    return render_template("area.html", page="regional", ps=ps, rows=rows, scene_json=json.dumps(scene),
                           flat_json=json.dumps(scene_flat), ground_range=(min(grounds), max(grounds)),
                           total=total, rec_total=rec_total, columns=ad.COLUMNS, grades=ad.GRADES, shapes=ad.SHAPES,
                           today=time.strftime("%d %B %Y"))


@app.route("/area-design/choice", methods=["POST"])
@need("start")
def area_choice():
    """The engineer changes the design of one tank (or goes back to the recommended one)."""
    area = load_area()
    f = request.form
    no = f.get("tank", "")
    items = {str(it["no"]): it for it in (area.get("plan_summary") or {}).get("items") or []}
    if no not in items:
        abort(400)
    choices = area.setdefault("choices", {})
    if f.get("reset"):
        choices.pop(no, None)
        flash(f"Tank {no} is back to the recommended design.", "ok")
    else:
        try:
            n, g, hd = int(f.get("num_columns")), int(f.get("grade")), round(float(f.get("hd_ratio")), 2)
            if n not in ad.COLUMNS or g not in ad.GRADES or hd not in ad.SHAPES:
                raise ValueError
        except (TypeError, ValueError):
            flash("Choose the columns, a grade of M30 or more, and a tank shape from the lists.", "error")
            return redirect(url_for("area_design"))
        _, out, s = ad.design(items[no]["site"], n, g, hd)
        if not s["valid"]:
            flash(f"Tank {no} with {n} columns, M{g}, H/D {hd} fails a check ({next(w for w in out.warnings if 'NOT valid' in w)}) "
                  "and was not saved.", "error")
            return redirect(url_for("area_design"))
        choices[no] = {"num_columns": n, "grade": g, "hd_ratio": hd}
        flash(f"Tank {no} changed to {n} columns, M{g}, H/D {hd}. The report below is updated.", "ok")
    save_area(area)
    return redirect(url_for("area_design") + f"#tank{no}")


@app.route("/regional", methods=["GET", "POST"])
@need("view")
def regional():
    if request.method == "POST" and "start" not in ROLE_CAN.get(g.user["role"], set()):
        abort(403)                               # only the Project Manager changes the area plan
    area = load_area()
    text = area.get("zones") or DEMO_ZONES_CSV
    result = None
    if request.method == "POST" or area.get("zones"):
        if request.method == "POST":
            text = (request.form.get("zones") or "").strip() + "\n"
        if len(text) > 20000:
            flash("That is too much text for a zone list (limit 20,000 characters).", "error")
            return render_template("regional.html", page="regional", text=text, result=None, demo=False, from_map=False,
                                   soil_types=list(codes.TYPICAL_SBC_KPA))
        try:
            zones = rp.load_zones_from_text(text)
            if not zones:
                raise ValueError("No zones found. The first line must be the column names.")
            arrangements = quiet(rp.with_sharing, quiet(rp.plan, zones))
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
                    mem = [zones[j] for j in grp["zones"]]
                    tsite = {"capacity_kl": grp["capacity_kl"], "staging_height_m": grp["staging_m"],
                             "soil_bearing_kpa": round(min(z["soil"] for z in mem)),
                             "wind_speed_m_s": max(z["wind"] for z in mem),
                             "seismic_zone_factor": max(z["seismic"] for z in mem),
                             "seismic_soil_type": max((z["seismic_soil"] for z in mem), key=rp._SOIL_RANK.get)}
                    chains = best.get("chains", [])
                    fed_from = next((c for c in chains if c["end"] == i), None)
                    feeds = [c for c in chains if c["feeder"] == i]
                    if fed_from:
                        role = (f"End tank, fed by gravity from Tank {fed_from['feeder']}" if fed_from["gravity"]
                                else f"End tank, water pumped on from Tank {fed_from['feeder']}")
                    else:
                        role = "Filled straight from the source"
                    if feeds:
                        role += "; also feeder for " + ", ".join(f"Tank {c['end']}" for c in feeds)
                    tanks.append({"site": tsite, "no": i, "cap": grp["capacity_kl"], "need": grp["need_kl"],
                                  "role": role, "held": grp.get("need_kl_shared"),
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
                for t in tanks:                          # the recommended design for every tank
                    t["rec"] = quiet(ad.recommend, t["site"])
                area = load_area()
                if area.get("zones") != text:
                    area.pop("choices", None)            # a new plan: the engineer's earlier choices no longer apply
                area["zones"] = text
                area["plan_summary"] = {
                    "tanks": len(tanks), "total": round(rp.total(best), 1),
                    "list": [{"no": t["no"], "cap": t["cap"], "serves": t["serves"]} for t in tanks],
                    "items": [{"no": t["no"], "serves": t["serves"], "site": t["site"], "ground_m": t["ground"],
                               "role": t["role"], "need_kl": t["need"], "held_kl": t["held"],
                               "rec": ({k: t["rec"]["pick"][k] for k in ("num_columns", "grade", "hd_ratio")}
                                       if t["rec"] else None),
                               "rec_why": t["rec"]["why"] if t["rec"] else ""} for t in tanks],
                    "chains": best.get("chains", []), "saving": best.get("saving", 0.0),
                    "pipes": [{k: p[k] for k in ("from", "to", "length_m", "dia_mm", "flow_lps", "kind")}
                              for p in (net["pipes"] if net else [])],
                    "pump_head_m": net["pump_head_m"] if net else None,
                    "source": net["source"]["name"] if net else None}
                save_area(area)
                result = {"zones": zones, "tanks": tanks, "best": best, "total": rp.total(best),
                          "by_k": by_k, "sens": sens, "map_svg": map_svg, "net": net,
                          "years": rp.DESIGN_YEARS, "frac": rp.STORAGE_FRACTION,
                          "radius": rp.MAX_SERVICE_RADIUS_KM, "overhead": rp.SITE_OVERHEAD}
        except SystemExit as e:
            flash(str(e), "error")
        except Exception as e:
            flash(f"Could not read the zone list: {e}", "error")
    return render_template("regional.html", page="regional", text=text, result=result, hd=rp.HD_RATIO,
                           from_map=bool((area.get("map") or {}).get("zones")), demo=(text.strip() == DEMO_ZONES_CSV.strip()),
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
    names = {"num_columns": "columns", "grade": "concrete grade", "hd_ratio": "tank shape H/D",
             "capacity_liters": "capacity", "staging_height_m": "staging height", "soil_bearing_kpa": "soil bearing",
             "wind_speed_m_s": "wind speed", "seismic_zone_factor": "seismic factor", "seismic_soil_type": "soil type"}
    changes = []
    for k, label in names.items():
        old = orig_plan.get(k, orig_site.get(k)) if k in orig_plan else orig_site.get(k)
        new = st["plan"].get(k) if k in st["plan"] else st["site"].get(k)
        if old != new and old is not None:
            if k == "capacity_liters":
                old, new = f"{old / 1000:.0f} kL", f"{new / 1000:.0f} kL"
            elif k == "grade":
                old, new = f"M{old}", f"M{new}"
            changes.append(f"{label} {old} → {new}")
    return render_template("advice.html", page="advice", st=st, a=a, compare=compare, changes=changes,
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


@app.route("/project/start-with", methods=["POST"])
@need("start")
def start_project_with():
    """Start a construction project with the design the engineer chose on the details page.
    An existing project is kept as a dated backup file, not deleted."""
    f = request.form
    try:
        vals = {k: _num(k, lo, hi, label, f) for k, (lo, hi, label) in DESIGN_LIMITS.items()}
        n = int(_num("num_columns", 6, 16, "Columns", f))
        grade = int(_num("grade", 20, 40, "Concrete grade", f))
        hd = round(_num("hd_ratio", 0.3, 1.0, "Tank shape H/D", f), 2)
        soil_kind = f.get("seismic_soil_type") if f.get("seismic_soil_type") in ("rock", "medium", "soft") else "medium"
    except ValueError as e:
        flash(str(e), "error")
        return redirect(url_for("design"))
    if project_exists():
        backup = ct.STATE_FILE.replace(".json", time.strftime("_%Y%m%d_%H%M%S.json"))
        os.replace(ct.STATE_FILE, backup)
    site = {"capacity_liters": vals["capacity_kl"] * 1000, "staging_height_m": vals["staging_height_m"],
            "soil_bearing_kpa": vals["soil_bearing_kpa"], "wind_speed_m_s": vals["wind_speed_m_s"],
            "seismic_zone_factor": vals["seismic_zone_factor"], "seismic_soil_type": soil_kind}
    st = quiet(ct.new_state, site)
    st["log"] = [e for e in st["log"] if not e["text"].startswith("Project created")]   # the engineer's choice replaces the automatic one
    st["plan"] = {"num_columns": n, "grade": grade, "hd_ratio": hd}
    st["original_plan"] = dict(st["plan"])
    tank = (load_area().get("design") or {}).get("tank")
    if (f.get("tank_no") or "").isdigit():
        tank = {"no": f["tank_no"], "serves": f.get("tank_serves", "")}
    st["tank"] = tank
    ct.log(st, "decision", f"Project started with the engineer's chosen design: {n} columns, M{grade}, H/D {hd}, "
                           f"{vals['capacity_kl']:.0f} kL on {vals['staging_height_m']:.0f} m staging"
                           + (f", for Tank {tank['no']} of the area plan (serves {tank['serves']})." if tank else "."))
    ct.save_state(st)
    flash(f"Project started with {n} columns, M{grade}, H/D {hd}. Log progress on the Site desk.", "ok")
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


@app.route("/site-report", methods=["POST"])
@need("log")
def post_site_report():
    """Today on site: what is physically done, in site terms. The % of each stage is worked out."""
    st = get_state()
    f = request.form
    m = quiet(ct.site_measures, st)
    try:
        f_m3 = float(f.get("foundation_m3") or 0)
        storeys = int(f.get("storeys_done") or 0)
        wall_m = float(f.get("wall_m") or 0)
        if f_m3 < 0 or storeys < 0 or wall_m < 0:
            raise ValueError
    except ValueError:
        flash("Enter the foundation concrete in m³, the storeys as a whole number and the wall height in metres.", "error")
        return redirect(url_for("site_desk"))
    allowed = {k for items in ct.PART_ITEMS.values() for k, _, _ in items}
    rep = {"foundation_m3": min(f_m3, m["foundation_m3"]), "storeys_done": min(storeys, m["storeys"]),
           "wall_m": min(wall_m, m["wall_m"]), "done": [d for d in f.getlist("done") if d in allowed]}
    n_log = len(st["log"])
    changed = quiet(ct.record_site_report, st, rep)
    for e in st["log"][n_log:]:
        e["text"] = by(e["text"])
    ct.save_state(st)
    if changed:
        flash("Saved. " + ", ".join(f"{STAGE_LABEL[s]} {st['progress'][s]:.0f}%" for s in changed)
              + f". Whole project {ct.overall_progress(st):.0f}% done.", "ok")
    else:
        flash("Nothing new since the last report.", "ok")
    return redirect(url_for("site_desk"))


@app.route("/prices", methods=["POST"])
@need("site_data")
def post_prices():
    """Today's rates in rupees. Every cost and every ranking uses them from now on."""
    area = load_area()
    old = dict(cm.PRICES)
    new = {}
    for k in cm.DEFAULT_PRICES:
        raw = (request.form.get(k) or "").replace(",", "").strip()
        if not raw:
            continue
        try:
            v = float(raw)
            if v <= 0:
                raise ValueError
        except ValueError:
            flash(f"{cm.PRICE_LABELS[k]}: enter a positive number.", "error")
            return redirect(url_for("site_desk"))
        new[k] = v
    if request.form.get("reset"):
        new = {}
    area["prices"] = new
    save_area(area)
    use_project_prices()
    moved = [f"{cm.PRICE_LABELS[k].split(' (')[0]} ₹{old[k]:,.0f} → ₹{cm.PRICES[k]:,.0f}"
             for k in cm.PRICES if abs(cm.PRICES[k] - old[k]) > 1e-9]
    if moved and project_exists():
        st = get_state()
        ct.log(st, "prices", by("Prices changed: " + "; ".join(moved) + "."))
        ct.save_state(st)
    flash(("Prices saved: " + "; ".join(moved) + ". Advice and every cost now use them.") if moved
          else "Prices unchanged.", "ok")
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
        msg = f"M{grade} stock set to {val:.1f} m³."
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
        flash("Enter the cost cap in rupees, or leave it empty for none.", "error")
        return redirect(url_for("site_desk"))
    if new_cap != st["max_cost"]:
        st["max_cost"] = new_cap
        ct.log(st, "cap", by("Cost cap removed." if new_cap is None else f"Cost cap set to ₹{new_cap:,.0f}."))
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
    n_log = len(st["log"])
    quiet(ct.accept, st, request.form.get("option", "0"))
    for e in st["log"][n_log:]:
        e["text"] = by(e["text"])
    ct.save_state(st)
    p = st["plan"]
    flash(f"Plan updated: {p['num_columns']} columns, M{p['grade']}, H/D {p['hd_ratio']} for the work still to be cast. "
          "The Site desk and the 3D now follow it.", "ok")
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
