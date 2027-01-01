"""Tables, figures and number macros for the concurrency, contention-leakage and failure experiments.

Reads results/raw/conc_*.csv, fail_cases.csv and the summaries; writes paper/generated/table_conc_*.tex,
table_fail.tex, macros_conc.tex, results/figures/fig_conc_*.{pdf,png} and results/raw/conc_derived.json.
Only units with valid=1 enter a statistic; the counts of invalid units are reported.
"""

from __future__ import annotations

import csv
import json
from collections import defaultdict

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

import common
from stats_extra import auc, direction_neutral, stratified_perm_test

OUT, FIG, RAW = common.GENERATED, common.FIG, common.RAW
MIB = 2**20
plt.rcParams.update({"font.size": 8, "axes.grid": True, "grid.alpha": 0.3, "figure.dpi": 150, "pdf.fonttype": 42})
WL = json.loads((common.STUDY / "bench" / "concurrency_workload.json").read_text())
M: dict[str, str] = {}
D: dict = {}
NUMW = {1: "One", 2: "Two", 4: "Four", 8: "Eight", 0: "Zero", 6: "Six"}


INCLUDE_INVALID = False


def rd(name):
    with open(RAW / name) as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        for k, v in r.items():
            try:
                r[k] = float(v)
            except (ValueError, TypeError):
                pass
        if INCLUDE_INVALID and "valid" in r:
            r["valid"] = 1.0
    return rows


def save(fig, name):
    FIG.mkdir(parents=True, exist_ok=True)
    fig.savefig(FIG / f"{name}.pdf", metadata={"CreationDate": None, "Creator": None, "Producer": None})
    fig.savefig(FIG / f"{name}.png")
    plt.close(fig)


def f1(x, fmt=".1f"):
    return "--" if x != x else format(x, fmt)


def pct(x, q):
    return float(np.percentile(np.asarray(x, float), q)) if len(x) else float("nan")


def lay(s):
    return {"file": "File", "pack": "Pack"}[s]


