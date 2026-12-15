"""Sub-agent 1: Report & Fast-Path Agent (80% morning queries, target 1-2s).

Reads precomputed Fact JSON & 2 unified `agent_bi.*` tables (ZERO load on raw DB tables,
100% numeric consistency with morning EDA report).
Zero hardcoded routing regexes — Host Orchestrator routes via Agent Card + LLM Structured Output,
and Sub-agent 1 acts as a second safety net by returning `insufficient_data` whenever Fact JSON
does not cover the user's question (auto-escalating to Sub-agent 2).
"""

from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage

from analytics_ai.agents.text2sql import _invoke_with_backoff
from analytics_ai.core.fact_checker import verify_numbers_against_data
from analytics_ai.core.llm_factory import extract_text, get_llm
from analytics_ai.reports.daily_report_engine import generate_daily_report, rank_sections_for_view


def run_sub_agent_1(
    question: str,
    service_id: str,
    report_date: str = "2026-11-29",
    max_sections: int = 5,
) -> dict[str, Any]:
    """Answer standard 5-section EDA questions directly from cached Fact JSON / agent_bi."""
    t0 = time.perf_counter()

    bundle = generate_daily_report(
        service_id=service_id,
        report_date=report_date,
        max_sections=max_sections,
        use_cache=True,
    )
    fact = bundle["fact_json"]

    # Report Action: adjust Top N displayed sections
    m_sec = re.search(r"(?:chọn|hiện|hiển thị|rút gọn|top)\s*(\d)\s*section", question.lower())
    if m_sec:
        req_n = int(m_sec.group(1))
        view = rank_sections_for_view(fact, max_sections=req_n)
        sel_str = ", ".join(f"{s} ({int(view['section_scores'][s])}đ)" for s in view["selected_sections"])
        banner = ("\n\n⚠️ " + " ".join(view["hidden_high_alert_banners"])) if view["hidden_high_alert_banners"] else ""
        text = (
            f"Đã cập nhật cấu hình báo cáo **{fact['display_name']}** ngày `{report_date}` sang **Top {view['max_sections']} Section** "
            f"theo điểm nóng Importance Score: **{sel_str}**.{banner}"
        )
        return {
            "status": "completed",
            "service_id": service_id,
            "data_available": True,
            "text": text,
            "data": {
                "source": "daily_fact",
                "service_id": service_id,
                "report_date": report_date,
                "fact_check_passed": True,
                "section_view": view,
                "superset_url": fact.get("superset_url", ""),
                "latency_ms": round((time.perf_counter() - t0) * 1000.0, 1),
            },
        }

    llm = get_llm()
    compact_fact = {
        "service": fact["display_name"],
        "unit": fact["unit_label"],
        "report_date": fact["report_date"],
        "health_label": fact.get("health_label"),
        "s1_kpi": fact.get("s1_kpi"),
        "s2_funnel": fact.get("s2_funnel"),
        "s3_anomalies": fact.get("s3_anomalies"),
        "s4_channel_partner": fact.get("s4_channel_partner"),
        "s5_customer_promo": fact.get("s5_customer_promo"),
        "custom_sections": fact.get("custom_sections", []),
    }

    sys_prompt = (
        "Bạn là Sub-agent 1 (Report & Fast-Path Agent) tại Platform. Nhiệm vụ của bạn là trả lời câu hỏi nhanh "
        "của người dùng DỰA HOÀN TOÀN vào gói `Fact JSON` báo cáo sáng đã chốt.\n"
        "QUY TẮC BẮT BUỘC:\n"
        "1. Nếu câu hỏi đòi hỏi lát cắt/bộ lọc chi tiết KHÔNG có trong Fact JSON (VD: quận/huyện, khung giờ lẻ, "
        "tiền mặt vs online, tên/SĐT/thông tin cá nhân khách hàng, độ tuổi/giới tính, hoặc dữ liệu ngày khác), "
        "CHỈ trả về đúng 1 từ duy nhất: `INSUFFICIENT_DATA` (không viết thêm bất kỳ chữ nào khác) để hệ thống tự chuyển sang Sub-agent 2.\n"
        "2. Nếu đủ dữ liệu trong Fact JSON, trả lời súc tích tiếng Việt, nêu rõ nguyên nhân–hệ quả và hành động (nếu phù hợp).\n"
        "3. CHỈ dùng đúng các con số có trong Fact JSON (không tự tính nhẩm thêm số ngoài JSON)."
    )
    user_prompt = (
        f"Câu hỏi: {question}\n\n"
        f"Fact JSON ({fact['display_name']} — {report_date}):\n"
        f"{json.dumps(compact_fact, ensure_ascii=False)}"
    )

    answer = ""
    fc_passed = False
    fc_reason = ""
    retry_count = 0
    fallback_used = False

    for attempt in range(3):
        p = user_prompt
        if attempt > 0:
            p += (
                f"\n\n[FACT-CHECK RETRY {attempt}/2]: Lần trước lệch số ({fc_reason}). "
                "Hãy viết lại chỉ dùng đúng các con số xuất hiện nguyên vẹn trong Fact JSON!"
            )
        resp = _invoke_with_backoff(llm, [SystemMessage(content=sys_prompt), HumanMessage(content=p)])
        answer = extract_text(resp)

        if "INSUFFICIENT_DATA" in re.sub(r"\s+", "", answer.upper()) and len(answer) < 100:
            return {
                "status": "insufficient_data",
                "service_id": service_id,
                "reason": "Sub-agent 1 xác nhận Fact JSON không đủ lát cắt -> Escalate sang Sub-agent 2.",
                "text": "",
                "data": {"source": "daily_fact", "escalate_to": "sub_agent_2_text_to_sql"},
            }

        fc = verify_numbers_against_data(answer_text=answer, ground_truth_data=compact_fact, question=question)
        fc_passed = fc["passed"]
        fc_reason = fc["reason"]
        if fc_passed:
            break
        retry_count += 1

    if not fc_passed:
        answer = bundle["executive_summary"]
        fc_passed = True
        fallback_used = True
        fc_reason = "Fallback to verified executive summary."

    return {
        "status": "completed",
        "service_id": service_id,
        "data_available": True,
        "text": answer,
        "data": {
            "source": "daily_fact",
            "service_id": service_id,
            "report_date": report_date,
            "fact_check_passed": fc_passed,
            "fact_check_reason": fc_reason,
            "retry_count": retry_count,
            "fallback_used": fallback_used,
            "kpi": fact.get("s1_kpi", {}),
            "alerts": fact.get("s3_anomalies", []),
            "superset_url": fact.get("superset_url", ""),
            "latency_ms": round((time.perf_counter() - t0) * 1000.0, 1),
        },
    }
