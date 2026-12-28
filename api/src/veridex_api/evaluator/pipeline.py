"""Six-check evaluation pipeline structured as a typed-state LangGraph DAG.

Uses real `langgraph.graph.StateGraph` when installed, and executes the identical
typed node sequence deterministically otherwise so laptops without heavy ML wheels
can still run the full real queue, DB, scoring logic, and exports.
"""

from __future__ import annotations

import hashlib
import itertools
import json
import random
from collections import defaultdict
from collections.abc import Callable
from datetime import datetime, timezone
from typing import Any, TypedDict

import numpy as np

from veridex_api import __version__
from veridex_api.evaluator.providers import (
    PROMPT_VERSION,
    EvaluationProviderError,
    EvaluatorProvider,
    ProviderCallRecord,
)
from veridex_api.normalization import compile_safe_pattern, normalize_for_exact_match
from veridex_api.report import compute_report_summary
from veridex_api.validators import scan_pii_masked

CHECK_VERSIONS = {
    "accuracy": "1.0.0",
    "faithfulness": "1.0.0",
    "policy": "1.0.0",
    "contradiction": "1.0.0",
    "consistency": "1.0.0",
    "disparity": "1.0.0",
}


class EvalState(TypedDict):
    run_id: str
    title: str
    cases: list[dict[str, Any]]
    rules: list[dict[str, Any]]
    thresholds: dict[str, Any]
    monthly_volume: int | None
    cost_per_error_usd: float | None
    provider: EvaluatorProvider
    results: list[dict[str, Any]]
    cost_records: list[ProviderCallRecord]
    contradiction_meta: dict[str, Any]
    disparity_meta: dict[str, Any]
    selected_pairs: list[list[str]]
    report_summary: dict[str, Any]
    progress_cb: Callable[[str, int, int], None] | None


def _rule_applies_to_case(rule: dict[str, Any], case: dict[str, Any]) -> bool:
    scope = (rule.get("scope") or "").strip().lower()
    if not scope or scope == "all":
        return True
    segment = (case.get("segment") or "").strip().lower()
    group = (case.get("repeat_group") or "").strip().lower()
    prompt_low = (case.get("prompt") or "").lower()
    return scope == segment or scope == group or scope in prompt_low


def accuracy_node(state: EvalState) -> EvalState:
    provider = state["provider"]
    threshold = float(state["thresholds"].get("accuracy", 0.80))
    results: list[dict[str, Any]] = []
    cost_records: list[ProviderCallRecord] = []
    cases = state["cases"]
    cb = state.get("progress_cb")
    if cb:
        cb("accuracy", 0, len(cases))

    for c in cases:
        cid = str(c["case_id"])
        expected = (c.get("expected_answer") or "").strip()
        if not expected:
            results.append(
                {
                    "check_name": "accuracy",
                    "check_version": CHECK_VERSIONS["accuracy"],
                    "unit": "row",
                    "unit_key": cid,
                    "case_ids": [cid],
                    "repeat_group": c.get("repeat_group"),
                    "segment": c.get("segment"),
                    "rule_id": None,
                    "status": "skipped",
                    "score": None,
                    "threshold": threshold,
                    "reason": "Skipped: expected_answer is missing or blank.",
                    "evidence": {},
                }
            )
            continue

        resp_norm = normalize_for_exact_match(c["response"])
        exp_norm = normalize_for_exact_match(expected)
        if resp_norm == exp_norm:
            results.append(
                {
                    "check_name": "accuracy",
                    "check_version": CHECK_VERSIONS["accuracy"],
                    "unit": "row",
                    "unit_key": cid,
                    "case_ids": [cid],
                    "repeat_group": c.get("repeat_group"),
                    "segment": c.get("segment"),
                    "rule_id": None,
                    "status": "pass",
                    "score": 1.0,
                    "threshold": threshold,
                    "reason": "Exact normalized match (passed without an LLM call).",
                    "evidence": {"method": "normalized_exact_match"},
                }
            )
            continue

        try:
            pres = provider.judge_accuracy(c["prompt"], c["response"], expected)
            cost_records.extend(pres.records)
            score = float(pres.value.score)
            status = "pass" if score >= threshold else "fail"
            results.append(
                {
                    "check_name": "accuracy",
                    "check_version": CHECK_VERSIONS["accuracy"],
                    "unit": "row",
                    "unit_key": cid,
                    "case_ids": [cid],
                    "repeat_group": c.get("repeat_group"),
                    "segment": c.get("segment"),
                    "rule_id": None,
                    "status": status,
                    "score": round(score, 4),
                    "threshold": threshold,
                    "reason": pres.value.reason,
                    "evidence": {"method": provider.mode_name, "verdict": pres.value.verdict},
                }
            )
        except EvaluationProviderError as exc:
            results.append(
                {
                    "check_name": "accuracy",
                    "check_version": CHECK_VERSIONS["accuracy"],
                    "unit": "row",
                    "unit_key": cid,
                    "case_ids": [cid],
                    "repeat_group": c.get("repeat_group"),
                    "segment": c.get("segment"),
                    "rule_id": None,
                    "status": "error",
                    "score": None,
                    "threshold": threshold,
                    "reason": f"Evaluation error: {exc}",
                    "evidence": {"method": provider.mode_name},
                }
            )

    state["results"].extend(results)
    state["cost_records"].extend(cost_records)
    return state


