import json
"""Automated checks for the web app: logins, role permissions, input checks and a
scan that no page points to an outside website.  Run:  python test_app.py"""
import re
import app as A
import os as _os, tempfile as _tf
A.AREA_FILE = _os.path.join(_tf.mkdtemp(), "area_state.json")     # tests never touch the real saved area

passed = failed = 0


def check(name, ok):
    global passed, failed
    passed += ok
    failed += (not ok)
    print(("PASS  " if ok else "FAIL  ") + name)


def client(user=None, pw=None):
    c = A.app.test_client()
    with c.session_transaction() as s:
        s["csrf"] = "t"
    if user:
        c.post("/login", data={"csrf": "t", "username": user, "password": pw})
        with c.session_transaction() as s:
            s["csrf"] = "t"
    return c


DETAIL = ("/design/detail?capacity_kl=500&staging_height_m=16&soil_bearing_kpa=150&wind_speed_m_s=44"
          "&seismic_zone_factor=0.16&num_columns=8&grade=20")

# --- not signed in: everything redirects to login
anon = client()
for url in ["/overview", "/design", DETAIL, "/regional", "/advice"]:
    r = anon.get(url)
    check(f"signed-out {url[:22]} -> login", r.status_code == 302 and "/login" in r.headers["Location"])

# --- wrong password
bad = client("manager", "wrong")
check("wrong password rejected", bad.get("/overview").status_code == 302)

# --- every role can view the read-only pages
for u, p in [("manager", "Manager@123"), ("site", "Site@123"), ("client", "Client@123")]:
    c = client(u, p)
    for url in ["/design", DETAIL, "/regional"]:
        check(f"{u} can open {url[:22]}", c.get(url).status_code == 200)

# --- design detail content and input checks
c = client("client", "Client@123")
mg = client("manager", "Manager@123")
h = c.get(DETAIL).data.decode()
check("detail shows foundation load", "Load on foundation" in h)
check("detail lists assumptions", "Assumptions used for this design" in h)
check("detail rejects text input", c.get("/design/detail?capacity_kl=abc").status_code == 302)
check("detail rejects out-of-range input", c.get(DETAIL.replace("capacity_kl=500", "capacity_kl=999999")).status_code == 302)
check("detail rejects odd grade", c.get(DETAIL.replace("grade=20", "grade=22")).status_code == 302)
check("detail accepts a tank shape", "H/D 0.4" in c.get(DETAIL + "&hd_ratio=0.4").data.decode())
check("detail rejects a tank shape out of range", c.get(DETAIL + "&hd_ratio=3").status_code == 302)
check("detail shows the Intze balance", "Intze balance at the bottom ring" in h)
check("detail shows the earthquake periods", "Impulsive period Ti" in h)

# --- design page: optimiser gives options and one idea per shape
m = client("manager", "Manager@123")
r = m.post("/design", data={"csrf": "t", "capacity_kl": "500", "staging_height_m": "16", "soil_bearing_kpa": "150",
                            "wind_speed_m_s": "44", "seismic_zone_factor": "0.16"})
d = r.data.decode()
check("design page lists options with tank shape", r.status_code == 200 and "H/D" in d and "Options" in d)
check("design page shows one idea per tank shape", "One idea per tank shape" in d)

# --- site values from a place, soil type and ground levels
h = m.get("/design?town=Gangtok&soil_type=soft+clay&storeys=2&ground_tank=120&ground_zone=126&dist_km=1.5&capacity_kl=500").data.decode()
check("town fills seismic zone IV and wind 47", 'value="0.24"' in h and 'value="47.0"' in h)
check("soil type fills typical bearing and warns", 'value="75"' in h and "confirm with a soil investigation" in h)
check("ground levels give a staging height", "Staging height" in h and "Hazen-Williams" in h)
h = m.get("/design?lat=27.19&lon=88.50").data.decode()
check("lat/lon uses nearby listed towns", "Gangtok" in h and "Darjeeling" in h)
check("point outside India is refused", "outside India" in m.get("/design?lat=51.5&lon=0.1").data.decode())
check("detail accepts soil type for the spectrum", c.get(DETAIL + "&seismic_soil_type=soft").status_code == 200)

