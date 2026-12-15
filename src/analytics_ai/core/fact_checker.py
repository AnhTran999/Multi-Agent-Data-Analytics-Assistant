"""Deterministic Fact-Check Guardrail (Shared across Daily Report, Sub-agent 1, and Sub-agent 2).

Extracts numeric figures from LLM-generated Vietnamese/English `TextPart` and verifies 100%
match against ground-truth numbers in `Fact JSON` or Postgres `DataPart` rows (with +/-0.15
display rounding tolerance and unit-scale checks like VND -> triệu / tỷ).
"""

from __future__ import annotations

import re
from decimal import Decimal
from typing import Any


def _collect_ground_truth_numbers(obj: Any, acc: set[float]) -> None:
    """Recursively collect every numeric value from nested dicts/lists (Fact JSON / DataPart)."""
    if isinstance(obj, bool) or obj is None:
        return
    if isinstance(obj, (int, float, Decimal)):
        val = float(obj)
        acc.add(val)
        acc.add(abs(val))
        # Also allow common display scalings (million / billion VND, percentage x100)
        if abs(val) >= 1000:
            acc.add(round(val / 1_000.0, 2))
            acc.add(round(val / 1_000_000.0, 2))
            acc.add(round(val / 1_000_000_000.0, 2))
        if 0 < abs(val) <= 1.0:
            acc.add(round(val * 100.0, 2))
        return
    if isinstance(obj, dict):
        for v in obj.values():
            _collect_ground_truth_numbers(v, acc)
    elif isinstance(obj, (list, tuple)):
        for item in obj:
            _collect_ground_truth_numbers(item, acc)
    elif isinstance(obj, str):
        # Parse numeric strings inside JSON if any
        s = obj.strip().replace(",", "")
        try:
            val = float(s)
            acc.add(val)
            acc.add(abs(val))
        except ValueError:
            pass


