"""Turn raw CSV/JSON into LaTeX tables, figures and number macros. Every number in the paper comes from here."""

import csv
import json
import re
from collections import defaultdict

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

import common
from analyze_macros import write_macros
from stats_extra import direction_neutral, interp_at, stratified_perm_test

OUT = common.GENERATED
FIG = common.FIG
NUM: dict = {}
plt.rcParams.update({"font.size": 8, "axes.grid": True, "grid.alpha": 0.3, "figure.dpi": 150, "pdf.fonttype": 42})
COL = {"none": "#777777", "whole": "#d62728", "fixed": "#1f77b4", "cdc": "#2ca02c", "cdcm": "#17becf", "fastcdc": "#ff7f0e", "rabin": "#9467bd"}
MIB = 2**20


def rd(name):
    with open(common.RAW / name) as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        for k, v in r.items():
            try:
                r[k] = float(v)
            except (ValueError, TypeError):
                pass
    return rows


def ci_fmt(vals, fmt="{:.2f}"):
    m, lo, hi = common.t_ci(vals)
    return m, lo, hi, (fmt.format(m) + r"\,{\scriptsize$\pm$" + fmt.format((hi - lo) / 2) + "}")


def tex_escape(s):
    return str(s).replace("_", r"\_").replace("%", r"\%").replace("&", r"\&").replace("+", r"{+}")


def write_tex(name, text):
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / name).write_text(text)


def per_seed(rows, strategy, field, agg=np.median):
    by = defaultdict(list)
    for r in rows:
        if r["strategy"] == strategy and field in r and r[field] == r[field]:
            by[int(r["seed"])].append(r[field])
    return [float(agg(v)) for _, v in sorted(by.items())]


def per_seed_expr(rows, strategy, fn):
    by = defaultdict(list)
    for r in rows:
        if r["strategy"] == strategy:
            try:
                val = fn(r)
            except (KeyError, ZeroDivisionError):
                continue
            by[int(r["seed"])].append(val)
    return [float(np.median(v)) for _, v in sorted(by.items()) if v]


def kind_of(lab):
    return lab.split("+")[0].split("-")[0]


def save(fig, name):
    FIG.mkdir(parents=True, exist_ok=True)
    fig.savefig(FIG / f"{name}.pdf", metadata={"CreationDate": None, "Creator": None, "Producer": None})
    fig.savefig(FIG / f"{name}.png")
    plt.close(fig)