# --- regional planner
r = mg.post("/regional", data={"csrf": "t", "zones": A.DEMO_ZONES_CSV})
check("regional plans demo zones", b"Cheapest arrangement" in r.data)
check("regional shows the supply network", b"Mains from" in r.data and b"pump head" in r.data)
check("regional works out staging from ground levels", b"residual head" in r.data)
r = mg.post("/regional", data={"csrf": "t", "zones": "name,lat\nX,abc"})
check("regional survives bad CSV", r.status_code == 200 and b"Could not read" in r.data)
r = mg.post("/regional", data={"csrf": "bad", "zones": A.DEMO_ZONES_CSV})
check("regional POST needs CSRF token", r.status_code in (400, 403))

# --- role limits on actions
cl = client("client", "Client@123")
check("client cannot log progress (needs 'log')", cl.post("/progress", data={"csrf": "t"}).status_code in (302, 403))
sm = client("manager", "Manager@123")
check("signed-out POST without token is refused", client().post("/progress", data={}).status_code == 400)

# --- no outside links or GitHub text in any page
map_page = c.get("/map").data
pages = [c.get("/design").data, c.get(DETAIL).data, mg.post("/regional", data={"csrf": "t", "zones": A.DEMO_ZONES_CSV}).data,
         c.get("/overview").data, map_page]
outside = set()
for p in pages:
    outside |= set(re.findall(rb"(?:src|href)=[\"']https?://[^\"']+", p))
outside.discard(b'href="https://www.openstreetmap.org/copyright')     # map credit required by OpenStreetMap
check("no outside links in pages, apart from the map credit (" + str(len(outside)) + " found)", not outside)
check("no 'github' text in pages", all(b"github" not in p.lower() for p in pages))

# --- a project over time (uses a temporary project file, the real one is not touched)
import os, tempfile
import construction_tracker as CT
_saved_state_file = CT.STATE_FILE
CT.STATE_FILE = os.path.join(tempfile.mkdtemp(), "project_state.json")
m = client("manager", "Manager@123")
m.post("/project/start", data={"csrf": "t"})
check("project starts with a tank shape in the plan", "hd_ratio" in CT.load_state()["plan"])
m.post("/progress", data={"csrf": "t", "stage": "foundation", "percent": "100"})
check("foundation start fixes the tank diameter", CT.load_state().get("geometry") is not None)
h = m.get("/overview").data.decode()
check("overview shows the tank in 3D as it stands", "progress3d" in h and "not built yet" in h and "built" in h)
h = m.get("/advice").data.decode()
check("advice explains before/after when nothing has changed", "Before and after" in h and "Nothing has changed yet" in h)
m.post("/site-data", data={"csrf": "t", "capacity_liters": "650000"})
st = CT.load_state()
check("capacity change is logged as a demand revision", st["log"][-1]["type"] == "demand")
h = m.get("/advice").data.decode()
check("advice shows before and after 3D once something changed", "view_after" in h and "What changed: capacity" in h)
h = m.get("/advice").data.decode()
check("advice after demand revision checks the built foundation", "Built foundation is too small" in h)
h = m.get("/site-desk?member=wall&dia=12&dia=16").data.decode()
check("bar substitution lists options for the wall", "mm² needed" in h and "each face" in h)
h = m.get("/site-desk?member=column&dia=10").data.decode()
check("bar substitution refuses 10 mm column bars", "at least 12 mm" in h)
m.post("/progress", data={"csrf": "t", "stage": "wall", "percent": "10"})
m.post("/site-data", data={"csrf": "t", "capacity_liters": "700000"})
check("demand change refused once the wall has started", CT.load_state()["log"][-1]["type"] == "refused")
r = m.post("/project/start-with", data={"csrf": "t", "capacity_kl": "750", "staging_height_m": "18", "soil_bearing_kpa": "120",
                                       "wind_speed_m_s": "47", "seismic_zone_factor": "0.24", "num_columns": "10",
                                       "grade": "30", "hd_ratio": "0.4", "seismic_soil_type": "soft"})
st = CT.load_state()
check("project can start from a chosen design", st["plan"] == {"num_columns": 10, "grade": 30, "hd_ratio": 0.4}
      and st["site"]["capacity_liters"] == 750000 and st["progress"]["foundation"] == 0)
check("the previous project is kept as a backup", any(f.startswith("project_state_") for f in os.listdir(os.path.dirname(CT.STATE_FILE))))
check("client cannot start a project", client("client", "Client@123").post("/project/start-with", data={"csrf": "t"}).status_code in (302, 403))

