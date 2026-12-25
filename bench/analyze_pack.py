"""Tables and macros for the packed-layout and extended-corpus results (called from analyze.py)."""

import json
from collections import defaultdict

import numpy as np

import common
from stats_extra import direction_neutral, stratified_perm_test

MIB = 2**20
CORPUS_LABEL = {"synthetic": "Synthetic (6 seeds)", "real_usgs_dem": "USGS DEM (raster)", "real_usgs_lpc": "USGS lidar (LAZ)",
                "real_nist_cad_ext": "NIST CAD, extracted", "real_ne": "Natural Earth"}
CORPUS_TAG = {"synthetic": "Syn", "real_usgs_dem": "Dem", "real_usgs_lpc": "Lpc", "real_nist_cad_ext": "Nist", "real_ne": "Ne"}
STRAT_TAG = {"whole": "Whole", "fixed-8k": "FixedEight", "cdcm-8k": "CdcmEight", "fastcdc-8k": "FastcdcEight", "fixed-64k": "FixedSixtyFour", "cdcm-64k": "CdcmSixtyFour"}
EXT = [("dem", "real_usgs_dem", "USGS DEM (raster)"), ("lpc", "real_usgs_lpc", "USGS lidar (LAZ)"), ("nistext", "real_nist_cad_ext", "NIST CAD, extracted"),
       ("nistzip", "real_nist_cad_zip", "NIST CAD, ZIP")]


def _f(x, d=2):
    return f"{x:.{d}f}"


def _sg(x, d=2):
    return ("$+$" if x >= 0 else "$-$") + f"{abs(x):.{d}f}"


def _ci_txt(m, lo, hi, d=1):
    return f"{_sg(m, d)} [{_sg(lo, d)}, {_sg(hi, d)}]"