def _strip_non_metric_tokens(text: str) -> str:
    """Remove dates, hours, promo codes, identifiers, and non-metric numbers before extraction."""
    cleaned = text
    # Remove fenced SQL/code blocks (e.g., if LLM quotes SQL syntax numbers like LIMIT 50, status=8)
    cleaned = re.sub(r"```.*?```", " ", cleaned, flags=re.DOTALL)
    cleaned = re.sub(r"`[^`]+`", " ", cleaned)
    # Remove ISO dates (2026-11-29) and Vietnamese dates (29/11/2026, 29/11)
    cleaned = re.sub(r"\b\d{4}-\d{1,2}-\d{1,2}\b", " ", cleaned)
    cleaned = re.sub(r"\b\d{1,2}/\d{1,2}(?:/\d{2,4})?\b", " ", cleaned)
    # Remove time ranges & clock expressions (18h-22h, 17h–20h, 18:00, 00:30, +7h, UTC+7)
    cleaned = re.sub(r"\b\d{1,2}h\d{0,2}\s*[-–to]+\s*\d{1,2}h\d{0,2}\b", " ", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\b\d{1,2}:\d{2}(?::\d{2})?\b", " ", cleaned)
    cleaned = re.sub(r"UTC\s*[+-]\s*\d+", " ", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"[+-]\s*7\s*(?:h|giờ|hours?)\b", " ", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\b\d{1,2}h\b", " ", cleaned, flags=re.IGNORECASE)
    # Remove T-0, T-1, V1, V2, Section 1..5, Top N, Big4, 24 tháng, 7 ngày, 30 ngày, 15 giây, 3km, 1-2 sao
    cleaned = re.sub(r"\bT[-–]\d+\b", " ", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\bV[12]\b", " ", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\b(?:Section|Phần|Chặng|Bước|Case|Nhánh|Lớp|Top)\s*\d+\b", " ", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\bBig\s*4\b", " ", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\b(?:TAXI\d+K|StarCine\d+K|PHIM\d+K|FILM\d+K|BIG\d+K)\b", " ", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\b\d+\s*(?:giây|s|km|tháng|ngày|năm|tuần|chỗ|sao|★)\b", " ", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\b\d+\s*[-–]\s*\d+\s*(?:sao|★|giây|phút)\b", " ", cleaned, flags=re.IGNORECASE)
    # Remove numbered markdown list prefixes at line start (e.g. "1. ", "2) ")
    cleaned = re.sub(r"(?m)^\s*\d+[\.\)]\s+", " ", cleaned)
    # Remove alphanumeric identifiers (e.g., URBANCAB, 2D, 3D, Landmark 81, T16, T18, status = 8, payment_method = 0)
    cleaned = re.sub(r"\b[A-Za-z_]+\d+[A-Za-z0-9_]*\b", " ", cleaned)
    cleaned = re.sub(r"\b\d+[A-Za-z]+\b", " ", cleaned)
    cleaned = re.sub(r"\bstatus\s*=\s*\d+\b", " ", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\b(?:0|1|2)\s*=\s*(?:Tiền mặt|QR-Pay|Billing)", " ", cleaned, flags=re.IGNORECASE)
    return cleaned


def _parse_number_token(token: str) -> list[float]:
    """Parse a number token that may use Vietnamese or English decimal/thousands separators."""
    s = token.strip().rstrip("%").strip()
    if not s:
        return []
    candidates: list[float] = []

    # Pattern 1: Vietnamese thousands with dots (e.g. 520.000 or 1.250.000)
    if re.fullmatch(r"[+-]?\d{1,3}(?:\.\d{3})+", s):
        try:
            candidates.append(float(s.replace(".", "")))
        except ValueError:
            pass

    # Pattern 2: English thousands with commas (e.g. 520,000 or 1,250,000.5)
    if re.fullmatch(r"[+-]?\d{1,3}(?:,\d{3})+(?:\.\d+)?", s):
        try:
            candidates.append(float(s.replace(",", "")))
        except ValueError:
            pass

    # Pattern 3: Vietnamese decimal comma (e.g. 71,4 or -15,0 or 2,08)
    if "," in s and "." not in s:
        try:
            candidates.append(float(s.replace(",", ".")))
        except ValueError:
            pass

    # Pattern 4: Standard float (e.g. 71.4, -15.0, 42)
    try:
        candidates.append(float(s.replace(",", "")))
    except ValueError:
        pass

    return list(dict.fromkeys(candidates))


def verify_numbers_against_data(
    answer_text: str,
    ground_truth_data: Any,
    question: str = "",
    tolerance: float = 0.15,
) -> dict[str, Any]:
    """Verify every numeric figure in `answer_text` appears in `ground_truth_data` (or the user question)."""
    gt_numbers: set[float] = set()
    _collect_ground_truth_numbers(ground_truth_data, gt_numbers)

    # Also allow exact column sums across grouped DB rows (e.g. 5 failed + 7 timeout = 12 total)
    if isinstance(ground_truth_data, list) and 1 < len(ground_truth_data) <= 20:
        col_sums: dict[str, float] = {}
        for row in ground_truth_data:
            if isinstance(row, dict):
                for k, v in row.items():
                    if isinstance(v, (int, float, Decimal)) and not isinstance(v, bool):
                        col_sums[k] = col_sums.get(k, 0.0) + float(v)
        for total_v in col_sums.values():
            _collect_ground_truth_numbers(total_v, gt_numbers)

    # Also allow numbers explicitly mentioned by the user in their own question (e.g. threshold 15s, 3km, 2026)
    if question:
        for tok in re.findall(r"[+-]?\d+(?:[.,]\d+)*", question):
            for val in _parse_number_token(tok):
                gt_numbers.add(val)
                gt_numbers.add(abs(val))

    cleaned = _strip_non_metric_tokens(answer_text)
    raw_tokens = re.findall(r"(?<![A-Za-z0-9_])[+-]?\d+(?:[.,]\d+)*%?", cleaned)

    checked: list[str] = []
    mismatched: list[str] = []

    for tok in raw_tokens:
        # Ignore bare years like 2025/2026 or trivial single-digit enumerations when no decimals
        vals = _parse_number_token(tok)
        if not vals:
            continue
        if any(v in (2024.0, 2025.0, 2026.0) for v in vals):
            continue

        checked.append(tok)
        matched = False
        for v in vals:
            for gt in gt_numbers:
                # Allow +/- tolerance (0.15) or 0.5% relative rounding tolerance for large amounts
                rel_tol = max(tolerance, abs(gt) * 0.005)
                if abs(v - gt) <= rel_tol or abs(abs(v) - abs(gt)) <= rel_tol:
                    matched = True
                    break
            if matched:
                break

        if not matched:
            mismatched.append(tok)

    passed = len(mismatched) == 0
    return {
        "passed": passed,
        "checked_numbers": checked,
        "mismatched_numbers": mismatched,
        "ground_truth_count": len(gt_numbers),
        "reason": "All numbers verified against ground truth."
        if passed
        else f"Found ungrounded numbers not in DataPart/Fact JSON: {mismatched}",
    }


def format_deterministic_fallback(rows: list[dict[str, Any]], service_id: str) -> str:
    """Safe zero-hallucination fallback summary rendered purely from DB rows."""
    if not rows:
        return (
            f"Hệ thống đã truy vấn dữ liệu dịch vụ `{service_id}` nhưng không tìm thấy bản ghi "
            "nào thỏa mãn điều kiện lọc."
        )
    lines = [
        f"Kết quả truy vấn thực tế từ dữ liệu dịch vụ `{service_id}` ({len(rows)} dòng — chế độ tổng hợp chuẩn xác 100% từ DB):"
    ]
    for idx, row in enumerate(rows[:10], start=1):
        kv = ", ".join(f"{k}: {v}" for k, v in row.items())
        lines.append(f"{idx}. {kv}")
    if len(rows) > 10:
        lines.append(f"... (hiển thị 10/{len(rows)} dòng đầu tiên).")
    return "\n".join(lines)
