"""Builds the historic-fire grids and the fire-recurrence probability model.

Inputs : data/fire_history.csv (FIRMS archive), data/fire_nrt.csv (hourly NRT log),
         data/blocks.geojson (for per-block planning stats and edge priorities)
Outputs: data/grids.bin + data/grids.json, data/block_risk.json, data/priority_edges.geojson

Grid: 0.00225 deg (~250 m) cells. A fire season runs Jul-Jun and is named by the year it ends
(season 2027 = Jul 2026 - Jun 2027, the coming dry season).
Target: P(>=1 VIIRS 375 m active-fire detection in the cell next season).
"""
import datetime as dt, json, math, os
import numpy as np
from common import BBOX, DATA, load_points

D = 0.00225
W, S, E, N = BBOX
NX, NY = int(math.ceil((E - W) / D)), int(math.ceil((N - S) / D))
HALF = {"M": 0.0045, "S": 0.0017, "N": 0.0017, "J": 0.0017}  # half pixel footprint (deg)


def season_of(date):
    y, m = int(date[:4]), int(date[5:7])
    return y + 1 if m >= 7 else y


def gauss(a, sigma):
    r = int(3 * sigma) or 1
    k = np.exp(-0.5 * (np.arange(-r, r + 1) / sigma) ** 2); k /= k.sum()
    a = np.apply_along_axis(lambda v: np.convolve(v, k, "same"), 0, a)
    return np.apply_along_axis(lambda v: np.convolve(v, k, "same"), 1, a)


def rasterize(pts, first, last):
    """burn[season, y, x] for VIIRS and MODIS separately, plus FRP max/mean (VIIRS)."""
    ns = last - first + 1
    bv = np.zeros((ns, NY, NX), bool); bm = np.zeros((ns, NY, NX), bool)
    fmax = np.zeros((NY, NX), np.float32); fsum = np.zeros((NY, NX), np.float32); fn = np.zeros((NY, NX), np.float32)
    for lat, lon, date, _t, sen, _c, frp, _dn in pts:
        s = season_of(date)
        if not first <= s <= last:
            continue
        h = HALF.get(sen, 0.0017)
        x0, x1 = int((lon - h - W) / D), int((lon + h - W) / D)
        y0, y1 = int((N - lat - h) / D), int((N - lat + h) / D)
        x0, y0 = max(x0, 0), max(y0, 0); x1, y1 = min(x1, NX - 1), min(y1, NY - 1)
        if x0 > x1 or y0 > y1:
            continue
        if sen == "M":
            bm[s - first, y0:y1 + 1, x0:x1 + 1] = True
        else:
            bv[s - first, y0:y1 + 1, x0:x1 + 1] = True
            sl = np.s_[y0:y1 + 1, x0:x1 + 1]
            fmax[sl] = np.maximum(fmax[sl], frp); fsum[sl] += frp; fn[sl] += 1
    return bv, bm, fmax, np.where(fn > 0, fsum / np.maximum(fn, 1), 0)


OK = []  # complete VIIRS seasons (set in main); incomplete ones are left out of features
HIST = ["local_freq", "landscape_freq_2km", "modis_freq", "burned_last", "seasons_since", "recent3"]
COVN = ["tree_cover", "grass_shrub", "cropland", "settlement_2km", "water", "slope", "elevation"]
COV = None   # static landscape predictors (n, cells) from covariates.bin, or None
USE_COV = [False]


def load_covariates():
    """Land cover + terrain from scripts/build_covariates.py, scaled to roughly 0-1."""
    meta_p, bin_p = os.path.join(DATA, "covariates.json"), os.path.join(DATA, "covariates.bin")
    if not os.path.exists(bin_p):
        return None
    m = json.load(open(meta_p))
    if (m["nx"], m["ny"]) != (NX, NY):
        print("covariates.bin is for another grid: rerun scripts/build_covariates.py"); return None
    a = np.fromfile(bin_p, np.uint8).reshape(len(m["order"]), NY, NX).astype(np.float32)
    L = dict(zip(m["order"], a))
    return np.stack([L["tree"] / 250, L["grass_shrub"] / 250, L["crop"] / 250,
                     gauss(L["built"] / 250, 8.0) * 10, L["water"] / 250,
                     L["slope"] / 5 / 20, L["elev"] * 4 / 500]).reshape(7, -1).T