def layout_tables(rd, write_tex, tex_escape, NUM, M):
    rows = []
    for name in ("pack_layout_trials.csv", "pack_layout_real_trials.csv"):
        try:
            rows += rd(name)
        except FileNotFoundError:
            pass
    if not rows:
        return
    for r in rows:
        r["group"] = "synthetic" if str(r["corpus"]).startswith("seed_") else r["corpus"]
        lg = r["logical_bytes"]
        r["stored"] = lg / r["physical_bytes_data"]
        r["alloc"] = lg / r["allocated_bytes_data"]
        r["alloc_total"] = lg / r["allocated_bytes_total"]
        r["alloc_rounded"] = lg / (r["chunk_alloc_rounded_bytes"] + r["manifest_alloc_bytes"]) if r["layout"] == "file" else float("nan")
        r["meta_per_chunk"] = r["index_bytes"] / r["unique_chunks"] if r["unique_chunks"] else float("nan")
        r["ingest_mibs"] = lg / MIB / r["ingest_wall_s"]
        r["read_mibs"] = lg / MIB / r["retrieve_warm_verify_wall_s"]
        r["read_nov_mibs"] = lg / MIB / r["retrieve_warm_noverify_wall_s"]
        r["uncached_mibs"] = lg / MIB / r["retrieve_uncached_verify_wall_s"]
        r["scrub_mibs"] = r["scrub_bytes"] / MIB / r["scrub_wall_s"]
    loads = [r["loadavg_1m_start"] for r in rows] + [r["loadavg_1m_end"] for r in rows]
    quiet = sum(int(r["quiet"]) for r in rows)
    out = {"trials": len(rows), "quiet_trials": quiet, "load_min": min(loads), "load_med": float(np.median(loads)), "load_max": max(loads)}
    for g, nm in (("synthetic", "Syn"), ("real", "Real")):
        sel = [r for r in rows if (r["group"] == "synthetic") == (g == "synthetic")]
        if sel:
            ld = [r["loadavg_1m_start"] for r in sel] + [r["loadavg_1m_end"] for r in sel]
            M[f"Pack{nm}Trials"], M[f"Pack{nm}Quiet"] = str(len(sel)), str(sum(int(r["quiet"]) for r in sel))
            M[f"Pack{nm}LoadMin"], M[f"Pack{nm}LoadMax"] = f"{min(ld):.0f}", f"{max(ld):.0f}"
    M.update({"PackTrials": str(len(rows)), "PackQuietTrials": str(quiet), "PackLoadMin": f"{min(loads):.0f}", "PackLoadMed": f"{np.median(loads):.0f}",
              "PackLoadMax": f"{max(loads):.0f}"})
    t = [r"\begin{tabular}{lllrrrrrrrr}", r"\toprule",
         r"Corpus & Chunker & Layout & Stored & Alloc. & Alloc.+cat. & Meta B/chunk & Files & Ingest MiB/s & Read MiB/s & Scrub MiB/s\\", r"\midrule"]
    groups = [g for g in CORPUS_LABEL if any(r["group"] == g for r in rows)]
    cell = {}
    for g in groups:
        strats = [s for s in STRAT_TAG if any(r["group"] == g and r["strategy"] == s for r in rows)]
        for st in strats:
            for lay in ("file", "pack"):
                sel = [r for r in rows if r["group"] == g and r["strategy"] == st and r["layout"] == lay]
                if not sel:
                    continue
                med = {k: float(np.median([r[k] for r in sel])) for k in ("stored", "alloc", "alloc_total", "alloc_rounded", "meta_per_chunk", "store_files", "ingest_mibs",
                                                                           "read_mibs", "read_nov_mibs", "uncached_mibs", "scrub_mibs", "range_warm_verify_p50_us", "db_alloc_bytes")}
                cell[(g, st, lay)] = med
                t.append(" & ".join([CORPUS_LABEL[g], tex_escape(st), lay, _f(med["stored"], 3), _f(med["alloc"], 3), _f(med["alloc_total"], 3), _f(med["meta_per_chunk"], 0),
                                     f"{med['store_files']:.0f}", _f(med["ingest_mibs"], 0), _f(med["read_mibs"], 0), _f(med["scrub_mibs"], 0)]) + r"\\")
                tag = CORPUS_TAG[g] + STRAT_TAG[st] + ("File" if lay == "file" else "Pack")
                M[f"Lay{tag}Stored"], M[f"Lay{tag}Alloc"], M[f"Lay{tag}AllocCat"] = _f(med["stored"], 3), _f(med["alloc"], 3), _f(med["alloc_total"], 3)
                M[f"Lay{tag}Meta"], M[f"Lay{tag}Files"] = _f(med["meta_per_chunk"], 0), f"{med['store_files']:.0f}"
                M[f"Lay{tag}Ingest"], M[f"Lay{tag}Read"], M[f"Lay{tag}Scrub"] = _f(med["ingest_mibs"], 0), _f(med["read_mibs"], 0), _f(med["scrub_mibs"], 0)
                M[f"Lay{tag}RangeUs"] = _f(med["range_warm_verify_p50_us"], 0)
        t.append(r"\midrule")
    t[-1] = r"\bottomrule"
    t.append(r"\end{tabular}")
    write_tex("table_pack_layout.tex", "\n".join(t))
    syn = [r for r in rows if r["group"] == "synthetic"]
    pt = [r"\begin{tabular}{lrrrr}", r"\toprule", r"Chunker & $\Delta$ alloc.\ ratio & Ingest (\%) & Warm read (\%) & Scrub (\%)\\", r"\midrule"]
    paired = {}
    for st in [s for s in STRAT_TAG if any(r["strategy"] == s for r in syn)]:
        by = defaultdict(dict)
        for lay in ("file", "pack"):
            for seed in sorted({int(r["seed"]) for r in syn}):
                v = [r for r in syn if r["strategy"] == st and r["layout"] == lay and int(r["seed"]) == seed]
                if v:
                    by[lay][seed] = {k: float(np.median([x[k] for x in v])) for k in ("alloc", "ingest_mibs", "read_mibs", "scrub_mibs")}
        seeds = sorted(set(by["file"]) & set(by["pack"]))
        if len(seeds) < 2:
            continue
        d_alloc = common.t_ci([by["pack"][s]["alloc"] - by["file"][s]["alloc"] for s in seeds])
        rel = {k: common.t_ci([100 * (by["pack"][s][k] / by["file"][s][k] - 1) for s in seeds]) for k in ("ingest_mibs", "read_mibs", "scrub_mibs")}
        paired[st] = {"alloc": d_alloc, **rel, "seeds": len(seeds)}
        pt.append(" & ".join([tex_escape(st), _ci_txt(*d_alloc, d=3)] + [_ci_txt(*rel[k], d=0) for k in ("ingest_mibs", "read_mibs", "scrub_mibs")]) + r"\\")
        tag = STRAT_TAG[st]
        M[f"PackPaired{tag}Alloc"] = _sg(d_alloc[0], 3)
        for k, nm in (("ingest_mibs", "Ingest"), ("read_mibs", "Read"), ("scrub_mibs", "Scrub")):
            M[f"PackPaired{tag}{nm}"] = f"{rel[k][0]:+.0f}".replace("+", "$+$").replace("-", "$-$")
            M[f"PackPaired{tag}{nm}Lo"], M[f"PackPaired{tag}{nm}Hi"] = (f"{x:+.0f}".replace("+", "$+$").replace("-", "$-$") for x in rel[k][1:])
    pt += [r"\bottomrule", r"\end{tabular}"]
    write_tex("table_pack_paired.tex", "\n".join(pt))
    out["cells"] = {f"{g}|{st}|{lay}": v for (g, st, lay), v in cell.items()}
    out["paired_synthetic"] = paired
    NUM["pack_layout"] = out