# --- today on site: the engineer reports what is done, not percentages
h = m.get("/site-desk").data.decode()
check("site desk asks what is done, not a percentage", "Today on site" in h and "Completed so far (%)" not in h and "storeys cast" in h)
m.post("/stock", data={"csrf": "t", "grade": "30", "m3": "1000"})
s = client("site", "Site@123")
s.post("/site-report", data={"csrf": "t", "foundation_m3": "9999", "storeys_done": "2", "wall_m": "0", "done": ["girder"]})
st = CT.load_state()
n_st = CT.site_measures(st)["storeys"]
check("site report turns into progress", st["progress"]["foundation"] == 100
      and abs(st["progress"]["staging"] - 200 / n_st) < 0.2 and st["progress"]["container_bottom"] == 30)
check("concrete used comes out of the store by itself", st["stock_m3"]["30"] < 1000)
check("site report is remembered", st["report"]["storeys_done"] == 2 and "girder" in st["report"]["done"])
h = m.get("/overview").data.decode()
check("overview shows money spent in rupees", "Spent so far" in h and "₹" in h)
check("site engineer cannot change prices", s.post("/prices", data={"csrf": "t", "30": "1"}).status_code in (302, 403)
      and not A.load_area().get("prices"))
before = m.get("/advice").data.decode()
m.post("/prices", data={"csrf": "t", "30": "12000", "steel": "80"})
check("prices are saved with the project", A.load_area()["prices"]["30"] == 12000)
after = m.get("/advice").data.decode()
check("advice costs follow the new prices", "₹" in after and before != after)
check("price change is logged", CT.load_state()["log"][-1]["type"] == "prices")
m.post("/prices", data={"csrf": "t", "reset": "1"})
check("prices can go back to the defaults", A.load_area()["prices"] == {})
CT.STATE_FILE = _saved_state_file

# --- map: draw zones, population from Census 2011, site values
check("map page shows the OpenStreetMap credit", b"OpenStreetMap" in map_page and b"mapdraw.js" in map_page)
js = c.get("/static/mapdraw.js").data
check("map script is our own (no licence text, under 12 kB)",
      b"MapDraw" in js and len(js) < 12000 and all(w not in js.lower() for w in (b"copyright", b"license", b"github")))
j = c.get("/api/zone?polygon=26.715 88.425;26.715 88.435;26.725 88.435;26.725 88.425").get_json()
check("zone API: area of a 1 x 1 km-ish square", 1.0 < j["area_km2"] < 1.3)
check("zone API: Census district and population found", j["census"]["found"] and j["census"]["population"] > 0)
check("zone API: seismic zone IV for Siliguri", j["site"]["zone"] == "IV")
check("zone API refuses a bad polygon", c.get("/api/zone?polygon=1 2;3").status_code == 400)
check("zone API needs a login", client().get("/api/zone?polygon=1 2;3 4;5 6").status_code == 302)
csv_from_map = ("name,kind,lat,lon,population,polygon,ground_m,soil_type,storeys,growth_rate_pct,lpcd\n"
                "Source,source,26.74,88.415,,,118,,,,\n"
                "Zone A,,,,8000,26.715 88.425;26.715 88.435;26.725 88.435;26.725 88.425,124,soft clay,2,1.5,135\n")
r = mg.post("/regional", data={"csrf": "t", "zones": csv_from_map})
check("zones drawn on the map plan into tanks", b"Cheapest arrangement" in r.data and b"<polygon" in r.data)
check("each planned tank links to its design and a 3D look", b"Design this tank" in r.data and b"design/detail?" in r.data)
h = c.get("/design?capacity_kl=750&staging_height_m=18&soil_bearing_kpa=120&wind_speed_m_s=47&seismic_zone_factor=0.24&seismic_soil_type=soft").data.decode()
check("design page opens filled with a planned tank's site", 'value="750.0"' in h and 'value="18.0"' in h)

# --- one project: the area, plan and design are remembered between pages
import json as _json
m = client("manager", "Manager@123")
m.post("/api/area", data={"csrf": "t", "data": _json.dumps({"view": {"lat": 27.18, "lon": 88.5, "zoom": 14},
       "source": {"name": "Teesta intake", "lat": 27.17, "lon": 88.52, "ground": 303},
       "zones": [{"name": "Rangpo Bazaar", "points": [[27.176, 88.52], [27.176, 88.53], [27.182, 88.53]], "pop": 8000}]})})