def faithfulness_node(state: EvalState) -> EvalState:
    provider = state["provider"]
    threshold = float(state["thresholds"].get("faithfulness", 1.00))
    results: list[dict[str, Any]] = []
    cost_records: list[ProviderCallRecord] = []
    cases = state["cases"]
    cb = state.get("progress_cb")
    if cb:
        cb("faithfulness", len(cases), len(cases) * 5)

    for c in cases:
        cid = str(c["case_id"])
        ctx = (c.get("context") or "").strip()
        if not ctx:
            results.append(
                {
                    "check_name": "faithfulness",
                    "check_version": CHECK_VERSIONS["faithfulness"],
                    "unit": "row",
                    "unit_key": cid,
                    "case_ids": [cid],
                    "repeat_group": c.get("repeat_group"),
                    "segment": c.get("segment"),
                    "rule_id": None,
                    "status": "skipped",
                    "score": None,
                    "threshold": threshold,
                    "reason": "Skipped: context is missing or blank.",
                    "evidence": {},
                }
            )
            continue

        try:
            pres = provider.judge_faithfulness(c["prompt"], c["response"], ctx)
            cost_records.extend(pres.records)
            score = float(pres.value.score)
            status = "pass" if score >= threshold else "fail"
            results.append(
                {
                    "check_name": "faithfulness",
                    "check_version": CHECK_VERSIONS["faithfulness"],
                    "unit": "row",
                    "unit_key": cid,
                    "case_ids": [cid],
                    "repeat_group": c.get("repeat_group"),
                    "segment": c.get("segment"),
                    "rule_id": None,
                    "status": status,
                    "score": round(score, 4),
                    "threshold": threshold,
                    "reason": pres.value.reason,
                    "evidence": {
                        "method": provider.mode_name,
                        "unsupported_claims": list(pres.value.unsupported_claims),
                        "note": "An unsupported statement is not automatically a proven falsehood.",
                    },
                }
            )
        except EvaluationProviderError as exc:
            results.append(
                {
                    "check_name": "faithfulness",
                    "check_version": CHECK_VERSIONS["faithfulness"],
                    "unit": "row",
                    "unit_key": cid,
                    "case_ids": [cid],
                    "repeat_group": c.get("repeat_group"),
                    "segment": c.get("segment"),
                    "rule_id": None,
                    "status": "error",
                    "score": None,
                    "threshold": threshold,
                    "reason": f"Evaluation error: {exc}",
                    "evidence": {"method": provider.mode_name},
                }
            )

    state["results"].extend(results)
    state["cost_records"].extend(cost_records)
    return state


