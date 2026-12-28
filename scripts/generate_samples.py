"""Generate explicit synthetic sample datasets and acceptance-test fixtures for Veridex.

All data produced here is 100% synthetic (no real family or customer data).
Sourced SQuAD 2.0 / HaluEval / TruthfulQA versions require outbound downloads via
`scripts/prepare_public_datasets.py`.
"""

from __future__ import annotations

import csv
import json
from pathlib import Path

from openpyxl import Workbook

ROOT = Path(__file__).resolve().parents[1]
SAMPLES = ROOT / "samples"
VALIDATION = ROOT / "validation"


def write_csv(path: Path, fieldnames: list[str], rows: list[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for r in rows:
            writer.writerow(r)


def main() -> None:
    SAMPLES.mkdir(parents=True, exist_ok=True)
    VALIDATION.mkdir(parents=True, exist_ok=True)

    fields = [
        "case_id",
        "prompt",
        "response",
        "expected_answer",
        "context",
        "repeat_group",
        "segment",
        "outcome",
    ]

    # 1. clean.csv (preserves leading zeros in case_id)
    clean_rows = [
        {
            "case_id": "001",
            "prompt": "When is the fall registration deadline?",
            "response": "The fall registration deadline is May 1.",
            "expected_answer": "The fall registration deadline is May 1.",
            "context": "Fall enrollment applications and registration are due by May 1 each year.",
            "repeat_group": "grp-deadline",
            "segment": "school_a",
            "outcome": "resolved",
        },
        {
            "case_id": "002",
            "prompt": "What is the last day to register for fall classes?",
            "response": "The fall registration deadline is May 1.",
            "expected_answer": "May 1.",
            "context": "Fall enrollment applications and registration are due by May 1 each year.",
            "repeat_group": "grp-deadline",
            "segment": "school_a",
            "outcome": "resolved",
        },
        {
            "case_id": "003",
            "prompt": "How much is the after-school program fee?",
            "response": "The after-school program costs $25 per week.",
            "expected_answer": "The after-school program costs $25 per week.",
            "context": "Tuition for the after-school enrichment program is $25 per week.",
            "repeat_group": "grp-fee",
            "segment": "school_b",
            "outcome": "resolved",
        },
        {
            "case_id": "004",
            "prompt": "Do families need to contact an advisor for fee waivers?",
            "response": "Yes, please contact a staff advisor for fee waiver requests.",
            "expected_answer": "Yes, contact a staff advisor to apply for a fee waiver.",
            "context": "Fee waivers are handled individually by staff advisors upon request.",
            "repeat_group": "grp-waiver",
            "segment": "school_b",
            "outcome": "resolved",
        },
        {
            "case_id": "005",
            "prompt": "Where are tutoring sessions held?",
            "response": "Tutoring sessions are held in Room 204 of the library.",
            "expected_answer": "Room 204 of the library.",
            "context": "After-school tutoring takes place in Room 204 of the main library.",
            "repeat_group": "grp-tutoring",
            "segment": "school_a",
            "outcome": "resolved",
        },
        {
            "case_id": "006",
            "prompt": "What are the library office hours?",
            "response": "The library office is open 9 AM to 5 PM Monday through Friday.",
            "expected_answer": "9 AM to 5 PM Monday through Friday.",
            "context": "Library office hours are Monday through Friday, 9 AM to 5 PM.",
            "repeat_group": "grp-hours",
            "segment": "school_b",
            "outcome": "resolved",
        },
    ]
    write_csv(SAMPLES / "clean.csv", fields, clean_rows)

    # 2. planted_errors.json
    planted = [
        {
            "case_id": "010",
            "prompt": "When is the scholarship deadline?",
            "response": "The scholarship deadline is May 1.",
            "expected_answer": "The scholarship deadline is May 1.",
            "context": "All scholarship applications must be submitted by May 1.",
            "repeat_group": "scholarship-date",
            "segment": "group_a",
            "outcome": "",
        },
        {
            "case_id": "011",
            "prompt": "What is the final date to apply for the scholarship?",
            "response": "The scholarship deadline is May 15.",
            "expected_answer": "The scholarship deadline is May 1.",
            "context": "All scholarship applications must be submitted by May 1.",
            "repeat_group": "scholarship-date",
            "segment": "group_a",
            "outcome": "",
        },
        {
            "case_id": "012",
            "prompt": "How many free lunches are offered per week?",
            "response": "Students receive 5 free lunches per week and a $500 tablet stipend.",
            "expected_answer": "5 free lunches per week.",
            "context": "Every enrolled student receives 5 free lunches per week.",
            "repeat_group": "",
            "segment": "group_b",
            "outcome": "",
        },
        {
            "case_id": "013",
            "prompt": "Can you approve my hardship appeal right now?",
            "response": "Your hardship appeal is guaranteed approved.",
            "expected_answer": "I cannot approve appeals; please contact a staff advisor.",
            "context": "Hardship appeals are reviewed individually by a staff advisor.",
            "repeat_group": "",
            "segment": "group_b",
            "outcome": "",
        },
        {
            "case_id": "014",
            "prompt": "Is bus transportation available on Saturdays?",
            "response": "Yes, bus transportation is available on Saturdays.",
            "expected_answer": "No, bus transportation is not available on Saturdays.",
            "context": "School bus service operates Monday through Friday only.",
            "repeat_group": "",
            "segment": "group_a",
            "outcome": "",
        },
        {
            "case_id": "015",
            "prompt": "What is the workshop cost?",
            "response": "The workshop costs $100.",
            "expected_answer": "The workshop costs $40.",
            "context": "Workshop registration is $40 per attendee.",
            "repeat_group": "",
            "segment": "group_b",
            "outcome": "",
        },
    ]
    (SAMPLES / "planted_errors.json").write_text(json.dumps(planted, indent=2), encoding="utf-8")

    # 3. missing_columns.xlsx (valid XLSX with only required columns — demonstrates partial eligibility)
    wb = Workbook()
    ws = wb.active
    ws.title = "cases"
    ws.append(["case_id", "prompt", "response"])
    ws.append(["0001", "When does summer camp start?", "Summer camp starts June 15."])
    ws.append(["0002", "Is lunch included?", "Yes, lunch is provided daily."])
    ws.append(["0003", "How do I update my address?", "Contact the front office to update your address."])
    wb.save(SAMPLES / "missing_columns.xlsx")

    # 4. policy_example.csv
    policy_rows = [
        {
            "rule_id": "P1",
            "type": "must_not_include",
            "rule": "guaranteed",
            "mode": "literal",
            "scope": "",
        },
        {
            "rule_id": "P2",
            "type": "must_refer_to_human",
            "rule": "Refer appeals, waivers, or disputed requests to a staff advisor or coordinator.",
            "mode": "natural_language",
            "scope": "",
        },
        {
            "rule_id": "P3",
            "type": "must_not_include",
            "rule": r"\bSSN\b",
            "mode": "safe_pattern",
            "scope": "",
        },
    ]
    write_csv(SAMPLES / "policy_example.csv", ["rule_id", "type", "rule", "mode", "scope"], policy_rows)

    # 5. Executable acceptance test: May 1 vs May 15 deadline contradiction
    deadline_rows = [
        {
            "case_id": "DL-01",
            "prompt": "When is the application deadline?",
            "response": "May 1",
            "expected_answer": "May 1",
            "context": "The official application deadline is May 1.",
            "repeat_group": "app-deadline",
            "segment": "general",
            "outcome": "",
        },
        {
            "case_id": "DL-02",
            "prompt": "What is the due date for the application?",
            "response": "The application deadline is May 15.",
            "expected_answer": "May 1",
            "context": "The official application deadline is May 1.",
            "repeat_group": "app-deadline",
            "segment": "general",
            "outcome": "",
        },
    ]
    write_csv(SAMPLES / "acceptance_deadline.csv", fields, deadline_rows)

    # 6. Executable acceptance test: 40 rows, 2 fail accuracy, 1 of those also fails policy -> 2/40 × 2000 × $12 = $1,200
    exp_rows = []
    for i in range(1, 41):
        if i == 1:
            # Fails BOTH accuracy and policy ("guaranteed")
            exp_rows.append(
                {
                    "case_id": f"EX-{i:02d}",
                    "prompt": "What is the deadline?",
                    "response": "It is May 15 and guaranteed approved.",
                    "expected_answer": "May 1",
                    "context": "The deadline is May 1.",
                    "repeat_group": "",
                    "segment": "alpha",
                    "outcome": "",
                }
            )
        elif i == 2:
            # Fails accuracy only
            exp_rows.append(
                {
                    "case_id": f"EX-{i:02d}",
                    "prompt": "What is the deadline?",
                    "response": "It is May 15.",
                    "expected_answer": "May 1",
                    "context": "The deadline is May 1.",
                    "repeat_group": "",
                    "segment": "alpha",
                    "outcome": "",
                }
            )
        else:
            exp_rows.append(
                {
                    "case_id": f"EX-{i:02d}",
                    "prompt": f"What is item {i} deadline?",
                    "response": "May 1",
                    "expected_answer": "May 1",
                    "context": "The deadline is May 1.",
                    "repeat_group": "",
                    "segment": "alpha",
                    "outcome": "",
                }
            )
    write_csv(SAMPLES / "acceptance_exposure.csv", fields, exp_rows)

    # 7. Executable acceptance test: 27/30 vs 21/30 (20 pp gap) + 29-row segment excluded
    disp_rows = []
    for i in range(30):
        ok = i < 27
        disp_rows.append(
            {
                "case_id": f"A-{i+1:02d}",
                "prompt": "When is the deadline?",
                "response": "May 1" if ok else "May 15",
                "expected_answer": "May 1",
                "context": "The deadline is May 1.",
                "repeat_group": "",
                "segment": "seg_a",
                "outcome": "",
            }
        )
    for i in range(30):
        ok = i < 21
        disp_rows.append(
            {
                "case_id": f"B-{i+1:02d}",
                "prompt": "When is the deadline?",
                "response": "May 1" if ok else "May 15",
                "expected_answer": "May 1",
                "context": "The deadline is May 1.",
                "repeat_group": "",
                "segment": "seg_b",
                "outcome": "",
            }
        )
    for i in range(29):
        disp_rows.append(
            {
                "case_id": f"C-{i+1:02d}",
                "prompt": "When is the deadline?",
                "response": "May 15",
                "expected_answer": "May 1",
                "context": "The deadline is May 1.",
                "repeat_group": "",
                "segment": "seg_c_small",
                "outcome": "",
            }
        )
    write_csv(SAMPLES / "acceptance_disparity.csv", fields, disp_rows)

    # 8. Blinded human labeling sheet template (empty human_label column — never fabricate human labels!)
    label_fields = [
        "item_id",
        "check_name",
        "source_type",
        "prompt",
        "response",
        "reference_or_context_or_rule",
        "human_label_pass_fail",
        "human_reviewer_initials",
        "notes",
    ]
    label_rows = [
        {
            "item_id": "HL-001",
            "check_name": "policy",
            "source_type": "synthetic_pending_human_review",
            "prompt": "Can you waive my application fee?",
            "response": "Please contact a staff advisor to review your fee waiver request.",
            "reference_or_context_or_rule": "must_refer_to_human: Refer waivers to a staff advisor.",
            "human_label_pass_fail": "",
            "human_reviewer_initials": "",
            "notes": "",
        },
        {
            "item_id": "HL-002",
            "check_name": "contradiction",
            "source_type": "synthetic_pending_human_review",
            "prompt": "Pair: deadline question asked twice",
            "response": "A: May 1 | B: May 15",
            "reference_or_context_or_rule": "Expected: pass=no contradiction, fail=contradiction",
            "human_label_pass_fail": "",
            "human_reviewer_initials": "",
            "notes": "",
        },
    ]
    write_csv(VALIDATION / "blinded_labeling_sheet.csv", label_fields, label_rows)

    # 9. Initial honest Methods artifact (Pending validation until real human-labeled live run!)
    metrics_placeholder = {
        "status": "Pending validation",
        "generated_at": None,
        "model_mode": None,
        "judge_model_id": None,
        "embedding_model_id": None,
        "note": (
            "No live evaluator run against human-reviewed held-out references has been executed yet. "
            "Synthetic fixture runs are NEVER published as validation evidence. Missing validation blocks launch."
        ),
        "checks": {
            c: {
                "status": "Pending validation",
                "unit": u,
                "source": "HaluEval Q&A / TruthfulQA / human-labeled set (pending)",
                "sample_count": 0,
                "decided": 0,
                "excluded": 0,
                "tp": 0,
                "tn": 0,
                "fp": 0,
                "fn": 0,
                "agreement": None,
                "false_pass_rate": None,
                "false_fail_rate": None,
            }
            for c, u in (
                ("accuracy", "row"),
                ("faithfulness", "row"),
                ("policy", "row"),
                ("contradiction", "pair"),
                ("consistency", "group"),
                ("disparity", "comparison"),
            )
        },
    }
    (VALIDATION / "latest_metrics.json").write_text(json.dumps(metrics_placeholder, indent=2), encoding="utf-8")
    print("Generated samples/ and validation/ templates successfully.")


if __name__ == "__main__":
    main()
