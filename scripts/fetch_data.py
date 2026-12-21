"""ดึงจุดความร้อน NASA FIRMS (7 วัน) และค่าสถานี Air4Thai เฉพาะกรอบภาคเหนือ
แล้วเขียนเป็นไฟล์ JSON ให้แผนที่อ่าน (รันโดย GitHub Actions)

ต้องมีตัวแปรแวดล้อม FIRMS_KEY (ตั้งใน GitHub > Settings > Secrets and variables > Actions)
ใช้เฉพาะไลบรารีมาตรฐานของ Python ไม่ต้องติดตั้งอะไรเพิ่ม
"""
import csv
import io
import json
import os
import sys
import time
import urllib.request
from datetime import datetime, timezone

BBOX = (97.3, 14.9, 101.9, 20.6)  # W, S, E, N ครอบ 17 จังหวัดภาคเหนือ
DAYS = 7
SOURCES = ["VIIRS_SNPP_NRT", "VIIRS_NOAA20_NRT", "VIIRS_NOAA21_NRT", "MODIS_NRT"]
AIR4THAI = [
    "http://air4thai.pcd.go.th/services/getNewAQI_JSON.php",
    "https://air4thai.com/forweb/getAQI_JSON.php",
]
OUT = os.path.join(os.path.dirname(__file__), "..", "data")
UA = {"User-Agent": "north-fire-map/1.0 (GitHub Actions)"}


def get(url, tries=3, timeout=60):
    last = None
    for k in range(tries):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(5 * (k + 1))
    raise last


def in_box(lat, lon):
    return BBOX[0] <= lon <= BBOX[2] and BBOX[1] <= lat <= BBOX[3]


def fetch_firms(key):
    pts, bad = [], []
    for s in SOURCES:
        url = (f"https://firms.modaps.eosdis.nasa.gov/api/area/csv/{key}/{s}/"
               f"{','.join(map(str, BBOX))}/{DAYS}")
        try:
            txt = get(url).decode("utf-8", "replace")
            if "latitude" not in txt[:200].lower():
                raise RuntimeError(txt[:120])
            for row in csv.DictReader(io.StringIO(txt)):
                lat, lon = float(row["latitude"]), float(row["longitude"])
                if not in_box(lat, lon):
                    continue
                pts.append([
                    round(lat, 5), round(lon, 5), row.get("acq_date", ""),
                    row.get("acq_time", "").zfill(4), round(float(row.get("frp") or 0), 1),
                    row.get("confidence", ""), row.get("daynight", ""), s.replace("_NRT", ""),
                ])
        except Exception as e:  # noqa: BLE001
            bad.append(f"{s}: {e}")
            print("WARN", s, e, file=sys.stderr)
    return pts, bad


PUBLIC = {
    "VIIRS_SNPP": "suomi-npp-viirs-c2/csv/SUOMI_VIIRS_C2",
    "VIIRS_NOAA20": "noaa-20-viirs-c2/csv/J1_VIIRS_C2",
    "VIIRS_NOAA21": "noaa-21-viirs-c2/csv/J2_VIIRS_C2",
    "MODIS": "modis-c6.1/csv/MODIS_C6_1",
}


def fetch_public():
    """สำรอง: ไฟล์สาธารณะ FIRMS ภูมิภาคเอเชียตะวันออกเฉียงใต้ 7 วัน (ไม่ต้องใช้ key)"""
    pts, bad = [], []
    for s, p in PUBLIC.items():
        url = f"https://firms.modaps.eosdis.nasa.gov/data/active_fire/{p}_SouthEast_Asia_7d.csv"
        try:
            txt = get(url, timeout=120).decode("utf-8", "replace")
            n = 0
            for row in csv.DictReader(io.StringIO(txt)):
                lat, lon = float(row["latitude"]), float(row["longitude"])
                if not in_box(lat, lon):
                    continue
                n += 1
                pts.append([
                    round(lat, 5), round(lon, 5), row.get("acq_date", ""),
                    row.get("acq_time", "").zfill(4), round(float(row.get("frp") or 0), 1),
                    row.get("confidence", ""), row.get("daynight", ""), s,
                ])
            print(f"public {s}: {n} จุดในกรอบภาคเหนือ")
        except Exception as e:  # noqa: BLE001
            bad.append(f"{s}(public): {e}")
            print("WARN public", s, e, file=sys.stderr)
    return pts, bad