def features(bv, bm, first, s):
    """Feature stack for predicting season s from every complete season before it."""
    past = bv[[t - first for t in OK if 2013 <= t < s]].astype(np.float32)
    freq = past.mean(0)
    mfreq = bm[2001 - first:2013 - first].mean(0).astype(np.float32)
    last = past[-1]
    ever = past.any(0)
    idx = np.where(ever, np.argmax(past[::-1], 0) + 1, 12)
    X = np.stack([
        gauss(freq, 1.0),           # local recurrence (VIIRS era)
        gauss(freq, 8.0),           # landscape fire-proneness (~2 km)
        gauss(mfreq, 2.0),          # long-term MODIS 2001-2012 frequency
        gauss(last, 1.0),           # burned last season (fuel consumed / regime)
        np.minimum(idx, 12) / 12.0, # seasons since last detection
        gauss(past[-3:].mean(0), 2.0),  # recent 3-season trend
    ]).reshape(6, -1).T
    return np.hstack([X, COV]) if USE_COV[0] else X


def fit_logit(X, y, iters=30, l2=1e-3):
    X = np.hstack([np.ones((len(X), 1)), X]); b = np.zeros(X.shape[1])
    for _ in range(iters):
        p = 1 / (1 + np.exp(-np.clip(X @ b, -30, 30)))
        g = X.T @ (p - y) + l2 * b
        H = (X * (p * (1 - p))[:, None]).T @ X + l2 * np.eye(len(b))
        step = np.linalg.solve(H, g); b -= step
        if np.abs(step).max() < 1e-7:
            break
    return b


def predict(b, X):
    return 1 / (1 + np.exp(-np.clip(b[0] + X @ b[1:], -30, 30)))


def auc(p, y):
    o = np.argsort(p); r = np.empty(len(p)); r[o] = np.arange(1, len(p) + 1)
    n1 = y.sum(); n0 = len(y) - n1
    return float((r[y == 1].sum() - n1 * (n1 + 1) / 2) / (n1 * n0))


def training_set(bv, bm, first, seasons, rng, per=40000):
    Xs, ys = [], []
    for s in seasons:
        X = features(bv, bm, first, s); y = bv[s - first].ravel().astype(float)
        i = rng.choice(len(y), min(per, len(y)), replace=False)
        Xs.append(X[i]); ys.append(y[i])
    return np.vstack(Xs), np.concatenate(ys)


# ---------- geometry helpers for block stats ----------
def rings(geom):
    polys = geom["coordinates"] if geom["type"] == "MultiPolygon" else [geom["coordinates"]]
    return polys


def poly_mask(polys):
    """Boolean grid mask of cells whose centre falls inside the (multi)polygon."""
    xs = W + (np.arange(NX) + 0.5) * D; ys = N - (np.arange(NY) + 0.5) * D
    allpts = np.array([p for poly in polys for p in poly[0]])
    ix0, ix1 = np.searchsorted(xs, allpts[:, 0].min()), np.searchsorted(xs, allpts[:, 0].max())
    iy0, iy1 = np.searchsorted(-ys, -allpts[:, 1].max()), np.searchsorted(-ys, -allpts[:, 1].min())
    m = np.zeros((NY, NX), bool)
    if ix1 <= ix0 or iy1 <= iy0:
        return m
    gx, gy = np.meshgrid(xs[ix0:ix1], ys[iy0:iy1])
    inside = np.zeros(gx.shape, bool)
    for poly in polys:
        for k, ring in enumerate(poly):
            r = np.asarray(ring); x1, y1 = r[:-1, 0], r[:-1, 1]; x2, y2 = r[1:, 0], r[1:, 1]
            cross = np.zeros(gx.shape, bool)
            for a, b_, c, d in zip(x1, y1, x2, y2):
                if a == c and b_ == d:
                    continue
                cond = (b_ > gy) != (d > gy)
                xi = a + (gy - b_) * (c - a) / ((d - b_) if d != b_ else 1e-12)
                cross ^= cond & (gx < xi)
            inside ^= cross  # holes toggle back out
    m[iy0:iy1, ix0:ix1] = inside
    return m


