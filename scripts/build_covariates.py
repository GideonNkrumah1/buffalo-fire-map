"""Static landscape predictors on the model grid, built once per project (rerun if the bbox changes).

Sources (public, no key):
  ESA WorldCover 2021 v200, 10 m land cover   s3://esa-worldcover (eu-central-1)
  Copernicus DEM GLO-30, 30 m elevation         s3://copernicus-dem-30m
Both are cloud-optimised GeoTIFFs, so only the project's window is read, at ~50 m.

Output: data/<slug>/covariates.bin (uint8 layers, same 0.00225 deg grid as grids.bin)
        data/<slug>/covariates.json (layer order and scaling)
Needs rasterio (pip install rasterio); the hourly workflow does not.
"""
import json, math, os
import numpy as np
import rasterio
from rasterio.enums import Resampling
from rasterio.windows import from_bounds
from common import BBOX, DATA, P

D = 0.00225
SUB = 5                      # 5 x 5 sub-cells of ~50 m per model cell
d = D / SUB
W, S, E, N = BBOX
NX, NY = int(math.ceil((E - W) / D)), int(math.ceil((N - S) / D))
E2, S2 = W + NX * D, N - NY * D          # grid edges snapped to whole cells
FX, FY = NX * SUB, NY * SUB


def mosaic(tiles, resampling, nodata):
    """Read every tile's part of the project grid into one fine array."""
    out = np.full((FY, FX), nodata, np.float32)
    for url, (tw, ts, te, tn) in tiles:
        iw, ie, is_, in_ = max(W, tw), min(E2, te), max(S2, ts), min(N, tn)
        if iw >= ie or is_ >= in_:
            continue
        x0, x1 = round((iw - W) / d), round((ie - W) / d)
        y0, y1 = round((N - in_) / d), round((N - is_) / d)
        if x1 <= x0 or y1 <= y0:
            continue
        try:
            with rasterio.open(url) as src:
                win = from_bounds(W + x0 * d, N - y1 * d, W + x1 * d, N - y0 * d, src.transform)
                a = src.read(1, window=win, out_shape=(y1 - y0, x1 - x0), resampling=resampling, boundless=True, fill_value=nodata)
        except rasterio.errors.RasterioIOError:
            print("  missing tile (sea?)", url.rsplit("/", 1)[-1]); continue
        out[y0:y1, x0:x1] = a
        print("  read", url.rsplit("/", 1)[-1], a.shape)
    return out


def worldcover_tiles():
    t = []
    for la in range(int(math.floor(S2 / 3)) * 3, int(math.ceil(N / 3)) * 3, 3):
        for lo in range(int(math.floor(W / 3)) * 3, int(math.ceil(E2 / 3)) * 3, 3):
            name = f"{'N' if la >= 0 else 'S'}{abs(la):02d}{'E' if lo >= 0 else 'W'}{abs(lo):03d}"
            t.append((f"/vsicurl/https://esa-worldcover.s3.eu-central-1.amazonaws.com/v200/2021/map/ESA_WorldCover_10m_2021_v200_{name}_Map.tif",
                      (lo, la, lo + 3, la + 3)))
    return t


def dem_tiles():
    t = []
    for la in range(int(math.floor(S2)), int(math.ceil(N))):
        for lo in range(int(math.floor(W)), int(math.ceil(E2))):
            name = f"{'N' if la >= 0 else 'S'}{abs(la):02d}_00_{'E' if lo >= 0 else 'W'}{abs(lo):03d}_00"
            t.append((f"/vsicurl/https://copernicus-dem-30m.s3.amazonaws.com/Copernicus_DSM_COG_10_{name}_DEM/Copernicus_DSM_COG_10_{name}_DEM.tif",
                      (lo, la, lo + 1, la + 1)))
    return t


def block_mean(a):
    return a.reshape(NY, SUB, NX, SUB).mean((1, 3))


def main():
    os.environ.setdefault("GDAL_DISABLE_READDIR_ON_OPEN", "EMPTY_DIR")
    print(P["slug"], NX, "x", NY)
    lc = mosaic(worldcover_tiles(), Resampling.nearest, 0)
    frac = lambda *codes: block_mean(np.isin(lc, codes).astype(np.float32))
    tree, grass, crop, built, water = frac(10), frac(20, 30), frac(40), frac(50), frac(80, 90, 95)

    dem = mosaic(dem_tiles(), Resampling.bilinear, 0)
    lat = N - (np.arange(FY) + 0.5) * d
    dy = d * 110574.0; dx = d * 111320.0 * np.cos(np.radians(lat))[:, None]
    gy, gx = np.gradient(dem)
    slope = np.degrees(np.arctan(np.hypot(gx / dx, gy / dy)))
    slope_c, elev_c = block_mean(slope), block_mean(dem)

    layers = {"tree": tree * 250, "grass_shrub": grass * 250, "crop": crop * 250, "built": built * 250,
              "water": water * 250, "slope": slope_c * 5, "elev": elev_c / 4}
    with open(os.path.join(DATA, "covariates.bin"), "wb") as f:
        for k, v in layers.items():
            f.write(np.clip(np.round(v), 0, 255).astype(np.uint8).tobytes())
    json.dump({"nx": NX, "ny": NY, "cell": D, "bbox": [W, S, E, N], "order": list(layers),
               "scale": {"tree": "fraction*250", "grass_shrub": "fraction*250", "crop": "fraction*250",
                         "built": "fraction*250", "water": "fraction*250", "slope": "degrees*5", "elev": "metres/4"},
               "sources": ["ESA WorldCover 2021 v200 (10 m)", "Copernicus DEM GLO-30"]},
              open(os.path.join(DATA, "covariates.json"), "w"), indent=1)
    print({k: round(float(v.mean()), 1) for k, v in layers.items()})


if __name__ == "__main__":
    main()