def main_tables():
    rows = rd("main_trials.csv")
    strategies = [s for s in common.STRATEGIES if any(r["strategy"] == s for r in rows)]
    NUM["n_seeds_main"] = len({int(r["seed"]) for r in rows})
    NUM["n_repeats_main"] = len({int(r["repeat"]) for r in rows})
    NUM["n_trials_main"] = len(rows)
    NUM["quiet_trials"] = int(sum(r["quiet"] for r in rows))
    NUM["logical_mib_per_corpus_mean"] = float(np.mean([r["logical_bytes"] for r in rows if r["strategy"] == "none"]) / MIB)
    NUM["files_per_corpus"] = int(rows[0]["files"])
    t1 = [r"\begin{tabular}{lrrrrrrrr}", r"\toprule",
          r"Strategy & Ratio (apparent) & Ratio (allocated, chunks and manifests) & Catalog DB allocation (KiB) & Mean chunk (KiB) & Unique chunks & Ingest (MiB/s) & CPU (s/GiB) & $\Delta$RSS (MiB)\\", r"\midrule"]
    main = {}
    for s in strategies:
        ratio = per_seed_expr(rows, s, lambda r: r["logical_bytes"] / r["physical_bytes_data"])
        ratio_tot = per_seed_expr(rows, s, lambda r: r["logical_bytes"] / r["physical_bytes_total"])
        ratio_alloc = per_seed_expr(rows, s, lambda r: r["logical_bytes"] / r["allocated_bytes_data"])
        ratio_alloc_db = per_seed_expr(rows, s, lambda r: r["logical_bytes"] / r["allocated_bytes_total"])
        db_alloc = per_seed(rows, s, "db_alloc_bytes")
        uniq = per_seed(rows, s, "unique_chunks")
        meanc = per_seed_expr(rows, s, lambda r: r["chunk_bytes"] / r["unique_chunks"] / 1024)
        thr = per_seed_expr(rows, s, lambda r: r["logical_bytes"] / MIB / r["ingest_wall_s"])
        cpu = per_seed_expr(rows, s, lambda r: r["ingest_cpu_s"] / (r["logical_bytes"] / 2**30))
        rss = per_seed(rows, s, "peak_rss_delta_bytes")
        main[s] = {"ratio_alloc_db": ratio_alloc_db, "db_alloc": db_alloc, "ratio": ratio, "ratio_total": ratio_tot, "ratio_alloc": ratio_alloc, "thr": thr, "cpu": cpu, "uniq": uniq, "rss": rss, "meanc": meanc}
        t1.append(" & ".join([tex_escape(s), ci_fmt(ratio, "{:.3f}")[3], ci_fmt(ratio_alloc, "{:.3f}")[3],
                              ci_fmt([x / 1024 for x in db_alloc], "{:.0f}")[3] if s != "none" else "--",
                              ci_fmt(meanc, "{:.1f}")[3] if s != "none" else "--", ci_fmt(uniq, "{:.0f}")[3] if s != "none" else "--",
                              ci_fmt(thr, "{:.1f}")[3], ci_fmt(cpu, "{:.1f}")[3], ci_fmt([x / MIB for x in rss], "{:.1f}")[3]]) + r"\\")
    t1 += [r"\bottomrule", r"\end{tabular}"]
    write_tex("table_main.tex", "\n".join(t1))
    for s in strategies:
        for k, v in (("ratio", main[s]["ratio"]), ("ratio_total", main[s]["ratio_total"]), ("ratio_alloc", main[s]["ratio_alloc"]), ("ratio_alloc_db", main[s]["ratio_alloc_db"]), ("db_alloc_kib", [x / 1024 for x in main[s]["db_alloc"]]), ("thr", main[s]["thr"]),
                     ("cpu", main[s]["cpu"]), ("meanchunk", main[s]["meanc"])):
            NUM[f"{k}_{s}"] = common.t_ci(v)
        NUM[f"rss_{s}"] = common.t_ci([x / MIB for x in main[s]["rss"]])
    cas = [s for s in strategies if s != "none"]
    ratio_pairs = [("cdc-8k", "fixed-8k"), ("cdc-8k", "whole"), ("cdc-16k", "fixed-16k"), ("cdc-4k", "fixed-4k"), ("cdc-64k", "fixed-64k"), ("fixed-8k", "whole"),
                   ("cdcm-8k", "fixed-8k"), ("fastcdc-8k", "fixed-8k"), ("rabin-8k", "fixed-8k"), ("cdcm-8k", "cdc-8k"), ("fastcdc-8k", "cdcm-8k")]
    for a, b in ratio_pairs:
        if a in main and b in main:
            NUM[f"paired_ratio_{a}_vs_{b}"] = common.paired_ci(main[a]["ratio"], main[b]["ratio"])
            NUM[f"paired_alloc_{a}_vs_{b}"] = common.paired_ci(main[a]["ratio_alloc"], main[b]["ratio_alloc"])
    for a, b in [("cdc-8k", "fixed-8k"), ("cdc-4k", "fixed-4k"), ("cdc-16k", "fixed-16k"), ("cdc-64k", "fixed-64k"), ("cdcm-8k", "fixed-8k")]:
        if a in main and b in main:
            NUM[f"paired_thr_{a}_vs_{b}"] = common.paired_ci(main[a]["thr"], main[b]["thr"])
    for a, b in [("cdc-8k", "none"), ("whole", "none"), ("fixed-8k", "none")]:
        if a in main and b in main:
            NUM[f"thr_ratio_{a}_over_{b}"] = common.t_ci([x / y for x, y in zip(main[a]["thr"], main[b]["thr"])])
    if "cdc-8k+bin" in main:
        NUM["bin_vs_json_manifest"] = common.paired_ci(per_seed(rows, "cdc-8k+bin", "manifest_bytes"), per_seed(rows, "cdc-8k", "manifest_bytes"))
        NUM["manifest_kib_cdc-8k"] = common.t_ci([x / 1024 for x in per_seed(rows, "cdc-8k", "manifest_bytes")])
        NUM["manifest_kib_cdc-8k+bin"] = common.t_ci([x / 1024 for x in per_seed(rows, "cdc-8k+bin", "manifest_bytes")])

    t3 = [r"\begin{tabular}{lrrrrr}", r"\toprule", r"Strategy & Index (KiB) & Manifests (KiB) & Index lookup p50/p99 ($\mu$s) & Catalog lookup p50/p99 ($\mu$s) & Index+manifest / phys.\ (\%)\\", r"\midrule"]
    for s in cas:
        idx = per_seed(rows, s, "index_bytes")
        man = per_seed(rows, s, "manifest_bytes")
        i50, i99 = per_seed(rows, s, "index_lookup_p50_us"), per_seed(rows, s, "index_lookup_p99_us")
        c50, c99 = per_seed(rows, s, "catalog_lookup_p50_us"), per_seed(rows, s, "catalog_lookup_p99_us")
        ph = per_seed(rows, s, "physical_bytes_total")
        meta_frac = [100 * (a + b) / p for a, b, p in zip(idx, man, ph)]
        NUM[f"meta_frac_{s}"] = common.t_ci(meta_frac)
        NUM[f"index_kib_{s}"] = common.t_ci([x / 1024 for x in idx])
        NUM[f"index_p50_{s}"] = common.t_ci(i50)
        NUM[f"catalog_p50_{s}"] = common.t_ci(c50)
        t3.append(" & ".join([tex_escape(s), ci_fmt([x / 1024 for x in idx], "{:.0f}")[3], ci_fmt([x / 1024 for x in man], "{:.0f}")[3],
                              f"{np.mean(i50):.1f} / {np.mean(i99):.1f}", f"{np.mean(c50):.1f} / {np.mean(c99):.1f}", ci_fmt(meta_frac, "{:.2f}")[3]]) + r"\\")
    t3 += [r"\bottomrule", r"\end{tabular}"]
    write_tex("table_index.tex", "\n".join(t3))

    t2 = [r"\begin{tabular}{lrrrrr}", r"\toprule",
          r"Strategy & Full read, nocache hint, verify (MiB/s) & Full read, warm, no verify (MiB/s) & Full read, warm, verify (MiB/s) & Verify overhead, warm (\%) & Scrub (MiB/s)\\", r"\midrule"]
    for s in strategies:
        def thr_of(lab):
            return per_seed_expr(rows, s, lambda r: r["logical_bytes"] / MIB / r[f"retrieve_{lab}_wall_s"])
        uv = thr_of("uncached_verify") if s != "none" else []
        wn, wv = thr_of("warm_noverify"), (thr_of("warm_verify") if s != "none" else [])
        if s != "none":
            ov = [100 * (a / b - 1) for a, b in zip(wn, wv)]
            NUM[f"verify_overhead_{s}"] = common.t_ci(ov)
            NUM[f"warm_verify_thr_{s}"] = common.t_ci(wv)
            NUM[f"warm_noverify_thr_{s}"] = common.t_ci(wn)
            scr = per_seed_expr(rows, s, lambda r: r["scrub_bytes"] / MIB / r["scrub_wall_s"])
            NUM[f"scrub_{s}"] = common.t_ci(scr)
            t2.append(" & ".join([tex_escape(s), ci_fmt(uv, "{:.0f}")[3], ci_fmt(wn, "{:.0f}")[3], ci_fmt(wv, "{:.0f}")[3], ci_fmt(ov, "{:.1f}")[3], ci_fmt(scr, "{:.0f}")[3]]) + r"\\")
        else:
            t2.append(" & ".join([tex_escape(s), "--", ci_fmt(wn, "{:.0f}")[3], "--", "--", "--"]) + r"\\")
    t2 += [r"\bottomrule", r"\end{tabular}"]
    write_tex("table_retrieval.tex", "\n".join(t2))

    t4 = [r"\begin{tabular}{lrrrrr}", r"\toprule", r"Strategy & Range p50, warm, no verify ($\mu$s) & Range p50, warm, verify ($\mu$s) & Range p99, warm, verify ($\mu$s) & Bytes read per 64\,KiB request (KiB) & Amplification\\", r"\midrule"]
    for s in strategies:
        nv = per_seed(rows, s, "range_warm_noverify_p50_us")
        tb = per_seed(rows, s, "range_chunk_bytes_touched_per_request")
        NUM[f"range_amp_{s}"] = common.t_ci([x / 65536 for x in tb])
        NUM[f"range_p50_noverify_{s}"] = common.t_ci(nv)
        if s != "none":
            v50, v99 = per_seed(rows, s, "range_warm_verify_p50_us"), per_seed(rows, s, "range_warm_verify_p99_us")
            NUM[f"range_p50_verify_{s}"] = common.t_ci(v50)
            t4.append(" & ".join([tex_escape(s), ci_fmt(nv, "{:.0f}")[3], ci_fmt(v50, "{:.0f}")[3], ci_fmt(v99, "{:.0f}")[3], ci_fmt([x / 1024 for x in tb], "{:.0f}")[3], ci_fmt([x / 65536 for x in tb], "{:.2f}")[3]]) + r"\\")
        else:
            t4.append(" & ".join([tex_escape(s), ci_fmt(nv, "{:.0f}")[3], "--", "--", ci_fmt([x / 1024 for x in tb], "{:.0f}")[3], ci_fmt([x / 65536 for x in tb], "{:.2f}")[3]]) + r"\\")
    t4 += [r"\bottomrule", r"\end{tabular}"]
    write_tex("table_range.tex", "\n".join(t4))

    ud = {s: per_seed_expr(rows, s, lambda r: r["logical_bytes"] / MIB / r["retrieve_uncached_verify_wall_s"]) for s in cas}
    wd = {s: per_seed_expr(rows, s, lambda r: r["logical_bytes"] / MIB / r["retrieve_warm_verify_wall_s"]) for s in cas}
    NUM["cold_vs_warm_ratio_mean"] = float(np.mean([np.mean(ud[s]) / np.mean(wd[s]) for s in cas]))

    show = [s for s in strategies if s != "cdc-8k+bin"]
    fig, ax = plt.subplots(1, 3, figsize=(7.2, 2.4))
    x = np.arange(len(show))
    for a, key, ttl in zip(ax, ("thr", "cpu", "rss"), ("Ingest throughput (MiB/s)", "Ingest CPU (s/GiB)", r"Peak RSS increase (MiB)")):
        ms, errs = [], []
        for s in show:
            vals = main[s][key] if key != "rss" else [v / MIB for v in main[s]["rss"]]
            m, lo, hi = common.t_ci(vals)
            ms.append(m)
            errs.append((hi - lo) / 2 if hi == hi else 0)
        a.bar(x, ms, yerr=errs, color=[COL[kind_of(s)] for s in show], capsize=1.5, lw=0)
        a.set_xticks(x)
        a.set_xticklabels(show, rotation=75, ha="right")
        a.set_title(ttl, fontsize=8)
    fig.tight_layout()
    save(fig, "fig_ingest")

    fig, ax = plt.subplots(1, 2, figsize=(7.2, 2.4))
    w = 0.38
    xs = np.arange(len(cas))
    for j, (lab, ttl) in enumerate([("noverify", "no verify"), ("verify", "verify")]):
        vals = [per_seed_expr(rows, s, lambda r, lab=lab: r["logical_bytes"] / MIB / r[f"retrieve_warm_{lab}_wall_s"]) for s in cas]
        ms = [common.t_ci(v)[0] for v in vals]
        er = [(common.t_ci(v)[2] - common.t_ci(v)[1]) / 2 for v in vals]
        ax[0].bar(xs + (j - 0.5) * w, ms, w, yerr=er, capsize=1.5, label=ttl, lw=0)
        vals = [per_seed(rows, s, f"range_warm_{lab}_p50_us") for s in cas]
        ms = [common.t_ci(v)[0] for v in vals]
        er = [(common.t_ci(v)[2] - common.t_ci(v)[1]) / 2 for v in vals]
        ax[1].bar(xs + (j - 0.5) * w, ms, w, yerr=er, capsize=1.5, label=ttl, lw=0)
    for a, ttl in zip(ax, ("Full retrieval, warm (MiB/s)", "64 KiB range, warm p50 (us)")):
        a.set_xticks(xs)
        a.set_xticklabels(cas, rotation=75, ha="right")
        a.set_title(ttl, fontsize=8)
        a.legend(fontsize=6)
    fig.tight_layout()
    save(fig, "fig_retrieval")