def throughput():
    trials = rd("conc_trials.csv")
    ops = rd("conc_ops.csv")
    valid = [t for t in trials if t["valid"] == 1]
    D["throughput_trials"] = {"all": len(trials), "valid": len(valid), "invalid": len(trials) - len(valid),
                              "load_min": min(min(t["load1m_start"], t["load1m_end"]) for t in trials),
                              "load_max": max(max(t["load1m_start"], t["load1m_end"]) for t in trials),
                              "valid_load_max": max((max(t["load1m_start"], t["load1m_end"]) for t in valid), default=float("nan"))}
    vkey = {(t["plan_index"]) for t in valid}
    vops = [o for o in ops if o["plan_index"] in vkey]
    layouts = sorted({t["layout"] for t in trials})
    writers = sorted({int(t["writers"]) for t in trials})
    readers = sorted({int(t["mixed_readers"]) for t in trials})
    cell = {}
    for L in layouts:
        for W in writers:
            ts = [t for t in valid if t["layout"] == L and t["writers"] == W]
            if not ts:
                continue
            ing = [o for o in vops if o["layout"] == L and o["writers"] == W and o["phase"] == "ingest"]
            ro = [o for o in vops if o["layout"] == L and o["writers"] == W and o["phase"] == "readonly"]
            lat = [o["latency_s"] for o in ing]
            lock = [o["db_lock_s"] + o["append_lock_s"] for o in ing]
            mib = [t["logical_ingest_bytes"] / MIB / t["ingest_wall_s"] for t in ts]
            ro_mib = [t["readonly_bytes"] / MIB / t["readonly_wall_s"] for t in ts]
            c = {"trials": len(ts), "ingest_mib_s_med": float(np.median(mib)), "ingest_mib_s_min": min(mib), "ingest_mib_s_max": max(mib),
                 "ingest_ops_s_med": float(np.median([t["ingest_ops"] / t["ingest_wall_s"] for t in ts])),
                 "ing_p50_ms": pct(lat, 50) * 1e3, "ing_p95_ms": pct(lat, 95) * 1e3, "ing_p99_ms": pct(lat, 99) * 1e3,
                 "lock_share": float(np.sum(lock) / np.sum(lat)), "db_lock_p99_ms": pct([o["db_lock_s"] for o in ing], 99) * 1e3,
                 "append_lock_p99_ms": pct([o["append_lock_s"] for o in ing], 99) * 1e3,
                 "ro_mib_s_med": float(np.median(ro_mib)), "ro_p50_ms": pct([o["latency_s"] for o in ro], 50) * 1e3,
                 "ro_p99_ms": pct([o["latency_s"] for o in ro], 99) * 1e3,
                 "amp": float(np.median([t["chunk_bytes"] / t["unique_chunk_bytes"] for t in ts])),
                 "amp_max": max(t["chunk_bytes"] / t["unique_chunk_bytes"] for t in ts),
                 "alloc_amp": float(np.median([t["chunk_alloc_bytes"] / t["unique_chunk_bytes"] for t in ts])),
                 "dead_mib_med": float(np.median([t["recover_dead_bytes"] for t in ts])) / MIB,
                 "dead_mib_max": max(t["recover_dead_bytes"] for t in ts) / MIB,
                 "phys_logical": float(np.median([t["chunk_bytes"] / t["logical_bytes"] for t in ts])),
                 "index_b_per_chunk": float(np.median([t["index_bytes"] / t["unique_chunks"] for t in ts])),
                 "db_mib": float(np.median([t["db_alloc_bytes"] for t in ts])) / MIB,
                 "recover_ms": float(np.median([t["recover_s"] for t in ts])) * 1e3, "recover_ms_max": max(t["recover_s"] for t in ts) * 1e3,
                 "scrub_s": float(np.median([t["scrub_s"] for t in ts])), "verify_s": float(np.median([t["verify_s"] for t in ts])),
                 "read_failures": int(sum(t["read_failures"] for t in ts)), "verify_wrong": int(sum(t["verify_wrong_bytes"] + t["verify_errors"] for t in ts)),
                 "scrub_bad": int(sum(t["scrub_bad"] for t in ts)), "dup_versions": int(sum(t["duplicate_versions"] for t in ts)),
                 "unique_chunks": float(np.median([t["unique_chunks"] for t in ts])),
                 "unique_chunks_range": max(t["unique_chunks"] for t in ts) - min(t["unique_chunks"] for t in ts)}
            for R in readers:
                tr = [t for t in ts if t["mixed_readers"] == R]
                mo = [o for o in vops if o["layout"] == L and o["writers"] == W and o["mixed_readers"] == R and o["phase"] == "mixed"]
                c[f"mixed_w_mib_s_R{R}"] = float(np.median([t["logical_mixed_bytes"] / MIB / t["mixed_wall_s"] for t in tr])) if tr else float("nan")
                c[f"mixed_w_p99_ms_R{R}"] = pct([o["latency_s"] for o in mo if o["op"] == "ingest"], 99) * 1e3
                gets = [o for o in mo if o["op"] == "get"]
                c[f"mixed_get_p99_ms_R{R}"] = pct([o["latency_s"] for o in gets], 99) * 1e3 if gets else float("nan")
                c[f"mixed_gets_R{R}"] = len(gets)
            cell[(L, W)] = c
    D["throughput"] = {f"{L}/{W}": c for (L, W), c in cell.items()}
    t = [r"\begin{tabular}{lrrrrrrrrrr}", r"\toprule",
         r"Layout & $W$ & Trials & Ingest MiB/s [min--max] & p50 / p95 / p99 ms & Lock share & DB lock p99 ms & Mixed write MiB/s, $R{=}0$ / $R{=}4$ & Mixed read p99 ms & Read-only MiB/s & Read p50 / p99 ms\\",
         r"\midrule"]
    rh = readers[-1]
    for L in layouts:
        for W in writers:
            if (L, W) not in cell:
                t.append(f"{lay(L)} & {W} & 0 & \\multicolumn{{8}}{{l}}{{no valid trial}}\\\\")
    for (L, W), c in cell.items():
        t.append(f"{lay(L)} & {W} & {c['trials']} & {c['ingest_mib_s_med']:.1f} [{c['ingest_mib_s_min']:.1f}--{c['ingest_mib_s_max']:.1f}] & "
                 f"{c['ing_p50_ms']:.1f} / {c['ing_p95_ms']:.1f} / {c['ing_p99_ms']:.1f} & {100 * c['lock_share']:.0f}\\% & {c['db_lock_p99_ms']:.1f} & "
                 f"{f1(c[f'mixed_w_mib_s_R{readers[0]}'])} / {f1(c[f'mixed_w_mib_s_R{rh}'])} & {f1(c[f'mixed_get_p99_ms_R{rh}'])} & "
                 f"{c['ro_mib_s_med']:.1f} & {c['ro_p50_ms']:.1f} / {c['ro_p99_ms']:.1f}\\\\")
    t += [r"\bottomrule", r"\end{tabular}"]
    (OUT / "table_conc_throughput.tex").write_text("\n".join(t) + "\n")
    t = [r"\begin{tabular}{lrrrrrrrrr}", r"\toprule",
         r"Layout & $W$ & Stored / unique chunk bytes [max] & Allocated / unique & Dead MiB [max] & Index B/chunk & Catalog MiB & Recover ms [max] & Scrub s & Verify s\\",
         r"\midrule"]
    for (L, W), c in cell.items():
        t.append(f"{lay(L)} & {W} & {c['amp']:.4f} [{c['amp_max']:.4f}] & {c['alloc_amp']:.3f} & {c['dead_mib_med']:.2f} [{c['dead_mib_max']:.2f}] & "
                 f"{c['index_b_per_chunk']:.0f} & {c['db_mib']:.1f} & {c['recover_ms']:.0f} [{c['recover_ms_max']:.0f}] & {c['scrub_s']:.2f} & {c['verify_s']:.2f}\\\\")
    t += [r"\bottomrule", r"\end{tabular}"]
    (OUT / "table_conc_storage.tex").write_text("\n".join(t) + "\n")

    fig, ax = plt.subplots(1, 2, figsize=(7, 2.4))
    for L, mk in zip(layouts, "os"):
        ws = [W for W in writers if (L, W) in cell]
        for tt in [t for t in valid if t["layout"] == L]:
            ax[0].scatter(tt["writers"], tt["logical_ingest_bytes"] / MIB / tt["ingest_wall_s"], s=8, marker=mk, color="0.6", zorder=1)
        ax[0].plot(ws, [cell[(L, W)]["ingest_mib_s_med"] for W in ws], marker=mk, label=f"{lay(L)} ingest")
        ax[0].plot(ws, [cell[(L, W)]["ro_mib_s_med"] for W in ws], marker=mk, ls="--", label=f"{lay(L)} read-only")
        ax[1].plot(ws, [cell[(L, W)]["ing_p99_ms"] for W in ws], marker=mk, label=f"{lay(L)} ingest p99")
        ax[1].plot(ws, [cell[(L, W)]["ing_p50_ms"] for W in ws], marker=mk, ls=":", label=f"{lay(L)} ingest p50")
    for a in ax:
        a.set_xscale("log", base=2)
        a.set_xticks(writers, [str(w) for w in writers])
        a.set_xlabel("concurrent processes")
    ax[0].set_ylabel("MiB/s (logical)")
    ax[1].set_ylabel("latency per object (ms)")
    ax[1].set_yscale("log")
    ax[0].legend(fontsize=6, loc="upper left")
    ax[1].legend(fontsize=6, loc="upper left", bbox_to_anchor=(1.01, 1.0), borderaxespad=0)
    fig.tight_layout()
    save(fig, "fig_conc_throughput")

    growth = [g for g in rd("conc_index_growth.csv") if g["valid"] == 1]
    fig, ax = plt.subplots(figsize=(3.4, 2.4))
    for L, mk in zip(layouts, "os"):
        vw = [W for W in writers if (L, W) in cell]
        for W, colr in zip([vw[0], vw[-1]] if vw else [], ("C0", "C3")):
            pts = [g for g in growth if g["layout"] == L and g["writers"] == W and g["repeat"] == min(g2["repeat"] for g2 in growth if g2["layout"] == L and g2["writers"] == W)]
            pts = [g for g in pts if g["plan_index"] == min(p["plan_index"] for p in pts)] if pts else []
            if pts:
                ax.plot([p["logical_bytes"] / MIB for p in pts], [p["unique_chunks"] / 1000 for p in pts], ls="-" if L == "file" else "--", color=colr,
                        label=f"{lay(L)}, $W={W}$")
    ax.set_xlabel("logical bytes committed (MiB)")
    ax.set_ylabel("chunk index entries (thousands)")
    ax.legend(fontsize=6)
    fig.tight_layout()
    save(fig, "fig_conc_index")
    slopes = {}
    for L in layouts:
        x = [g["logical_bytes"] / MIB for g in growth if g["layout"] == L]
        y = [g["unique_chunks"] for g in growth if g["layout"] == L]
        if len(x) > 2:
            slopes[L] = float(np.polyfit(x, y, 1)[0])
    D["index_growth_chunks_per_logical_mib"] = slopes
    return cell, writers, readers, layouts


