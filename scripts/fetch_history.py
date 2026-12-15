"""One-off (or yearly): pull NASA FIRMS yearly country archives for the project's countries,
clip to the project area and write data/<project>/fire_history.csv. Keyless public files."""
import os, sys
from common import DATA, P, fetch, load_points, parse_csv, save_points

SOURCES = [  # (folder, file prefix, sensor code, first year)
    ("modis", "modis", "M", 2000),
    ("viirs-snpp", "viirs-snpp", "S", 2012),
    ("viirs-jpss1", "viirs-jpss1", "N", 2018),   # NOAA-20 (NOAA-21 has no country archive yet)
]


def main(last_year, only=None):
    path = os.path.join(DATA, "fire_history.csv")
    pts = load_points(path)  # merge with what is already there
    for folder, prefix, code, first in SOURCES:
        if only and code not in only:
            continue
        for y in range(first, last_year + 1):
            for country in P["countries"]:
                url = f"https://firms.modaps.eosdis.nasa.gov/data/country/{folder}/{y}/{prefix}_{y}_{country}.csv"
                try:
                    rows = parse_csv(fetch(url), code)
                except Exception as e:  # year not published for this sensor
                    print("skip", folder, y, country, type(e).__name__, flush=True)
                    continue
                pts += rows
                print(folder, y, country, len(rows), flush=True)
    os.makedirs(DATA, exist_ok=True)
    pts = save_points(path, pts)
    print("total", len(pts))


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 2026, sys.argv[2] if len(sys.argv) > 2 else None)
