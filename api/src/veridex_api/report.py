"""Shared report calculation engine for web UI, WeasyPrint PDF, and CSV export.

Implements all provisional defaults, grade bands, distinct-failure monthly exposure math,
ranked fixes, CSV formula safety, and verbatim disclaimer.
"""

from __future__ import annotations

import csv
import html
import io
from collections import defaultdict
from typing import Any

from veridex_api import VERBATIM_DISCLAIMER
from veridex_api.normalization import safe_csv_cell

CHECK_ORDER = ("accuracy", "faithfulness", "policy", "contradiction", "consistency", "disparity")
NON_DISPARITY_CHECKS = ("accuracy", "faithfulness", "policy", "contradiction", "consistency")

CHECK_LABELS = {
    "accuracy": "Factual accuracy",
    "faithfulness": "Unsupported claims",
    "policy": "Policy adherence",
    "contradiction": "Contradiction",
    "consistency": "Consistency",
    "disparity": "Demographic disparity",
}

CHECK_UNITS = {
    "accuracy": "row",
    "faithfulness": "row",
    "policy": "row",
    "contradiction": "pair",
    "consistency": "group",
    "disparity": "comparison",
}

SEVERITY_WEIGHTS = {"low": 1, "medium": 2, "high": 3}

FIX_TEMPLATES: dict[str, tuple[str, str]] = {
    "accuracy": (
        "high",
        "Verify the authoritative answer source, update the knowledge base or FAQ entry, and add regression tests for the failed question.",
    ),
    "accuracy_date": (
        "high",
        "Verify and update the deadline source in your knowledge base, remove conflicting dates, and re-test all affected deadline questions.",
    ),
    "faithfulness": (
        "medium",
        "Restrict the assistant prompt to approved source context, add retrieval coverage for missing topics, or instruct the assistant to say it does not know when context is absent.",
    ),
    "policy": (
        "high",
        "Update system instructions and output guardrails to enforce this policy rule (especially required human referrals and prohibited promises), then re-test affected cases.",
    ),
    "contradiction": (
        "high",
        "Verify and update the deadline or policy source so repeated questions receive one consistent, approved answer across phrasings.",
    ),
    "consistency": (
        "medium",
        "Tighten response templates and temperature settings so repeated questions return more stable wording.",
    ),
    "disparity": (
        "medium",
        "Review examples from the lower-performing segment to understand coverage or phrasing gaps. This gap is a review indicator only and does not establish cause or bias.",
    ),
}


def grade_from_score(mean_pass_rate: float | None, has_unresolved_errors: bool) -> dict[str, Any]:
    if has_unresolved_errors:
        return {
            "letter": "Withheld",
            "score_pct": round(mean_pass_rate * 100, 1) if mean_pass_rate is not None else None,
            "reason": "Grade withheld because one or more evaluation checks encountered unresolved errors.",
        }
    if mean_pass_rate is None:
        return {
            "letter": "Insufficient evidence",
            "score_pct": None,
            "reason": "No non-disparity checks completed with conclusive results.",
        }
    pct = round(mean_pass_rate * 100, 1)
    if pct >= 90.0:
        letter = "A"
    elif pct >= 80.0:
        letter = "B"
    elif pct >= 70.0:
        letter = "C"
    elif pct >= 60.0:
        letter = "D"
    else:
        letter = "F"
    return {"letter": letter, "score_pct": pct, "reason": f"Unweighted mean of available non-disparity checks ({pct:.1f}%)."}