def agg_sweep(rows):
    labs = sorted({r["strategy"] for r in rows}, key=lambda s: (kind_of(s), int(s.split("-")[1][:-1]) if "-" in s else 0))
    agg = {}
    for lab in labs:
        sel = [r for r in rows if r["strategy"] == lab]
        agg[lab] = {
            "data": [r["logical_bytes"] / r["chunk_bytes"] for r in sel],
            "net": [r["logical_bytes"] / (r["chunk_bytes"] + r["manifest_bytes"]) for r in sel],
            "net_bin": [r["logical_bytes"] / (r["chunk_bytes"] + r["manifest_bytes_binary"]) for r in sel],
            "alloc": [r["logical_bytes"] / (r["chunk_alloc_bytes"] + r["manifest_alloc_bytes"]) for r in sel],
            "pack": [pack_alloc_ratio(r) for r in sel],
            "man": [100 * r["manifest_bytes"] / (r["chunk_bytes"] + r["manifest_bytes"]) for r in sel],
            "man_bin": [100 * r["manifest_bytes_binary"] / (r["chunk_bytes"] + r["manifest_bytes_binary"]) for r in sel],
            "mean_chunk": [r["chunk_bytes"] / r["unique_chunks"] for r in sel],
        }
    return labs, agg


def sweep_figs():
    rows = rd("dedup_chunk_sweep.csv")
    labs, agg = agg_sweep(rows)
    kinds = ("fixed", "cdc", "cdcm", "fastcdc", "rabin")
    fig, ax = plt.subplots(1, 4, figsize=(7.2, 2.3), sharey=True)
    for kind in kinds:
        ls = [l for l in labs if kind_of(l) == kind]
        sz = [int(l.split("-")[1][:-1]) for l in ls]
        for a, key in zip(ax, ("net", "net_bin", "alloc", "pack")):
            m = [common.t_ci(agg[l][key])[0] for l in ls]
            e = [(common.t_ci(agg[l][key])[2] - common.t_ci(agg[l][key])[1]) / 2 for l in ls]
            a.errorbar(sz, m, yerr=e, marker="o", ms=3, capsize=2, label=kind, color=COL[kind])
    for a, key, ttl in zip(ax, ("net", "net_bin", "alloc", "pack"), ("JSON manifests", "Binary manifests", "File per chunk, 4 KiB blocks", "64 MiB packs, 4 KiB blocks")):
        a.axhline(common.t_ci(agg["whole"][key])[0], color=COL["whole"], ls="--", label="whole-object")
        a.set_xscale("log", base=2)
        a.set_xlabel("target chunk size (KiB)")
        a.set_title(ttl, fontsize=8)
    ax[0].legend(fontsize=5)
    fig.tight_layout()
    save(fig, "fig_chunk_sweep")
    t = [r"\begin{tabular}{lrrrrrrr}", r"\toprule", r"Strategy & Ratio (chunks) & + JSON manifests & + binary manifests & Allocated, file per chunk & Allocated, packed & JSON manifest share (\%) & Mean unique chunk (KiB)\\", r"\midrule"]
    for l in labs:
        for k in ("data", "net", "net_bin", "alloc", "pack", "man", "man_bin"):
            NUM[f"sweep_{k}_{l}"] = common.t_ci(agg[l][k])
        NUM[f"sweep_meanchunk_{l}"] = common.t_ci([x / 1024 for x in agg[l]["mean_chunk"]])
        t.append(" & ".join([tex_escape(l), ci_fmt(agg[l]["data"], "{:.3f}")[3], ci_fmt(agg[l]["net"], "{:.3f}")[3], ci_fmt(agg[l]["net_bin"], "{:.3f}")[3],
                              ci_fmt(agg[l]["alloc"], "{:.3f}")[3], ci_fmt(agg[l]["pack"], "{:.3f}")[3], ci_fmt(agg[l]["man"], "{:.2f}")[3], ci_fmt([x / 1024 for x in agg[l]["mean_chunk"]], "{:.1f}")[3]]) + r"\\")
    t += [r"\bottomrule", r"\end{tabular}"]
    write_tex("table_sweep.tex", "\n".join(t))
    NUM["best_net_label"] = max((l for l in labs if l != "whole"), key=lambda l: np.mean(agg[l]["net"]))
    NUM["best_alloc_label"] = max((l for l in labs if l != "whole"), key=lambda l: np.mean(agg[l]["alloc"]))
    NUM["best_netbin_label"] = max((l for l in labs if l != "whole"), key=lambda l: np.mean(agg[l]["net_bin"]))
    NUM["best_pack_label"] = max((l for l in labs if l != "whole"), key=lambda l: np.mean(agg[l]["pack"]))
    for a, b in [("cdcm-8k", "fixed-8k"), ("cdcm-4k", "fixed-4k"), ("cdcm-64k", "fixed-64k")]:
        if a not in agg or b not in agg:
            continue
        NUM[f"sweep_pairedalloc_{a}_vs_{b}"] = common.paired_ci(agg[a]["alloc"], agg[b]["alloc"])
        NUM[f"sweep_pairedpack_{a}_vs_{b}"] = common.paired_ci(agg[a]["pack"], agg[b]["pack"])
    for a, b in [("cdc-8k", "fixed-8k"), ("cdc-16k", "fixed-16k"), ("cdc-4k", "fixed-4k"), ("cdcm-8k", "fixed-8k"), ("fastcdc-8k", "fixed-8k"), ("rabin-8k", "fixed-8k"),
                 ("cdcm-8k", "cdc-8k"), ("cdcm-4k", "fixed-4k"), ("cdcm-16k", "fixed-16k"), ("cdcm-64k", "fixed-64k"), ("fastcdc-64k", "fixed-64k"), ("rabin-64k", "fixed-64k")]:
        if a in agg and b in agg:
            NUM[f"sweep_paired_{a}_vs_{b}"] = common.paired_ci(agg[a]["net"], agg[b]["net"])
    mt = [r"\begin{tabular}{lrrrrr}", r"\toprule", r"Nominal size & fixed & cdc (legacy) & cdcm & fastcdc & rabin\\", r"\midrule"]
    for sz in (4, 8, 16, 64):
        cells = []
        for k in ("fixed", "cdc", "cdcm", "fastcdc", "rabin"):
            l = f"{k}-{sz}k"
            cells.append(f"{np.mean(agg[l]['net']):.3f} ({np.mean(agg[l]['mean_chunk']) / 1024:.1f})" if l in agg else "--")
        mt.append(" & ".join([f"{sz}\\,KiB"] + cells) + r"\\")
    mt += [r"\bottomrule", r"\end{tabular}"]
    write_tex("table_matched.tex", "\n".join(mt))

    bk = rd("dedup_by_kind.csv")
    kinds = ["pointcloud", "raster", "mesh", "archive", "binary"]
    sel_labs = ["whole", "fixed-8k", "cdc-8k", "cdcm-8k"]
    t = [r"\begin{tabular}{l" + "r" * len(sel_labs) + "}", r"\toprule", "File class & " + " & ".join(tex_escape(l) for l in sel_labs) + r"\\", r"\midrule"]
    seeds = sorted({int(r["seed"]) for r in bk})
    for k in kinds:
        cells = []
        for l in sel_labs:
            vals = []
            for seed in seeds:
                rr = [r for r in bk if r["strategy"] == l and r["kind"] == k and int(r["seed"]) == seed]
                vals.append(sum(r["logical_bytes"] for r in rr) / max(1, sum(r["new_bytes"] for r in rr)))
            NUM[f"kind_{k}_{l}"] = common.t_ci(vals)
            cells.append(ci_fmt(vals, "{:.2f}")[3])
        t.append(" & ".join([k] + cells) + r"\\")
    t += [r"\bottomrule", r"\end{tabular}"]
    write_tex("table_kind.tex", "\n".join(t))
    for k in kinds:
        a_ = [sum(r["logical_bytes"] for r in bk if r["strategy"] == "cdcm-8k" and r["kind"] == k and int(r["seed"]) == s) / max(1, sum(r["new_bytes"] for r in bk if r["strategy"] == "cdcm-8k" and r["kind"] == k and int(r["seed"]) == s)) for s in seeds]
        b_ = [sum(r["logical_bytes"] for r in bk if r["strategy"] == "fixed-8k" and r["kind"] == k and int(r["seed"]) == s) / max(1, sum(r["new_bytes"] for r in bk if r["strategy"] == "fixed-8k" and r["kind"] == k and int(r["seed"]) == s)) for s in seeds]
        NUM[f"kind_paired_{k}"] = common.paired_ci(a_, b_)


