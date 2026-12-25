"""Emit LaTeX number macros from the derived numbers. Names are CamelCase of the NUM key, digits spelled out."""

import re

import numpy as np

import common

_WORDS = {"0": "Zero", "1": "One", "2": "Two", "3": "Three", "4": "Four", "5": "Five", "6": "Six", "7": "Seven", "8": "Eight", "9": "Nine",
          "16": "Sixteen", "32": "ThirtyTwo", "64": "SixtyFour", "128": "OneTwentyEight"}
_FMT = [("edit_", "{:.1f}"), ("thr_", "{:.1f}"), ("paired_thr", "{:.1f}"), ("cpu_", "{:.1f}"), ("rss_", "{:.1f}"), ("tenant_penalty", "{:.0f}"), ("verify_overhead", "{:.0f}"),
        ("scrub_", "{:.0f}"), ("db_alloc_kib", "{:.0f}"), ("range_p50", "{:.0f}"), ("index_kib", "{:.0f}"), ("index_p50", "{:.1f}"), ("catalog_p50", "{:.1f}"), ("manifest_kib", "{:.1f}"),
        ("meanchunk", "{:.1f}"), ("sweep_meanchunk", "{:.1f}"), ("meta_frac", "{:.2f}"), ("range_amp", "{:.2f}"), ("warm_", "{:.0f}"), ("bin_vs_json", "{:.0f}"),
        ("sweep_man", "{:.2f}"), ("kind_", "{:.2f}")]


def sgn(x: float) -> str:
    """Signed two-decimal number with typeset plus and minus signs."""
    return ("$+$" if x >= 0 else "$-$") + f"{abs(x):.2f}"


def camel(key: str) -> str:
    out = []
    for tok in re.findall(r"[A-Za-z]+|\d+|\.", key):
        if tok == ".":
            out.append("P")
        elif tok.isdigit():
            out.append(_WORDS.get(tok) or "".join(_WORDS[c] for c in tok))
        else:
            out.append(tok.capitalize())
    return "".join(out)


def _fmt(key: str) -> str:
    for p, f in _FMT:
        if key.startswith(p):
            return f
    return "{:.2f}"


