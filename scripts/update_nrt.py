"""Hourly: pull NASA FIRMS near-real-time active fires (MODIS Aqua/Terra, VIIRS S-NPP,
NOAA-20, NOAA-21), keep the Buffalo area, append to data/fire_nrt.csv and write
data/live.json (last 7 days, tagged with the block each detection falls in or near)."""
import datetime as dt, json, math, os
from common import DATA, fetch, parse_csv, load_points, save_points

BASE = "https://firms.modaps.eosdis.nasa.gov/data/active_fire"
FEEDS = [
    ("M", f"{BASE}/modis-c6.1/csv/MODIS_C6_1_Northern_and_Central_Africa_7d.csv"),
    ("S", f"{BASE}/suomi-npp-viirs-c2/csv/SUOMI_VIIRS_C2_Northern_and_Central_Africa_7d.csv"),
    ("N", f"{BASE}/noaa-20-viirs-c2/csv/J1_VIIRS_C2_Northern_and_Central_Africa_7d.csv"),
    ("J", f"{BASE}/noaa-21-viirs-c2/csv/J2_VIIRS_C2_Northern_and_Central_Africa_7d.csv"),
]


def inside(lon, lat, geom):
    polys = geom["coordinates"] if geom["type"] == "MultiPolygon" else [geom["coordinates"]]
    for poly in polys:
        hit = False
        for ring in poly:
            for (x1, y1), (x2, y2) in zip(ring[:-1], ring[1:]):
                if (y1 > lat) != (y2 > lat) and lon < x1 + (lat - y1) * (x2 - x1) / (y2 - y1):
                    hit = not hit
        if hit:
            return True
    return False


def nearest_km(lon, lat, geom):
    best = 1e9
    polys = geom["coordinates"] if geom["type"] == "MultiPolygon" else [geom["coordinates"]]
    for poly in polys:
        for x, y in poly[0][::3]:
            best = min(best, math.hypot((x - lon) * 110.2, (y - lat) * 110.6))
    return best


def main():
    status, new = {}, []
    for code, url in FEEDS:
        try:
            rows = parse_csv(fetch(url), code); new += rows; status[code] = len(rows)
        except Exception as e:
            status[code] = f"error: {type(e).__name__}"
    path = os.path.join(DATA, "fire_nrt.csv")
    allp = save_points(path, load_points(path) + new)

    blocks = []
    bp = os.path.join(DATA, "blocks.geojson")
    if os.path.exists(bp):
        for f in json.load(open(bp, encoding="utf-8"))["features"]:
            xs = [c[0] for poly in (f["geometry"]["coordinates"]) for c in poly[0]]
            ys = [c[1] for poly in (f["geometry"]["coordinates"]) for c in poly[0]]
            blocks.append((f["properties"].get("code"), f["geometry"], min(xs), min(ys), max(xs), max(ys)))

    cutoff = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=7)).strftime("%Y-%m-%d")
    live = []
    for lat, lon, date, t, sen, conf, frp, dn in allp:
        if date < cutoff:
            continue
        blk, dist = None, None
        for code, g, x0, y0, x1, y1 in blocks:
            if x0 - 0.03 <= lon <= x1 + 0.03 and y0 - 0.03 <= lat <= y1 + 0.03:
                if x0 <= lon <= x1 and y0 <= lat <= y1 and inside(lon, lat, g):
                    blk, dist = code, 0.0; break
                d = nearest_km(lon, lat, g)
                if d <= 3 and (dist is None or d < dist):
                    blk, dist = code, round(d, 2)
        live.append([lat, lon, date, t, sen, conf, frp, dn, blk, dist])
    out = {"updated": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%MZ"), "feeds": status,
           "fields": ["lat", "lon", "date", "time", "sensor", "conf", "frp", "dn", "block", "km"], "points": live}
    json.dump(out, open(os.path.join(DATA, "live.json"), "w"), separators=(",", ":"))
    print(out["updated"], status, len(live), "points in last 7 days")


if __name__ == "__main__":
    main()