def model_check(NUM, M):
    p = common.RAW / "pack_summary.json"
    if not p.exists():
        return
    S = json.loads(p.read_text())
    mc = S.get("model_check")
    if mc:
        M["PackModelCases"] = str(mc["cases"])
        M["PackModelEqual"] = "all" if mc["apparent_all_equal"] else "not all"
        M["PackAllocExcessMin"], M["PackAllocExcessMax"] = f"{mc['alloc_excess_pct_min']:.1f}", f"{mc['alloc_excess_pct_max']:.1f}"
        NUM["pack_model_check"] = {k: v for k, v in mc.items() if k != "rows"}
    ll = S.get("leakage_load")
    if ll:
        M["PackLeakLoadMin"], M["PackLeakLoadMax"] = f"{ll['min']:.0f}", f"{ll['max']:.0f}"


def integrity_tables(rd, write_tex, tex_escape, NUM, M):
    try:
        c = rd("pack_corruption.csv")
        ir = rd("pack_interrupted.csv")
    except FileNotFoundError:
        return
    t = [r"\begin{tabular}{lllrrrrr}", r"\toprule", r"Layout & Chunker & Flipped region & Flips & Detected on read & Read correct & Silent if verify off & Detected by scrub\\", r"\midrule"]
    for r in c:
        t.append(" & ".join([r["layout"], tex_escape(r["strategy"]), r["region"]] + [str(int(r[k])) for k in ("trials", "detected_on_read", "read_ok",
                                                                                                           "silent_wrong_bytes_without_verify", "detected_by_scrub")]) + r"\\")
    t += [r"\bottomrule", r"\end{tabular}"]
    write_tex("table_pack_corruption.tex", "\n".join(t))
    for lay in ("file", "pack"):
        for reg in ("payload", "header"):
            sel = [r for r in c if r["layout"] == lay and r["region"] == reg]
            if not sel:
                continue
            tag = ("File" if lay == "file" else "Pack") + reg.capitalize()
            for k, nm in (("trials", "N"), ("detected_on_read", "Read"), ("read_ok", "ReadOk"), ("silent_wrong_bytes_without_verify", "Silent"), ("detected_by_scrub", "Scrub")):
                M[f"PCorr{tag}{nm}"] = str(int(sum(r[k] for r in sel)))
    hdr = [r for r in c if r["region"] == "header"]
    if hdr:
        M["PCorrHeaderAfterMean"] = f"{sum(r['records_unparseable_after'] for r in hdr) / sum(r['trials'] for r in hdr):.0f}"
    for lay in ("file", "pack"):
        sel = [r for r in ir if r["layout"] == lay]
        tag = "File" if lay == "file" else "Pack"
        M[f"PInt{tag}Cases"] = str(len(sel))
        M[f"PInt{tag}Visible"] = str(int(sum(r["asset_visible_after_crash"] for r in sel if r["point"] != "after_commit")))
        M[f"PInt{tag}Ok"] = str(int(sum(r["final_read_ok"] for r in sel)))
        M[f"PInt{tag}Kills"] = str(sum(1 for r in sel if r["mode"] == "os_exit"))
    pk = [r for r in ir if r["layout"] == "pack" and r["mode"] in ("os_exit", "inject") and r["tail_bytes_truncated"] != ""]
    M["PIntPackMaxTruncKiB"] = f"{max(float(r['tail_bytes_truncated']) for r in pk) / 1024:.1f}" if pk else "0"
    M["PIntPackResidual"] = str(int(sum(float(r["bytes_after_recover_minus_base"]) for r in ir if r["layout"] == "pack" and r["mode"] == "inject" and r["asset_visible_after_crash"] == 0)))
    M["PIntFileResidual"] = str(int(sum(float(r["bytes_after_recover_minus_base"]) for r in ir if r["layout"] == "file" and r["mode"] == "inject" and r["asset_visible_after_crash"] == 0)))
    torn = [r for r in ir if r["mode"] == "torn_record"]
    if torn:
        M["PIntTornTrunc"], M["PIntTornOk"] = str(int(torn[0]["tail_bytes_truncated"])), "correct" if int(torn[0]["final_read_ok"]) else "incorrect"
    NUM["pack_integrity"] = {"corruption": c, "interrupted_cases": len(ir)}


