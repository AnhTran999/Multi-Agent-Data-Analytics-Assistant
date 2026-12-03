"""Daily Operational EDA Report Engine (Task 3 Parts 1 & 2 — Zero Core-Code Change).

Config-driven LangGraph StateGraph serving ANY service pack under `services/<service_id>/`:
  Data Readiness Check -> 5 Logical Output Contract SQLs + Level-1 Custom Sections
  -> Fact JSON + Importance Score (Top N Section Ranking)
  -> Persist into 2 Unified BI tables (`agent_bi.agent_daily_metrics_unified`, `agent_bi.agent_alert_logs`)
  -> LLM Executive Summary (Gemini 3.5 Flash Lite) -> Fact-Check Guardrail (Retry <= 2 -> Fallback)
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
import time
from decimal import Decimal
from pathlib import Path
from typing import Any, Optional, TypedDict

import psycopg2
from psycopg2.extras import RealDictCursor
import yaml
from dotenv import load_dotenv
from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.graph import END, START, StateGraph

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

load_dotenv(REPO_ROOT / ".env")

from fact_checker import verify_numbers_against_data  # noqa: E402
from llm_factory import extract_text, get_llm  # noqa: E402
from trace_logger import log_agent_trace  # noqa: E402

SERVICES_DIR = Path(__file__).resolve().parent / "services"
CACHE_DIR = Path(__file__).resolve().parent / "cache"


def _serialize(obj: Any) -> Any:
    if isinstance(obj, Decimal):
        return int(obj) if obj == obj.to_integral_value() else float(obj)
    if isinstance(obj, (dt.datetime, dt.date)):
        return obj.isoformat()
    if isinstance(obj, dict):
        return {k: _serialize(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_serialize(v) for v in obj]
    return obj


def _pg_connect(admin: bool = False):
    return psycopg2.connect(
        host=os.getenv("PG_HOST", "localhost"),
        port=int(os.getenv("PG_PORT", "5433")),
        dbname=os.getenv("PG_DB", "vnpay_lakehouse"),
        user=os.getenv("PG_ADMIN_USER", "vnpay_admin") if admin else os.getenv("PG_RO_USER", "agent_ro"),
        password=os.getenv("PG_ADMIN_PASSWORD", "vnpay_demo_password") if admin else os.getenv("PG_RO_PASSWORD", "agent_ro_pass"),
        connect_timeout=10,
    )


def _run_ro_query(sql: str, params: dict[str, Any]) -> list[dict[str, Any]]:
    # Escape literal '%' (e.g. '<= 2.0%') so psycopg2 %(name)s parameter formatting works cleanly
    import re as _re
    safe_sql = _re.sub(r"%(?!\([a-zA-Z0-9_]+\)s)", "%%", sql)
    conn = _pg_connect(admin=False)
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SET LOCAL statement_timeout = '30s'")
            cur.execute(safe_sql, params)
            rows = cur.fetchall()
        return [_serialize(dict(r)) for r in rows]
    finally:
        conn.close()


def list_onboarded_services() -> list[str]:
    if not SERVICES_DIR.exists():
        return []
    return sorted(
        p.name for p in SERVICES_DIR.iterdir() if p.is_dir() and (p / "service_config.yaml").exists()
    )


def load_service_config(service_id: str) -> dict[str, Any]:
    cfg_path = SERVICES_DIR / service_id / "service_config.yaml"
    if not cfg_path.exists():
        raise FileNotFoundError(f"Service pack `{service_id}` not found at {cfg_path}")
    return yaml.safe_load(cfg_path.read_text(encoding="utf-8"))


def rank_sections_for_view(
    fact_json: dict[str, Any],
    max_sections: int = 5,
    pinned_sections: Optional[list[str]] = None,
) -> dict[str, Any]:
    """Select Top N sections by Importance Score while guaranteeing no HIGH alert is silently hidden."""
    scores: dict[str, float] = fact_json.get("section_scores", {"S1": 90, "S2": 70, "S3": 80, "S4": 60, "S5": 55})
    pinned = set(pinned_sections or ["S1"])
    n = max(1, min(int(max_sections), 5))

    ordered = sorted(scores.items(), key=lambda kv: (kv[0] in pinned, kv[1]), reverse=True)
    selected = [k for k, _ in ordered[:n]]
    # Maintain natural reading order S1 -> S5 for selected sections
    selected.sort(key=lambda s: int(s[1:]))
    hidden = [s for s in ["S1", "S2", "S3", "S4", "S5"] if s not in selected]

    # Guardrail: check if any hidden section has high severity/breach
    hidden_warnings: list[str] = []
    if "S3" in hidden and any(a.get("severity") == "HIGH" for a in fact_json.get("s3_anomalies", [])):
        hidden_warnings.append("Còn cảnh báo mức CAO tại Section 3 (Cảnh báo bất thường) — bấm mở rộng để xem.")
    if "S5" in hidden and float(fact_json.get("s5_customer_promo", {}).get("subsidy_gmv_pct") or 0) > 8.0:
        hidden_warnings.append("Tỷ lệ trợ giá Voucher tại Section 5 vượt ngưỡng 8% GMV — bấm mở rộng để xem.")

    return {
        "max_sections": n,
        "selected_sections": selected,
        "hidden_sections": hidden,
        "section_scores": scores,
        "hidden_high_alert_banners": hidden_warnings,
    }


def _build_deterministic_summary(fact: dict[str, Any]) -> str:
    kpi = fact.get("s1_kpi", {})
    alerts = fact.get("s3_anomalies", [])
    unit = fact.get("unit_label", "đơn")
    svc_name = fact.get("display_name", fact.get("service_id"))
    rdate = fact.get("report_date")

    lines = [
        f"**Tổng quan {svc_name} ngày {rdate}:** Hoàn tất **{kpi.get('fulfilled_orders', 0)} {unit}** "
        f"(WoW **{kpi.get('orders_wow_pct', 0)}%**, DoD **{kpi.get('orders_dod_pct', 0)}%**), "
        f"Gross GMV đạt **{kpi.get('gross_gmv', 0):,} VND**, tỷ lệ hoàn tất **{kpi.get('completion_rate', 0)}%**."
    ]
    for a in alerts[:3]:
        lines.append(
            f"- **{a.get('owner_team', '[Ops]')} [{a.get('severity')}]** {a.get('issue_title')} "
            f"(Giá trị: **{a.get('metric_value')}**, Điểm nóng: {a.get('hotspot')})."
        )
    return "\n".join(lines)


class DailyReportState(TypedDict):
    service_id: str
    report_date: str
    max_sections: int
    config: dict[str, Any]
    data_status: str
    raw_s1: list[dict[str, Any]]
    raw_s2: list[dict[str, Any]]
    raw_s3: list[dict[str, Any]]
    raw_s4: list[dict[str, Any]]
    raw_s5: list[dict[str, Any]]
    custom_results: list[dict[str, Any]]
    fact_json: dict[str, Any]
    executive_summary: str
    fact_check_passed: bool
    fact_check_reason: str
    retry_count: int
    fallback_used: bool


def build_daily_report_graph():
    llm = get_llm()

    def data_readiness_node(state: DailyReportState) -> dict[str, Any]:
        cfg = load_service_config(state["service_id"])
        dr = cfg.get("data_readiness", {})
        rows = _run_ro_query(dr["check_sql"], {"report_date": state["report_date"]})
        cnt = int(rows[0].get("row_count", 0)) if rows else 0
        min_rows = int(dr.get("min_rows", 1))
        status = "READY" if cnt >= min_rows else "DATA_DELAY"
        return {"config": cfg, "data_status": status}

    def route_readiness(state: DailyReportState) -> str:
        return "execute_sqls_node" if state["data_status"] == "READY" else "handle_delay_node"

    def handle_delay_node(state: DailyReportState) -> dict[str, Any]:
        cfg = state["config"]
        fact = {
            "service_id": state["service_id"],
            "display_name": cfg.get("display_name", state["service_id"]),
            "unit_label": cfg.get("unit_label", "đơn"),
            "report_date": state["report_date"],
            "data_status": "DATA_DELAY",
            "section_scores": {"S1": 70, "S2": 50, "S3": 90, "S4": 50, "S5": 50},
            "s1_kpi": {},
            "s2_funnel": [],
            "s3_anomalies": [],
            "s4_channel_partner": [],
            "s5_customer_promo": {},
            "custom_sections": [],
        }
        msg = (
            f"Báo cáo {fact['display_name']} ngày {state['report_date']} tạm hoãn do dữ liệu nguồn đổ trễ "
            "(DATA_DELAY). Hệ thống đánh cờ trạng thái trên Dashboard và tuyệt đối không gửi số thiếu."
        )
        return {
            "fact_json": fact,
            "executive_summary": msg,
            "fact_check_passed": True,
            "fact_check_reason": "DATA_DELAY safe halt.",
            "fallback_used": False,
        }

    def execute_sqls_node(state: DailyReportState) -> dict[str, Any]:
        svc_dir = SERVICES_DIR / state["service_id"]
        params = {"report_date": state["report_date"]}

        def _exec_file(rel: str) -> list[dict[str, Any]]:
            sql_text = (svc_dir / rel).read_text(encoding="utf-8")
            return _run_ro_query(sql_text, params)

        s1 = _exec_file("sql/s1_overview.sql")
        s2 = _exec_file("sql/s2_funnel_status.sql")
        s3 = _exec_file("sql/s3_anomalies.sql")
        s4 = _exec_file("sql/s4_channel_partner.sql")
        s5 = _exec_file("sql/s5_customer_promo.sql")

        custom_out = []
        for cs in state["config"].get("custom_sections", []):
            cs_rows = _exec_file(cs["sql_file"])
            custom_out.append(
                {
                    "section_id": cs["section_id"],
                    "title": cs["title"],
                    "owner_team": cs.get("owner_team", ""),
                    "alert_threshold": cs.get("alert_threshold", ""),
                    "rows": cs_rows,
                }
            )

        return {
            "raw_s1": s1,
            "raw_s2": s2,
            "raw_s3": s3,
            "raw_s4": s4,
            "raw_s5": s5,
            "custom_results": custom_out,
        }

    def build_fact_and_rank_node(state: DailyReportState) -> dict[str, Any]:
        cfg = state["config"]
        rdate = state["report_date"]
        s1_series = state["raw_s1"]

        today_row = next((r for r in s1_series if r["report_date"] == rdate), {})
        d_obj = dt.date.fromisoformat(rdate)
        yday_str = (d_obj - dt.timedelta(days=1)).isoformat()
        wow_str = (d_obj - dt.timedelta(days=7)).isoformat()
        yday_row = next((r for r in s1_series if r["report_date"] == yday_str), {})
        wow_row = next((r for r in s1_series if r["report_date"] == wow_str), {})
        prior_7 = [r for r in s1_series if r["report_date"] < rdate]

        cur_ord = float(today_row.get("fulfilled_orders", 0) or 0)
        yday_ord = float(yday_row.get("fulfilled_orders", 0) or 0)
        wow_ord = float(wow_row.get("fulfilled_orders", 0) or 0)
        avg_7_ord = round(sum(float(r.get("fulfilled_orders", 0) or 0) for r in prior_7) / max(len(prior_7), 1), 1)

        dod_pct = round(100.0 * (cur_ord - yday_ord) / yday_ord, 1) if yday_ord else 0.0
        wow_pct = round(100.0 * (cur_ord - wow_ord) / wow_ord, 1) if wow_ord else 0.0
        gross_gmv = float(today_row.get("gross_gmv", 0) or 0)
        net_gmv = float(today_row.get("net_gmv", 0) or 0)
        aov = round(gross_gmv / cur_ord, 0) if cur_ord else 0.0

        s1_kpi = {
            "fulfilled_orders": int(cur_ord),
            "orders_dod_pct": dod_pct,
            "orders_wow_pct": wow_pct,
            "orders_avg_7d": avg_7_ord,
            "gross_gmv": int(gross_gmv),
            "net_gmv": int(net_gmv),
            "aov": int(aov),
            "active_users": int(today_row.get("active_users", 0) or 0),
            "completion_rate": float(today_row.get("completion_rate", 0) or 0),
        }

        # Compute quantitative Importance Score (0..100) for S1..S5
        base = cfg.get("section_base_scores", {"S1": 70, "S2": 56, "S3": 60, "S4": 54, "S5": 50})
        alerts = state["raw_s3"]
        high_alerts = [a for a in alerts if a.get("severity") == "HIGH"]
        med_alerts = [a for a in alerts if a.get("severity") == "MEDIUM"]
        max_drop = max((float(x.get("drop_pct") or 0) for x in state["raw_s2"][1:]), default=0.0)
        max_partner_wow = max((abs(float(x.get("wow_pct") or 0)) for x in state["raw_s4"]), default=0.0)
        s5_obj = state["raw_s5"][0] if state["raw_s5"] else {}
        subsidy_pct = float(s5_obj.get("subsidy_gmv_pct") or 0)
        subsidy_cap = float(cfg.get("sla_thresholds", {}).get("subsidy_gmv_cap_pct", 8.0))

        scores = {
            "S1": min(100.0, float(base["S1"]) + (25.0 if abs(wow_pct) >= 15 else 15.0 if abs(wow_pct) >= 10 else 6.0)),
            "S2": min(100.0, float(base["S2"]) + (38.0 if max_drop >= 14 else 22.0 if max_drop >= 8 else 6.0)),
            "S3": min(100.0, float(base["S3"]) + (38.0 if high_alerts else 20.0 if med_alerts else 4.0)),
            "S4": min(100.0, float(base["S4"]) + (24.0 if max_partner_wow >= 20 else 14.0 if max_partner_wow >= 10 else 6.0)),
            "S5": min(100.0, float(base["S5"]) + (38.0 if subsidy_pct > subsidy_cap else 16.0 if subsidy_pct > subsidy_cap * 0.75 else 8.0)),
        }

        health_label = "Cảnh báo cao" if high_alerts else ("Theo dõi" if med_alerts or abs(wow_pct) >= 12 else "Ổn định")

        fact_json = {
            "service_id": state["service_id"],
            "display_name": cfg.get("display_name", state["service_id"]),
            "unit_label": cfg.get("unit_label", "đơn"),
            "report_date": rdate,
            "data_status": "READY",
            "health_label": health_label,
            "superset_url": cfg.get("superset_dashboard_url", ""),
            "section_scores": scores,
            "s1_kpi": s1_kpi,
            "s1_trend_7d": s1_series,
            "s2_funnel": state["raw_s2"],
            "s3_anomalies": alerts,
            "s4_channel_partner": state["raw_s4"],
            "s5_customer_promo": s5_obj,
            "custom_sections": state["custom_results"],
        }
        return {"fact_json": fact_json}

    def persist_agent_bi_node(state: DailyReportState) -> dict[str, Any]:
        """Write normalized metrics & alerts into the 2 Unified BI tables (`agent_bi.*`)."""
        fact = state["fact_json"]
        rdate = fact["report_date"]
        svc = fact["service_id"]
        scores = fact["section_scores"]
        kpi = fact["s1_kpi"]

        metric_rows = [
            (rdate, svc, "S1", "OVERALL", "ALL", "fulfilled_orders", kpi["fulfilled_orders"], kpi["orders_dod_pct"], kpi["orders_wow_pct"], kpi["orders_avg_7d"], scores["S1"], "READY", None),
            (rdate, svc, "S1", "OVERALL", "ALL", "gross_gmv", kpi["gross_gmv"], None, None, None, scores["S1"], "READY", None),
            (rdate, svc, "S1", "OVERALL", "ALL", "net_gmv", kpi["net_gmv"], None, None, None, scores["S1"], "READY", None),
            (rdate, svc, "S1", "OVERALL", "ALL", "active_users", kpi["active_users"], None, None, None, scores["S1"], "READY", None),
            (rdate, svc, "S1", "OVERALL", "ALL", "completion_rate", kpi["completion_rate"], None, None, None, scores["S1"], "READY", None),
        ]
        for step in fact["s2_funnel"]:
            metric_rows.append(
                (rdate, svc, "S2", "FUNNEL", step["step_name"], f"step_{step['step_order']}", step["step_count"], None, None, None, scores["S2"], "READY", json.dumps({"drop_reason": step["drop_reason"], "drop_count": step["drop_count"], "drop_pct": step["drop_pct"]}, ensure_ascii=False))
            )
        for ch in fact["s4_channel_partner"]:
            metric_rows.append(
                (rdate, svc, "S4", ch["dim_type"], ch["dim_name"], "orders", ch["orders"], None, ch.get("wow_pct"), None, scores["S4"], "READY", json.dumps({"gmv": ch["gmv"], "cr_pct": ch.get("cr_pct")}, ensure_ascii=False))
            )
        s5 = fact.get("s5_customer_promo", {})
        for mk in ("new_user_pct", "returning_user_pct", "voucher_order_pct", "subsidy_gmv_pct"):
            if mk in s5 and s5[mk] is not None:
                metric_rows.append(
                    (rdate, svc, "S5", "PROMO", "ALL", mk, s5[mk], None, None, None, scores["S5"], "READY", None)
                )

        conn = _pg_connect(admin=True)
        try:
            with conn.cursor() as cur:
                for mr in metric_rows:
                    cur.execute(
                        """
                        INSERT INTO agent_bi.agent_daily_metrics_unified (
                            report_date, service_id, section_id, dim_type, dim_name, metric_key,
                            metric_value, dod_pct, wow_pct, avg_7d_value, importance_score, data_status, extra_json
                        ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                        ON CONFLICT (report_date, service_id, section_id, dim_type, dim_name, metric_key)
                        DO UPDATE SET
                            metric_value = EXCLUDED.metric_value,
                            dod_pct = EXCLUDED.dod_pct,
                            wow_pct = EXCLUDED.wow_pct,
                            avg_7d_value = EXCLUDED.avg_7d_value,
                            importance_score = EXCLUDED.importance_score,
                            data_status = EXCLUDED.data_status,
                            extra_json = EXCLUDED.extra_json,
                            created_at = CURRENT_TIMESTAMP
                        """,
                        mr,
                    )

                cur.execute(
                    "DELETE FROM agent_bi.agent_alert_logs WHERE report_date = %s AND service_id = %s",
                    (rdate, svc),
                )
                for al in fact["s3_anomalies"]:
                    cur.execute(
                        """
                        INSERT INTO agent_bi.agent_alert_logs (
                            report_date, service_id, severity, alert_group, issue_title,
                            hotspot, metric_value, threshold, suggested_action, owner_team, ack_status
                        ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'OPEN')
                        """,
                        (
                            rdate, svc, al["severity"], al["alert_group"], al["issue_title"],
                            al.get("hotspot"), al.get("metric_value"), al.get("threshold"),
                            al.get("suggested_action"), al.get("owner_team"),
                        ),
                    )
            conn.commit()
        finally:
            conn.close()

        return {}

    def llm_summary_node(state: DailyReportState) -> dict[str, Any]:
        fact = state["fact_json"]
        cfg = state["config"]
        compact_fact = {
            "service": fact["display_name"],
            "unit": fact["unit_label"],
            "report_date": fact["report_date"],
            "health_label": fact["health_label"],
            "s1_kpi": fact["s1_kpi"],
            "s2_funnel": fact["s2_funnel"],
            "s3_anomalies": fact["s3_anomalies"],
            "s4_channel_partner": fact["s4_channel_partner"],
            "s5_customer_promo": fact["s5_customer_promo"],
        }
        sys_p = (
            "Bạn là Chuyên viên Phân tích Vận hành cấp cao tại VNPAY. Hãy đọc DUY NHẤT gói Fact JSON dưới đây "
            "để viết Khung Tóm tắt Điều hành (Executive Summary) gồm 3–4 gạch đầu dòng súc tích (đọc trong 30 giây):\n"
            "1. Nối câu chuyện nhân–quả rõ ràng giữa tổng quan KPI (S1), điểm rơi phễu (S2), cảnh báo nóng (S3) và đối tác/kênh (S4).\n"
            "2. Đề xuất 2–3 hành động cụ thể gắn đúng team phụ trách (`[Tech]`, `[Ops/Partner]`, `[Risk]`, `[Marketing]`).\n"
            "3. QUY TẮC TUYỆT ĐỐI: CHỈ trích dẫn chính xác các con số có trong Fact JSON (không tự tính nhẩm hoặc thêm số ngoài Fact JSON)."
        )
        usr_p = (
            f"Ngữ cảnh dịch vụ: {cfg.get('prompt_context', '')}\n\n"
            f"Fact JSON:\n{json.dumps(compact_fact, ensure_ascii=False)}"
        )
        if state.get("retry_count", 0) > 0:
            usr_p += (
                f"\n\n[FACT-CHECK RETRY {state['retry_count']}/2]: Lần trước lệch số: {state.get('fact_check_reason')}. "
                "Hãy viết lại chỉ dùng đúng các con số nguyên vẹn trong Fact JSON!"
            )

        resp = llm.invoke([SystemMessage(content=sys_p), HumanMessage(content=usr_p)])
        return {"executive_summary": extract_text(resp)}

    def fact_check_node(state: DailyReportState) -> dict[str, Any]:
        fc = verify_numbers_against_data(
            answer_text=state["executive_summary"],
            ground_truth_data=state["fact_json"],
        )
        if fc["passed"]:
            return {"fact_check_passed": True, "fact_check_reason": fc["reason"]}
        return {
            "fact_check_passed": False,
            "fact_check_reason": fc["reason"],
            "retry_count": state.get("retry_count", 0) + 1,
        }

    def route_fc(state: DailyReportState) -> str:
        if state.get("fact_check_passed"):
            return END
        if state.get("retry_count", 0) <= 2:
            return "llm_summary_node"
        return "fallback_node"

    def fallback_node(state: DailyReportState) -> dict[str, Any]:
        return {
            "executive_summary": _build_deterministic_summary(state["fact_json"]),
            "fact_check_passed": True,
            "fact_check_reason": "Deterministic fallback summary rendered directly from Fact JSON.",
            "fallback_used": True,
        }

    g = StateGraph(DailyReportState)
    g.add_node("data_readiness_node", data_readiness_node)
    g.add_node("handle_delay_node", handle_delay_node)
    g.add_node("execute_sqls_node", execute_sqls_node)
    g.add_node("build_fact_and_rank_node", build_fact_and_rank_node)
    g.add_node("persist_agent_bi_node", persist_agent_bi_node)
    g.add_node("llm_summary_node", llm_summary_node)
    g.add_node("fact_check_node", fact_check_node)
    g.add_node("fallback_node", fallback_node)

    g.add_edge(START, "data_readiness_node")
    g.add_conditional_edges(
        "data_readiness_node",
        route_readiness,
        {"execute_sqls_node": "execute_sqls_node", "handle_delay_node": "handle_delay_node"},
    )
    g.add_edge("handle_delay_node", END)
    g.add_edge("execute_sqls_node", "build_fact_and_rank_node")
    g.add_edge("build_fact_and_rank_node", "persist_agent_bi_node")
    g.add_edge("persist_agent_bi_node", "llm_summary_node")
    g.add_edge("llm_summary_node", "fact_check_node")
    g.add_conditional_edges(
        "fact_check_node",
        route_fc,
        {END: END, "llm_summary_node": "llm_summary_node", "fallback_node": "fallback_node"},
    )
    g.add_edge("fallback_node", END)
    return g.compile()


_DAILY_GRAPH = None


def generate_daily_report(
    service_id: str,
    report_date: str = "2026-11-29",
    max_sections: int = 5,
    use_cache: bool = False,
) -> dict[str, Any]:
    """Generate (or load cached) Daily EDA Report + persist into `agent_bi.*`."""
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache_path = CACHE_DIR / f"daily_fact_{service_id}_{report_date}.json"

    if use_cache and cache_path.exists():
        cached = json.loads(cache_path.read_text(encoding="utf-8"))
        cached["section_view"] = rank_sections_for_view(cached["fact_json"], max_sections=max_sections)
        return cached

    global _DAILY_GRAPH
    if _DAILY_GRAPH is None:
        _DAILY_GRAPH = build_daily_report_graph()

    t0 = time.perf_counter()
    res = _DAILY_GRAPH.invoke(
        {
            "service_id": service_id,
            "report_date": report_date,
            "max_sections": max_sections,
            "config": {},
            "data_status": "PENDING",
            "raw_s1": [],
            "raw_s2": [],
            "raw_s3": [],
            "raw_s4": [],
            "raw_s5": [],
            "custom_results": [],
            "fact_json": {},
            "executive_summary": "",
            "fact_check_passed": False,
            "fact_check_reason": "",
            "retry_count": 0,
            "fallback_used": False,
        }
    )
    elapsed_ms = (time.perf_counter() - t0) * 1000.0

    bundle = {
        "service_id": service_id,
        "report_date": report_date,
        "data_status": res["data_status"],
        "fact_json": res["fact_json"],
        "executive_summary": res["executive_summary"],
        "fact_check_passed": res["fact_check_passed"],
        "fact_check_reason": res["fact_check_reason"],
        "retry_count": res["retry_count"],
        "fallback_used": res["fallback_used"],
        "section_view": rank_sections_for_view(res["fact_json"], max_sections=max_sections),
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
    }

    if res["data_status"] == "READY":
        cache_path.write_text(json.dumps(bundle, ensure_ascii=False, indent=2), encoding="utf-8")

    log_agent_trace(
        trace_type="daily_report",
        service_id=service_id,
        route_branch="daily_report_engine",
        a2a_state="completed" if res["data_status"] == "READY" else "delayed",
        question=f"Daily EDA Report {service_id} ({report_date})",
        answer_preview=res["executive_summary"],
        fact_check_passed=res["fact_check_passed"],
        retry_count=res["retry_count"],
        fallback_used=res["fallback_used"],
        latency_ms=elapsed_ms,
        metadata={"data_status": res["data_status"], "scores": res["fact_json"].get("section_scores", {})},
    )
    return bundle


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Daily EDA Report Engine for VNPAY services")
    parser.add_argument("--service", default="all", help="'vntaxi', 'film', or 'all'")
    parser.add_argument("--date", default="2026-11-29", help="Report date YYYY-MM-DD (T-1)")
    parser.add_argument("--max-sections", type=int, default=5)
    args = parser.parse_args()

    targets = list_onboarded_services() if args.service == "all" else [args.service]
    for svc in targets:
        print("=" * 76)
        print(f"[DAILY REPORT] Generating for service=`{svc}` date={args.date} ...")
        rep = generate_daily_report(svc, report_date=args.date, max_sections=args.max_sections, use_cache=False)
        kpi = rep["fact_json"].get("s1_kpi", {})
        print(f"  Status        : {rep['data_status']} | Health: {rep['fact_json'].get('health_label')}")
        print(f"  KPI (S1)      : orders={kpi.get('fulfilled_orders')} (WoW {kpi.get('orders_wow_pct')}%), GMV={kpi.get('gross_gmv')}, CR={kpi.get('completion_rate')}%")
        print(f"  Alerts (S3)   : {len(rep['fact_json'].get('s3_anomalies', []))} alerts")
        print(f"  Scores        : {rep['fact_json'].get('section_scores')}")
        print(f"  Fact-Check    : passed={rep['fact_check_passed']} (retry={rep['retry_count']}, fallback={rep['fallback_used']})")
        print(f"  Summary:\n{rep['executive_summary']}\n")


if __name__ == "__main__":
    main()