def real_tables():
    try:
        rows = rd("real_sweep.csv")
        files = rd("real_files.csv")
    except FileNotFoundError:
        return
    labs = [r["strategy"] for r in rows]
    t = [r"\begin{tabular}{lrrrrr}", r"\toprule", r"Strategy & Ratio (chunks) & + JSON manifests & + binary manifests & Allocated (4\,KiB) & Mean unique chunk (KiB)\\", r"\midrule"]
    for r in rows:
        lg = r["logical_bytes"]
        d, n, nb = lg / r["chunk_bytes"], lg / (r["chunk_bytes"] + r["manifest_bytes"]), lg / (r["chunk_bytes"] + r["manifest_bytes_binary"])
        al = lg / (r["chunk_alloc_bytes"] + r["manifest_alloc_bytes"])
        mc = r["chunk_bytes"] / r["unique_chunks"] / 1024
        NUM[f"real_{r['strategy']}"] = {"data": d, "net": n, "net_bin": nb, "alloc": al, "mean_chunk_kib": mc, "logical_bytes": lg, "chunk_bytes": r["chunk_bytes"], "manifest_bytes": r["manifest_bytes"], "manifest_bytes_binary": r["manifest_bytes_binary"]}
        t.append(" & ".join([tex_escape(r["strategy"]), f"{d:.3f}", f"{n:.3f}", f"{nb:.3f}", f"{al:.3f}", f"{mc:.1f}" if r["strategy"] != "whole" else "--"]) + r"\\")
    t += [r"\bottomrule", r"\end{tabular}"]
    write_tex("table_real.tex", "\n".join(t))
    NUM["real_logical_mib"] = rows[0]["logical_bytes"] / MIB
    NUM["real_files"] = len({f["name"] for f in files})
    tags = []
    for f in files:
        tg = f["name"].split("/")[0]
        if tg not in tags:
            tags.append(tg)
    sel = ["whole", "fixed-8k", "cdcm-8k"]
    t = [r"\begin{tabular}{lrrrr}", r"\toprule", r"Release & Size (MiB) & new bytes whole (\%) & new bytes fixed-8k (\%) & new bytes cdcm-8k (\%)\\", r"\midrule"]
    for tg in tags:
        sz = sum(f["size"] for f in files if f["strategy"] == "whole" and f["name"].startswith(tg + "/"))
        cells = [f"{100 * sum(f['new_bytes'] for f in files if f['strategy'] == l and f['name'].startswith(tg + '/')) / sz:.1f}" for l in sel]
        for l, c in zip(sel, cells):
            NUM[f"real_rel_{tg}_{l}"] = float(c)
        t.append(" & ".join([tg, f"{sz / MIB:.0f}"] + cells) + r"\\")
    t += [r"\bottomrule", r"\end{tabular}"]
    write_tex("table_real_releases.tex", "\n".join(t))
    NUM["real_tags"] = tags
    real_bootstrap(files)
    real_release_diff()


def real_bootstrap(files):
    """Percentile bootstrap of the real-corpus chunk-data ratio over layers (6) and over files (108).

    Each file's new bytes are fixed by the release-by-release ingest order, so this shows how much the ratio
    depends on which layers or files are in the corpus. It is not the sampling error of a random draw.
    """
    rng = np.random.default_rng(5)
    strats = ["whole", "fixed-8k", "cdcm-8k", "fastcdc-8k", "rabin-8k"]

    def stem(n):
        return n.split("/")[1].rsplit(".", 1)[0]

    names = sorted({f["name"] for f in files})
    layers = sorted({stem(n) for n in names})
    size = {f["name"]: f["size"] for f in files if f["strategy"] == "whole"}
    new = {s_: {f["name"]: f["new_bytes"] for f in files if f["strategy"] == s_} for s_ in strats}
    for unit, groups in (("layer", [[n for n in names if stem(n) == lay] for lay in layers]), ("file", [[n] for n in names])):
        lg = np.array([sum(size[n] for n in g) for g in groups], float)
        nw = {s_: np.array([sum(new[s_][n] for n in g) for g in groups], float) for s_ in strats}
        point = {s_: lg.sum() / nw[s_].sum() for s_ in strats}
        boots = {s_: [] for s_ in strats}
        paired = []
        for _ in range(2000):
            i = rng.integers(0, len(groups), len(groups))
            r = {s_: lg[i].sum() / nw[s_][i].sum() for s_ in strats}
            for s_ in strats:
                boots[s_].append(r[s_])
            paired.append(r["cdcm-8k"] - r["fixed-8k"])
        for s_ in strats:
            NUM[f"real_boot_{unit}_{s_}"] = (float(point[s_]), float(np.percentile(boots[s_], 2.5)), float(np.percentile(boots[s_], 97.5)))
        NUM[f"real_boot_{unit}_paired_cdcm-8k_vs_fixed-8k"] = (float(point["cdcm-8k"] - point["fixed-8k"]), float(np.percentile(paired, 2.5)), float(np.percentile(paired, 97.5)))
        NUM[f"real_boot_{unit}_share_cdcm_better"] = float(np.mean(np.array(paired) > 0))
        NUM[f"real_boot_{unit}_groups"] = len(groups)


