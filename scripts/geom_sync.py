"""Keeps the project layers in data/*.geojson in step with Chameleon (rb-core), fetching only what changed.

Chameleon is reachable only through Claude's connector, so a Claude scheduled task drives this script.
Every query below returns ONE cell of JSON; save that cell, exactly as returned, to the named file in work/.

  python scripts/geom_sync.py fp-sql           -> work/fp.sql        (run it, save cell to work/fp.json)
  python scripts/geom_sync.py diff             -> prints NO_CHANGE, or writes work/ids_*.sql
                                                  (run each, save cells to work/ids_*.json)
  python scripts/geom_sync.py plan             -> prints NO_CHANGE, APPLY_ONLY (only deletions),
                                                  or writes work/fetch.sql with __K__ placeholder
                                                  (run it with __K__ = 0, 1, 2 ... saving work/fetch_K.json,
                                                  until the cell is null)
  python scripts/geom_sync.py apply            -> updates data/*.geojson + data/geom_state.json, prints a summary
  python scripts/geom_sync.py init <chunk_dir> -> builds data/geom_state.json from a full TSV export

A feature's fingerprint is md5(md5(base64 TWKB) || attrs json). Features are grouped into buckets by layer and
the first hex digit of their id; a bucket's fingerprint is md5 of "id:fp" joined by "," in byte order of id.
"""
import ast, base64, glob, hashlib, json, os, sys
from common import DATA, P, ROOT
from build_geometry import twkb

WORK = os.path.join(ROOT, "work", P["slug"])
STATE = os.path.join(DATA, "geom_state.json")
NAMES = {"block": "blocks", "subcomp": "subcompartments", "firebreak": "firebreaks", "road": "roads",
         "unplantable": "unplantable"}
PROJECT = P["id"]

U = f"""WITH p AS (SELECT '{PROJECT}'::uuid AS pid),
u AS (
 SELECT 'block' l, b.id::text id, json_build_object('code',b.code,'name',b.name,'status',b.status,'ha',round(b.area_hectares::numeric,2))::text a, replace(encode(ST_AsTWKB(b.geometry,6),'base64'),E'\\n','') g FROM planning_block b,p WHERE b.project_id=p.pid AND b.is_deleted=false AND b.geometry IS NOT NULL
 UNION ALL SELECT 'subcomp', s.id::text, json_build_object('code',s.code,'status',s.status,'ha',round(s.area_hectares::numeric,2),'planted',s.planting_date,'plan_yr',s.planned_planting_year,'lease',s.lease_id,'tenure',s.reserve_or_leased)::text, replace(encode(ST_AsTWKB(s.geometry,6),'base64'),E'\\n','') FROM compartment_subcompartment s,p WHERE s.project_id=p.pid AND s.is_deleted=false AND s.geometry IS NOT NULL
 UNION ALL SELECT 'firebreak', f.id::text, json_build_object('code',f.code,'planted',f.planted,'width_m',f.width_m,'km',round(f.length_km::numeric,3),'ha',round(f.area_ha::numeric,2))::text, replace(encode(ST_AsTWKB(f.geometry,6),'base64'),E'\\n','') FROM firebreak_firebreak f,p WHERE f.project_id=p.pid AND f.is_deleted=false AND f.geometry IS NOT NULL
 UNION ALL SELECT 'road', r.id::text, json_build_object('code',r.code,'class',r.road_class,'status',r.status,'managed',r.managed_by,'km',round(r.length_km::numeric,3),'built',r.build_year)::text, replace(encode(ST_AsTWKB(r.geometry,6),'base64'),E'\\n','') FROM road_road r,p WHERE r.project_id=p.pid AND r.is_deleted=false AND r.geometry IS NOT NULL
 UNION ALL SELECT 'unplantable', a.id::text, json_build_object('code',a.code,'cat',a.sub_category,'ha',round(a.area_hectares::numeric,2))::text, replace(encode(ST_AsTWKB(a.geometry,6),'base64'),E'\\n','') FROM unplantablearea_unplantablearea a,p WHERE a.project_id=p.pid AND a.is_deleted=false AND a.geometry IS NOT NULL
),
v AS (SELECT l, id, l||':'||left(id,1) bk, md5(md5(g)||a) h FROM u)"""


def fp(m, a):
    return hashlib.md5((m + a).encode()).hexdigest()


def bucket_hash(items):
    return hashlib.md5(",".join(f"{i}:{h}" for i, h in sorted(items, key=lambda t: t[0].encode())).encode()).hexdigest()


def load_state():
    return json.load(open(STATE)) if os.path.exists(STATE) else {}