def leak_stats(rows, field, rng, n_perm, n_boot):
    sizes = sorted({r["object_bytes"] for r in rows})
    runs = sorted({r["run"] for r in rows})
    by = defaultdict(lambda: ([], []))
    for r in rows:
        by[(r["object_bytes"], r["run"])][0 if r["present"] == 1 else 1].append(-r[field])
    cells = {sz: [(np.array(by[(sz, rn)][0]), np.array(by[(sz, rn)][1])) for rn in runs if by[(sz, rn)][0] and by[(sz, rn)][1]] for sz in sizes}
    cells = {k: v for k, v in cells.items() if v}
    pt = stratified_perm_test(cells, n_perm, rng)
    boots = []
    for _ in range(n_boot):
        vals = []
        for sz, units in cells.items():
            pick = [units[i] for i in rng.integers(len(units), size=len(units))]
            vals.append(auc(np.concatenate([u[0] for u in pick]), np.concatenate([u[1] for u in pick])))
        boots.append(float(np.mean(vals)))
    boots = np.array(boots)
    nb = np.maximum(boots, 1 - boots)
    a = pt["stat"]
    pres = [r[field] for r in rows if r["present"] == 1]
    absn = [r[field] for r in rows if r["present"] == 0]
    return {"auc": a, "auc_lo": float(np.percentile(boots, 2.5)), "auc_hi": float(np.percentile(boots, 97.5)), "astar": direction_neutral(a),
            "astar_lo": float(np.percentile(nb, 2.5)), "astar_hi": float(np.percentile(nb, 97.5)), "p": pt["p"], "astar_null": pt["null_neutral_mean"],
            "ms_present": float(np.median(pres)) * 1e3, "ms_absent": float(np.median(absn)) * 1e3, "n_present": len(pres), "n_absent": len(absn),
            "units": sum(len(v) for v in cells.values())}