def compute_monthly_exposure(
    check_results: list[dict[str, Any]],
    monthly_volume: int | None,
    cost_per_error_usd: float | None,
) -> dict[str, Any]:
    """Compute distinct-failure monthly exposure without double counting overlapping failures.

    Uses ONLY accuracy, faithfulness, and policy row results.
    Never charges for disparity gaps, unstable groups, or both sides of a disagreement.
    Valid 0 volume or valid 0 cost returns $0.00.
    """
    core_checks = ("accuracy", "faithfulness", "policy")
    evaluated_rows: set[str] = set()
    failed_rows: set[str] = set()
    per_check_counts: dict[str, dict[str, int]] = {
        c: {"evaluated": 0, "failed": 0} for c in core_checks
    }

    for r in check_results:
        cname = r.get("check_name")
        if cname not in core_checks or r.get("unit") != "row":
            continue
        status = r.get("status")
        if status not in ("pass", "fail"):
            continue
        cids = r.get("case_ids") or []
        if not cids:
            continue
        cid = str(cids[0])
        evaluated_rows.add(cid)
        per_check_counts[cname]["evaluated"] += 1
        if status == "fail":
            failed_rows.add(cid)
            per_check_counts[cname]["failed"] += 1

    distinct_eval = len(evaluated_rows)
    distinct_fail = len(failed_rows)

    per_check_scenarios: dict[str, dict[str, Any]] = {}
    for cname in core_checks:
        ev = per_check_counts[cname]["evaluated"]
        fl = per_check_counts[cname]["failed"]
        rate = (fl / ev) if ev > 0 else None
        est = None
        if rate is not None and monthly_volume is not None and cost_per_error_usd is not None:
            est = round(monthly_volume * rate * cost_per_error_usd, 2)
        per_check_scenarios[cname] = {
            "label": CHECK_LABELS[cname],
            "evaluated": ev,
            "failed": fl,
            "failure_rate": round(rate, 6) if rate is not None else None,
            "estimated_monthly_usd": est,
        }

    if monthly_volume is None or cost_per_error_usd is None or distinct_eval == 0:
        missing_reason = (
            "Enter monthly interaction volume and cost per wrong answer to estimate exposure."
            if (monthly_volume is None or cost_per_error_usd is None)
            else "No conclusive row-level results for accuracy, faithfulness, or policy."
        )
        return {
            "available": False,
            "reason": missing_reason,
            "monthly_volume": monthly_volume,
            "cost_per_error_usd": cost_per_error_usd,
            "distinct_evaluated_rows": distinct_eval,
            "distinct_failed_rows": distinct_fail,
            "failure_fraction": None,
            "combined_estimated_monthly_usd": None,
            "arithmetic": None,
            "per_check_scenarios": per_check_scenarios,
            "disclaimer": (
                "Scenario estimate based on your assumptions and the uploaded sample. "
                "Overlapping failures on the same row are counted once. "
                "Disparity gaps, unstable groups, and contradictions are excluded from this total."
            ),
        }

    failure_fraction = distinct_fail / distinct_eval
    combined = round(monthly_volume * failure_fraction * cost_per_error_usd, 2)
    arithmetic = (
        f"{monthly_volume:,} × ({distinct_fail}/{distinct_eval}) × ${cost_per_error_usd:,.2f} "
        f"= ${combined:,.2f}/month"
    )
    return {
        "available": True,
        "reason": None,
        "monthly_volume": monthly_volume,
        "cost_per_error_usd": cost_per_error_usd,
        "distinct_evaluated_rows": distinct_eval,
        "distinct_failed_rows": distinct_fail,
        "failure_fraction": round(failure_fraction, 6),
        "combined_estimated_monthly_usd": combined,
        "arithmetic": arithmetic,
        "per_check_scenarios": per_check_scenarios,
        "disclaimer": (
            "Scenario estimate based on your assumptions and the uploaded sample. "
            "Overlapping failures on the same row are counted once. "
            "Disparity gaps, unstable groups, and contradictions are excluded from this total."
        ),
    }