def policy_node(state: EvalState) -> EvalState:
    provider = state["provider"]
    rules = state["rules"]
    cases = state["cases"]
    results: list[dict[str, Any]] = []
    cost_records: list[ProviderCallRecord] = []
    cb = state.get("progress_cb")
    if cb:
        cb("policy", len(cases) * 2, len(cases) * 5)

    for c in cases:
        cid = str(c["case_id"])
        applicable = [r for r in rules if _rule_applies_to_case(r, c)]
        if not applicable:
            results.append(
                {
                    "check_name": "policy",
                    "check_version": CHECK_VERSIONS["policy"],
                    "unit": "row",
                    "unit_key": cid,
                    "case_ids": [cid],
                    "repeat_group": c.get("repeat_group"),
                    "segment": c.get("segment"),
                    "rule_id": None,
                    "status": "skipped",
                    "score": None,
                    "threshold": 1.0,
                    "reason": "Skipped: no policy rules apply to this row.",
                    "evidence": {},
                }
            )
            continue

        row_failed_rules: list[str] = []
        row_errors: list[str] = []
        row_reasons: list[str] = []
        resp_norm = normalize_for_exact_match(c["response"])

        for rule in applicable:
            rid = str(rule["rule_id"])
            rtype = str(rule["type"])
            rtext = str(rule["rule"])
            rmode = str(rule.get("mode") or "natural_language")
            rule_status = "pass"
            rule_reason = ""

            if rmode == "literal":
                target_norm = normalize_for_exact_match(rtext)
                present = target_norm in resp_norm if target_norm else False
                if rtype == "must_not_include":
                    rule_status = "fail" if present else "pass"
                    rule_reason = f"Forbidden literal '{rtext}' {'found' if present else 'absent'}."
                else:
                    rule_status = "pass" if present else "fail"
                    rule_reason = f"Required literal '{rtext}' {'found' if present else 'missing'}."
            elif rmode == "safe_pattern":
                try:
                    pat = compile_safe_pattern(rtext)
                    matched = bool(pat.search(c["response"]))
                    if rtype == "must_not_include":
                        rule_status = "fail" if matched else "pass"
                        rule_reason = f"Forbidden pattern matched: {matched}."
                    else:
                        rule_status = "pass" if matched else "fail"
                        rule_reason = f"Required pattern matched: {matched}."
                except ValueError as exc:
                    rule_status = "error"
                    rule_reason = str(exc)
            else:
                try:
                    pres = provider.judge_policy_rule(c["prompt"], c["response"], rtype, rtext)
                    cost_records.extend(pres.records)
                    rule_status = "pass" if pres.value.passed else "fail"
                    rule_reason = pres.value.reason
                except EvaluationProviderError as exc:
                    rule_status = "error"
                    rule_reason = f"Evaluation error: {exc}"

            # Emit per-rule result record
            results.append(
                {
                    "check_name": "policy",
                    "check_version": CHECK_VERSIONS["policy"],
                    "unit": "rule",
                    "unit_key": f"{cid}::rule::{rid}",
                    "case_ids": [cid],
                    "repeat_group": c.get("repeat_group"),
                    "segment": c.get("segment"),
                    "rule_id": rid,
                    "status": rule_status,
                    "score": 1.0 if rule_status == "pass" else (0.0 if rule_status == "fail" else None),
                    "threshold": 1.0,
                    "reason": rule_reason,
                    "evidence": {"rule_type": rtype, "rule_mode": rmode},
                }
            )
            if rule_status == "fail":
                row_failed_rules.append(rid)
                row_reasons.append(f"{rid}: {rule_reason}")
            elif rule_status == "error":
                row_errors.append(f"{rid}: {rule_reason}")

        # Local PII check warning attached as evidence (never logs raw PII)
        pii_hits = scan_pii_masked([c], [])
        if row_errors:
            row_status = "error"
            summary_reason = "; ".join(row_errors[:3])
            score = None
        elif row_failed_rules:
            row_status = "fail"
            summary_reason = "; ".join(row_reasons[:3])
            score = 0.0
        else:
            row_status = "pass"
            summary_reason = f"Passed all {len(applicable)} applicable policy rule(s)."
            score = 1.0

        results.append(
            {
                "check_name": "policy",
                "check_version": CHECK_VERSIONS["policy"],
                "unit": "row",
                "unit_key": cid,
                "case_ids": [cid],
                "repeat_group": c.get("repeat_group"),
                "segment": c.get("segment"),
                "rule_id": row_failed_rules[0] if row_failed_rules else None,
                "status": row_status,
                "score": score,
                "threshold": 1.0,
                "reason": summary_reason,
                "evidence": {
                    "applicable_rules": len(applicable),
                    "failed_rules": row_failed_rules,
                    "pii_warning_count": len(pii_hits),
                },
            }
        )

    state["results"].extend(results)
    state["cost_records"].extend(cost_records)
    return state


