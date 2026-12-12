from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from datetime import datetime, timedelta
import pytz
import swisseph as swe
from geopy.geocoders import Nominatim
from timezonefinder import TimezoneFinder

app = FastAPI(title="KosmiK Pathfinder v8 Ephemeris & Vimshottari Webhook")
geolocator = Nominatim(user_agent="kosmik_pathfinder_v8")
tf = TimezoneFinder()

SIGNS = ["Aries","Taurus","Gemini","Cancer","Leo","Virgo","Libra","Scorpio","Sagittarius","Capricorn","Aquarius","Pisces"]
LORDS = ["Mars","Venus","Mercury","Moon","Sun","Mercury","Venus","Mars","Jupiter","Saturn","Saturn","Jupiter"]
ELEMS = ["Fire","Earth","Air","Water"] * 3
NAKS = ["Ashwini","Bharani","Krittika","Rohini","Mrigashira","Ardra","Punarvasu","Pushya","Ashlesha",
        "Magha","Purva Phalguni","Uttara Phalguni","Hasta","Chitra","Swati","Vishakha","Anuradha","Jyeshtha",
        "Mula","Purva Ashadha","Uttara Ashadha","Shravana","Dhanishta","Shatabhisha","Purva Bhadrapada","Uttara Bhadrapada","Revati"]
VIM_ORDER = ["Ketu", "Venus", "Sun", "Moon", "Mars", "Rahu", "Jupiter", "Saturn", "Mercury"]
VIM_YEARS = {"Ketu": 7, "Venus": 20, "Sun": 6, "Moon": 10, "Mars": 7, "Rahu": 18, "Jupiter": 16, "Saturn": 19, "Mercury": 17}
DAYS_PER_YEAR = 365.2425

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

def compute_vimshottari(moon_lon_sid, birth_dt_naive, target_dt_naive):
    nak_span = 360.0 / 27.0
    nak_idx = int(moon_lon_sid // nak_span)
    rem_frac = 1.0 - ((moon_lon_sid % nak_span) / nak_span)
    start_idx = nak_idx % 9

    cur = birth_dt_naive
    md_list = []
    for k in range(10):
        lord = VIM_ORDER[(start_idx + k) % 9]
        yrs = VIM_YEARS[lord] * (rem_frac if k == 0 else 1.0)
        end = cur + timedelta(days=yrs * DAYS_PER_YEAR)
        md_list.append((lord, cur, end))
        cur = end

    md_lord, md_s, md_e = next(((l, s, e) for l, s, e in md_list if s <= target_dt_naive < e), md_list[-1])
    full_md_start = (md_e - timedelta(days=VIM_YEARS[md_lord] * DAYS_PER_YEAR)) if md_s == birth_dt_naive else md_s

    def subdivide(p_lord, p_start, p_end):
        p_idx = VIM_ORDER.index(p_lord)
        total_days = (p_end - p_start).total_seconds() / 86400.0
        c = p_start
        for k in range(9):
            l = VIM_ORDER[(p_idx + k) % 9]
            e = c + timedelta(days=total_days * (VIM_YEARS[l] / 120.0))
            if c <= target_dt_naive < e or k == 8:
                return l, c, e
            c = e

    ad_lord, ad_s, ad_e = subdivide(md_lord, full_md_start, md_e)
    pd_lord, pd_s, pd_e = subdivide(ad_lord, ad_s, ad_e)
    sd_lord, sd_s, sd_e = subdivide(pd_lord, pd_s, pd_e)

    fmt = lambda d: d.strftime("%Y-%m-%d")
    return (
        f"MD: {md_lord} ({fmt(md_s)}–{fmt(md_e)}) | "
        f"AD: {ad_lord} ({fmt(ad_s)}–{fmt(ad_e)}) | "
        f"PD: {pd_lord} ({fmt(pd_s)}–{fmt(pd_e)}) | "
        f"SD: {sd_lord} ({fmt(sd_s)}–{fmt(sd_e)})"
    )

@app.post("/analyze")
def analyze_chart(req: BirthRequest):
    loc = geolocator.geocode(req.place, timeout=10)
    if not loc:
        raise HTTPException(status_code=400, detail=f"City not found: {req.place}")
    tz_name = tf.timezone_at(lat=loc.latitude, lng=loc.longitude) or "Asia/Kolkata"
    tz = pytz.timezone(tz_name)
    birth_naive = datetime.strptime(f"{req.dob} {req.tob}", "%Y-%m-%d %H:%M")
    dt_utc = tz.localize(birth_naive).astimezone(pytz.UTC)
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

    # 4-Chart Core (D-1, D-9, D-10, D-24)
    lag_d1, lag_d10, lag_d24 = varga(asc, 1), varga(asc, 10), varga(asc, 24)
    l10_d1 = LORDS[(lag_d1 + 9) % 12]
    l10_d10 = LORDS[(lag_d10 + 9) % 12]

    nak_i = int(lons[l10_d1] // (360.0 / 27.0))
    pada = int((lons[l10_d1] % (360.0 / 27.0)) // (360.0 / 108.0)) + 1
    d9_10l = varga(lons[l10_d1], 9)

    # Jaimini 8-Karaka AmK
    k_list = [((lons[p] % 30.0), p) for p in ["Sun","Moon","Mars","Mercury","Jupiter","Venus","Saturn"]]
    k_list.append((30.0 - (lons["Rahu"] % 30.0), "Rahu"))
    k_list.sort(reverse=True)
    amk = k_list[1][1]
    amk_nak = NAKS[int(lons[amk] // (360.0 / 27.0))]
    amk_pada = int((lons[amk] % (360.0 / 27.0)) // (360.0 / 108.0)) + 1
    amk_d9 = SIGNS[varga(lons[amk], 9)]

    # Current Vimshottari MD / AD / PD / SD as of today
    vim_str = compute_vimshottari(lons["Moon"], birth_naive, datetime.now())

    return {
        "d1_summary": f"{SIGNS[lag_d1]} / 10L {l10_d1}",
        "d9_summary": f"{NAKS[nak_i]} P{pada} · {SIGNS[d9_10l]} ({ELEMS[d9_10l]})",
        "d10_summary": f"{SIGNS[lag_d10]} / 10L {l10_d10}",
        "d24_lagna": SIGNS[lag_d24],
        "amk_summary": f"{amk} ({amk_nak} P{amk_pada} · {amk_d9})",
        "primary_domain": PLANET_DOM[l10_d10],
        "secondary_domain": PLANET_DOM[amk],
        "work_form": "Hybrid (Job + Advisory)" if l10_d1 != l10_d10 else "Salaried Service / Institutional",
        "audit_flag": "AUTO-COMPUTED (v8): Verify BTR if D-10 Lagna near 3° boundary.",
        "vimshottari_current": vim_str
    }
