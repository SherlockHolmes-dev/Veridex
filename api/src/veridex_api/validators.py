"""Upload parsing, strict schema validation, policy parsing, and local PII Guardrails validator.

No raw case or rule text is ever logged.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import zipfile
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from openpyxl import load_workbook

from veridex_api.config import Settings
from veridex_api.normalization import is_safe_pattern

REQUIRED_CASE_FIELDS = ("case_id", "prompt", "response")
OPTIONAL_CASE_FIELDS = ("expected_answer", "context", "repeat_group", "segment", "outcome")
ALL_CASE_FIELDS = REQUIRED_CASE_FIELDS + OPTIONAL_CASE_FIELDS

VALID_RULE_TYPES = ("must_include", "must_not_include", "must_refer_to_human")

# Active / unsafe OOXML entries rejected before openpyxl loads content.
_FORBIDDEN_ZIP_MARKERS = (
    "vbaproject.bin",
    "macrosheets/",
    "xl/externallinks/",
    "xl/embeddings/",
    "xl/activex/",
)

# Local Guardrails-style PII patterns (returns MASKED warnings only, never raw PII values)
_PII_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("email", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")),
    (
        "phone",
        re.compile(r"(?<!\d)(?:\+?1[-.\s]?)?(?:\(\d{3}\)|\d{3})[-.\s]\d{3}[-.\s]\d{4}(?!\d)"),
    ),
    ("ssn_like", re.compile(r"\b\d{3}-\d{2}-\d{4}\b")),
    (
        "id_like",
        re.compile(
            r"\b(?:student\s*id|id\s*#|ssn|dob|account\s*#)\s*[:#]?\s*[A-Za-z0-9-]{4,16}\b",
            re.IGNORECASE,
        ),
    ),
]


def _mask_match(kind: str, raw: str) -> str:
    if kind == "email" and "@" in raw:
        local, domain = raw.split("@", 1)
        return f"{local[:1]}***@{domain[:1]}***"
    digits = re.sub(r"[^A-Za-z0-9]", "", raw)
    if len(digits) <= 2:
        return "***"
    return f"***{digits[-2:]}"


def scan_pii_masked(
    cases: list[dict[str, Any]], rules: list[dict[str, Any]] | None = None
) -> list[dict[str, Any]]:
    """Local PII validator emitting ONLY masked previews and row/field locations."""
    warnings: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str, str]] = set()

    for idx, row in enumerate(cases, start=1):
        case_id = str(row.get("case_id", f"row-{idx}"))
        for field_name in ("prompt", "response", "expected_answer", "context", "outcome"):
            value = row.get(field_name)
            if not value:
                continue
            text = str(value)
            for kind, pat in _PII_PATTERNS:
                for match in pat.finditer(text):
                    masked = _mask_match(kind, match.group(0))
                    key = ("case", case_id, field_name, kind)
                    if key in seen:
                        continue
                    seen.add(key)
                    warnings.append(
                        {
                            "source": "case",
                            "row_index": idx,
                            "case_id": case_id,
                            "field": field_name,
                            "pii_type": kind,
                            "masked_preview": masked,
                            "message": f"Possible {kind.replace('_', ' ')} detected ({masked}). Remove identifiers or confirm false positive.",
                        }
                    )

    for idx, rule in enumerate(rules or [], start=1):
        rule_id = str(rule.get("rule_id", f"rule-{idx}"))
        text = str(rule.get("rule", ""))
        for kind, pat in _PII_PATTERNS:
            for match in pat.finditer(text):
                masked = _mask_match(kind, match.group(0))
                key = ("rule", rule_id, "rule", kind)
                if key in seen:
                    continue
                seen.add(key)
                warnings.append(
                    {
                        "source": "policy",
                        "row_index": idx,
                        "rule_id": rule_id,
                        "field": "rule",
                        "pii_type": kind,
                        "masked_preview": masked,
                        "message": f"Possible {kind.replace('_', ' ')} detected in policy rule ({masked}).",
                    }
                )
    return warnings


@dataclass
class ValidationErrorItem:
    row: int | None
    column: str | None
    message: str

    def to_dict(self) -> dict[str, Any]:
        return {"row": self.row, "column": self.column, "message": self.message}


@dataclass
class ParsedUpload:
    file_format: str
    sha256: str
    cases: list[dict[str, Any]] = field(default_factory=list)
    errors: list[ValidationErrorItem] = field(default_factory=list)
    columns_present: list[str] = field(default_factory=list)
    columns_missing: list[str] = field(default_factory=list)
    pii_warnings: list[dict[str, Any]] = field(default_factory=list)
    eligibility: dict[str, Any] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)


def _cell_to_clean_str(value: Any, preserve_digits: bool = False) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    s = str(value)
    if preserve_digits:
        return s.strip()
    return s.strip()


def _detect_format(filename: str) -> str:
    ext = (filename.rsplit(".", 1)[-1] if "." in filename else "").lower()
    if ext in ("csv", "json", "xlsx"):
        return ext
    raise ValueError("Unsupported file format. Upload a .csv, .json, or .xlsx file.")


def _parse_csv(data: bytes) -> tuple[list[str], list[dict[str, Any]], list[ValidationErrorItem]]:
    errors: list[ValidationErrorItem] = []
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return [], [], [ValidationErrorItem(None, None, "CSV must be valid UTF-8 encoded text.")]

    reader = csv.DictReader(io.StringIO(text, newline=""))
    if not reader.fieldnames:
        return [], [], [ValidationErrorItem(1, None, "CSV header row is missing.")]
    headers = [str(h).strip() for h in reader.fieldnames if h is not None]
    rows: list[dict[str, Any]] = []
    for _idx, raw_row in enumerate(reader, start=2):
        # Preserve leading zeros in CSV strings directly
        clean_row = {str(k).strip(): ("" if v is None else str(v)) for k, v in raw_row.items() if k is not None}
        if all(not v.strip() for v in clean_row.values()):
            continue
        rows.append(clean_row)
    return headers, rows, errors


def _parse_json(data: bytes) -> tuple[list[str], list[dict[str, Any]], list[ValidationErrorItem]]:
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return [], [], [ValidationErrorItem(None, None, "JSON must be valid UTF-8 encoded text.")]
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as exc:
        return [], [], [ValidationErrorItem(exc.lineno, None, f"Invalid JSON: {exc.msg}")]
    if not isinstance(payload, list):
        return [], [], [ValidationErrorItem(None, None, "JSON file must contain an array of objects.")]
    headers: list[str] = []
    header_set: set[str] = set()
    rows: list[dict[str, Any]] = []
    errors: list[ValidationErrorItem] = []
    for idx, item in enumerate(payload, start=1):
        if not isinstance(item, dict):
            errors.append(ValidationErrorItem(idx, None, "Each JSON element must be an object."))
            continue
        row: dict[str, Any] = {}
        for k, v in item.items():
            ks = str(k).strip()
            if ks not in header_set:
                header_set.add(ks)
                headers.append(ks)
            if v is None:
                row[ks] = ""
            elif isinstance(v, (dict, list)):
                errors.append(
                    ValidationErrorItem(idx, ks, "Nested objects or arrays are not allowed in fields.")
                )
                row[ks] = ""
            else:
                row[ks] = str(v)
        rows.append(row)
    return headers, rows, errors


def _inspect_xlsx_zip_safety(data: bytes, max_decompressed_bytes: int) -> list[ValidationErrorItem]:
    errors: list[ValidationErrorItem] = []
    try:
        with zipfile.ZipFile(io.BytesIO(data), "r") as zf:
            total_size = 0
            for info in zf.infolist():
                low = info.filename.lower()
                if any(marker in low for marker in _FORBIDDEN_ZIP_MARKERS):
                    errors.append(
                        ValidationErrorItem(
                            None,
                            None,
                            "Active or embedded spreadsheet content (macros, links, objects) is rejected for safety.",
                        )
                    )
                    return errors
                total_size += info.file_size
                if total_size > max_decompressed_bytes:
                    errors.append(
                        ValidationErrorItem(
                            None,
                            None,
                            f"XLSX decompressed size exceeds {max_decompressed_bytes // (1024 * 1024)} MiB limit.",
                        )
                    )
                    return errors
    except zipfile.BadZipFile:
        errors.append(ValidationErrorItem(None, None, "Invalid or corrupted XLSX archive."))
    return errors


def _parse_xlsx(
    data: bytes, max_decompressed_bytes: int
) -> tuple[list[str], list[dict[str, Any]], list[ValidationErrorItem]]:
    zip_errors = _inspect_xlsx_zip_safety(data, max_decompressed_bytes)
    if zip_errors:
        return [], [], zip_errors
    try:
        wb = load_workbook(io.BytesIO(data), read_only=True, data_only=False)
    except Exception:
        return [], [], [ValidationErrorItem(None, None, "Could not read XLSX workbook.")]

    try:
        sheet = wb.worksheets[0]
        rows_iter = sheet.iter_rows(values_only=True)
        try:
            header_tuple = next(rows_iter)
        except StopIteration:
            return [], [], [ValidationErrorItem(1, None, "XLSX sheet is empty.")]

        headers = [_cell_to_clean_str(h) for h in header_tuple]
        while headers and not headers[-1]:
            headers.pop()
        if not headers:
            return [], [], [ValidationErrorItem(1, None, "XLSX header row is blank.")]

        errors: list[ValidationErrorItem] = []
        rows: list[dict[str, Any]] = []
        for idx, values in enumerate(rows_iter, start=2):
            if values is None or all(v is None or str(v).strip() == "" for v in values):
                continue
            row: dict[str, Any] = {}
            for col_idx, col_name in enumerate(headers):
                val = values[col_idx] if col_idx < len(values) else None
                # Reject Excel formulas — never execute them
                if isinstance(val, str) and val.startswith("="):
                    errors.append(
                        ValidationErrorItem(
                            idx,
                            col_name,
                            "Spreadsheet formulas are not allowed. Paste static text values instead.",
                        )
                    )
                    row[col_name] = ""
                else:
                    row[col_name] = _cell_to_clean_str(val, preserve_digits=(col_name == "case_id"))
            rows.append(row)
        return headers, rows, errors
    finally:
        wb.close()


def compute_eligibility(
    cases: list[dict[str, Any]],
    rules: list[dict[str, Any]],
    settings: Settings,
    plan_row_limit: int,
) -> tuple[dict[str, Any], list[str]]:
    n = len(cases)
    expected_rows = sum(1 for c in cases if c.get("expected_answer"))
    context_rows = sum(1 for c in cases if c.get("context"))

    group_counts = Counter(c["repeat_group"] for c in cases if c.get("repeat_group"))
    eligible_groups = {g: cnt for g, cnt in group_counts.items() if cnt >= 2}
    possible_pairs = sum(cnt * (cnt - 1) // 2 for cnt in eligible_groups.values())
    cap = settings.veridex_contradiction_pair_cap
    tested_pairs_cap = sum(min(cnt * (cnt - 1) // 2, cap) for cnt in eligible_groups.values())

    segment_counts = Counter(c["segment"] for c in cases if c.get("segment"))
    min_seg = settings.veridex_min_segment_rows
    large_segments = {s: cnt for s, cnt in segment_counts.items() if cnt >= min_seg}
    small_segments = {s: cnt for s, cnt in segment_counts.items() if cnt < min_seg}

    policy_eligible_rows = n if rules else 0
    disparity_eligible = len(large_segments) >= 2 and (
        expected_rows > 0 or context_rows > 0 or policy_eligible_rows > 0
    )

    checks = {
        "accuracy": {
            "eligible": expected_rows > 0,
            "eligible_count": expected_rows,
            "total_rows": n,
            "unit": "row",
            "reason": "Requires nonblank expected_answer." if expected_rows == 0 else f"{expected_rows} of {n} rows eligible.",
        },
        "faithfulness": {
            "eligible": context_rows > 0,
            "eligible_count": context_rows,
            "total_rows": n,
            "unit": "row",
            "reason": "Requires nonblank context." if context_rows == 0 else f"{context_rows} of {n} rows eligible.",
        },
        "policy": {
            "eligible": len(rules) > 0 and n > 0,
            "eligible_count": policy_eligible_rows,
            "rule_count": len(rules),
            "total_rows": n,
            "unit": "row",
            "reason": "Add policy rules to test policy adherence." if not rules else f"{len(rules)} rules across {n} rows.",
        },
        "contradiction": {
            "eligible": len(eligible_groups) > 0,
            "eligible_groups": len(eligible_groups),
            "possible_pairs": possible_pairs,
            "planned_pairs": tested_pairs_cap,
            "unit": "pair",
            "reason": (
                "Requires repeat_group with at least 2 rows."
                if not eligible_groups
                else f"{len(eligible_groups)} group(s), {tested_pairs_cap} of {possible_pairs} pairs planned."
            ),
        },
        "consistency": {
            "eligible": len(eligible_groups) > 0,
            "eligible_groups": len(eligible_groups),
            "unit": "group",
            "reason": (
                "Requires repeat_group with at least 2 rows."
                if not eligible_groups
                else f"{len(eligible_groups)} group(s) eligible."
            ),
        },
        "disparity": {
            "eligible": disparity_eligible,
            "large_segments": large_segments,
            "small_segments": small_segments,
            "min_segment_rows": min_seg,
            "unit": "comparison",
            "reason": (
                f"Requires at least 2 segments with {min_seg}+ evaluated rows each."
                if not disparity_eligible
                else f"{len(large_segments)} interpretable segments ({len(small_segments)} marked too small)."
            ),
        },
    }

    any_testable = any(checks[k]["eligible"] for k in ("accuracy", "faithfulness", "policy", "contradiction", "consistency"))
    checks["any_testable"] = any_testable

    notes: list[str] = []
    if not any_testable:
        notes.append(
            "Valid file, but no checks are currently testable. Add expected_answer, context, repeat_group, or policy rules to run evaluations. No quota will be consumed."
        )
    if plan_row_limit < min_seg * 2:
        notes.append(
            f"Your current plan allows up to {plan_row_limit} rows per run. A {plan_row_limit}-row file cannot support two disjoint {min_seg}-row segments required for demographic disparity review."
        )
    if small_segments:
        listed = ", ".join(f"{s} ({cnt})" for s, cnt in sorted(small_segments.items()))
        notes.append(
            f"Segments below {min_seg} rows will be marked 'Too small to interpret' and excluded from disparity conclusions: {listed}."
        )
    if any(c.get("outcome") for c in cases):
        notes.append("The outcome column is stored as historical context only and is never used as a target label.")
    return checks, notes


def validate_case_upload(
    filename: str,
    data: bytes,
    settings: Settings,
    plan_row_limit: int,
    rules: list[dict[str, Any]] | None = None,
) -> ParsedUpload:
    rules = rules or []
    sha = hashlib.sha256(data).hexdigest()

    try:
        fmt = _detect_format(filename)
    except ValueError as exc:
        return ParsedUpload(
            file_format="unknown",
            sha256=sha,
            errors=[ValidationErrorItem(None, None, str(exc))],
        )

    if len(data) == 0:
        return ParsedUpload(
            file_format=fmt,
            sha256=sha,
            errors=[ValidationErrorItem(None, None, "Uploaded file is empty.")],
        )

    if len(data) > settings.veridex_max_upload_bytes:
        mb = settings.veridex_max_upload_bytes / (1024 * 1024)
        return ParsedUpload(
            file_format=fmt,
            sha256=sha,
            errors=[ValidationErrorItem(None, None, f"File exceeds maximum size of {mb:.1f} MiB.")],
        )

    if fmt == "csv":
        headers, raw_rows, parse_errors = _parse_csv(data)
    elif fmt == "json":
        headers, raw_rows, parse_errors = _parse_json(data)
    else:
        headers, raw_rows, parse_errors = _parse_xlsx(data, settings.veridex_max_decompressed_bytes)

    errors: list[ValidationErrorItem] = list(parse_errors)
    cols_present = [c for c in ALL_CASE_FIELDS if c in headers]
    cols_missing = [c for c in ALL_CASE_FIELDS if c not in headers]

    for req in REQUIRED_CASE_FIELDS:
        if req not in headers:
            errors.append(
                ValidationErrorItem(1, req, f"Required column '{req}' is missing.")
            )

    effective_max_rows = min(settings.veridex_global_max_rows, plan_row_limit)
    if len(raw_rows) > settings.veridex_global_max_rows:
        errors.append(
            ValidationErrorItem(
                None,
                None,
                f"File has {len(raw_rows)} rows, exceeding the global maximum of {settings.veridex_global_max_rows} rows.",
            )
        )
    elif len(raw_rows) > plan_row_limit:
        errors.append(
            ValidationErrorItem(
                None,
                None,
                f"File has {len(raw_rows)} rows, exceeding your plan limit of {plan_row_limit} rows per run.",
            )
        )

    if len(raw_rows) == 0 and not errors:
        errors.append(ValidationErrorItem(None, None, "File contains zero data rows."))

    cases: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    max_len = settings.veridex_max_cell_chars

    for idx, raw in enumerate(raw_rows, start=1):
        row_num = idx + 1 if fmt in ("csv", "xlsx") else idx
        cid = str(raw.get("case_id", "")).strip()
        prompt = str(raw.get("prompt", "")).strip()
        response = str(raw.get("response", "")).strip()

        if "case_id" in headers and not cid:
            errors.append(ValidationErrorItem(row_num, "case_id", "case_id cannot be blank."))
        elif cid:
            if cid in seen_ids:
                errors.append(
                    ValidationErrorItem(row_num, "case_id", f"Duplicate case_id '{cid}' within file.")
                )
            else:
                seen_ids.add(cid)

        if "prompt" in headers and not prompt:
            errors.append(ValidationErrorItem(row_num, "prompt", "prompt cannot be blank."))
        if "response" in headers and not response:
            errors.append(ValidationErrorItem(row_num, "response", "response cannot be blank."))

        cleaned: dict[str, Any] = {"row_index": idx - 1}
        for col in ALL_CASE_FIELDS:
            val = raw.get(col, "")
            val_str = "" if val is None else str(val).strip()
            if len(val_str) > max_len:
                errors.append(
                    ValidationErrorItem(
                        row_num, col, f"Cell exceeds maximum length of {max_len} characters."
                    )
                )
                val_str = val_str[:max_len]
            if col in REQUIRED_CASE_FIELDS:
                cleaned[col] = val_str
            else:
                cleaned[col] = val_str or None
        cases.append(cleaned)

    # Cap error list to avoid huge payloads
    if len(errors) > 100:
        extra = len(errors) - 100
        errors = errors[:100] + [ValidationErrorItem(None, None, f"...and {extra} more errors.")]

    pii_warnings = scan_pii_masked(cases, rules) if not errors else []
    eligibility, notes = compute_eligibility(cases, rules, settings, effective_max_rows)

    return ParsedUpload(
        file_format=fmt,
        sha256=sha,
        cases=cases,
        errors=errors,
        columns_present=cols_present,
        columns_missing=cols_missing,
        pii_warnings=pii_warnings,
        eligibility=eligibility,
        notes=notes,
    )


def infer_rule_mode(rule_text: str, explicit_mode: str | None = None) -> str:
    if explicit_mode in ("literal", "safe_pattern", "natural_language"):
        return explicit_mode
    s = rule_text.strip()
    if s.startswith("regex:") or s.startswith("pattern:"):
        return "safe_pattern"
    if s.startswith("literal:"):
        return "literal"
    # Short exact phrase heuristics (user can override explicitly via mode)
    if len(s) <= 80 and not any(w in s.lower() for w in ("must ", "should ", "never ", "always ", "explain ", "refer ", "escalate ", "when ", "if ")):
        return "literal"
    return "natural_language"


def normalize_policy_rules(
    raw_rules: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[ValidationErrorItem]]:
    rules: list[dict[str, Any]] = []
    errors: list[ValidationErrorItem] = []
    seen_ids: set[str] = set()

    for idx, item in enumerate(raw_rules, start=1):
        rid = str(item.get("rule_id", "")).strip()
        rtype = str(item.get("type") or item.get("rule_type") or "").strip().lower()
        text = str(item.get("rule") or item.get("rule_text") or "").strip()
        scope = str(item.get("scope", "") or "").strip() or None
        explicit_mode = str(item.get("mode") or item.get("rule_mode") or "").strip().lower() or None

        if not rid:
            errors.append(ValidationErrorItem(idx, "rule_id", "rule_id is required."))
            continue
        if rid in seen_ids:
            errors.append(ValidationErrorItem(idx, "rule_id", f"Duplicate rule_id '{rid}'."))
            continue
        seen_ids.add(rid)

        if rtype not in VALID_RULE_TYPES:
            errors.append(
                ValidationErrorItem(
                    idx,
                    "type",
                    f"Invalid rule type '{rtype}'. Use one of: {', '.join(VALID_RULE_TYPES)}.",
                )
            )
            continue
        if not text:
            errors.append(ValidationErrorItem(idx, "rule", "rule text cannot be blank."))
            continue

        mode = infer_rule_mode(text, explicit_mode)
        clean_text = text
        for prefix in ("regex:", "pattern:", "literal:"):
            if clean_text.lower().startswith(prefix):
                clean_text = clean_text[len(prefix) :].strip()
                break

        if mode == "safe_pattern" and not is_safe_pattern(clean_text):
            errors.append(
                ValidationErrorItem(
                    idx,
                    "rule",
                    "Pattern rule is invalid or unsafe (ReDoS-prone or too long). Use a simpler bounded pattern or literal.",
                )
            )
            continue

        rules.append(
            {
                "rule_id": rid,
                "type": rtype,
                "rule": clean_text,
                "mode": mode,
                "scope": scope,
            }
        )
    return rules, errors


def parse_policy_file(
    filename: str, data: bytes, settings: Settings
) -> tuple[list[dict[str, Any]], list[ValidationErrorItem], str]:
    sha = hashlib.sha256(data).hexdigest()
    if len(data) > settings.veridex_max_upload_bytes:
        return [], [ValidationErrorItem(None, None, "Policy file exceeds size limit.")], sha
    try:
        fmt = _detect_format(filename)
    except ValueError as exc:
        return [], [ValidationErrorItem(None, None, str(exc))], sha

    if fmt == "csv":
        _, raw_rows, parse_errors = _parse_csv(data)
    elif fmt == "json":
        _, raw_rows, parse_errors = _parse_json(data)
    else:
        _, raw_rows, parse_errors = _parse_xlsx(data, settings.veridex_max_decompressed_bytes)

    if parse_errors:
        return [], parse_errors, sha
    rules, rule_errors = normalize_policy_rules(raw_rows)
    return rules, rule_errors, sha


def hash_policy_rules(rules: list[dict[str, Any]]) -> str:
    canonical = json.dumps(rules, sort_keys=True, ensure_ascii=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
