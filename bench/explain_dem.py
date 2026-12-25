"""Describe the TIFF layout of every USGS DEM version (classic TIFF only): first-IFD position, tile size, compression,
predictor, sample format. Writes results/raw/real_dem_layout.json; used to explain the DEM sharing result."""

import json
import struct

import common

TAGS = {256: "width", 258: "bits_per_sample", 259: "compression", 317: "predictor", 322: "tile_width", 323: "tile_length", 339: "sample_format"}


def ifd(data: bytes) -> dict:
    bo = "<" if data[:2] == b"II" else ">"
    if struct.unpack(bo + "H", data[2:4])[0] != 42:
        return {"format": "not classic TIFF"}
    off = struct.unpack(bo + "I", data[4:8])[0]
    n = struct.unpack(bo + "H", data[off : off + 2])[0]
    out = {"first_ifd_offset": off}
    for i in range(n):
        e = data[off + 2 + 12 * i : off + 14 + 12 * i]
        tag, typ, _ = struct.unpack(bo + "HHI", e[:8])
        if tag in TAGS:
            out[TAGS[tag]] = struct.unpack(bo + ("H" if typ == 3 else "I"), e[8 : 10 if typ == 3 else 12])[0]
    return out


def main():
    d = common.DATA / "real_usgs_dem"
    desc = json.loads((d / "corpus.json").read_text())
    rows = []
    for f in desc["files"]:
        data = (d / f["file"]).read_bytes()
        rows.append({"name": f["name"], "size": f["size"], "sha256": f["sha256"], **ifd(data)})
    common.dump_json(common.RAW / "real_dem_layout.json", {"files": rows})
    for r in rows:
        print(r["name"], r["size"], r.get("first_ifd_offset"), r.get("tile_width"), r.get("compression"), r.get("predictor"))


if __name__ == "__main__":
    main()