def fetch_air4thai():
    for u in AIR4THAI:
        try:
            j = json.loads(get(u))
            st = []
            for s in j.get("stations", []):
                try:
                    lat, lon = float(s["lat"]), float(s["long"])
                except Exception:  # noqa: BLE001
                    continue
                if 14 <= lat <= 21.3 and 96.5 <= lon <= 102.5:
                    st.append({k: s.get(k) for k in ("stationID", "nameTH", "nameEN", "areaTH", "lat", "long", "AQILast")})
            if st:
                return {"stations": st, "updated": datetime.now(timezone.utc).isoformat()}
        except Exception as e:  # noqa: BLE001
            print("WARN air4thai", u, e, file=sys.stderr)
    return None


def write_archive(pts):
    """เก็บจุดความร้อนแยกไฟล์รายวัน data/archive/YYYY-MM-DD.csv (รวมของเดิม ไม่ซ้ำ)"""
    arch = os.path.join(OUT, "archive")
    os.makedirs(arch, exist_ok=True)
    by_day = {}
    for p in pts:
        by_day.setdefault(p[2], []).append(p)
    hdr = ["latitude", "longitude", "acq_date", "acq_time", "frp", "confidence", "daynight", "source"]
    for day, rows in by_day.items():
        if not day:
            continue
        fn = os.path.join(arch, f"{day}.csv")
        seen, keep = set(), []
        if os.path.exists(fn):
            with open(fn, encoding="utf-8") as f:
                for r in csv.reader(f):
                    if r and r[0] != "latitude":
                        seen.add(tuple(r[:4] + r[7:8]))
                        keep.append(r)
        for r in rows:
            r = [str(x) for x in r]
            k = tuple(r[:4] + r[7:8])
            if k not in seen:
                seen.add(k)
                keep.append(r)
        keep.sort(key=lambda r: (r[3], r[0]))
        with open(fn, "w", encoding="utf-8", newline="") as f:
            w = csv.writer(f)
            w.writerow(hdr)
            w.writerows(keep)


def main():
    os.makedirs(OUT, exist_ok=True)
    key = os.environ.get("FIRMS_KEY", "").strip()
    pts, bad, src = [], [], ""
    if key:
        pts, bad = fetch_firms(key)
        src = "FIRMS API"
        if bad:
            print("FIRMS API มีปัญหา:", " | ".join(bad), file=sys.stderr)
    else:
        print("ไม่พบ FIRMS_KEY — ใช้ไฟล์สาธารณะแทน", file=sys.stderr)
    if not key or len(bad) == len(SOURCES):
        pts, bad2 = fetch_public()
        src = "FIRMS public files"
        if not pts and len(bad2) == len(PUBLIC):
            sys.exit("ดึง FIRMS ไม่ได้ทั้ง API และไฟล์สาธารณะ: " + " | ".join(bad + bad2))
        bad = bad2
    now = datetime.now(timezone.utc).isoformat()
    with open(os.path.join(OUT, "hotspots.json"), "w", encoding="utf-8") as f:
        json.dump({"updated": now, "days": DAYS, "bbox": BBOX, "source": src, "bad": bad, "pts": pts}, f,
                  ensure_ascii=False, separators=(",", ":"))
    print(f"hotspots: {len(pts)} จุด จาก {src} (ล้มเหลว {len(bad)} แหล่ง)")
    a = fetch_air4thai()
    if a:
        with open(os.path.join(OUT, "air4thai.json"), "w", encoding="utf-8") as f:
            json.dump(a, f, ensure_ascii=False, separators=(",", ":"))
        print(f"air4thai: {len(a['stations'])} สถานี")
    if os.environ.get("WRITE_ARCHIVE") == "1":
        write_archive(pts)
        print("archive: เขียนแล้ว")


if __name__ == "__main__":
    main()