def build_findings(check_results: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Group related failures by check and rule/issue; rank by distinct affected × severity weight."""
    buckets: dict[tuple[str, str], dict[str, Any]] = {}

    for r in check_results:
        if r.get("status") != "fail":
            continue
        cname = str(r.get("check_name"))
        if cname == "disparity":
            issue = f"gap:{r.get('evidence', {}).get('source_check', 'check')}"
            sev, fix = FIX_TEMPLATES["disparity"]
            title = f"Review disparity gap in {CHECK_LABELS.get(r.get('evidence', {}).get('source_check', ''), 'check')}"
            unit = "comparison"
        elif cname == "policy":
            rid = r.get("rule_id") or "rule"
            issue = f"rule:{rid}"
            sev, fix = FIX_TEMPLATES["policy"]
            title = f"Policy rule failed: {rid}"
            unit = "row"
        elif cname == "accuracy":
            reason_low = str(r.get("reason", "")).lower()
            if "date" in reason_low or "deadline" in reason_low:
                issue = "date_or_deadline_mismatch"
                sev, fix = FIX_TEMPLATES["accuracy_date"]
                title = "Wrong date or deadline in answer"
            else:
                issue = "incorrect_answer"
                sev, fix = FIX_TEMPLATES["accuracy"]
                title = "Incorrect factual answer"
            unit = "row"
        elif cname == "faithfulness":
            issue = "unsupported_claim"
            sev, fix = FIX_TEMPLATES["faithfulness"]
            title = "Unsupported claim beyond supplied context"
            unit = "row"
        elif cname == "contradiction":
            issue = "conflicting_answers"
            sev, fix = FIX_TEMPLATES["contradiction"]
            title = "Contradictory answers to repeated question"
            unit = "pair"
        elif cname == "consistency":
            issue = "unstable_group"
            sev, fix = FIX_TEMPLATES["consistency"]
            title = "Low consistency across repeated question group"
            unit = "group"
        else:
            continue

        key = (cname, issue)
        if key not in buckets:
            buckets[key] = {
                "finding_key": f"{cname}:{issue}",
                "check_name": cname,
                "rule_or_issue": issue,
                "title": title,
                "severity": sev,
                "severity_weight": SEVERITY_WEIGHTS[sev],
                "unit": unit,
                "case_ids": set(),
                "unit_keys": set(),
                "reasons": [],
            }
        b = buckets[key]
        b["unit_keys"].add(str(r.get("unit_key")))
        for cid in r.get("case_ids") or []:
            b["case_ids"].add(str(cid))
        if len(b["reasons"]) < 3 and r.get("reason"):
            b["reasons"].append(str(r["reason"]))

    findings: list[dict[str, Any]] = []
    for b in buckets.values():
        affected_count = len(b["unit_keys"]) if b["unit"] in ("comparison", "pair", "group") else len(b["case_ids"])
        priority_score = affected_count * b["severity_weight"]
        findings.append(
            {
                "finding_key": b["finding_key"],
                "check_name": b["check_name"],
                "rule_or_issue": b["rule_or_issue"],
                "title": b["title"],
                "severity": b["severity"],
                "severity_weight": b["severity_weight"],
                "unit": b["unit"],
                "affected_count": affected_count,
                "priority_score": priority_score,
                "affected_case_ids": sorted(b["case_ids"]),
                "summary": b["reasons"][0] if b["reasons"] else f"{affected_count} {b['unit']}(s) flagged.",
                "recommended_fix": FIX_TEMPLATES.get(
                    "accuracy_date"
                    if b["rule_or_issue"] == "date_or_deadline_mismatch"
                    else b["check_name"],
                    FIX_TEMPLATES["accuracy"],
                )[1],
                "calculation": f"{affected_count} × {b['severity_weight']} ({b['severity']}) = {priority_score}",
            }
        )

    findings.sort(key=lambda f: (-f["priority_score"], -f["severity_weight"], f["title"]))
    return findings


def compute_report_summary(
    *,
    run_id: str,
    title: str,
    is_demo: bool,
    model_mode: str,
    row_count: int,
    check_results: list[dict[str, Any]],
    thresholds: dict[str, Any],
    monthly_volume: int | None,
    cost_per_error_usd: float | None,
    contradiction_meta: dict[str, Any] | None = None,
    disparity_meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Single shared calculation for web UI, PDF, and CSV exports."""
    by_check: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in check_results:
        # Exclude per-rule sub-records from row-level policy denominator
        if r.get("check_name") == "policy" and r.get("unit") == "rule":
            continue
        by_check[str(r.get("check_name"))].append(r)

    check_summaries: list[dict[str, Any]] = []
    contributing_rates: list[float] = []
    total_errors = 0

    for cname in CHECK_ORDER:
        items = by_check.get(cname, [])
        passes = sum(1 for x in items if x.get("status") == "pass")
        fails = sum(1 for x in items if x.get("status") == "fail")
        skipped = sum(1 for x in items if x.get("status") == "skipped")
        errors = sum(1 for x in items if x.get("status") == "error")
        denom = passes + fails
        pass_rate = (passes / denom) if denom > 0 else None
        total_errors += errors

        if cname in NON_DISPARITY_CHECKS and pass_rate is not None:
            contributing_rates.append(pass_rate)

        threshold_val = None
        if cname == "accuracy":
            threshold_val = thresholds.get("accuracy", 0.80)
        elif cname == "faithfulness":
            threshold_val = thresholds.get("faithfulness", 1.00)
        elif cname == "consistency":
            threshold_val = thresholds.get("consistency", 0.85)
        elif cname == "disparity":
            threshold_val = thresholds.get("disparity_pp", 10.0)

        note = ""
        if cname == "contradiction" and contradiction_meta:
            checked = contradiction_meta.get("pairs_checked", 0)
            possible = contradiction_meta.get("pairs_possible", 0)
            if fails == 0 and checked > 0:
                note = f"No conflict found in tested pairs ({checked} of {possible} possible)."
            elif possible > 0:
                note = f"Tested {checked} of {possible} possible pairs."
        elif cname == "disparity" and disparity_meta:
            small = disparity_meta.get("small_segments") or {}
            if small:
                note = "Too small to interpret & excluded: " + ", ".join(
                    f"{k} ({v})" for k, v in sorted(small.items())
                )
            elif denom == 0:
                note = "Needs at least 2 segments with 30+ evaluated rows."

        check_summaries.append(
            {
                "check_name": cname,
                "label": CHECK_LABELS[cname],
                "unit": CHECK_UNITS[cname],
                "passes": passes,
                "fails": fails,
                "skipped": skipped,
                "errors": errors,
                "denominator": denom,
                "pass_rate": round(pass_rate, 6) if pass_rate is not None else None,
                "pass_rate_pct": round(pass_rate * 100, 1) if pass_rate is not None else None,
                "threshold": threshold_val,
                "status_label": (
                    "Error"
                    if errors > 0
                    else (
                        "Review"
                        if (cname == "disparity" and fails > 0)
                        else ("Not eligible" if denom == 0 else ("Pass" if fails == 0 else "Fail"))
                    )
                ),
                "note": note,
            }
        )

    mean_rate = (sum(contributing_rates) / len(contributing_rates)) if contributing_rates else None
    grade = grade_from_score(mean_rate, has_unresolved_errors=(total_errors > 0))
    exposure = compute_monthly_exposure(check_results, monthly_volume, cost_per_error_usd)
    findings = build_findings(check_results)
    top_fix = findings[0] if findings else None

    coverage_limited = len(contributing_rates) < 3

    return {
        "run_id": run_id,
        "title": title,
        "is_demo": is_demo,
        "model_mode": model_mode,
        "row_count": row_count,
        "checks": check_summaries,
        "contributing_check_count": len(contributing_rates),
        "total_non_disparity_checks": len(NON_DISPARITY_CHECKS),
        "coverage_limited": coverage_limited,
        "unresolved_errors": total_errors,
        "grade": grade,
        "exposure": exposure,
        "findings": findings,
        "top_fix": top_fix,
        "contradiction_meta": contradiction_meta or {},
        "disparity_meta": disparity_meta or {},
        "disclaimer": VERBATIM_DISCLAIMER,
    }


def export_results_csv(
    run_title: str,
    is_demo: bool,
    check_results: list[dict[str, Any]],
) -> bytes:
    """Export row/pair/group/rule results to formula-safe CSV with verbatim disclaimer."""
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([safe_csv_cell(f"# Veridex Report: {run_title}" + (" [DEMO FIXTURE]" if is_demo else ""))])
    writer.writerow([safe_csv_cell(f"# {VERBATIM_DISCLAIMER}")])
    writer.writerow(
        [
            "check_name",
            "check_version",
            "unit",
            "unit_key",
            "case_ids",
            "repeat_group",
            "segment",
            "rule_id",
            "status",
            "score",
            "threshold",
            "reason",
            "mode_label",
        ]
    )
    mode_label = "Demo" if is_demo else "Local"
    for r in check_results:
        writer.writerow(
            [
                safe_csv_cell(r.get("check_name", "")),
                safe_csv_cell(r.get("check_version", "")),
                safe_csv_cell(r.get("unit", "")),
                safe_csv_cell(r.get("unit_key", "")),
                safe_csv_cell("; ".join(str(c) for c in (r.get("case_ids") or []))),
                safe_csv_cell(r.get("repeat_group") or ""),
                safe_csv_cell(r.get("segment") or ""),
                safe_csv_cell(r.get("rule_id") or ""),
                safe_csv_cell(r.get("status", "")),
                safe_csv_cell("" if r.get("score") is None else r.get("score")),
                safe_csv_cell("" if r.get("threshold") is None else r.get("threshold")),
                safe_csv_cell(r.get("reason", "")),
                safe_csv_cell(mode_label),
            ]
        )
    return buf.getvalue().encode("utf-8")


def render_report_html(summary: dict[str, Any]) -> str:
    """Trusted HTML report with strictly escaped values for WeasyPrint PDF rendering."""
    esc = html.escape
    demo_banner = (
        '<div style="background:#fff4d6;border:1px solid #d97706;padding:8px 12px;margin-bottom:14px;font-weight:bold;">'
        'DEMO FIXTURE RESULT — Synthetic model responses were used. Do not treat as live model validation.'
        '</div>'
        if summary.get("is_demo")
        else ""
    )
    top_fix = summary.get("top_fix")
    if top_fix:
        top_fix_html = (
            f'<div style="border-left:4px solid #b91c1c;background:#fef2f2;padding:10px 14px;margin-bottom:16px;">'
            f'<div style="font-size:11px;text-transform:uppercase;color:#991b1b;font-weight:bold;">Highest-Priority Fix</div>'
            f'<div style="font-size:15px;font-weight:bold;margin:4px 0;">{esc(str(top_fix["title"]))} '
            f'({esc(str(top_fix["affected_count"]))} {esc(str(top_fix["unit"]))}(s))</div>'
            f'<div style="font-size:12px;">{esc(str(top_fix["recommended_fix"]))}</div>'
            f'</div>'
        )
    else:
        top_fix_html = '<div style="padding:10px 14px;background:#f0fdf4;border-left:4px solid #15803d;margin-bottom:16px;">No failing issues detected in the evaluated checks.</div>'

    rows_html = []
    for c in summary.get("checks", []):
        rate_str = f"{c['pass_rate_pct']:.1f}%" if c["pass_rate_pct"] is not None else "N/A"
        thresh_str = str(c["threshold"]) if c["threshold"] is not None else "—"
        rows_html.append(
            f"<tr>"
            f"<td>{esc(str(c['label']))}</td>"
            f"<td>{esc(str(c['unit']))}</td>"
            f"<td>{c['passes']}/{c['denominator']} ({esc(rate_str)})</td>"
            f"<td>{c['skipped']} / {c['errors']}</td>"
            f"<td>{esc(thresh_str)}</td>"
            f"<td>{esc(str(c['status_label']))}</td>"
            f"</tr>"
        )

    exp = summary.get("exposure", {})
    exp_html = (
        f"<p><strong>Estimated monthly exposure:</strong> {esc(str(exp['arithmetic']))}</p>"
        if exp.get("available")
        else f"<p><strong>Estimated monthly exposure:</strong> Unavailable ({esc(str(exp.get('reason', '')))})</p>"
    )

    findings_html = []
    for f in summary.get("findings", [])[:20]:
        findings_html.append(
            f"<tr>"
            f"<td>{esc(str(f['title']))}</td>"
            f"<td>{esc(str(f['severity']))}</td>"
            f"<td>{esc(str(f['calculation']))}</td>"
            f"<td>{esc(str(f['recommended_fix']))}</td>"
            f"</tr>"
        )

    grade = summary.get("grade", {})
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<title>Veridex Report — {esc(str(summary.get('title', 'Evaluation')))}</title>
<style>
  @page {{ size: letter; margin: 0.6in; }}
  body {{ font-family: Arial, Helvetica, sans-serif; color: #0f172a; font-size: 12px; line-height: 1.45; }}
  h1 {{ font-size: 20px; margin: 0 0 4px 0; }}
  h2 {{ font-size: 14px; margin: 18px 0 8px 0; border-bottom: 1px solid #cbd5e1; padding-bottom: 4px; }}
  table {{ width: 100%; border-collapse: collapse; margin-top: 8px; }}
  th, td {{ border: 1px solid #cbd5e1; padding: 6px 8px; text-align: left; vertical-align: top; }}
  th {{ background: #f1f5f9; font-weight: bold; }}
  .meta {{ color: #475569; font-size: 11px; margin-bottom: 14px; }}
  .disclaimer {{ margin-top: 22px; padding: 10px 12px; border: 1px solid #94a3b8; background: #f8fafc; font-size: 11px; }}
</style>
</head>
<body>
  <h1>Veridex Evaluation Report</h1>
  <div class="meta">Intelligent Decision Reliability and Accountability Lab · Run: {esc(str(summary.get('title', '')))} · ID: {esc(str(summary.get('run_id', '')))} · Rows: {int(summary.get('row_count', 0))} · Grade: {esc(str(grade.get('letter', 'N/A')))} ({int(summary.get('contributing_check_count', 0))}/5 checks)</div>
  {demo_banner}
  {top_fix_html}
  <h2>1. Check Summary</h2>
  <table>
    <thead><tr><th>Check</th><th>Unit</th><th>Pass rate</th><th>Skipped / Errors</th><th>Threshold</th><th>Status</th></tr></thead>
    <tbody>{''.join(rows_html)}</tbody>
  </table>
  <h2>2. Estimated Monthly Exposure</h2>
  {exp_html}
  <p style="font-size:11px;color:#475569;">{esc(str(exp.get('disclaimer', '')))}</p>
  <h2>3. Ranked Fixes</h2>
  <table>
    <thead><tr><th>Issue</th><th>Severity</th><th>Priority score</th><th>Recommended fix</th></tr></thead>
    <tbody>{''.join(findings_html) or '<tr><td colspan="4">No failing issues recorded.</td></tr>'}</tbody>
  </table>
  <div class="disclaimer"><strong>Notice:</strong> {esc(VERBATIM_DISCLAIMER)}</div>
</body>
</html>"""


def render_report_pdf(summary: dict[str, Any]) -> tuple[bytes | None, str | None]:
    """Render PDF using WeasyPrint with restricted resource loading (blocks all external/file fetches)."""
    html_doc = render_report_html(summary)
    try:
        from weasyprint import HTML

        def _deny_all_urls(_url: str) -> dict[str, Any]:
            raise ValueError("External resource loading disabled for PDF security.")

        pdf_bytes = HTML(string=html_doc, base_url=None, url_fetcher=_deny_all_urls).write_pdf()
        return pdf_bytes, None
    except Exception as exc:
        return None, f"PDF engine unavailable on this host ({type(exc).__name__}: {exc}). Install system pango/cairo libraries."