CORPUS_FILES = [
    ("ne", "Natural Earth", "real_sweep.csv", "real_files.csv"),
    ("cenext", "Census, extracted", "real_census_ext_sweep.csv", "real_census_ext_files.csv"),
    ("cenzip", "Census, ZIP", "real_census_zip_sweep.csv", "real_census_zip_files.csv"),
]
EXT_FILES = [
    ("dem", "USGS DEM (raster)", "real_usgs_dem_sweep.csv", "real_usgs_dem_files.csv"),
    ("lpc", "USGS lidar (LAZ)", "real_usgs_lpc_sweep.csv", "real_usgs_lpc_files.csv"),
    ("nistext", "NIST CAD, extracted", "real_nist_cad_ext_sweep.csv", "real_nist_cad_ext_files.csv"),
    ("nistzip", "NIST CAD, ZIP", "real_nist_cad_zip_sweep.csv", "real_nist_cad_zip_files.csv"),
]
FAMILIES = ("cdcm", "fastcdc", "rabin")


def pack_alloc_ratio(r):
    return r["logical_bytes"] / (r["pack_chunk_alloc_bytes"] + r["pack_manifest_alloc_bytes"])


def _group_of(key, name):
    base = name.split("/", 1)[1]
    if key == "ne":
        return base.rsplit(".", 1)[0]
    if key == "cenext":
        return base.split("_", 2)[2]
    if key == "nistext":
        return name.split("/", 1)[0]
    return None


def real_matched():
    """Compare each CDC family with fixed-8k at the same realized mean chunk, by interpolation in log size, per real corpus."""
    rng = np.random.default_rng(11)
    t = [r"\begin{tabular}{llrrrrrr}", r"\toprule",
         r"Corpus & Chunker & Bracket (KiB) & Matched ratio & Fixed-8k ratio & Difference [95\% CI] & Alloc.\ diff., file & Alloc.\ diff., packed\\", r"\midrule"]
    out = {}
    for key, label, sweep_csv, files_csv in CORPUS_FILES + EXT_FILES:
        try:
            rows, files = rd(sweep_csv), rd(files_csv)
        except FileNotFoundError:
            continue
        info = {}
        for r in rows:
            lg = r["logical_bytes"]
            info[r["strategy"]] = {"mean": r["chunk_bytes"] / r["unique_chunks"] / 1024 if r["unique_chunks"] else float("nan"), "data": lg / r["chunk_bytes"],
                                   "net": lg / (r["chunk_bytes"] + r["manifest_bytes"]), "alloc": lg / (r["chunk_alloc_bytes"] + r["manifest_alloc_bytes"]), "pack": pack_alloc_ratio(r)}
        if "fixed-8k" not in info:
            continue
        fx = info["fixed-8k"]
        names = sorted({f["name"] for f in files})
        size = {f["name"]: f["size"] for f in files if f["strategy"] == "whole"}
        newb = {}
        for f in files:
            newb.setdefault(f["strategy"], {})[f["name"]] = f["new_bytes"]
        gk = {n: _group_of(key, n) for n in names}
        groups = None
        if all(v is not None for v in gk.values()):
            uniq = sorted(set(gk.values()))
            groups = [[n for n in names if gk[n] == g] for g in uniq]
        for fam in FAMILIES:
            labs = {k: v for k, v in info.items() if k.startswith(fam + "-")}
            if not labs:
                continue
            pts_data = [(v["mean"], v["data"]) for v in labs.values()]
            res = interp_at(pts_data, fx["mean"])
            entry = {"fixed_data": fx["data"], "fixed_net": fx["net"], "fixed_alloc": fx["alloc"], "fixed_pack": fx["pack"], "label": label}
            if res is None:
                entry["status"] = "outside measured range"
                out[f"{key}_{fam}"] = entry
                t.append(" & ".join([label, fam, "outside range", "--", f"{fx['data']:.3f}", "--", "--", "--"]) + r"\\")
                continue
            val, lo_s, hi_s, w = res
            by_mean = {v["mean"]: (k, v) for k, v in labs.items()}
            lo_l, hi_l = by_mean[lo_s][0], by_mean[hi_s][0]
            net_i = interp_at([(v["mean"], v["net"]) for v in labs.values()], fx["mean"])[0]
            alloc_i = interp_at([(v["mean"], v["alloc"]) for v in labs.values()], fx["mean"])[0]
            pack_i = interp_at([(v["mean"], v["pack"]) for v in labs.values()], fx["mean"])[0]
            ci = None
            if groups:
                lgs = np.array([sum(size[n] for n in g) for g in groups], float)
                nw = {k: np.array([sum(newb[k][n] for n in g) for g in groups], float) for k in (lo_l, hi_l, "fixed-8k")}
                d = []
                for _ in range(2000):
                    i = rng.integers(0, len(groups), len(groups))
                    L_ = lgs[i].sum()
                    d.append(w * L_ / nw[lo_l][i].sum() + (1 - w) * L_ / nw[hi_l][i].sum() - L_ / nw["fixed-8k"][i].sum())
                ci = (float(np.percentile(d, 2.5)), float(np.percentile(d, 97.5)))
            entry.update({"matched_data": val, "diff_data": val - fx["data"], "diff_net": net_i - fx["net"], "diff_alloc": alloc_i - fx["alloc"],
                          "diff_pack": pack_i - fx["pack"], "matched_pack": pack_i, "bracket": [lo_l, hi_l],
                          "bracket_means": [lo_s, hi_s], "weight_low": w, "ci": ci, "n_groups": len(groups) if groups else None})
            out[f"{key}_{fam}"] = entry
            sg = lambda x: ("$+$" if x >= 0 else "$-$") + f"{abs(x):.2f}"
            cis = f"{sg(val - fx['data'])} [{sg(ci[0])}, {sg(ci[1])}]" if ci else f"{sg(val - fx['data'])} [n/a]"
            t.append(" & ".join([label, fam, f"{lo_s:.1f}--{hi_s:.1f}", f"{val:.3f}", f"{fx['data']:.3f}", cis, sg(alloc_i - fx["alloc"]), sg(pack_i - fx["pack"])]) + r"\\")
    t += [r"\bottomrule", r"\end{tabular}"]
    write_tex("table_real_matched.tex", "\n".join(t))
    NUM["real_matched"] = out