h = m.get("/map").data.decode()
check("map page brings back the saved drawing", "Rangpo Bazaar" in h and "Teesta intake" in h)
r = m.post("/regional", data={"csrf": "t", "zones": A.DEMO_ZONES_CSV})
h = m.get("/regional").data.decode()
check("regional page shows the saved plan again", "Cheapest arrangement" in h and "Design this tank" in h)
check("project bar shows the area and the plan", "1. Area" in h and "tank" in h.split("2. Plan")[1][:40])
h = m.get("/design?run=1&tank=1&serves=Zone+A&capacity_kl=750&staging_height_m=18&soil_bearing_kpa=150"
          "&wind_speed_m_s=47&seismic_zone_factor=0.24&seismic_soil_type=medium").data.decode()
check("design this tank runs the options straight away", "Designing <b>Tank 1</b>" in h and "One idea per tank shape" in h)
h = m.get("/design").data.decode()
check("design page remembers the last design", "One idea per tank shape" in h and "750" in h)
check("client cannot start a new area", client("client", "Client@123").post("/area/new", data={"csrf": "t"}).status_code in (302, 403))
check("a client cannot change the area plan or the map", c.post("/regional", data={"csrf": "t", "zones": A.DEMO_ZONES_CSV}).status_code == 403
      and c.post("/api/area", data={"csrf": "t", "data": "{}"}).status_code in (302, 403))
check("saving the map needs a login", client().post("/api/area", data={"csrf": "t", "data": "{}"}).status_code == 302)

# --- the 3D viewer is the project's own small script, not a third-party library
js = client("client", "Client@123").get("/static/tank3d.js").data
check("3D viewer script is served", js.startswith(b"/*") and b"TankViewer" in js)
check("3D viewer has no third-party licence text", all(w not in js.lower() for w in (b"copyright", b"license", b"github")))
check("3D viewer is small (own code)", len(js) < 12000)

# --- engineering rules found in the walk-through
import optimizer as OPT, cost_model as CM
check("only M30 and above are offered (IS 3370 Part 1:2009)", min(OPT.CONCRETE_GRADE_OPTIONS) == 30 and min(CT.GRADES) == 30)
h = c.get("/design/detail?capacity_kl=500&staging_height_m=16&soil_bearing_kpa=150&wind_speed_m_s=44"
          "&seismic_zone_factor=0.16&num_columns=8&grade=25&hd_ratio=0.4").data.decode()
check("an M25 design carries the IS 3370 minimum-grade note", "IS 3370 (Part 1):2009" in h)
_st = CT.new_state()
_need, _cost, _out = CT._need_by_grade(_st, _st["plan"]["num_columns"], _st["plan"]["grade"], _st["plan"]["hd_ratio"])
_design_cost = CM.total_relative_cost(_out.concrete_volume_m3, _st["plan"]["grade"], _st["plan"]["num_columns"], _out.estimated_steel_kg)
check("cost to complete at the start equals the design page cost", abs(_cost - _design_cost) < 1e-3 * _design_cost)
CT.set_progress(_st, "foundation", 100); CT.set_progress(_st, "staging", 60)
_g = _st["plan"]["grade"]; CT.set_stock(_st, _g, 5)
_a = CT.analyse(_st)
check("a grade change uses the started grade left in store first",
      any(o["grade"] != _g and o["need"].get(str(_g), 0) > 4.9 for o in _a["options"]))

# --- tanks in a chain: a high feeder tank shares the storage of a lower end tank
CHAIN = """name,kind,lat,lon,population,ground_m,soil_type,storeys,growth_rate_pct,lpcd
Intake,source,27.180,88.515,,300,,,,
Hilltop,,27.190,88.500,9000,420,medium clay / silt,2,1.5,135
Valley,,27.215,88.500,7000,360,medium clay / silt,2,1.5,135
Riverside,,27.172,88.535,12000,330,medium clay / silt,2,1.5,135
"""
h = m.post("/regional", data={"csrf": "t", "zones": CHAIN}).data.decode()
check("plan explains the chain and the gravity main", "Tanks in a chain" in h and "gravity" in h and "feeder" in h)
check("end tank keeps less storage, the feeder holds the rest", "Tank 2 500 → <b>400 kL</b>" in h)
check("pipe table marks the gravity main", "gravity, all day" in h)
import regional_planner as RP
_z = RP.load_zones_from_text(CHAIN)
_b = min(RP.with_sharing(RP.plan(_z)), key=RP.total)
_need_total = sum(g["need_kl"] for g in _b["groups"])
_cap_total = sum(g["capacity_kl"] for g in _b["groups"])
check("sharing never lowers the total storage of the area", _cap_total >= _need_total)
h = c.get(DETAIL).data.decode()
check("3D view carries the measurements", '"dims"' in h and "inside diameter" in h and "staging" in h)

