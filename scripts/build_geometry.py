"""Turns the rb-core export (TSV: layer, id, md5(base64 TWKB), attrs json, base64 TWKB)
into per-layer GeoJSON in data/. Verifies every geometry against its md5."""
import base64, glob, hashlib, json, os, sys
from common import DATA


def varint(buf, i):
    r = s = 0
    while True:
        b = buf[i]; i += 1
        r |= (b & 0x7F) << s; s += 7
        if not b & 0x80:
            return r, i


def zz(n):
    return (n >> 1) ^ -(n & 1)


def twkb(buf):
    t = buf[0] & 0x0F; scale = 10 ** zz(buf[0] >> 4); meta = buf[1]; i = 2
    if meta & 0x10:
        return None
    if meta & 0x08:
        i += 1
    if meta & 0x02:
        _, i = varint(buf, i)
    if meta & 0x01:
        for _ in range(4):
            _, i = varint(buf, i)
    st = [0, 0]

    def pts(i, closed):
        n, i = varint(buf, i); out = []
        for _ in range(n):
            dx, i = varint(buf, i); dy, i = varint(buf, i)
            st[0] += zz(dx); st[1] += zz(dy)
            out.append([round(st[0] / scale, 7), round(st[1] / scale, 7)])
        if closed and out and out[0] != out[-1]:
            out.append(out[0])
        return out, i

    def poly(i):
        nr, i = varint(buf, i); rs = []
        for _ in range(nr):
            r, i = pts(i, True); rs.append(r)
        return rs, i

    if t == 2:
        c, i = pts(i, False); return {"type": "LineString", "coordinates": c}
    if t == 3:
        c, i = poly(i); return {"type": "Polygon", "coordinates": c}
    n, i = varint(buf, i)
    if meta & 0x04:
        for _ in range(n):
            _, i = varint(buf, i)
    parts = []
    for _ in range(n):
        if t == 5:
            c, i = pts(i, False)
        else:
            c, i = poly(i)
        parts.append(c)
    return {"type": "MultiLineString" if t == 5 else "MultiPolygon", "coordinates": parts}


def main(src):
    layers, bad, seen = {}, [], set()
    for fn in sorted(glob.glob(os.path.join(src, "chunk_*.tsv"))):
        for ln, line in enumerate(open(fn, encoding="utf-8"), 1):
            line = line.rstrip("\r\n")
            if not line.strip():
                continue
            parts = line.split("\t")
            if len(parts) != 5:
                bad.append((fn, ln, "fields")); continue
            l, fid, m, a, g = (p.strip() for p in parts)
            if hashlib.md5(g.encode()).hexdigest() != m:
                bad.append((os.path.basename(fn), ln, l, fid)); continue
            if fid in seen:
                continue
            seen.add(fid)
            geom = twkb(base64.b64decode(g))
            if geom is None:
                continue
            props = {k: v for k, v in json.loads(a).items() if v is not None}
            layers.setdefault(l, []).append({"type": "Feature", "id": fid, "properties": props, "geometry": geom})
    names = {"block": "blocks", "subcomp": "subcompartments", "firebreak": "firebreaks", "road": "roads", "unplantable": "unplantable"}
    for l, feats in layers.items():
        json.dump({"type": "FeatureCollection", "features": feats},
                  open(os.path.join(DATA, names[l] + ".geojson"), "w"), separators=(",", ":"))
        print(l, len(feats))
    print("bad rows:", len(bad))
    for b in bad:
        print("  ", b)


if __name__ == "__main__":
    main(sys.argv[1])