def real_multi_tables():
    """Per-corpus summary at 8 KiB for the supplement and the second-corpus text."""
    t = [r"\begin{tabular}{llrrrrr}", r"\toprule", r"Corpus & Strategy & Stored ratio & Allocated ratio & Mean chunk (KiB) & New bytes in last release (\%)\\", r"\midrule"]
    multi = {}
    for key, label, sweep_csv, files_csv in CORPUS_FILES:
        try:
            rows, files = rd(sweep_csv), rd(files_csv)
        except FileNotFoundError:
            continue
        rel = lambda n: n.split("/")[0]
        last = max(rel(f["name"]) for f in files)
        for r in rows:
            if r["strategy"] not in ("whole", "fixed-8k", "cdc-8k", "cdcm-8k", "fastcdc-8k", "rabin-8k"):
                continue
            lg = r["logical_bytes"]
            net = lg / (r["chunk_bytes"] + r["manifest_bytes"])
            al = lg / (r["chunk_alloc_bytes"] + r["manifest_alloc_bytes"])
            mc = r["chunk_bytes"] / r["unique_chunks"] / 1024
            sz = sum(f["size"] for f in files if f["strategy"] == r["strategy"] and rel(f["name"]) == last)
            nw = sum(f["new_bytes"] for f in files if f["strategy"] == r["strategy"] and rel(f["name"]) == last)
            multi[f"{key}_{r['strategy']}"] = {"net": net, "alloc": al, "mean_chunk_kib": mc, "last_new_pct": 100 * nw / sz, "logical_mib": lg / MIB, "files": len({f["name"] for f in files})}
            t.append(" & ".join([label, tex_escape(r["strategy"]), f"{net:.3f}", f"{al:.3f}", "--" if r["strategy"] == "whole" else f"{mc:.1f}", f"{100 * nw / sz:.1f}"]) + r"\\")
    t += [r"\bottomrule", r"\end{tabular}"]
    write_tex("table_real_multi.tex", "\n".join(t))
    NUM["real_multi"] = multi



def real_release_diff():
    p = common.RAW / "real_release_diff.json"
    if not p.exists():
        return
    d = json.loads(p.read_text())["files"]
    NUM["release_diff"] = {x["file"].split("/")[0]: x for x in d}


def edit_figs():
    rows = rd("dedup_edit_sensitivity.csv")
    edits = ["exact", "header", "inplace", "append", "insert", "delete", "reorder", "transform"]
    heat = ["whole", "fixed-8k", "cdc-8k", "cdcm-8k", "fastcdc-8k", "rabin-8k", "fixed-64k", "cdc-64k", "cdcm-64k"]
    tab = ["fixed-8k", "cdc-8k", "cdcm-8k", "fastcdc-8k", "rabin-8k", "fixed-64k", "cdc-64k", "cdcm-64k", "fastcdc-64k"]
    allabs = sorted({r["strategy"] for r in rows})
    cell = {}
    for e in edits:
        for l in allabs:
            by = defaultdict(list)
            for r in rows:
                if r["strategy"] == l and r["edit"] == e:
                    by[int(r["seed"])].append(r["new_bytes"] / r["variant_bytes"])
            vals = [100 * np.mean(v) for v in by.values()]
            NUM[f"edit_{e}_{l}"] = common.t_ci(vals)
            cell[(e, l)] = vals
    NUM["edit_seeds"] = len({int(r["seed"]) for r in rows})
    for l_a, l_b in (("cdcm-8k", "fixed-8k"), ("cdc-8k", "fixed-8k"), ("fastcdc-8k", "fixed-8k"), ("rabin-8k", "fixed-8k"), ("cdcm-64k", "fixed-64k")):
        NUM[f"edit_inplace_paired_{l_a}_vs_{l_b}"] = common.paired_ci(cell[("inplace", l_a)], cell[("inplace", l_b)])
    t = [r"\begin{tabular}{l" + "r" * len(tab) + "}", r"\toprule", "Edit & " + " & ".join(tex_escape(l) for l in tab) + r"\\", r"\midrule"]
    for e in edits:
        t.append(" & ".join([e] + [ci_fmt(cell[(e, l)], "{:.1f}")[3] for l in tab]) + r"\\")
    t += [r"\bottomrule", r"\end{tabular}"]
    write_tex("table_edit.tex", "\n".join(t))
    tab5 = ["fixed-8k", "cdc-8k", "cdcm-8k", "rabin-8k"]
    t = [r"\begin{tabular}{l" + "r" * len(tab5) + "}", r"\toprule", "Edit & " + " & ".join(tex_escape(l) for l in tab5) + r"\\", r"\midrule"]
    for e in edits:
        t.append(" & ".join([e] + [f"{common.t_ci(cell[(e, l)])[0]:.1f}" for l in tab5]) + r"\\")
    t += [r"\bottomrule", r"\end{tabular}"]
    write_tex("table_edit_main.tex", "\n".join(t))
    mat = np.array([[np.mean(cell[(e, l)]) for e in edits] for l in heat])
    fig, ax = plt.subplots(figsize=(3.5, 2.8))
    im = ax.imshow(mat, cmap="viridis_r", vmin=0, vmax=100, aspect="auto")
    ax.set_xticks(range(len(edits)))
    ax.set_xticklabels(edits, rotation=60, ha="right")
    ax.set_yticks(range(len(heat)))
    ax.set_yticklabels(heat)
    for i in range(len(heat)):
        for j in range(len(edits)):
            ax.text(j, i, f"{mat[i, j]:.0f}", ha="center", va="center", color="w" if mat[i, j] < 60 else "k", fontsize=6)
    ax.grid(False)
    fig.colorbar(im, ax=ax, label="% of variant stored as new bytes")
    fig.tight_layout()
    save(fig, "fig_edits")


def duprate_tenant():
    rows = rd("dedup_dup_rate.csv")
    fig, ax = plt.subplots(1, 2, figsize=(7.2, 2.4))
    ps = sorted({r["p_exact"] for r in rows})
    t = [r"\begin{tabular}{lrrrrr}", r"\toprule", r"Exact-duplicate probability & Realised exact-duplicate files & whole & fixed-8k & cdc-8k & cdcm-8k\\", r"\midrule"]
    labs = ("whole", "fixed-8k", "cdc-8k", "cdcm-8k")
    for lab in labs:
        m, e = [], []
        for p in ps:
            vals = [r["logical_bytes"] / r["chunk_bytes"] for r in rows if r["strategy"] == lab and r["p_exact"] == p]
            NUM[f"duprate_{lab}_{p}"] = common.t_ci(vals)
            c = common.t_ci(vals)
            m.append(c[0])
            e.append((c[2] - c[1]) / 2)
        ax[0].errorbar(ps, m, yerr=e, marker="o", ms=3, capsize=2, label=lab, color=COL[kind_of(lab)])
    for p in ps:
        ex = [r["exact_files"] for r in rows if r["p_exact"] == p and r["strategy"] == "whole"]
        cells = [ci_fmt([r["logical_bytes"] / r["chunk_bytes"] for r in rows if r["strategy"] == lab and r["p_exact"] == p], "{:.2f}")[3] for lab in labs]
        t.append(" & ".join([f"{p:.1f}", f"{np.mean(ex):.1f}"] + cells) + r"\\")
    t += [r"\bottomrule", r"\end{tabular}"]
    write_tex("table_duprate.tex", "\n".join(t))
    ax[0].set_xlabel("probability a derived file is an exact copy")
    ax[0].set_title("Dedup ratio vs. duplicate rate", fontsize=8)
    ax[0].legend(fontsize=6)
    tr = rd("dedup_tenant_scope.csv")
    cf = sorted({r["common_frac"] for r in tr})
    for mode, c in (("identical", "#9467bd"), ("random", "#2ca02c")):
        m, e = [], []
        for f in cf:
            vals = [100 * (r["tenant_bytes"] / r["global_bytes"] - 1) for r in tr if r["common_frac"] == f and r["mode"] == mode]
            cc = common.t_ci(vals)
            NUM[f"tenant_penalty_{mode}_{f}"] = cc
            m.append(cc[0])
            e.append((cc[2] - cc[1]) / 2)
        ax[1].errorbar(cf, m, yerr=e, marker="o", ms=3, capsize=2, label=f"{mode} shared draw", color=c)
    ax[1].set_xlabel("fraction of each tenant's files drawn from the shared pool")
    ax[1].set_ylabel("extra physical bytes (%)")
    ax[1].set_title("Cost of tenant-scoped dedup (cdcm-8k, 4 tenants)", fontsize=8)
    ax[1].legend(fontsize=6)
    fig.tight_layout()
    save(fig, "fig_duprate_tenant")
    t = [r"\begin{tabular}{rlrrr}", r"\toprule", r"Shared fraction & Shared draw & Global ratio & Per-tenant ratio & Extra physical bytes (\%)\\", r"\midrule"]
    for f in cf:
        for mode in ("identical", "random"):
            sel = [r for r in tr if r["common_frac"] == f and r["mode"] == mode]
            t.append(" & ".join([f"{f:.2f}", mode, ci_fmt([r["logical_bytes"] / r["global_bytes"] for r in sel], "{:.2f}")[3],
                                  ci_fmt([r["logical_bytes"] / r["tenant_bytes"] for r in sel], "{:.2f}")[3],
                                  ci_fmt([100 * (r["tenant_bytes"] / r["global_bytes"] - 1) for r in sel], "{:.1f}")[3]]) + r"\\")
    t += [r"\bottomrule", r"\end{tabular}"]
    write_tex("table_tenant.tex", "\n".join(t))