def leakage_tables(rd, write_tex, tex_escape, NUM, M):
    try:
        pr = rd("pack_leakage_probes.csv")
        stor = rd("pack_leakage_storage.csv")
    except FileNotFoundError:
        return
    from run_security import auc

    rng = np.random.default_rng(5)
    N = 5000
    tags = {"global+hidden": "Hidden", "global+constant-work": "Constant", "tenant-scoped": "Tenant"}
    t = [r"\begin{tabular}{llrrrrrr}", r"\toprule", r"& & \multicolumn{2}{c}{1st probe} & \multicolumn{2}{c}{2nd tenant} & &\\", r"\cmidrule(lr){3-4}\cmidrule(lr){5-6}",
         r"Configuration & Layout & AUC / $A^{\ast}$ & $p$ & AUC / $A^{\ast}$ & $p$ & Median ms (present / absent) & Phys.\ / logical\\", r"\midrule"]
    L = {}
    for cfg in tags:
        for lay in ("file", "pack"):
            sel = [p for p in pr if p["config"] == cfg and p["layout"] == lay]
            if not sel:
                continue
            res = {}
            for field in ("t_first_s", "t_second_tenant_s"):
                cells = defaultdict(lambda: defaultdict(lambda: ([], [])))
                for p in sel:
                    if p["overlap"] in (0.0, 1.0):
                        cells[p["object_bytes"]][int(p["run"])][0 if p["overlap"] == 1.0 else 1].append(-p[field])
                strata = {sz: [(np.array(h), np.array(m)) for h, m in byrun.values()] for sz, byrun in cells.items()}
                a = float(np.mean([auc(np.concatenate([h for h, _ in v]), np.concatenate([m for _, m in v])) for v in strata.values()]))
                pt = stratified_perm_test(strata, N, rng)
                res[field] = (a, pt["p"], pt["null_neutral_mean"])
            hit = [p["t_first_s"] for p in sel if p["overlap"] == 1.0]
            miss = [p["t_first_s"] for p in sel if p["overlap"] == 0.0]
            ss = [r for r in stor if r["config"] == cfg and r["layout"] == lay]
            phys = float(np.mean([r["chunk_bytes"] / r["logical_bytes"] for r in ss]))
            x = {"auc": res["t_first_s"][0], "p": res["t_first_s"][1], "auc2": res["t_second_tenant_s"][0], "p2": res["t_second_tenant_s"][1],
                 "neutral": direction_neutral(res["t_first_s"][0]), "neutral2": direction_neutral(res["t_second_tenant_s"][0]),
                 "neutral_null": res["t_first_s"][2], "neutral2_null": res["t_second_tenant_s"][2],
                 "ms_hit": 1e3 * float(np.median(hit)), "ms_miss": 1e3 * float(np.median(miss)), "phys": phys, "n_hit": len(hit), "n_miss": len(miss)}
            L[f"{cfg}|{lay}"] = x
            fp = lambda v: f"$<${1 / (N + 1):.4f}" if v <= 1.5 / (N + 1) else f"{v:.3f}"
            t.append(" & ".join([tex_escape(cfg), lay, f"{_f(x['auc'])} / {_f(x['neutral'])}", fp(x["p"]), f"{_f(x['auc2'])} / {_f(x['neutral2'])}", fp(x["p2"]),
                                 f"{x['ms_hit']:.1f} / {x['ms_miss']:.1f}", _f(phys)]) + r"\\")
            tg = tags[cfg] + ("File" if lay == "file" else "Pack")
            M[f"PLeak{tg}Auc"], M[f"PLeak{tg}P"], M[f"PLeak{tg}AucSecond"], M[f"PLeak{tg}PSecond"] = _f(x["auc"]), f"{x['p']:.3f}", _f(x["auc2"]), f"{x['p2']:.3f}"
            M[f"PLeak{tg}Adv"], M[f"PLeak{tg}AdvSecond"] = _f(x["neutral"]), _f(x["neutral2"])
            M[f"PLeak{tg}AdvNull"], M[f"PLeak{tg}AdvNullSecond"] = _f(x["neutral_null"]), _f(x["neutral2_null"])
            M[f"PLeak{tg}PEq"], M[f"PLeak{tg}PSecondEq"] = ((f"<{1 / (N + 1):.4f}" if v <= 1.5 / (N + 1) else f"={v:.3f}") for v in (x["p"], x["p2"]))
            M[f"PLeak{tg}HitMs"], M[f"PLeak{tg}MissMs"], M[f"PLeak{tg}Phys"] = f"{x['ms_hit']:.1f}", f"{x['ms_miss']:.1f}", _f(phys)
            M[f"PLeak{tg}N"] = str(x["n_hit"])
    t += [r"\bottomrule", r"\end{tabular}"]
    write_tex("table_pack_leakage.tex", "\n".join(t))
    NUM["pack_leakage"] = L


