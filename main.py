from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from datetime import datetime
import pytz
import swisseph as swe
from geopy.geocoders import Nominatim
from timezonefinder import TimezoneFinder

app = FastAPI(title="KosmiK Pathfinder v6 Ephemeris Webhook")
geolocator = Nominatim(user_agent="kosmik_pathfinder_v6")
tf = TimezoneFinder()

SIGNS = ["Aries","Taurus","Gemini","Cancer","Leo","Virgo","Libra","Scorpio","Sagittarius","Capricorn","Aquarius","Pisces"]
LORDS = ["Mars","Venus","Mercury","Moon","Sun","Mercury","Venus","Mars","Jupiter","Saturn","Saturn","Jupiter"]
ELEMS = ["Fire","Earth","Air","Water"] * 3
NAKS = ["Ashwini","Bharani","Krittika","Rohini","Mrigashira","Ardra","Punarvasu","Pushya","Ashlesha",
        "Magha","Purva Phalguni","Uttara Phalguni","Hasta","Chitra","Swati","Vishakha","Anuradha","Jyeshtha",
        "Mula","Purva Ashadha","Uttara Ashadha","Shravana","Dhanishta","Shatabhisha","Purva Bhadrapada","Uttara Bhadrapada","Revati"]
PLANET_DOM = {
    "Sun": "4. Governance, Law, Defense & Public Administration",
    "Moon": "3. Medicine, Healthcare & Life Sciences",
    "Mars": "2. Technology, Engineering & Applied Sciences",
    "Mercury": "1. Finance, Banking, Risk & Economics",
    "Jupiter": "5. Education, Academia, Research & Advisory",
    "Venus": "7. Arts, Entertainment, Design & Luxury",
    "Saturn": "9. Agriculture, Earth Sciences, Real Estate & Manufacturing",
    "Rahu": "2. Technology, Engineering & Applied Sciences",
    "Ketu": "10. Occult Sciences, Spirituality & Transformation",
}

class BirthRequest(BaseModel):
    name: str
    dob: str          # YYYY-MM-DD
    tob: str          # HH:MM (24-hour)
    place: str        # City, State, Country

def varga(lon, v):
    s = int(lon // 30); d = lon % 30.0
    if v == 1: return s
    if v == 9: return int(lon // (30.0 / 9.0)) % 12
    if v == 10: return ((s if s % 2 == 0 else (s + 8) % 12) + int(d // 3.0)) % 12
    if v == 24: return ((4 if s % 2 == 0 else 3) + int(d // 1.25)) % 12

@app.post("/analyze")
def analyze_chart(req: BirthRequest):
    loc = geolocator.geocode(req.place, timeout=10)
    if not loc:
        raise HTTPException(status_code=400, detail=f"City not found: {req.place}")
    tz_name = tf.timezone_at(lat=loc.latitude, lng=loc.longitude) or "Asia/Kolkata"
    tz = pytz.timezone(tz_name)
    dt_local = tz.localize(datetime.strptime(f"{req.dob} {req.tob}", "%Y-%m-%d %H:%M"))
    dt_utc = dt_local.astimezone(pytz.UTC)
    jd = swe.julday(dt_utc.year, dt_utc.month, dt_utc.day, dt_utc.hour + dt_utc.minute/60.0)

    # Locked Rulebook Standard: True Chitrapaksha (Lahiri) + Mean Nodes
    swe.set_sid_mode(swe.SIDM_TRUE_CITRA)
    flags = swe.FLG_SWIEPH | swe.FLG_SIDEREAL
    cusps, ascmc = swe.houses_ex(jd, loc.latitude, loc.longitude, b'P', flags)
    asc = ascmc[0] % 360.0

    pids = {"Sun": swe.SUN, "Moon": swe.MOON, "Mars": swe.MARS, "Mercury": swe.MERCURY,
            "Jupiter": swe.JUPITER, "Venus": swe.VENUS, "Saturn": swe.SATURN, "Rahu": swe.MEAN_NODE}
    lons = {"Lagna": asc}
    for p, pid in pids.items():
        lons[p] = swe.calc_ut(jd, pid, flags)[0][0] % 360.0
    lons["Ketu"] = (lons["Rahu"] + 180.0) % 360.0

    # D-1, D-9, D-10, D-24 Core
    lag_d1, lag_d10, lag_d24 = varga(asc, 1), varga(asc, 10), varga(asc, 24)
    l10_d1 = LORDS[(lag_d1 + 9) % 12]
    l10_d10 = LORDS[(lag_d10 + 9) % 12]

    nak_i = int(lons[l10_d1] // (360.0 / 27.0))
    pada = int((lons[l10_d1] % (360.0 / 27.0)) // (360.0 / 108.0)) + 1
    d9_10l = varga(lons[l10_d1], 9)

    # Jaimini 8-Karaka AmK (Sun-Saturn + Reverse Rahu)
    k_list = [((lons[p] % 30.0), p) for p in ["Sun","Moon","Mars","Mercury","Jupiter","Venus","Saturn"]]
    k_list.append((30.0 - (lons["Rahu"] % 30.0), "Rahu"))
    k_list.sort(reverse=True)
    amk = k_list[1][1]
    amk_nak = NAKS[int(lons[amk] // (360.0 / 27.0))]
    amk_pada = int((lons[amk] % (360.0 / 27.0)) // (360.0 / 108.0)) + 1
    amk_d9 = SIGNS[varga(lons[amk], 9)]

    return {
        "d1_summary": f"{SIGNS[lag_d1]} / 10L {l10_d1}",
        "d9_summary": f"{NAKS[nak_i]} P{pada} · {SIGNS[d9_10l]} ({ELEMS[d9_10l]})",
        "d10_summary": f"{SIGNS[lag_d10]} / 10L {l10_d10}",
        "d24_lagna": SIGNS[lag_d24],
        "amk_summary": f"{amk} ({amk_nak} P{amk_pada} · {amk_d9})",
        "primary_domain": PLANET_DOM[l10_d10],
        "secondary_domain": PLANET_DOM[amk],
        "work_form": "Hybrid (Job + Advisory)" if l10_d1 != l10_d10 else "Salaried Service / Institutional",
        "audit_flag": "AUTO-COMPUTED (v6): Verify BTR if D-10 Lagna near 3° boundary."
    }
