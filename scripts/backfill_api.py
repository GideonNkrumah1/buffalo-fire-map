"""Fills the gap between the last published FIRMS yearly archive and the hourly NRT log,
using the FIRMS area API. Needs a free MAP_KEY (https://firms.modaps.eosdis.nasa.gov/api/map_key/)
in the FIRMS_MAP_KEY environment variable / GitHub secret. Without it this script does nothing."""
import datetime as dt, os
from common import BBOX, DATA, fetch, load_points, parse_csv, save_points

SOURCES = {"VIIRS_NOAA20_NRT": "N", "VIIRS_NOAA21_NRT": "J", "VIIRS_SNPP_NRT": "S", "MODIS_NRT": "M"}


def main():
    key = os.environ.get("FIRMS_MAP_KEY", "").strip()
    if not key:
        print("FIRMS_MAP_KEY not set; skipping backfill"); return
    hist = os.path.join(DATA, "fire_history.csv")
    have = load_points(hist)
    last = max(p[2] for p in have)                       # last day covered by yearly archives
    marker = os.path.join(DATA, "backfill_until.txt")
    start = open(marker).read().strip() if os.path.exists(marker) else last
    day = dt.date.fromisoformat(start) + dt.timedelta(days=1)
    end = dt.date.today() - dt.timedelta(days=1)
    bbox = ",".join(str(v) for v in BBOX)
    new = []
    while day <= end:
        n = min(10, (end - day).days + 1)
        for src, code in SOURCES.items():
            url = f"https://firms.modaps.eosdis.nasa.gov/api/area/csv/{key}/{src}/{bbox}/{n}/{day.isoformat()}"
            try:
                new += parse_csv(fetch(url), code)
            except Exception as e:
                print("fail", src, day, type(e).__name__)
        day += dt.timedelta(days=n)
    save_points(os.path.join(DATA, "fire_nrt.csv"), load_points(os.path.join(DATA, "fire_nrt.csv")) + new)
    open(marker, "w").write(end.isoformat())
    print("backfilled", len(new), "detections up to", end)


if __name__ == "__main__":
    main()
