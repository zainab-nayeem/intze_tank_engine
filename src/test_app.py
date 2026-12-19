"""Automated checks for the web app: logins, role permissions, input checks and a
scan that no page points to an outside website.  Run:  python test_app.py"""
import re
import app as A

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
r = c.post("/regional", data={"csrf": "t", "zones": A.DEMO_ZONES_CSV})
check("regional plans demo zones", b"Cheapest arrangement" in r.data)
check("regional shows the pumping network", b"Pumping mains from" in r.data and b"pump head" in r.data)
check("regional works out staging from ground levels", b"residual head" in r.data)
r = c.post("/regional", data={"csrf": "t", "zones": "name,lat\nX,abc"})
check("regional survives bad CSV", r.status_code == 200 and b"Could not read" in r.data)
r = c.post("/regional", data={"csrf": "bad", "zones": A.DEMO_ZONES_CSV})
check("regional POST needs CSRF token", r.status_code in (400, 403))

# --- role limits on actions
cl = client("client", "Client@123")
check("client cannot log progress (needs 'log')", cl.post("/progress", data={"csrf": "t"}).status_code in (302, 403))
sm = client("manager", "Manager@123")
check("signed-out POST without token is refused", client().post("/progress", data={}).status_code == 400)

# --- no outside links or GitHub text in any page
map_page = c.get("/map").data
pages = [c.get("/design").data, c.get(DETAIL).data, c.post("/regional", data={"csrf": "t", "zones": A.DEMO_ZONES_CSV}).data,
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
h = m.get("/advice").data.decode()
check("advice shows before and after 3D", "Before and after" in h and "view_after" in h)
m.post("/site-data", data={"csrf": "t", "capacity_liters": "650000"})
st = CT.load_state()
check("capacity change is logged as a demand revision", st["log"][-1]["type"] == "demand")
h = m.get("/advice").data.decode()
check("advice after demand revision checks the built foundation", "Built foundation is too small" in h)
h = m.get("/site-desk?member=wall&dia=12&dia=16").data.decode()
check("bar substitution lists options for the wall", "mm² needed" in h and "each face" in h)
h = m.get("/site-desk?member=column&dia=10").data.decode()
check("bar substitution refuses 10 mm column bars", "at least 12 mm" in h)
m.post("/progress", data={"csrf": "t", "stage": "wall", "percent": "10"})
m.post("/site-data", data={"csrf": "t", "capacity_liters": "700000"})
check("demand change refused once the wall has started", CT.load_state()["log"][-1]["type"] == "refused")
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
r = c.post("/regional", data={"csrf": "t", "zones": csv_from_map})
check("zones drawn on the map plan into tanks", b"Cheapest arrangement" in r.data and b"<polygon" in r.data)

# --- the 3D viewer is the project's own small script, not a third-party library
js = client("client", "Client@123").get("/static/tank3d.js").data
check("3D viewer script is served", js.startswith(b"/*") and b"TankViewer" in js)
check("3D viewer has no third-party licence text", all(w not in js.lower() for w in (b"copyright", b"license", b"github")))
check("3D viewer is small (own code)", len(js) < 12000)

print(f"\n{passed} passed, {failed} failed")
raise SystemExit(1 if failed else 0)