def extended_tables(rd, write_tex, tex_escape, NUM, M):
    """Per-corpus summary for the extended corpora, plus the per-version new-byte share for the versioned DEM tiles."""
    t = [r"\begin{tabular}{lrrrrrrr}", r"\toprule",
         r"Corpus & Files & MiB & Whole & Fixed-8k & cdcm-8k & cdcm-8k alloc., file & cdcm-8k alloc., packed\\", r"\midrule"]
    out = {}
    for key, sub, label in EXT:
        try:
            rows = {r["strategy"]: r for r in rd(f"{sub}_sweep.csv".replace("real_", "real_", 1))}
            files = rd(f"{sub}_files.csv")
        except FileNotFoundError:
            continue
        lg = rows["whole"]["logical_bytes"]
        net = {s: lg / (r["chunk_bytes"] + r["manifest_bytes"]) for s, r in rows.items()}
        alloc = {s: lg / (r["chunk_alloc_bytes"] + r["manifest_alloc_bytes"]) for s, r in rows.items()}
        pack = {s: lg / (r["pack_chunk_alloc_bytes"] + r["pack_manifest_alloc_bytes"]) for s, r in rows.items()}
        mean = {s: r["chunk_bytes"] / r["unique_chunks"] / 1024 for s, r in rows.items()}
        nf = len({f["name"] for f in files})
        e = {"files": nf, "mib": lg / MIB, "net": net, "alloc": alloc, "pack": pack, "mean_kib": mean}
        t.append(" & ".join([label, str(nf), f"{lg / MIB:.0f}", _f(net["whole"], 3), _f(net["fixed-8k"], 3), _f(net["cdcm-8k"], 3), _f(alloc["cdcm-8k"], 3), _f(pack["cdcm-8k"], 3)]) + r"\\")
        tag = camel_key(key)
        M[f"Ext{tag}Files"], M[f"Ext{tag}MiB"] = str(nf), f"{lg / MIB:.0f}"
        for s, nm in (("whole", "Whole"), ("fixed-8k", "FixedEight"), ("cdcm-8k", "CdcmEight"), ("fastcdc-8k", "FastcdcEight"), ("rabin-8k", "RabinEight")):
            if s in net:
                M[f"Ext{tag}{nm}Net"], M[f"Ext{tag}{nm}Alloc"], M[f"Ext{tag}{nm}Pack"] = _f(net[s], 3), _f(alloc[s], 3), _f(pack[s], 3)
                if s != "whole":
                    M[f"Ext{tag}{nm}MeanChunk"] = _f(mean[s], 1)
        if key == "dem":
            by_tile = defaultdict(list)
            for f in files:
                if f["strategy"] == "whole":
                    by_tile[f["name"].split("/")[0]].append(f["name"])
            later = {n for v in by_tile.values() for n in sorted(v)[1:]}
            share = {}
            for s in ("whole", "fixed-8k", "cdcm-8k", "fastcdc-8k", "rabin-8k", "fixed-64k", "cdcm-64k"):
                v = [100 * f["new_bytes"] / f["size"] for f in files if f["strategy"] == s and f["name"] in later]
                if v:
                    share[s] = {"median": float(np.median(v)), "min": float(min(v)), "max": float(max(v))}
            e["dem_later_new_pct"] = share
            e["dem_versions"] = {k: len(v) for k, v in by_tile.items()}
            for s, nm in (("whole", "Whole"), ("fixed-8k", "FixedEight"), ("cdcm-8k", "CdcmEight"), ("fixed-64k", "FixedSixtyFour"), ("cdcm-64k", "CdcmSixtyFour")):
                if s in share:
                    M[f"ExtDemLater{nm}Med"], M[f"ExtDemLater{nm}Min"], M[f"ExtDemLater{nm}Max"] = (f"{share[s][k]:.1f}" for k in ("median", "min", "max"))
            M["ExtDemTiles"] = str(len(by_tile))
            M["ExtDemLaterN"] = str(len(later))
        out[key] = e
    t += [r"\bottomrule", r"\end{tabular}"]
    if out:
        write_tex("table_real_extended.tex", "\n".join(t))
        M["ExtTotalMiB"] = f"{sum(e['mib'] for k, e in out.items() if k != 'nistzip'):.0f}"
    NUM["extended"] = out


def camel_key(k):
    return {"dem": "Dem", "lpc": "Lpc", "nistext": "Nistext", "nistzip": "Nistzip"}[k]


def run(rd, write_tex, tex_escape, NUM):
    M: dict = {}
    model_check(NUM, M)
    layout_tables(rd, write_tex, tex_escape, NUM, M)
    integrity_tables(rd, write_tex, tex_escape, NUM, M)
    leakage_tables(rd, write_tex, tex_escape, NUM, M)
    extended_tables(rd, write_tex, tex_escape, NUM, M)
    return M