def fmt_p(p, n_perm):
    if p <= 1 / n_perm:
        return f"$<${1 / n_perm:.4f}"
    return f"{p:.4f}" if p < 0.001 else f"{p:.3f}"


def leakage():
    lw = WL["leakage"]
    probes = rd("conc_leakage_probes.csv")
    blocks = rd("conc_leakage_blocks.csv")
    vprobes = [p for p in probes if p["valid"] == 1]
    units = {(b["run"], b["object_bytes"], b["valid"]) for b in blocks}
    D["leak_units"] = {"all": len({u[:2] for u in units}), "valid": len({u[:2] for u in units if u[2] == 1})}
    D["leak_load"] = {"min": min(min(b["load1m_block_start"], b["load1m_block_end"]) for b in blocks),
                      "max": max(max(b["load1m_block_start"], b["load1m_block_end"]) for b in blocks)}
    n_perm = lw["n_perm"]
    rng = np.random.default_rng(20261231)
    configs = list(lw["configs"])
    layouts = sorted({p["layout"] for p in probes})
    bgs = sorted({int(p["background"]) for p in probes})
    res = {}
    for cfg in configs:
        for L in layouts:
            for B in bgs:
                sel = [p for p in vprobes if p["config"] == cfg and p["layout"] == L and p["background"] == B]
                if not sel:
                    continue
                bl = [b for b in blocks if b["valid"] == 1 and b["config"] == cfg and b["layout"] == L and b["background"] == B]
                r1 = leak_stats(sel, "t_first_s", rng, n_perm, lw["n_boot"])
                r2 = leak_stats(sel, "t_second_tenant_s", rng, n_perm, lw["n_boot"])
                r1.update({f"second_{k}": v for k, v in r2.items()})
                r1["phys_over_logical"] = float(np.sum([b["chunk_bytes"] for b in bl]) / np.sum([b["logical_bytes"] for b in bl]))
                r1["bg_ops"] = float(np.median([b["bg_ingests"] + b["bg_gets"] for b in bl]))
                r1["lock_ms_present"] = float(np.median([p["db_lock_s"] + p["append_lock_s"] for p in sel if p["present"] == 1])) * 1e3
                res[(cfg, L, B)] = r1
    D["leakage"] = {f"{c}/{L}/{B}": v for (c, L, B), v in res.items()}
    hdr = " & ".join([f"$B={B}$" for B in bgs])
    t = [r"\begin{tabular}{ll" + "r" * len(bgs) + "rr}", r"\toprule",
         r"Configuration & Layout & " + hdr + r" & Second tenant, $B=" + str(bgs[-1]) + r"$ & Median ms present / absent, $B=" + str(bgs[-1]) + r"$\\",
         r"\midrule"]
    for cfg in configs:
        for L in layouts:
            cells = []
            for B in bgs:
                x = res.get((cfg, L, B))
                cells.append("--" if x is None else f"{x['auc']:.2f} / {x['astar']:.2f} ({fmt_p(x['p'], n_perm)})")
            x = res.get((cfg, L, bgs[-1]))
            sec = "--" if x is None else f"{x['second_auc']:.2f} / {x['second_astar']:.2f} ({fmt_p(x['second_p'], n_perm)})"
            med = "--" if x is None else f"{x['ms_present']:.1f} / {x['ms_absent']:.1f}"
            t.append(f"{cfg} & {lay(L)} & " + " & ".join(cells) + f" & {sec} & {med}\\\\")
    t += [r"\bottomrule", r"\end{tabular}"]
    (OUT / "table_conc_leakage.tex").write_text("\n".join(t) + "\n")
    fig, ax = plt.subplots(1, len(layouts), figsize=(7, 2.4), sharey=True)
    ax = np.atleast_1d(ax)
    for a, L in zip(ax, layouts):
        for k, cfg in enumerate(configs):
            xs = [B for B in bgs if (cfg, L, B) in res]
            ys = [res[(cfg, L, B)]["astar"] for B in xs]
            lo = [res[(cfg, L, B)]["astar"] - res[(cfg, L, B)]["astar_lo"] for B in xs]
            hi = [res[(cfg, L, B)]["astar_hi"] - res[(cfg, L, B)]["astar"] for B in xs]
            a.errorbar(np.array(xs) + 0.08 * (k - 1.5), ys, yerr=[lo, hi], marker="os^D"[k], capsize=2, label=cfg)
        nulls = [res[k]["astar_null"] for k in res if k[1] == L]
        a.axhline(float(np.mean(nulls)), color="0.5", ls=":", lw=1)
        a.set_title(f"{lay(L)} layout")
        a.set_xticks(bgs)
        a.set_xlabel("background tenant processes $B$")
    ax[0].set_ylabel(r"$A^{\ast}$ (first probe)")
    h, lab = ax[0].get_legend_handles_labels()
    fig.legend(h, lab, fontsize=6, loc="upper center", ncol=len(lab), frameon=False)
    fig.tight_layout(rect=(0, 0, 1, 0.9))
    save(fig, "fig_conc_leakage")
    return res, configs, layouts, bgs