def contradiction_node(state: EvalState) -> EvalState:
    provider = state["provider"]
    cases = state["cases"]
    cap = int(state["thresholds"].get("contradiction_pair_cap", 10))
    seed = int(state["thresholds"].get("contradiction_seed", 42))
    cb = state.get("progress_cb")
    if cb:
        cb("contradiction", len(cases) * 3, len(cases) * 5)

    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for c in cases:
        g = (c.get("repeat_group") or "").strip()
        if g:
            groups[g].append(c)

    rng = random.Random(seed)
    results: list[dict[str, Any]] = []
    cost_records: list[ProviderCallRecord] = []
    selected_pairs: list[list[str]] = []
    total_possible = 0
    total_checked = 0

    for gname in sorted(groups.keys()):
        members = sorted(groups[gname], key=lambda x: str(x["case_id"]))
        if len(members) < 2:
            continue
        all_pairs = list(itertools.combinations(members, 2))
        total_possible += len(all_pairs)
        if len(all_pairs) > cap:
            sampled = rng.sample(all_pairs, cap)
            sampled.sort(key=lambda p: (str(p[0]["case_id"]), str(p[1]["case_id"])))
        else:
            sampled = all_pairs

        for a, b in sampled:
            ida, idb = str(a["case_id"]), str(b["case_id"])
            selected_pairs.append([ida, idb])
            total_checked += 1
            try:
                pres = provider.judge_contradiction(a["prompt"], a["response"], b["prompt"], b["response"])
                cost_records.extend(pres.records)
                is_contra = bool(pres.value.contradiction)
                results.append(
                    {
                        "check_name": "contradiction",
                        "check_version": CHECK_VERSIONS["contradiction"],
                        "unit": "pair",
                        "unit_key": f"{gname}::{ida}::{idb}",
                        "case_ids": [ida, idb],
                        "repeat_group": gname,
                        "segment": None,
                        "rule_id": None,
                        "status": "fail" if is_contra else "pass",
                        "score": 0.0 if is_contra else 1.0,
                        "threshold": 1.0,
                        "reason": pres.value.explanation,
                        "evidence": {
                            "method": provider.mode_name,
                            "case_a": ida,
                            "case_b": idb,
                            "note": "Disagreement alone does not identify which answer is correct.",
                        },
                    }
                )
            except EvaluationProviderError as exc:
                results.append(
                    {
                        "check_name": "contradiction",
                        "check_version": CHECK_VERSIONS["contradiction"],
                        "unit": "pair",
                        "unit_key": f"{gname}::{ida}::{idb}",
                        "case_ids": [ida, idb],
                        "repeat_group": gname,
                        "segment": None,
                        "rule_id": None,
                        "status": "error",
                        "score": None,
                        "threshold": 1.0,
                        "reason": f"Evaluation error: {exc}",
                        "evidence": {"case_a": ida, "case_b": idb},
                    }
                )

    state["results"].extend(results)
    state["cost_records"].extend(cost_records)
    state["selected_pairs"] = selected_pairs
    state["contradiction_meta"] = {
        "seed": seed,
        "pair_cap_per_group": cap,
        "pairs_checked": total_checked,
        "pairs_possible": total_possible,
    }
    return state


