"""Shared settings for the fire map pipeline (stdlib + numpy only).
The project comes from the PROJECT environment variable (a slug in projects.json; default buffalo)."""
import csv, io, json, os, urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROJECTS = json.load(open(os.path.join(ROOT, "projects.json"), encoding="utf-8"))
P = next(p for p in PROJECTS if p["slug"] == os.environ.get("PROJECT", "buffalo"))
DATA = os.path.join(ROOT, "data", P["slug"])
os.makedirs(DATA, exist_ok=True)

# Project block extent (from rb-core planning_block) + ~11 km buffer
BBOX = tuple(P["bbox"])  # west, south, east, north

FIELDS = ["lat", "lon", "date", "time", "sensor", "conf", "frp", "dn"]
SENSOR_CODE = {"MODIS": "M", "VIIRS_SNPP": "S", "VIIRS_NOAA20": "N", "VIIRS_NOAA21": "J"}


def in_bbox(lat, lon):
    w, s, e, n = BBOX
    return s <= lat <= n and w <= lon <= e


def fetch(url, timeout=180):
    req = urllib.request.Request(url, headers={"User-Agent": "fire-map-pipeline/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def keep(row, sensor):
    """Drop low-confidence detections and non-vegetation (static/offshore) sources."""
    t = row.get("type")
    if t not in (None, "", "0"):
        return False
    c = (row.get("confidence") or "").strip().lower()
    if sensor == "M":
        try:
            return int(c) >= 30
        except ValueError:
            return False
    return c not in ("l", "low")


def parse_csv(text, sensor):
    out = []
    for row in csv.DictReader(io.StringIO(text)):
        try:
            lat, lon = float(row["latitude"]), float(row["longitude"])
        except (KeyError, ValueError):
            continue
        if not in_bbox(lat, lon) or not keep(row, sensor):
            continue
        try:
            frp = round(float(row.get("frp") or 0), 1)
        except ValueError:
            frp = 0.0
        out.append([round(lat, 5), round(lon, 5), row["acq_date"], row["acq_time"].zfill(4),
                    sensor, (row.get("confidence") or "").strip()[:3], frp, row.get("daynight", "")])
    return out


def load_points(path):
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        r = csv.reader(f)
        next(r, None)
        return [[float(a), float(b), c, d, e, g, float(h), i] for a, b, c, d, e, g, h, i in r]


def save_points(path, pts):
    pts = sorted({(p[0], p[1], p[2], p[3], p[4]): p for p in pts}.values(), key=lambda p: (p[2], p[3]))
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(FIELDS)
        w.writerows(pts)
    return pts