def buckets(state):
    out = {}
    for fid, (l, h) in state.items():
        out.setdefault(f"{l}:{fid[0]}", []).append((fid, h))
    return {k: bucket_hash(v) for k, v in out.items()}


def cell(path):
    """Reads a saved query cell. Tolerates a cell saved with or without surrounding quotes / as null."""
    if not os.path.exists(path):
        return None
    txt = open(path, encoding="utf-8").read().strip()
    if not txt or txt in ("null", "None"):
        return None
    try:
        v = json.loads(txt)
    except ValueError:  # the connector may display the cell Python-style ({'a': 'b'})
        v = ast.literal_eval(txt)
    if isinstance(v, str):
        v = json.loads(v)
    return v


def write(name, sql):
    os.makedirs(WORK, exist_ok=True)
    open(os.path.join(WORK, name), "w", encoding="utf-8").write(sql)


def cmd_fp_sql():
    for f in glob.glob(os.path.join(WORK, "*")):
        os.remove(f)
    write("fp.sql", U + """
SELECT json_object_agg(bk, bh) FROM (SELECT bk, md5(string_agg(id||':'||h, ',' ORDER BY id COLLATE "C")) bh FROM v GROUP BY bk) t""")
    print("work/fp.sql")


def changed_buckets():
    live = cell(os.path.join(WORK, "fp.json")) or {}
    have = buckets(load_state())
    return sorted(k for k in set(live) | set(have) if live.get(k) != have.get(k)), live


def cmd_diff():
    ch, live = changed_buckets()
    if not live:
        sys.exit("fp.json is empty or missing: the fingerprint query did not run or returned nothing. Stop.")
    if not ch:
        print("NO_CHANGE"); return
    if not load_state() or len(ch) > 40:  # first load or most of the project changed: fetch whole buckets
        json.dump({"need": [], "gone": [], "buckets": ch}, open(os.path.join(WORK, "plan.json"), "w"))
        write_fetch("bk IN (" + ",".join("'" + k + "'" for k in ch) + ")")
        print(f"FETCH (whole buckets: {len(ch)}) -> skip ids and plan; run work/fetch.sql for __K__ = 0,1,2,... "
              f"saving work/fetch_K.json until the cell is null, then apply")
        return
    groups = [ch[i:i + 8] for i in range(0, len(ch), 8)]
    for n, g in enumerate(groups):
        lst = ",".join("'" + k + "'" for k in g)
        write(f"ids_{n}.sql", U + f"""
SELECT json_object_agg(left(id,8), left(h,8)) FROM v WHERE bk IN ({lst})""")
    print(f"CHANGED buckets: {len(ch)} -> run work/ids_0.sql .. ids_{len(groups) - 1}.sql")


def cmd_plan():
    ch, _ = changed_buckets()
    if not ch:
        print("NO_CHANGE"); return
    state = load_state()
    live = {}  # id prefix (8 hex) -> feature fingerprint prefix (8 hex)
    for f in sorted(glob.glob(os.path.join(WORK, "ids_*.json"))):
        live.update(cell(f) or {})
    if len(glob.glob(os.path.join(WORK, "ids_*.json"))) < len(glob.glob(os.path.join(WORK, "ids_*.sql"))):
        sys.exit("Some ids_N.json are missing: run every work/ids_N.sql and save each cell. Stop.")
    chs = set(ch)
    old = {fid[:8]: fid for fid, (l, _) in state.items() if f"{l}:{fid[0]}" in chs}
    need = sorted(p for p, h in live.items() if p not in old or state[old[p]][1][:8] != h)
    gone = sorted(fid for p, fid in old.items() if p not in live)
    json.dump({"need": need, "gone": gone}, open(os.path.join(WORK, "plan.json"), "w"))
    if not need:
        print(f"APPLY_ONLY: {len(gone)} removed"); return
    write_fetch("left(id,8) IN (" + ",".join("'" + i + "'" for i in need) + ")")
    print(f"FETCH: {len(need)} new/changed, {len(gone)} removed -> run work/fetch.sql for __K__ = 0,1,2,... "
          f"saving work/fetch_K.json until the cell is null")


def cmd_bulk():
    """Full reload of every feature (first load of a project): no fingerprint step needed."""
    for f in glob.glob(os.path.join(WORK, "*")):
        os.remove(f)
    allb = [f"{l}:{h}" for l in NAMES for h in "0123456789abcdef"]
    write("plan.json", json.dumps({"need": [], "gone": [], "buckets": allb}))
    write_fetch("true")
    print("FETCH (everything) -> run work/fetch.sql for __K__ = 0,1,2,... saving work/fetch_K.json until the cell "
          "is null, then apply")