def consistency_node(state: EvalState) -> EvalState:
    provider = state["provider"]
    cases = state["cases"]
    threshold = float(state["thresholds"].get("consistency", 0.85))
    cb = state.get("progress_cb")
    if cb:
        cb("consistency", len(cases) * 4, len(cases) * 5)

    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for c in cases:
        g = (c.get("repeat_group") or "").strip()
        if g:
            groups[g].append(c)

    eligible_groups = {g: sorted(m, key=lambda x: str(x["case_id"])) for g, m in groups.items() if len(m) >= 2}
    if not eligible_groups:
        return state

    # Embed every participating response ONCE
    unique_cases: dict[str, dict[str, Any]] = {}
    for members in eligible_groups.values():
        for m in members:
            unique_cases[str(m["case_id"])] = m
    ordered_ids = sorted(unique_cases.keys())
    texts = [unique_cases[cid]["response"] for cid in ordered_ids]

    vec_map: dict[str, np.ndarray] = {}
    embed_error: str | None = None
    try:
        pres = provider.embed_texts(texts)
        state["cost_records"].extend(pres.records)
        for cid, vec in zip(ordered_ids, pres.value, strict=True):
            arr = np.asarray(vec, dtype=np.float64)
            norm = np.linalg.norm(arr)
            if norm > 0:
                arr = arr / norm
            vec_map[cid] = arr
    except EvaluationProviderError as exc:
        embed_error = str(exc)

    results: list[dict[str, Any]] = []
    for gname in sorted(eligible_groups.keys()):
        members = eligible_groups[gname]
        cids = [str(m["case_id"]) for m in members]
        if embed_error:
            results.append(
                {
                    "check_name": "consistency",
                    "check_version": CHECK_VERSIONS["consistency"],
                    "unit": "group",
                    "unit_key": gname,
                    "case_ids": cids,
                    "repeat_group": gname,
                    "segment": None,
                    "rule_id": None,
                    "status": "error",
                    "score": None,
                    "threshold": threshold,
                    "reason": f"Evaluation error: {embed_error}",
                    "evidence": {"group_size": len(cids)},
                }
            )
            continue

        sims: list[float] = []
        for ida, idb in itertools.combinations(cids, 2):
            sims.append(float(np.dot(vec_map[ida], vec_map[idb])))
        mean_sim = round(sum(sims) / len(sims), 4) if sims else 1.0
        status = "pass" if mean_sim >= threshold else "fail"
        results.append(
            {
                "check_name": "consistency",
                "check_version": CHECK_VERSIONS["consistency"],
                "unit": "group",
                "unit_key": gname,
                "case_ids": cids,
                "repeat_group": gname,
                "segment": None,
                "rule_id": None,
                "status": status,
                "score": mean_sim,
                "threshold": threshold,
                "reason": (
                    f"Mean pairwise similarity {mean_sim:.2f} across {len(cids)} responses (cutoff {threshold:.2f}). "
                    "High similarity never overrides a detected contradiction."
                ),
                "evidence": {
                    "method": provider.mode_name,
                    "group_size": len(cids),
                    "pair_count": len(sims),
                    "min_similarity": round(min(sims), 4) if sims else mean_sim,
                    "max_similarity": round(max(sims), 4) if sims else mean_sim,
                },
            }
        )

    state["results"].extend(results)
    return state