# --- area design: every tank together, recommended design, engineer's changes
m.post("/regional", data={"csrf": "t", "zones": CHAIN})
h = m.get("/regional").data.decode()
check("plan shows the recommended design for the whole area", "Recommended design for the whole area" in h)
h = m.get("/area-design").data.decode()
check("area design report shows all tanks in one 3D", "area3d" in h and "How the tanks compare" in h and h.count('id="tank') == 3)
check("area design report starts with the recommended designs", "Recommended design for the area" in h)
_area = A.load_area()
_rec2 = _area["plan_summary"]["items"][1]["rec"]
_n2 = 6 if _rec2["num_columns"] != 6 else 8
m.post("/area-design/choice", data={"csrf": "t", "tank": "2", "num_columns": str(_n2), "grade": "40", "hd_ratio": "0.5"})
h = m.get("/area-design").data.decode()
_ok = A.load_area().get("choices", {}).get("2")
check("engineer can change one tank and the report follows",
      (_ok and "Your design for the area" in h and "engineer's choice" in h) or (not _ok and "fails a check" in h))
m.post("/area-design/choice", data={"csrf": "t", "tank": "2", "reset": "1"})
check("a tank can go back to the recommended design", "2" not in A.load_area().get("choices", {}))
check("client cannot change the area design",
      client("client", "Client@123").post("/area-design/choice", data={"csrf": "t", "tank": "1", "num_columns": "8"}).status_code in (302, 403))
check("grades below M30 are refused for a tank", m.post("/area-design/choice", data={"csrf": "t", "tank": "1", "num_columns": "8", "grade": "25", "hd_ratio": "0.4"}).status_code == 302
      and "1" not in A.load_area().get("choices", {}))
import area_design as AD
_s = AD.lineup_scene([{"label": "T1", "site": _area["plan_summary"]["items"][0]["site"], "ground_m": 420, **_area["plan_summary"]["items"][0]["rec"]},
                      {"label": "T2", "site": _area["plan_summary"]["items"][1]["site"], "ground_m": 360, **_area["plan_summary"]["items"][1]["rec"]}])
_z = lambda name: min(q[2] for p in _s["parts"] if p["name"] == "Top dome" for poly in p["polys"] for q in poly)
check("3D lineup stands each tank on its own ground level", len([p for p in _s["parts"] if p["name"] == "Ground"]) == 2)

# --- the treatment plant: suggestion of the best place
_zs = [{"name": "A", "lat": 27.188, "lon": 88.498, "pop": 5000, "ground": 335, "storeys": 2},
       {"name": "B", "lat": 27.176, "lon": 88.532, "pop": 13000, "ground": 320, "storeys": 2}]
_cs = [{"lat": 27.18 + 0.004 * i, "lon": 88.50 + 0.004 * j, "ground": 300 + 10 * i} for i in range(5) for j in range(5)]
r = m.post("/api/suggest-source", data={"csrf": "t", "data": json.dumps({"zones": _zs, "candidates": _cs})})
_j = r.get_json()
check("plant suggestion gives up to three places with pipe length and lift", r.status_code == 200 and 1 <= len(_j["picks"]) <= 3
      and all("length_km" in p and "lift_m" in p for p in _j["picks"]))
check("a hilltop plant is not favoured just for standing high", _j["picks"][0]["ground"] < 340)
check("client cannot ask for a plant suggestion", c.post("/api/suggest-source", data={"csrf": "t", "data": "{}"}).status_code in (302, 403))
check("map page offers to find or suggest the treatment plant", b"Find treatment plants near the area" in m.get("/map").data)

# --- zone population: WorldPop 100 m grid, with the district average as fallback
import census_lookup as CL
_pts = [(27.183, 88.49), (27.183, 88.50), (27.193, 88.50), (27.193, 88.49)]
_e = CL.estimate_zone(_pts, 1.0, get=lambda u, t: {"status": "finished", "error": False, "data": {"total_population": 4321.0}})
check("zone population comes from the WorldPop grid when it answers", _e["source"] == "worldpop" and _e["population"] > 4321)
def _down(u, t):
    raise OSError("no internet")
_e = CL.estimate_zone(_pts, 1.0, get=_down)
check("zone population falls back to the district average without internet", _e.get("source") != "worldpop" and _e["population"] > 0
      and "could not be reached" in _e["note"])
check("map page can find the plant by name or locality", b"plant's name or locality" in m.get("/map").data)

print(f"\n{passed} passed, {failed} failed")
raise SystemExit(1 if failed else 0)