def write_fetch(where):
    write("fetch.sql", U + f""",
w AS (SELECT l, id, md5(g) m, a, g FROM v JOIN u USING (l, id) WHERE {where}),
c AS (SELECT *, floor(sum(length(g)+length(a)+80) OVER (ORDER BY l, id COLLATE "C") / 30000)::int k FROM w)
SELECT json_agg(json_build_array(l, id, m, a, g) ORDER BY l, id COLLATE "C") FROM c WHERE k = __K__""")


def cmd_apply():
    plan = json.load(open(os.path.join(WORK, "plan.json")))
    rows = {}
    for f in sorted(glob.glob(os.path.join(WORK, "fetch_*.json"))):
        for l, fid, m, a, g in cell(f) or []:
            if hashlib.md5(g.encode()).hexdigest() != m:
                sys.exit(f"Geometry for {fid} in {os.path.basename(f)} does not match its checksum; it was not saved "
                         f"exactly. Re-run that chunk and save the cell unchanged. Nothing was written.")
            rows[fid] = (l, m, a, g)
    got = {fid[:8] for fid in rows}
    missing = [p for p in plan["need"] if p not in got]
    if missing:
        sys.exit(f"{len(missing)} features missing from fetch_*.json (e.g. {missing[0]}). Run the remaining "
                 f"fetch chunks. Nothing was written.")
    state = load_state()
    if plan.get("buckets"):  # whole-bucket fetch: anything in those buckets that did not come back is gone
        bks = set(plan["buckets"])
        plan["gone"] = [fid for fid, (l, _) in state.items() if f"{l}:{fid[0]}" in bks and fid not in rows]
    empty = {"type": "FeatureCollection", "features": []}
    layers = {l: json.load(open(p, encoding="utf-8")) if os.path.exists(p := os.path.join(DATA, n + ".geojson"))
              else dict(empty, features=[]) for l, n in NAMES.items()}
    index = {l: {f["id"]: i for i, f in enumerate(fc["features"])} for l, fc in layers.items()}
    counts = {}
    drop = set(plan["gone"]) | {fid for fid in rows if fid in state and state[fid][0] != rows[fid][0]}
    for fid in drop:
        l = state[fid][0]
        if fid in index[l]:
            layers[l]["features"][index[l][fid]] = None
        if fid in plan["gone"]:
            counts.setdefault(l, [0, 0, 0])[2] += 1
            state.pop(fid, None)
    for fid, (l, m, a, g) in rows.items():
        feat = {"type": "Feature", "id": fid, "properties": {k: v for k, v in json.loads(a).items() if v is not None},
                "geometry": twkb(base64.b64decode(g))}
        c = counts.setdefault(l, [0, 0, 0])
        if fid in index[l] and fid not in drop:
            layers[l]["features"][index[l][fid]] = feat; c[1] += 1
        else:
            layers[l]["features"].append(feat); c[0] += 1
        state[fid] = [l, fp(m, a)]
    for l, fc in layers.items():
        fc["features"] = [f for f in fc["features"] if f is not None]
        if l in counts or not os.path.exists(os.path.join(DATA, NAMES[l] + ".geojson")):
            json.dump(fc, open(os.path.join(DATA, NAMES[l] + ".geojson"), "w"), separators=(",", ":"))
    json.dump(state, open(STATE, "w"), separators=(",", ":"), sort_keys=True)
    live = cell(os.path.join(WORK, "fp.json")) or {}
    still = sorted(k for k in set(live) | set(buckets(state)) if live.get(k) != buckets(state).get(k))
    parts = [f"{NAMES[l]}: {a} added, {u} changed, {d} removed" for l, (a, u, d) in sorted(counts.items())]
    print("SUMMARY: " + ("; ".join(parts) or "no feature changes"))
    if still:
        print(f"WARNING: {len(still)} buckets still differ from Chameleon ({', '.join(still[:5])}); "
              f"the next run will try again.")


def cmd_init(src):
    state = {}
    for fn in sorted(glob.glob(os.path.join(src, "chunk_*.tsv"))):
        for line in open(fn, encoding="utf-8"):
            parts = [p.strip() for p in line.rstrip("\r\n").split("\t")]
            if len(parts) == 5 and hashlib.md5(parts[4].encode()).hexdigest() == parts[2]:
                state[parts[1]] = [parts[0], fp(parts[2], parts[3])]
    json.dump(state, open(STATE, "w"), separators=(",", ":"), sort_keys=True)
    print(len(state), "features in state")


if __name__ == "__main__":
    c = sys.argv[1]
    {"fp-sql": cmd_fp_sql, "diff": cmd_diff, "plan": cmd_plan, "apply": cmd_apply, "bulk": cmd_bulk}.get(c, lambda: cmd_init(sys.argv[2]))()