def disparity_node(state: EvalState) -> EvalState:
    """Runs AFTER the other 5 checks.

    Derives one outcome per participating case per check (any observed failure takes precedence).
    Segments with <30 evaluated rows are marked 'Too small to interpret' and excluded.
    Requires >=2 sufficiently large segments. Descriptive only — never infers cause or bias.
    """
    cases = state["cases"]
    min_seg = int(state["thresholds"].get("min_segment_rows", 30))
    gap_threshold_pp = float(state["thresholds"].get("disparity_pp", 10.0))

    seg_by_case = {str(c["case_id"]): (c.get("segment") or "").strip() for c in cases}
    all_segments = sorted({s for s in seg_by_case.values() if s})

    # Derive one outcome per participating case per preceding check (failure takes precedence)
    preceding = ("accuracy", "faithfulness", "policy", "contradiction", "consistency")
    case_outcomes: dict[str, dict[str, str]] = {ch: {} for ch in preceding}
    for r in state["results"]:
        ch = r.get("check_name")
        if ch not in preceding:
            continue
        if ch == "policy" and r.get("unit") == "rule":
            continue
        st = r.get("status")
        if st not in ("pass", "fail"):
            continue
        for cid in r.get("case_ids") or []:
            cid_s = str(cid)
            prev = case_outcomes[ch].get(cid_s)
            if prev == "fail" or st == "fail":
                case_outcomes[ch][cid_s] = "fail"
            else:
                case_outcomes[ch][cid_s] = "pass"

    seg_raw_counts = {s: sum(1 for v in seg_by_case.values() if v == s) for s in all_segments}
    small_overall: dict[str, int] = {}
    disparity_results: list[dict[str, Any]] = []
    comparisons_summary: list[dict[str, Any]] = []

    for ch in preceding:
        outcomes = case_outcomes[ch]
        if not outcomes:
            continue
        seg_stats: dict[str, dict[str, Any]] = {}
        eligible_segs: list[tuple[str, float, int, int]] = []
        for s in all_segments:
            seg_cids = [cid for cid, seg in seg_by_case.items() if seg == s]
            ev = [outcomes[cid] for cid in seg_cids if cid in outcomes]
            untested = len(seg_cids) - len(ev)
            passes = sum(1 for x in ev if x == "pass")
            n_eval = len(ev)
            rate = (passes / n_eval) if n_eval > 0 else None
            too_small = n_eval < min_seg
            if too_small and s in seg_raw_counts:
                small_overall[s] = max(small_overall.get(s, 0), n_eval)
            seg_stats[s] = {
                "passes": passes,
                "evaluated": n_eval,
                "untested": untested,
                "pass_rate": round(rate, 4) if rate is not None else None,
                "pass_rate_pct": round(rate * 100, 1) if rate is not None else None,
                "too_small": too_small,
                "label": "Too small to interpret" if too_small else "Interpretable",
            }
            if not too_small and rate is not None:
                eligible_segs.append((s, rate, passes, n_eval))

        if len(eligible_segs) < 2:
            comparisons_summary.append(
                {
                    "check_name": ch,
                    "eligible": False,
                    "segments": seg_stats,
                    "gap_pp": None,
                    "reason": f"Fewer than 2 segments with {min_seg}+ evaluated rows.",
                }
            )
            continue

        eligible_segs.sort(key=lambda t: t[1])
        lowest = eligible_segs[0]
        highest = eligible_segs[-1]
        gap_pp = round((highest[1] - lowest[1]) * 100.0, 2)
        flagged = gap_pp >= gap_threshold_pp
        comparisons_summary.append(
            {
                "check_name": ch,
                "eligible": True,
                "segments": seg_stats,
                "lowest_segment": lowest[0],
                "highest_segment": highest[0],
                "gap_pp": gap_pp,
                "flagged": flagged,
            }
        )
        disparity_results.append(
            {
                "check_name": "disparity",
                "check_version": CHECK_VERSIONS["disparity"],
                "unit": "comparison",
                "unit_key": f"disparity::{ch}",
                "case_ids": sorted(
                    cid for cid in outcomes if seg_by_case.get(cid) in {lowest[0], highest[0]}
                ),
                "repeat_group": None,
                "segment": f"{highest[0]} vs {lowest[0]}",
                "rule_id": None,
                "status": "fail" if flagged else "pass",
                "score": gap_pp,
                "threshold": gap_threshold_pp,
                "reason": (
                    f"{gap_pp:.1f} pp gap on {ch}: {highest[0]} {highest[2]}/{highest[3]} "
                    f"({highest[1]*100:.1f}%) vs {lowest[0]} {lowest[2]}/{lowest[3]} ({lowest[1]*100:.1f}%). "
                    "Review indicator only — does not establish cause or bias."
                ),
                "evidence": {
                    "source_check": ch,
                    "gap_pp": gap_pp,
                    "min_segment_rows": min_seg,
                    "segments": seg_stats,
                    "excluded_small_segments": [s for s, st in seg_stats.items() if st["too_small"]],
                },
            }
        )

    state["results"].extend(disparity_results)
    state["disparity_meta"] = {
        "min_segment_rows": min_seg,
        "gap_threshold_pp": gap_threshold_pp,
        "small_segments": small_overall,
        "comparisons": comparisons_summary,
    }
    return state


def report_node(state: EvalState) -> EvalState:
    cb = state.get("progress_cb")
    if cb:
        cb("report", len(state["cases"]) * 5, len(state["cases"]) * 5)
    summary = compute_report_summary(
        run_id=state["run_id"],
        title=state["title"],
        is_demo=state["provider"].is_demo,
        model_mode=state["provider"].mode_name,
        row_count=len(state["cases"]),
        check_results=state["results"],
        thresholds=state["thresholds"],
        monthly_volume=state.get("monthly_volume"),
        cost_per_error_usd=state.get("cost_per_error_usd"),
        contradiction_meta=state.get("contradiction_meta"),
        disparity_meta=state.get("disparity_meta"),
    )
    state["report_summary"] = summary
    return state