def write_macros(NUM, rd):
    M: dict[str, str] = {}
    for k, v in NUM.items():
        n = camel(k)
        if isinstance(v, tuple) and len(v) == 3 and all(isinstance(x, float) for x in v):
            f = _fmt(k)
            M[n] = f.format(v[0]) + " (" + f.format(v[1]) + "--" + f.format(v[2]) + ")"
            M[n + "M"] = f.format(v[0])
            M[n + "Half"] = f.format((v[2] - v[1]) / 2)
        elif "share" in k and isinstance(v, float):
            M[n] = f"{100 * v:.0f}"
        elif isinstance(v, (int, float)) and not isinstance(v, bool):
            M[n] = f"{v:.1f}" if isinstance(v, float) else str(v)
        elif isinstance(v, str):
            M[n] = v
    for k, v in NUM.items():
        if k.startswith("real_") and isinstance(v, dict) and "net" in v:
            n = camel(k)
            M[n + "Data"], M[n + "Net"], M[n + "NetBin"], M[n + "Alloc"] = (f"{v[x]:.2f}" for x in ("data", "net", "net_bin", "alloc"))
            M[n + "MeanChunk"] = f"{v['mean_chunk_kib']:.1f}"
    for k, e in NUM.get("real_matched", {}).items():
        n = camel("real_matched_" + k)
        M[n + "Fixed"] = f"{e['fixed_data']:.2f}"
        if "matched_data" not in e:
            continue
        M[n + "Matched"] = f"{e['matched_data']:.2f}"
        M[n + "Diff"], M[n + "NetDiff"], M[n + "AllocDiff"] = sgn(e["diff_data"]), sgn(e["diff_net"]), sgn(e["diff_alloc"])
        M[n + "PackDiff"] = sgn(e["diff_pack"])
        M[n + "BracketLo"], M[n + "BracketHi"] = f"{e['bracket_means'][0]:.1f}", f"{e['bracket_means'][1]:.1f}"
        if e.get("ci"):
            M[n + "Lo"], M[n + "Hi"] = sgn(e["ci"][0]), sgn(e["ci"][1])
            M[n + "Groups"] = str(e["n_groups"])
    for k, e in NUM.get("real_multi", {}).items():
        n = camel("real_multi_" + k)
        M[n + "Net"], M[n + "Alloc"], M[n + "MeanChunk"], M[n + "LastNew"] = f"{e['net']:.2f}", f"{e['alloc']:.2f}", f"{e['mean_chunk_kib']:.1f}", f"{e['last_new_pct']:.1f}"
        M[camel("real_multi_" + k.split("_")[0]) + "LogicalMiB"] = f"{e['logical_mib']:.0f}"
        M[camel("real_multi_" + k.split("_")[0]) + "Files"] = str(e["files"])
    rel_words = {"4": "Four", "5": "Five", "0": "Zero", "1": "One", "2": "Two"}
    for tag, x in NUM.get("release_diff", {}).items():
        t = "V" + "".join(rel_words[c] if c.isdigit() else "" for c in tag[1:])
        M[f"RelDiff{t}Bytes"], M[f"RelDiff{t}Blocks"] = str(x.get("differing_bytes", "")), str(x.get("blocks_8k_touched", ""))
        M[f"RelDiff{t}SizeMiB"] = f"{x['size'] / 2**20:.1f}"
        M[f"RelDiff{t}FixedKiB"], M[f"RelDiff{t}CdcmKiB"] = f"{x['fixed_8k_new_bytes'] / 1024:.0f}", f"{x['cdcm_8k_new_bytes'] / 1024:.0f}"
    rows = rd("main_trials.csv")
    loads = [r["loadavg_1m_start"] for r in rows] + [r["loadavg_1m_end"] for r in rows]
    ncpu = int(rows[0]["ncpu"])
    M.update({"LoadMin": f"{min(loads):.0f}", "LoadMed": f"{float(np.median(loads)):.0f}", "LoadMax": f"{max(loads):.0f}", "NCpu": str(ncpu),
              "LoadLimit": str(int(common.CPU_LOAD_LIMIT_PER_CORE * ncpu)), "QuietTrials": str(int(NUM["quiet_trials"])), "TotalTrials": str(len(rows)),
              "QuietPct": f"{100 * NUM['quiet_trials'] / len(rows):.0f}"})
    M["NSeeds"], M["NRepeats"], M["NTrials"] = str(NUM["n_seeds_main"]), str(NUM["n_repeats_main"]), str(NUM["n_trials_main"])
    M["LogicalMiB"], M["FilesPerCorpus"] = f"{NUM['logical_mib_per_corpus_mean']:.1f}", str(NUM["files_per_corpus"])
    M["ColdWarmRatio"] = f"{NUM['cold_vs_warm_ratio_mean']:.2f}"
    sw = [r for r in rd("dedup_chunk_sweep.csv") if r["strategy"] in ("cdc-8k", "fixed-8k")]
    M["ManBytesPerRef"] = f"{np.mean([r['manifest_bytes'] / r['chunk_refs'] for r in sw]):.0f}"
    swb = [r for r in rd("dedup_chunk_sweep.csv") if r["strategy"] in ("cdc-8k", "fixed-8k")]
    M["ManBytesPerRefBin"] = f"{np.mean([r['manifest_bytes_binary'] / r['chunk_refs'] for r in swb]):.0f}"
    cor = NUM["corruption"]
    M["CorrTrials"] = str(sum(v["trials"] for v in cor.values()))
    M["CorrDetected"] = str(sum(v["detected_on_read"] for v in cor.values()))
    M["CorrSilent"] = str(sum(v["silent_wrong_bytes_without_verify"] for v in cor.values()))
    M["CorrScrub"] = str(sum(v["detected_by_scrub"] for v in cor.values()))
    M["CorrManRead"] = str(sum(v["manifest_flip_detected_on_read"] for v in cor.values()))
    M["CorrManScrub"] = str(sum(v["manifest_flip_detected_by_scrub"] for v in cor.values()))
    for fmt, tag in (("json", "Json"), ("binary", "Bin")):
        fz = NUM["manifest_fuzz"][fmt]
        for k, name in (("mutations", "N"), ("rejected_by_parser_alone", "Reject"), ("accepted_by_parser_alone", "Accept"), ("accepted_changed_chunk_digest", "ChunkDigest"),
                        ("accepted_changed_chunker_only", "Chunker"), ("accepted_semantically_equal", "Equal"), ("accepted_with_digest_check", "DigestAccept")):
            M[f"Fuzz{tag}{name}"] = str(fz[k])
    it = NUM["interrupted"]
    M["IntCases"], M["IntInject"], M["IntKill"] = str(it["cases"]), str(it["inject_cases"]), str(it["kill_cases"])
    M["IntVisible"], M["IntFinalOk"], M["IntMaxOrphans"] = str(it["visible_partial"]), str(it["recover_final_ok"]), str(it["max_orphan_files"])
    M["IntAfterCommitVisible"], M["IntRemaining"] = str(it["after_commit_visible"]), str(it["files_after_recover_nonlive"])
    mg = NUM["migration"]
    M["MigVersions"], M["MigSeconds"], M["MigRate"] = str(mg["versions"]), f"{mg['seconds']:.1f}", f"{mg['mib_per_s']:.0f}"
    M["MigDual"], M["MigLogicalMiB"] = f"{mg['chunk_bytes_dual_state'] / mg['chunk_bytes_before']:.2f}", f"{mg['logical_bytes'] / 2**20:.1f}"
    az = NUM["authz"]
    for k, name in (("real_probes", "RealProbes"), ("real_denied_by_authorization_error", "RealDenied"), ("real_other_outcome", "RealOther"), ("absent_probes", "AbsentProbes"),
                    ("absent_authorization_error", "AbsentDenied"), ("invalid_probes", "InvalidProbes"), ("invalid_input_error", "InvalidRejected"), ("control_probes", "ControlProbes"),
                    ("control_allowed", "ControlAllowed"), ("message_controls", "MessageControls"), ("message_controls_identical", "MessageControlsIdentical"),
                    ("probe_types", "ProbeTypes"), ("all_as_expected", "AllExpected"), ("all_probes", "AllProbes"), ("configs", "Configs")):
        M["Authz" + name] = str(az[k])
    tags = {"global+stats": "Stats", "global+hidden": "Hidden", "global+constant-work": "Constant", "global+random-threshold": "Random", "tenant-scoped": "Tenant"}
    for cfg, x in NUM["leakage"].items():
        t = tags[cfg]
        M[f"LeakAuc{t}"] = f"{x['auc']:.2f}"
        M[f"LeakAuc{t}Lo"], M[f"LeakAuc{t}Hi"] = f"{x['auc_lo']:.2f}", f"{x['auc_hi']:.2f}"
        M[f"LeakSep{t}"], M[f"LeakSep{t}Lo"], M[f"LeakSep{t}Hi"] = f"{x['sep']:.2f}", f"{x['sep_lo']:.2f}", f"{x['sep_hi']:.2f}"
        M[f"LeakNull{t}"], M[f"LeakNullNinetyFive{t}"] = f"{x['null_mean']:.2f}", f"{x['null95']:.2f}"
        M[f"LeakSep{t}Second"], M[f"LeakNullNinetyFive{t}Second"] = f"{x['sep2']:.2f}", f"{x['null95_2']:.2f}"
        M[f"LeakAuc{t}Second"] = f"{x['auc2']:.2f}"
        M[f"LeakAdv{t}"], M[f"LeakAdv{t}Lo"], M[f"LeakAdv{t}Hi"] = f"{x['neutral']:.2f}", f"{x['neutral_lo']:.2f}", f"{x['neutral_hi']:.2f}"
        M[f"LeakAdv{t}Second"], M[f"LeakAdv{t}SecondLo"], M[f"LeakAdv{t}SecondHi"] = f"{x['neutral2']:.2f}", f"{x['neutral2_lo']:.2f}", f"{x['neutral2_hi']:.2f}"
        M[f"LeakAdvNull{t}"], M[f"LeakAdvNull{t}Second"] = f"{x['neutral_null']:.2f}", f"{x['neutral2_null']:.2f}"
        M[f"LeakAuc{t}SecondLo"], M[f"LeakAuc{t}SecondHi"] = f"{x['auc2_lo']:.2f}", f"{x['auc2_hi']:.2f}"
        M[f"LeakHitMs{t}"], M[f"LeakMissMs{t}"] = f"{x['median_ms_hit']:.1f}", f"{x['median_ms_miss']:.1f}"
        M[f"LeakPhys{t}"] = f"{x['phys_over_logical']:.2f}"
        M[f"LeakRunMin{t}"], M[f"LeakRunMax{t}"] = f"{x['per_run_min']:.2f}", f"{x['per_run_max']:.2f}"
        for lv, nm in ((0.25, "Quarter"), (0.5, "Half"), (0.75, "ThreeQuarter")):
            M[f"LeakPartial{t}{nm}"] = f"{x['partial_auc'][lv]:.2f}"
            M[f"LeakPartialAdv{t}{nm}"] = f"{x['partial_neutral'][lv]:.2f}"
        M[f"LeakNHit{t}"], M[f"LeakNMiss{t}"] = str(x["n_hit"]), str(x["n_miss"])
        if x["receipt_acc"] == x["receipt_acc"]:
            M[f"LeakAcc{t}"] = f"{x['receipt_acc']:.2f}"
        for sz, a in x["by_size"].items():
            M[f"LeakAuc{t}Size" + camel(f"{sz // 1024}k")] = f"{a:.2f}"
            M[f"LeakAdv{t}Size" + camel(f"{sz // 1024}k")] = f"{max(a, 1 - a):.2f}"
        M[f"LeakP{t}"], M[f"LeakP{t}Second"] = (f"{x['p1']:.3f}", f"{x['p2']:.3f}")
        for sz, pv in x["by_size_p"].items():
            M[f"LeakP{t}Size" + camel(f"{sz // 1024}k")] = f"{pv:.3f}"
        M[f"LeakNRuns{t}"] = str(x["n_runs"])
        for sz, a in x["by_size_sep"].items():
            M[f"LeakSep{t}Size" + camel(f"{sz // 1024}k")] = f"{a:.2f}"
    ll = NUM["leak_load"]
    M["LeakLoadMin"], M["LeakLoadMax"], M["LeakLoadMed"] = f"{ll['min']:.0f}", f"{ll['max']:.0f}", f"{ll['median']:.0f}"
    M["LeakProbes"] = str(NUM["leakage"]["global+stats"]["probes"])
    M.update(NUM.get("_macros", {}))
    bad = [k for k in M if not re.fullmatch(r"[A-Za-z]+", k)]
    if bad:
        raise ValueError(f"macro names must be letters only: {bad[:5]}")
    lines = [f"\\newcommand{{\\{k}}}{{{v.replace('%', chr(92) + '%')}}}" for k, v in sorted(M.items())]
    common.GENERATED.mkdir(parents=True, exist_ok=True)
    (common.GENERATED / "macros.tex").write_text("\n".join(lines) + "\n")
    return M
