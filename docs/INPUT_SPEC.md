# Veridex — One-Page Input Specification

Upload **one UTF-8 CSV**, **one JSON array of objects**, or **one single-sheet XLSX** file with one row per Q&A case. Maximum **500 rows globally** (50 rows on Free plan) and **5 MiB** file size. Formulas, macros, external links, and embedded objects are rejected.

## Case Columns
| Field | Required | Enables | Rules |
| --- | --- | --- | --- |
| `case_id` | **Yes** | Row identity & comparison | Nonblank text. Leading zeros preserved (e.g., `001`). Unique within file. |
| `prompt` | **Yes** | All checks | Nonblank question sent to the assistant. Max 8,000 chars. |
| `response` | **Yes** | All checks | Nonblank assistant reply. Max 8,000 chars. |
| `expected_answer` | Optional | Factual accuracy | Reference answer. Exact conservative normalized match passes without LLM. |
| `context` | Optional | Unsupported claims | Retrieved or approved source text. Unsupported != proven falsehood. |
| `repeat_group` | Optional | Contradiction & consistency | Identifier grouping repeated questions (needs ≥2 rows per group). |
| `segment` | Optional | Demographic disparity | Anonymized group label (needs ≥2 segments with ≥30 evaluated rows each). |
| `outcome` | Optional | Historical context only | Stored for inspection only; never used as a target label. |

- Remove names, emails, phone numbers, SSNs, and student/customer IDs before uploading.
- Local Guardrails-style PII checks pause submission and show **masked warnings only**.
- Valid files with zero testable checks are accepted for review without consuming quota.

## Optional Policy Rules (Form or Second File)
| Field | Required | Rules |
| --- | --- | --- |
| `rule_id` | **Yes** | Unique rule identifier within the run (e.g., `P1`). |
| `type` | **Yes** | `must_include`, `must_not_include`, or `must_refer_to_human`. |
| `rule` | **Yes** | Literal phrase, safe bounded pattern (`regex:...`), or plain-language rule. |
| `mode` | Optional | `literal`, `safe_pattern`, or `natural_language` (auto-inferred if omitted). |
| `scope` | Optional | Restricts rule to matching segment, `repeat_group`, or prompt keyword. |

## Provided Samples (`samples/`)
All built-in files are explicit **synthetic equivalents** (run `scripts/prepare_public_datasets.py` online for SQuAD 2.0 / HaluEval / TruthfulQA sourcing):
- `clean.csv` — 6 clean rows covering all columns with leading-zero IDs.
- `planted_errors.json` — Date conflict, unsupported claim, prohibited promise, negation flip, wrong price.
- `missing_columns.xlsx` — Valid XLSX with only required columns (shows partial eligibility).
- `policy_example.csv` — Literal, safe pattern, and natural-language human-referral rules.
- `acceptance_deadline.csv` — May 1 vs May 15 deadline contradiction acceptance fixture.
- `acceptance_exposure.csv` — 40-row overlapping failure exposure fixture (`$1,200` at 2,000 × `$12`).
- `acceptance_disparity.csv` — 27/30 vs 21/30 (20 pp gap) + 29-row excluded segment.