def failures():
    rows = rd("fail_cases.csv")
    v = [r for r in rows if r["valid"] == 1]
    D["fail_units"] = {"cases_all": len(rows), "cases_valid": len(v), "invalid": len(rows) - len(v)}
    fams = ["kill", "truncate", "torn_wal", "conc_kill"]
    label = {"kill": "Process killed during one ingest", "truncate": "Committed data truncated", "torn_wal": "WAL frames lost or corrupted",
             "conc_kill": "Four writers killed (SIGKILL)"}
    t = [r"\begin{tabular}{lrrrrrrrr}", r"\toprule",
         r"Failure family & Cases (file / pack) & As expected & Prior assets exact & Affected: exact / detected / absent & Silent wrong & Leftovers & Recover ms file / pack (median)\\",
         r"\midrule"]
    tot = defaultdict(int)
    for f in fams:
        rr = [r for r in v if r["family"] == f]
        if not rr:
            continue
        nf, npk = sum(r["layout"] == "file" for r in rr), sum(r["layout"] == "pack" for r in rr)
        ok = sum(int(r["as_expected"]) for r in rr)
        prior = sum(int(r["post_exact"]) for r in rr)
        prior_n = sum(int(r["post_exact"] + r["post_detected"] + r["post_absent"] + r["post_silent_wrong"]) for r in rr)
        ex, de, ab = (sum(int(r[f"extra_post_{k}"]) for r in rr) for k in ("exact", "detected", "absent"))
        sil = sum(int(r["post_silent_wrong"] + r["extra_post_silent_wrong"]) for r in rr)
        left = sum(int(r["leftovers_after_recover"]) for r in rr)
        rf = np.median([r["recover_s"] for r in rr if r["layout"] == "file"]) * 1e3
        rp = np.median([r["recover_s"] for r in rr if r["layout"] == "pack"]) * 1e3
        t.append(f"{label[f]} & {nf} / {npk} & {ok}/{len(rr)} & {prior}/{prior_n} & {ex} / {de} / {ab} & {sil} & {left} & {f1(rf, '.0f')} / {f1(rp, '.0f')}\\\\")
        D[f"fail_{f}"] = {"cases": len(rr), "as_expected": ok, "prior_exact": prior, "prior_total": prior_n, "affected_exact": ex, "affected_detected": de,
                          "affected_absent": ab, "silent": sil, "leftovers": left, "recover_ms_file": float(rf), "recover_ms_pack": float(rp),
                          "max_recover_ms": max(r["recover_s"] for r in rr) * 1e3}
        for k in ("cases", "as_expected", "silent"):
            tot[k] += D[f"fail_{f}"][k]
    t += [r"\bottomrule", r"\end{tabular}"]
    (OUT / "table_fail.tex").write_text("\n".join(t) + "\n")
    D["fail_total"] = dict(tot)
    tw = [r for r in v if r["family"] == "torn_wal"]
    D["fail_torn"] = {c: sorted({int(r["late_surviving"]) for r in tw if r["case"] == c}) for c in sorted({r["case"] for r in tw})}
    ck = [r for r in v if r["family"] == "conc_kill"]
    if ck:
        D["fail_conc"] = {"acked": int(sum(r["late_acked"] for r in ck)), "surviving": int(sum(r["late_surviving"] for r in ck)),
                          "unacked_committed": int(sum(r["late_surviving"] - r["late_acked"] for r in ck)),
                          "dead_mib": float(sum(r["dead_bytes"] for r in ck)) / MIB, "orphans": int(sum(r["orphans_removed"] for r in ck))}
    tr = [r for r in v if r["family"] == "truncate" and r["expected"] == "detected_loss"]
    D["fail_trunc_scrub_min"] = int(min(r["scrub_bad"] for r in tr)) if tr else 0