def cell_val(grid, lon, lat):
    x, y = int((lon - W) / D), int((N - lat) / D)
    return float(grid[y, x]) if 0 <= x < NX and 0 <= y < NY else 0.0


def edge_priorities(blocks, prob_out):
    """Split every block boundary into ~100 m pieces scored by fire pressure just outside it."""
    feats = []
    for f in blocks:
        code = f["properties"].get("code")
        for poly in rings(f["geometry"]):
            ring = poly[0]
            seg, cls_prev = [ring[0]], None
            for a, b in zip(ring[:-1], ring[1:]):
                L = math.hypot((b[0] - a[0]) * 110.2, (b[1] - a[1]) * 110.6) * 1000
                n = max(1, int(L // 100))
                for i in range(1, n + 1):
                    p = [a[0] + (b[0] - a[0]) * i / n, a[1] + (b[1] - a[1]) * i / n]
                    v = cell_val(prob_out, (seg[-1][0] + p[0]) / 2, (seg[-1][1] + p[1]) / 2)
                    c = 3 if v >= 0.6 else 2 if v >= 0.45 else 1
                    if cls_prev is not None and c != cls_prev and len(seg) > 1:
                        feats.append({"type": "Feature", "properties": {"block": code, "p": cls_prev},
                                      "geometry": {"type": "LineString", "coordinates": [[round(q, 6) for q in pt] for pt in seg]}})
                        seg = [seg[-1]]
                    cls_prev = c
                    seg.append(p)
            if len(seg) > 1:
                feats.append({"type": "Feature", "properties": {"block": code, "p": cls_prev},
                              "geometry": {"type": "LineString", "coordinates": [[round(q, 6) for q in pt] for pt in seg]}})
    return {"type": "FeatureCollection", "features": feats}


def main():
    pts = load_points(os.path.join(DATA, "fire_history.csv")) + load_points(os.path.join(DATA, "fire_nrt.csv"))
    today = dt.date.today()
    cur = today.year + 1 if today.month >= 7 else today.year   # season in progress / next
    first, last = 2001, cur
    bv, bm, fmax, fmean = rasterize(pts, first, last)
    rng = np.random.default_rng(7)
    # a season counts only if its VIIRS record is reasonably complete (FIRMS yearly archives
    # lag a year; scripts/backfill_api.py fills the gap when FIRMS_MAP_KEY is set)
    counts = {}
    for p in pts:
        if p[4] != "M":
            s = season_of(p[2]); counts[s] = counts.get(s, 0) + 1
    med = float(np.median([counts.get(s, 0) for s in range(2013, cur)]))
    OK[:] = [s for s in range(2013, cur) if counts.get(s, 0) >= 0.4 * med]
    missing = [s for s in range(2013, cur) if s not in OK]
    done = OK[-1]  # last complete season

    # validation: train on seasons before `done`, test on `done`; with landscape predictors and
    # without, keeping whichever predicts the held-out season better
    global COV
    COV = load_covariates()
    yv = bv[done - first].ravel().astype(float)
    tried = {}
    for use in ([False, True] if COV is not None else [False]):
        USE_COV[0] = use
        Xt, yt = training_set(bv, bm, first, [s for s in OK if 2018 <= s < done], np.random.default_rng(7))
        bb = fit_logit(Xt, yt)
        tried[use] = (auc(predict(bb, features(bv, bm, first, done)), yv), bb)
    USE_COV[0] = max(tried, key=lambda u: tried[u][0])
    b = tried[USE_COV[0]][1]
    pv = predict(b, features(bv, bm, first, done))
    top = pv >= np.quantile(pv, 0.9)
    metrics = {"validated_on_season": done, "auc": round(auc(pv, yv), 3),
               "auc_history_only": round(tried[False][0], 3),
               "auc_with_landscape": round(tried[True][0], 3) if True in tried else None,
               "landscape_used": USE_COV[0],
               "top10pct_capture": round(float(yv[top].sum() / max(yv.sum(), 1)), 3),
               "base_rate": round(float(yv.mean()), 4), "mean_pred": round(float(pv.mean()), 4),
               "burn_rate_top20": round(float(yv[pv >= np.quantile(pv, 0.8)].mean()), 3),
               "burn_rate_bottom20": round(float(yv[pv <= np.quantile(pv, 0.2)].mean()), 3),
               "burn_rate_high": round(float(yv[pv >= 0.5].mean()), 3) if (pv >= 0.5).any() else None,
               "burn_rate_low": round(float(yv[pv < 0.35].mean()), 3) if (pv < 0.35).any() else None}

    # final model on all complete seasons -> predict the coming season
    Xa, ya = training_set(bv, bm, first, [s for s in OK if s >= 2018], rng)
    b = fit_logit(Xa, ya)
    prob = predict(b, features(bv, bm, first, cur)).reshape(NY, NX)

    vseas = bv[2013 - first:cur - first]
    n_v = vseas.sum(0)
    allb = vseas.any(0) | bm[:2013 - first].any(0)
    n_all = n_v + bm[:2013 - first].sum(0)
    lastseas = np.zeros((NY, NX), np.uint8)
    for s in range(first, last + 1):
        lastseas[(bv[s - first] | bm[s - first])] = s - 2000
    this_season = bv[cur - first]
    # live check of the forecast on the season in progress (the forecast never saw it):
    # share of this season's burned cells that fall in the riskiest fifth of the land
    burned = this_season.ravel(); pr_flat = prob.ravel()
    q80 = float(np.quantile(pr_flat, 0.8))
    metrics["season_check"] = {"season": cur, "cells_burned": int(burned.sum()),
                               "pct_in_top20": round(float((pr_flat[burned] >= q80).mean() * 100), 1) if burned.sum() else None,
                               "pct_in_bottom40": round(float((pr_flat[burned] <= np.quantile(pr_flat, 0.4)).mean() * 100), 1) if burned.sum() else None}

    layers = {
        "prob": np.clip(np.round(prob * 250), 0, 250).astype(np.uint8),
        "last": lastseas,
        "count": np.minimum(n_all, 255).astype(np.uint8),
        "frpmax": np.minimum(np.round(fmax), 255).astype(np.uint8),
        "frpmean": np.minimum(np.round(fmean), 255).astype(np.uint8),
        "now": this_season.astype(np.uint8),
    }
    with open(os.path.join(DATA, "grids.bin"), "wb") as f:
        for k in layers:
            f.write(layers[k].tobytes())
    meta = {"bbox": [W, S, E, N], "cell": D, "nx": NX, "ny": NY, "order": list(layers),
            "season_now": cur, "seasons_viirs": [2013, done], "seasons_modis": [2001, 2012],
            "seasons_missing": missing, "metrics": metrics, "coef": [round(float(c), 4) for c in b],
            "features": ["intercept"] + HIST + (COVN if USE_COV[0] else []),
            "built": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%MZ"), "n_detections": len(pts)}

    bpath = os.path.join(DATA, "blocks.geojson")
    if os.path.exists(bpath):
        blocks = json.load(open(bpath, encoding="utf-8"))["features"]
        stats = {}
        for f in blocks:
            m = poly_mask(rings(f["geometry"]))
            if not m.any():
                continue
            p = prob[m]; code = f["properties"].get("code")
            stats[code] = {"p_mean": round(float(p.mean()), 3), "p_max": round(float(p.max()), 3),
                           "pct_high": round(float((p >= 0.5).mean() * 100), 1),
                           "burned_seasons_10y": int(bv[done - 9 - first:done - first + 1][:, m].any(1).sum()),
                           "pct_ever": round(float(allb[m].mean() * 100), 1),
                           "frp_max": round(float(fmax[m].max()), 1),
                           "now": int(this_season[m].sum())}
        json.dump(stats, open(os.path.join(DATA, "block_risk.json"), "w"), separators=(",", ":"))
        # pressure just outside a boundary: focal max of probability over ~500 m
        pr = prob.copy()
        for _ in range(2):
            pr = np.maximum.reduce([pr, np.roll(pr, 1, 0), np.roll(pr, -1, 0), np.roll(pr, 1, 1), np.roll(pr, -1, 1)])
        json.dump(edge_priorities(blocks, pr), open(os.path.join(DATA, "priority_edges.geojson"), "w"), separators=(",", ":"))
    json.dump(meta, open(os.path.join(DATA, "grids.json"), "w"), indent=1)
    print(json.dumps(metrics))


if __name__ == "__main__":
    main()