def security_tables():
    from run_security import auc

    S = json.loads((common.RAW / "security_summary.json").read_text())
    c = rd("security_corruption.csv")
    t = [r"\begin{tabular}{lrrrrrr}", r"\toprule", r"Strategy & Chunk flips & Detected on read & Silent if verify off & Detected by scrub & Manifest flips detected (read / scrub)\\", r"\midrule"]
    for r in c:
        t.append(" & ".join([tex_escape(r["strategy"])] + [str(int(r[k])) for k in ("trials", "detected_on_read", "silent_wrong_bytes_without_verify", "detected_by_scrub")]
                            + [f"{int(r['manifest_flip_detected_on_read'])} / {int(r['manifest_flip_detected_by_scrub'])}"]) + r"\\")
    t += [r"\bottomrule", r"\end{tabular}"]
    write_tex("table_corruption.tex", "\n".join(t).replace("rrrrrr", "rrrrr", 1))
    NUM["corruption"] = {r["strategy"]: {k: int(r[k]) for k in r if k != "strategy"} for r in c}
    NUM["manifest_fuzz"] = S["manifest_fuzz"]
    NUM["migration"] = S["migration"]
    NUM["authz"] = S["authz"]
    NUM["leak_load"] = S["leakage_load"]
    ir = rd("security_interrupted.csv")
    NUM["interrupted"] = {
        "cases": len(ir),
        "inject_cases": sum(1 for r in ir if r["mode"] == "inject"),
        "kill_cases": sum(1 for r in ir if r["mode"] == "os_exit"),
        "visible_partial": int(sum(r["asset_visible_after_crash"] for r in ir if r["point"] != "after_commit")),
        "after_commit_visible": int(sum(r["asset_visible_after_crash"] for r in ir if r["point"] == "after_commit")),
        "recover_final_ok": int(sum(r["final_read_ok"] for r in ir)),
        "files_after_recover_nonlive": int(sum(r["files_after_recover"] for r in ir if r["asset_visible_after_crash"] == 0)),
        "max_orphan_files": int(max(r["files_after_crash"] for r in ir if r["asset_visible_after_crash"] == 0)),
    }
    az = rd("security_authz.csv")
    t = [r"\begin{tabular}{llrr}", r"\toprule", r"Probe & Expected & Configurations as expected & Outcome\\", r"\midrule"]
    seen = []
    for r in az:
        if r["probe"] not in seen:
            seen.append(r["probe"])
    for p in seen:
        sel = [r for r in az if r["probe"] == p]
        outs = sorted({r["outcome"] for r in sel})
        t.append(" & ".join([tex_escape(p), tex_escape(sel[0]["expected"]), f"{int(sum(r['as_expected'] for r in sel))}/{len(sel)}", tex_escape(", ".join(outs))]) + r"\\")
    t += [r"\bottomrule", r"\end{tabular}"]
    write_tex("table_authz.tex", "\n".join(t))

    pr = rd("security_leakage_probes.csv")
    stor = rd("security_leakage_storage.csv")
    cfgs = list(dict.fromkeys(p["config"] for p in pr))
    rng = np.random.default_rng(0)
    N_BOOT, N_PERM, N_PERM_TEST = 1000, 400, 5000

    def cells(sel, field, lv_hit, lv_miss=0.0):
        """{object size: {run: (present timings, absent timings)}}. Timings are negated so that larger means faster."""
        out: dict = {}
        for p in sel:
            if p["overlap"] in (lv_hit, lv_miss):
                c = out.setdefault(p["object_bytes"], {}).setdefault(int(p["run"]), ([], []))
                c[0 if p["overlap"] == lv_hit else 1].append(-p[field])
        return {sz: {r: (np.array(h), np.array(m)) for r, (h, m) in runs.items()} for sz, runs in out.items()}

    def per_size(cl, runs=None):
        """Per object size: AUC that a present object ingests faster, pooling the chosen runs (runs may repeat)."""
        res = {}
        for sz, byrun in sorted(cl.items()):
            chosen = list(byrun) if runs is None else [r for r in runs if r in byrun]
            h = np.concatenate([byrun[r][0] for r in chosen])
            m = np.concatenate([byrun[r][1] for r in chosen])
            res[sz] = auc(h, m)
        return res

    def stats(cl, runs=None):
        a = np.array(list(per_size(cl, runs).values()))
        return float(a.mean()), float(np.maximum(a, 1 - a).mean())

    def run_boot(cl):
        """Percentile intervals from resampling whole runs (the unit of independence): the signed AUC, the per-size
        either-direction AUC, and the direction-neutral AUC max(AUC, 1 - AUC) of the same resampled signed AUC."""
        run_ids = sorted({r for byrun in cl.values() for r in byrun})
        d, a_ = [], []
        for _ in range(N_BOOT):
            x, y = stats(cl, list(rng.choice(run_ids, len(run_ids))))
            d.append(x)
            a_.append(y)
        n_ = np.maximum(d, 1 - np.asarray(d))
        return ((float(np.percentile(d, 2.5)), float(np.percentile(d, 97.5))), (float(np.percentile(a_, 2.5)), float(np.percentile(a_, 97.5))),
                (float(np.percentile(n_, 2.5)), float(np.percentile(n_, 97.5))))

    def perm_null(cl):
        """Either-direction AUC when present/absent labels are shuffled within object size: the value expected from noise alone."""
        pooled = {}
        for sz, byrun in cl.items():
            h = np.concatenate([v[0] for v in byrun.values()])
            m = np.concatenate([v[1] for v in byrun.values()])
            pooled[sz] = (np.concatenate([h, m]), len(h))
        vals = []
        for _ in range(N_PERM):
            per = []
            for allv, nh in pooled.values():
                q = rng.permutation(allv)
                a = auc(q[:nh], q[nh:])
                per.append(max(a, 1 - a))
            vals.append(np.mean(per))
        return float(np.mean(vals)), float(np.percentile(vals, 95))

    def fmt_auc(a, lo, hi):
        return f"$\\geq${lo:.2f} ({a:.2f})" if lo >= 0.99 else f"{a:.2f} [{lo:.2f}, {hi:.2f}]"

    def fmt_p(p):
        return f"$<${1 / (N_PERM_TEST + 1):.4f}" if p <= 1.5 / (N_PERM_TEST + 1) else f"{p:.3f}"

    L = {}
    SIZES = sorted({int(p["object_bytes"]) for p in pr})
    t = [r"\begin{tabular}{lrrrrrrrrr}", r"\toprule", r"& & \multicolumn{3}{c}{1st probe} & \multicolumn{3}{c}{2nd tenant} & &\\", r"\cmidrule(lr){3-5}\cmidrule(lr){6-8}",
         r"Configuration & Receipt acc. & AUC [CI] & $A^{\ast}$ [CI] & $p$ & AUC [CI] & $A^{\ast}$ [CI] & $p$ & Median ms (present / absent) & Phys.\ / logical\\", r"\midrule"]
    t_size = [r"\begin{tabular}{l" + "r" * len(SIZES) + "}", r"\toprule", "Configuration & " + " & ".join(f"{sz // 1024}\\,KiB" for sz in SIZES) + r"\\", r"\midrule"]
    for cfg in cfgs:
        sel = [p for p in pr if p["config"] == cfg]
        cl1 = cells(sel, "t_first_s", 1.0)
        cl2 = cells(sel, "t_second_tenant_s", 1.0)
        a1, s1 = stats(cl1)
        (lo, hi), (slo, shi), (nlo, nhi) = run_boot(cl1)
        a2, s2 = stats(cl2)
        (lo2, hi2), (slo2, shi2), (nlo2, nhi2) = run_boot(cl2)
        null_mean, null95 = perm_null(cl1)
        null_mean2, null95_2 = perm_null(cl2)
        pt1 = stratified_perm_test({sz: list(byrun.values()) for sz, byrun in cl1.items()}, N_PERM_TEST, rng)
        pt2 = stratified_perm_test({sz: list(byrun.values()) for sz, byrun in cl2.items()}, N_PERM_TEST, rng)
        hit = np.concatenate([h for byrun in cl1.values() for h, _ in byrun.values()])
        miss = np.concatenate([m for byrun in cl1.values() for _, m in byrun.values()])
        ps = per_size(cl1)
        ps_p = {int(sz): stratified_perm_test({sz: list(byrun.values())}, N_PERM_TEST, rng)["p"] for sz, byrun in cl1.items()}
        per_run = [auc(h, m) for byrun in cl1.values() for h, m in byrun.values()]
        part = {}
        for lv in (0.25, 0.5, 0.75):
            part[lv] = stats(cells(sel, "t_first_s", lv))[0]
        n1, n2 = direction_neutral(a1), direction_neutral(a2)
        acc = float("nan")
        rec = [p for p in sel if p["receipt_new_bytes"] != "" and p["overlap"] in (0.0, 1.0)]
        if rec:
            acc = float(np.mean([(p["receipt_new_bytes"] == 0) == (p["overlap"] == 1.0) for p in rec]))
        ss = [r for r in stor if r["config"] == cfg]
        phys = float(np.mean([r["chunk_bytes"] / r["logical_bytes"] for r in ss]))
        recpart = {}
        if rec:
            for lv in LEVELS_:
                v = [1 - p["receipt_new_bytes"] / p["object_bytes"] for p in sel if p["overlap"] == lv and p["receipt_new_bytes"] != ""]
                recpart[lv] = float(np.mean(v))
        n_runs = len({int(p["run"]) for p in sel})
        L[cfg] = {"auc": a1, "auc_lo": lo, "auc_hi": hi, "sep": s1, "sep_lo": slo, "sep_hi": shi, "null_mean": null_mean, "null95": null95,
                  "auc2": a2, "auc2_lo": lo2, "auc2_hi": hi2, "sep2": s2, "sep2_lo": slo2, "sep2_hi": shi2, "null95_2": null95_2, "p1": pt1["p"], "p2": pt2["p"],
                  "neutral": n1, "neutral_lo": nlo, "neutral_hi": nhi, "neutral2": n2, "neutral2_lo": nlo2, "neutral2_hi": nhi2,
                  "neutral_null": pt1["null_neutral_mean"], "neutral2_null": pt2["null_neutral_mean"],
                  "receipt_acc": acc, "phys_over_logical": phys, "partial_auc": part, "partial_neutral": {lv: direction_neutral(v) for lv, v in part.items()},
                  "median_ms_hit": float(-np.median(hit) * 1e3), "median_ms_miss": float(-np.median(miss) * 1e3), "per_run_min": min(per_run), "per_run_max": max(per_run),
                  "by_size_p": ps_p, "by_size": {int(k): v for k, v in ps.items()}, "by_size_sep": {int(k): max(v, 1 - v) for k, v in ps.items()},
                  "receipt_dedup_fraction": recpart, "probes": len(sel), "n_hit": len(hit), "n_miss": len(miss), "n_runs": n_runs}
        t.append(" & ".join([tex_escape(cfg), "n/a" if acc != acc else f"{acc:.2f}", fmt_auc(a1, lo, hi), fmt_auc(n1, nlo, nhi), fmt_p(pt1["p"]),
                             fmt_auc(a2, lo2, hi2), fmt_auc(n2, nlo2, nhi2), fmt_p(pt2["p"]),
                             f"{L[cfg]['median_ms_hit']:.1f} / {L[cfg]['median_ms_miss']:.1f}", f"{phys:.2f}"]) + r"\\")
        t_size.append(" & ".join([tex_escape(cfg)] + [f"{ps[sz]:.2f} / {direction_neutral(ps[sz]):.2f} ({fmt_p(ps_p[int(sz)])})" for sz in SIZES]) + r"\\")
    t += [r"\bottomrule", r"\end{tabular}"]
    t_size += [r"\bottomrule", r"\end{tabular}"]
    write_tex("table_leakage.tex", "\n".join(t))
    write_tex("table_leak_size.tex", "\n".join(t_size))
    t = [r"\begin{tabular}{lrrrr}", r"\toprule", r"Configuration & AUC / $A^{\ast}$, 25\% overlap & 50\% overlap & 75\% overlap & Receipt: deduplicated fraction at 0 / 25 / 50 / 75 / 100\%\\", r"\midrule"]
    for cfg in cfgs:
        x = L[cfg]
        rp = " / ".join(f"{x['receipt_dedup_fraction'][lv]:.2f}" for lv in LEVELS_) if x["receipt_dedup_fraction"] else "n/a"
        t.append(" & ".join([tex_escape(cfg)] + [f"{x['partial_auc'][lv]:.2f} / {x['partial_neutral'][lv]:.2f}" for lv in (0.25, 0.5, 0.75)] + [rp]) + r"\\")
    t += [r"\bottomrule", r"\end{tabular}"]
    write_tex("table_partial.tex", "\n".join(t))
    NUM["leakage"] = L


LEVELS_ = (0.0, 0.25, 0.5, 0.75, 1.0)


def main():
    main_tables()
    sweep_figs()
    real_tables()
    real_matched()
    real_multi_tables()
    edit_figs()
    duprate_tenant()
    security_tables()
    import analyze_pack

    pack_macros = analyze_pack.run(rd, write_tex, tex_escape, NUM)
    common.dump_json(common.RAW / "derived_numbers.json", NUM)
    NUM["_macros"] = pack_macros
    write_macros(NUM, rd)
    print(f"tables -> {OUT}, figures -> {FIG}")


if __name__ == "__main__":
    main()