def macros(cell, writers, readers, layouts, leak, configs, llayouts, bgs):
    tt = D["throughput_trials"]
    M["ConcTrials"], M["ConcTrialsValid"], M["ConcTrialsInvalid"] = str(tt["all"]), str(tt["valid"]), str(tt["invalid"])
    M["ConcLoadMin"], M["ConcLoadMax"], M["ConcValidLoadMax"] = f"{tt['load_min']:.1f}", f"{tt['load_max']:.1f}", f"{tt['valid_load_max']:.1f}"
    cs = json.loads((RAW / "conc_summary.json").read_text())
    M["ConcLogicalPerPhaseMiB"] = f"{cs['throughput']['logical_bytes_per_phase']['ingest'] / MIB:.0f}"
    M["ConcMixedLogicalMiB"] = f"{cs['throughput']['logical_bytes_per_phase']['mixed'] / MIB:.0f}"
    M["ConcHours"] = f"{(cs['throughput']['elapsed_s'] + cs['leakage']['elapsed_s']) / 3600:.1f}"
    for (L, W), c in cell.items():
        k = f"Conc{lay(L)}{NUMW[W]}"
        M[k + "MiB"] = f"{c['ingest_mib_s_med']:.1f}"
        M[k + "PFifty"], M[k + "PNinetyFive"], M[k + "PNinetyNine"] = (f"{c[x]:.0f}" for x in ("ing_p50_ms", "ing_p95_ms", "ing_p99_ms"))
        M[k + "Lock"] = f"{100 * c['lock_share']:.0f}"
        M[k + "DbLockPNinetyNine"] = f"{c['db_lock_p99_ms']:.0f}"
        M[k + "Amp"] = f"{c['amp']:.4f}"
        M[k + "AmpMax"] = f"{c['amp_max']:.4f}"
        M[k + "DeadMiB"] = f"{c['dead_mib_med']:.2f}"
        M[k + "RecoverMs"] = f"{c['recover_ms']:.0f}"
        M[k + "ScrubS"] = f"{c['scrub_s']:.1f}"
        M[k + "VerifyS"] = f"{c['verify_s']:.1f}"
        M[k + "RoMiB"] = f"{c['ro_mib_s_med']:.0f}"
        M[k + "RoPNinetyNine"] = f"{c['ro_p99_ms']:.0f}"
        M[k + "MixedGetPNinetyNine"] = f"{c[f'mixed_get_p99_ms_R{readers[-1]}']:.0f}"
        M[k + "MixedWZero"] = f1(c[f'mixed_w_mib_s_R{readers[0]}'])
        M[k + "MixedWR"] = f"{c[f'mixed_w_mib_s_R{readers[-1]}']:.1f}"
        M[k + "IndexB"] = f"{c['index_b_per_chunk']:.0f}"
        M[k + "AllocAmp"] = f"{c['alloc_amp']:.3f}"
    for L in layouts:
        ws = [W for W in writers if (L, W) in cell]
        if not ws:
            continue
        lo_w, hi_w = ws[0], ws[-1]
        w1, wn = cell[(L, lo_w)], cell[(L, hi_w)]
        best = max(ws, key=lambda W: cell[(L, W)]["ingest_mib_s_med"])
        M[f"Conc{lay(L)}BaseW"], M[f"Conc{lay(L)}TopW"] = str(lo_w), str(hi_w)
        M[f"Conc{lay(L)}Speedup"] = f"{wn['ingest_mib_s_med'] / w1['ingest_mib_s_med']:.1f}"
        M[f"Conc{lay(L)}BestW"] = str(best)
        M[f"Conc{lay(L)}BestSpeedup"] = f"{cell[(L, best)]['ingest_mib_s_med'] / w1['ingest_mib_s_med']:.1f}"
        M[f"Conc{lay(L)}RoSpeedup"] = f"{wn['ro_mib_s_med'] / w1['ro_mib_s_med']:.1f}"
    M["ConcReadFailures"] = str(sum(c["read_failures"] for c in cell.values()))
    M["ConcVerifyWrong"] = str(sum(c["verify_wrong"] for c in cell.values()))
    M["ConcScrubBad"] = str(sum(c["scrub_bad"] for c in cell.values()))
    M["ConcDupVersions"] = str(sum(c["dup_versions"] for c in cell.values()))
    M["ConcMixedGets"] = str(sum(c[f"mixed_gets_R{readers[-1]}"] for c in cell.values()))
    M["ConcUniqueChunkRange"] = str(int(max(c["unique_chunks_range"] for c in cell.values())))
    M["ConcFileAmpMax"] = f"{max(c['amp_max'] for (L, W), c in cell.items() if L == 'file'):.4f}"
    M["ConcPackAmpMax"] = f"{max(c['amp_max'] for (L, W), c in cell.items() if L == 'pack'):.4f}"
    M["ConcRecoverMsMax"] = f"{max(c['recover_ms_max'] for c in cell.values()):.0f}"
    M["ConcWriters"] = ", ".join(str(w) for w in writers)
    M["ConcMaxW"] = str(writers[-1])
    M["ConcMixedR"] = str(readers[-1])
    lu = D["leak_units"]
    M["CLeakUnits"], M["CLeakUnitsValid"] = str(lu["all"]), str(lu["valid"])
    M["CLeakLoadMin"], M["CLeakLoadMax"] = f"{D['leak_load']['min']:.1f}", f"{D['leak_load']['max']:.1f}"
    M["CLeakBMax"] = str(bgs[-1])
    short = {"global+hidden": "Hidden", "global+constant-work": "Constant", "global+random-threshold": "Random", "tenant-scoped": "Tenant"}
    n_perm = WL["leakage"]["n_perm"]
    for (cfg, L, B), x in leak.items():
        k = f"CLeak{short[cfg]}{lay(L)}{NUMW[B]}"
        M[k + "Auc"], M[k + "Adv"] = f"{x['auc']:.2f}", f"{x['astar']:.2f}"
        M[k + "AdvLo"], M[k + "AdvHi"] = f"{x['astar_lo']:.2f}", f"{x['astar_hi']:.2f}"
        M[k + "P"] = fmt_p(x["p"], n_perm)
        M[k + "Null"] = f"{x['astar_null']:.2f}"
        M[k + "SecondAdv"], M[k + "SecondAuc"], M[k + "SecondP"] = f"{x['second_astar']:.2f}", f"{x['second_auc']:.2f}", fmt_p(x["second_p"], n_perm)
        M[k + "HitMs"], M[k + "MissMs"] = f"{x['ms_present']:.1f}", f"{x['ms_absent']:.1f}"
        M[k + "Phys"] = f"{x['phys_over_logical']:.2f}"
        M[k + "BgOps"] = f"{x['bg_ops']:.0f}"
    M["CLeakNPerCell"] = str(int(next(iter(leak.values()))["n_present"]))
    M["CLeakNull"] = f"{np.mean([x['astar_null'] for x in leak.values()]):.2f}"
    for f in ("kill", "truncate", "torn_wal", "conc_kill"):
        x = D.get(f"fail_{f}")
        if not x:
            continue
        k = "Fail" + {"kill": "Kill", "truncate": "Trunc", "torn_wal": "Torn", "conc_kill": "Conc"}[f]
        M[k + "Cases"], M[k + "Ok"], M[k + "Silent"] = str(x["cases"]), str(x["as_expected"]), str(x["silent"])
        M[k + "Detected"], M[k + "Absent"], M[k + "Exact"] = str(x["affected_detected"]), str(x["affected_absent"]), str(x["affected_exact"])
        M[k + "RecoverFileMs"], M[k + "RecoverPackMs"] = f1(x['recover_ms_file'], '.0f'), f1(x['recover_ms_pack'], '.0f')
        M[k + "RecoverMaxMs"] = f"{x['max_recover_ms']:.0f}"
    M["FailCases"], M["FailOk"], M["FailSilent"] = str(D["fail_total"]["cases"]), str(D["fail_total"]["as_expected"]), str(D["fail_total"]["silent"])
    M["FailCasesInvalid"] = str(D["fail_units"]["invalid"])
    if "fail_conc" in D:
        fc = D["fail_conc"]
        M["FailConcAcked"], M["FailConcSurviving"], M["FailConcUnacked"] = str(fc["acked"]), str(fc["surviving"]), str(fc["unacked_committed"])
    M["FailTruncScrubMin"] = str(D["fail_trunc_scrub_min"])
    lines = [f"\\newcommand{{\\{k}}}{{{v}}}" for k, v in sorted(M.items())]
    (OUT / "macros_conc.tex").write_text("\n".join(lines) + "\n")


def main():
    global INCLUDE_INVALID
    import argparse

    ap = argparse.ArgumentParser()
    ap.add_argument("--diagnostic-include-invalid", action="store_true", help="treat every unit as valid (smoke tests of quick runs only)")
    INCLUDE_INVALID = ap.parse_args().diagnostic_include_invalid
    D["diagnostic_include_invalid"] = INCLUDE_INVALID
    OUT.mkdir(parents=True, exist_ok=True)
    cell, writers, readers, layouts = throughput()
    leak, configs, llayouts, bgs = leakage()
    failures()
    macros(cell, writers, readers, layouts, leak, configs, llayouts, bgs)
    common.dump_json(RAW / "conc_derived.json", D)


if __name__ == "__main__":
    main()