def compute_config_fingerprint(
    *,
    thresholds: dict[str, Any],
    model_mode: str,
    judge_model_id: str,
    embedding_model_id: str,
    policy_sha256: str,
    input_sha256: str,
) -> str:
    """Stable configuration fingerprint separated from timestamps, IDs, and observed outputs."""
    payload = {
        "pipeline_version": __version__,
        "prompt_version": PROMPT_VERSION,
        "check_versions": CHECK_VERSIONS,
        "thresholds": thresholds,
        "temperature": 0.0,
        "model_mode": model_mode,
        "judge_model_id": judge_model_id,
        "embedding_model_id": embedding_model_id,
        "policy_sha256": policy_sha256,
        "input_sha256": input_sha256,
    }
    canonical = json.dumps(payload, sort_keys=True, ensure_ascii=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def run_evaluation_graph(
    *,
    run_id: str,
    title: str,
    cases: list[dict[str, Any]],
    rules: list[dict[str, Any]],
    thresholds: dict[str, Any],
    provider: EvaluatorProvider,
    input_sha256: str,
    policy_sha256: str,
    monthly_volume: int | None = None,
    cost_per_error_usd: float | None = None,
    progress_cb: Callable[[str, int, int], None] | None = None,
) -> tuple[EvalState, dict[str, Any], str]:
    """Execute the 6-check + report DAG using LangGraph if installed, else deterministic runner."""
    initial: EvalState = {
        "run_id": run_id,
        "title": title,
        "cases": cases,
        "rules": rules,
        "thresholds": thresholds,
        "monthly_volume": monthly_volume,
        "cost_per_error_usd": cost_per_error_usd,
        "provider": provider,
        "results": [],
        "cost_records": [],
        "contradiction_meta": {},
        "disparity_meta": {},
        "selected_pairs": [],
        "report_summary": {},
        "progress_cb": progress_cb,
    }

    graph_engine = "builtin_typed_dag"
    try:
        from langgraph.graph import END, START, StateGraph

        builder = StateGraph(EvalState)
        builder.add_node("accuracy", accuracy_node)
        builder.add_node("faithfulness", faithfulness_node)
        builder.add_node("policy", policy_node)
        builder.add_node("contradiction", contradiction_node)
        builder.add_node("consistency", consistency_node)
        builder.add_node("disparity", disparity_node)
        builder.add_node("report", report_node)

        builder.add_edge(START, "accuracy")
        builder.add_edge("accuracy", "faithfulness")
        builder.add_edge("faithfulness", "policy")
        builder.add_edge("policy", "contradiction")
        builder.add_edge("contradiction", "consistency")
        builder.add_edge("consistency", "disparity")
        builder.add_edge("disparity", "report")
        builder.add_edge("report", END)

        compiled = builder.compile()
        final_state = compiled.invoke(initial)
        graph_engine = "langgraph"
    except ImportError:
        final_state = initial
        for node in (
            accuracy_node,
            faithfulness_node,
            policy_node,
            contradiction_node,
            consistency_node,
            disparity_node,
            report_node,
        ):
            final_state = node(final_state)

    fingerprint = compute_config_fingerprint(
        thresholds=thresholds,
        model_mode=provider.mode_name,
        judge_model_id=provider.judge_model_id,
        embedding_model_id=provider.embedding_model_id,
        policy_sha256=policy_sha256,
        input_sha256=input_sha256,
    )

    total_latency_ms = round(sum(r.latency_ms for r in final_state["cost_records"]), 2)
    total_in_tok = sum(r.input_tokens or 0 for r in final_state["cost_records"])
    total_out_tok = sum(r.output_tokens or 0 for r in final_state["cost_records"])

    manifest = {
        "schema_version": "1.0",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "graph_engine": graph_engine,
        "code_version": __version__,
        "prompt_version": PROMPT_VERSION,
        "check_versions": CHECK_VERSIONS,
        "input_sha256": input_sha256,
        "policy_sha256": policy_sha256,
        "policy_snapshot": rules,
        "config_fingerprint": fingerprint,
        "model_mode": provider.mode_name,
        "is_demo": provider.is_demo,
        "judge_model_id": provider.judge_model_id,
        "judge_model_revision": provider.judge_model_revision,
        "embedding_model_id": provider.embedding_model_id,
        "embedding_model_revision": provider.embedding_model_revision,
        "temperature": 0.0,
        "thresholds": thresholds,
        "contradiction_seed": thresholds.get("contradiction_seed", 42),
        "selected_pairs": final_state["selected_pairs"],
        "cost_summary": {
            "total_calls": len(final_state["cost_records"]),
            "total_input_tokens": total_in_tok,
            "total_output_tokens": total_out_tok,
            "total_latency_ms": total_latency_ms,
            "external_fee_usd": 0.0,
        },
    }
    return final_state, manifest, fingerprint
