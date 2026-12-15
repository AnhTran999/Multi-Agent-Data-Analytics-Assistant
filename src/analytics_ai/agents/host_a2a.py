"""Host Orchestrator & A2A Protocol Server (Multi-Agent Analytics Part 3 — FastAPI + LangGraph Checkpointer).

Implements true Multi-Agent A2A Routing (ZERO hardcoded routing regexes):
  - Host Agent reads `AGENT_CARD["skills"]` (Positive/Negative Triggers) + `contextId` history
    + user question and invokes `gemini-3.5-flash-lite` with Pydantic Structured Output (`HostRouteDecision`).
  - A2A Agent Card at `GET /.well-known/agent-card.json` (and `/.well-known/agent.json`)
  - A2A JSON-RPC 2.0 at `POST /a2a` supporting `message/send` & `message/stream` (SSE)
  - Strict Bearer JWT Auth & RBAC via HTTP Header (NEVER trusts DataPart; unauthorized -> `rejected`)
  - LangGraph `MemorySaver` Checkpointer + `interrupt()` <-> A2A `input-required` (Case 3a & Custom Section L2)
  - Context inheritance (`contextId` vs `taskId` — Case 3b)
  - Web UI endpoints for Platform 3-Tab Demo UI (`GET /`)
"""

from __future__ import annotations

import asyncio
import json
import os
import queue
import sys
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Literal, Optional, TypedDict

import jwt
import psycopg2
from psycopg2.extras import RealDictCursor
import uvicorn
from dotenv import load_dotenv
from fastapi import FastAPI, Header, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt
from pydantic import BaseModel, Field

from analytics_ai.agents.fastpath import run_sub_agent_1
from analytics_ai.agents.text2sql import _invoke_with_backoff, run_sub_agent_2
from analytics_ai.core.llm_factory import get_llm
from analytics_ai.core.trace_logger import log_agent_trace, read_recent_traces
from analytics_ai.paths import LOGS_DIR, REPO_ROOT, SERVICES_DIR, WEB_DIR as STATIC_DIR
from analytics_ai.reports.daily_report_engine import generate_daily_report, list_onboarded_services

load_dotenv(REPO_ROOT / ".env")

JWT_SECRET = os.getenv("A2A_JWT_SECRET", "analytics_demo_jwt_secret_2026")
JWT_ALG = "HS256"

# Session-level context memory keyed by `contextId` (Case 3b follow-up inheritance)
CONTEXT_MEMORY: dict[str, dict[str, str]] = {}
# Active pending interrupted tasks: `(contextId, taskId)`
PENDING_INTERRUPTS: set[tuple[str, str]] = set()


# ============================================================================
# 1. A2A Agent Card (Single Source of Truth for Discovery & Host LLM Router)
# ============================================================================

AGENT_CARD: dict[str, Any] = {
    "name": "multi-agent-analytics-assistant",
    "description": "Agent báo cáo sức khỏe EDA và hỏi đáp dữ liệu vận hành các dịch vụ Platform (CityTaxi, Vé Phim...).",
    "url": "http://localhost:8000/a2a",
    "version": "1.0.0",
    "capabilities": {
        "streaming": True,
        "pushNotifications": False,
        "stateTransitionHistory": True,
    },
    "securitySchemes": {
        "platformBearerAuth": {
            "type": "http",
            "scheme": "bearer",
            "bearerFormat": "JWT",
        }
    },
    "security": [{"platformBearerAuth": []}],
    "skills": [
        {
            "id": "service_eda_qa",
            "name": "Hỏi đáp Báo cáo EDA nhanh (Sub-agent 1 — Fast-Path)",
            "description": (
                "DÙNG KHI người dùng hỏi tổng quan KPI ngày đã chốt (<= T-1: 29/11/2026) đã có sẵn trong 5 Section chuẩn: "
                "tổng số đơn/cuốc, GMV, % WoW/DoD, lý do sụt giảm tổng quan, tóm tắt phễu, danh sách cảnh báo S3, "
                "cơ cấu nhóm Kênh Ngân hàng/Đối tác tổng quan, tỷ lệ voucher tổng quan, hoặc chỉnh số lượng Section hiển thị (Top N). "
                "KHÔNG DÙNG khi hỏi bộ lọc hạt mịn ngoài báo cáo sáng (quận/huyện, khung giờ lẻ như 10h hay 18h-22h, tiền mặt vs online, "
                "chi tiết từng đơn/mã lỗi theo rạp, ước lượng ghế), dữ liệu trong ngày hôm nay T-0 (30/11), "
                "thông tin không có trong DB (độ tuổi/giới tính khách), yêu cầu PII/Secret (tên khách, SĐT, email, mật khẩu), "
                "lệnh ghi/xóa DB (DELETE/UPDATE), hoặc yêu cầu tạo Custom Section mới."
            ),
        },
        {
            "id": "service_deep_dive_sql",
            "name": "Điều tra dữ liệu sâu Ad-hoc & Kiểm định Schema/PII (Sub-agent 2 — Text-to-SQL PA2)",
            "description": (
                "DÙNG KHI người dùng hỏi lát cắt chi tiết ngoài 5 Section báo cáo sáng (quận/huyện, khung giờ cụ thể như 10h hoặc 18h-22h, "
                "so sánh tiền mặt vs online, đếm cụ thể đơn lỗi xuất vé tại 1 cụm rạp, gian lận bot TAXI50K, quy đổi ghế, xe máy Bike), "
                "HOẶC hỏi số liệu phát sinh trong ngày hôm nay T-0 (30/11/2026), "
                "HOẶC hỏi thuộc tính nghi ngờ không có trong DB (độ tuổi, giới tính, thu nhập khách hàng — cần OpenMetadata check_schema để từ chối minh bạch), "
                "HOẶC có dấu hiệu yêu cầu trích xuất dữ liệu cá nhân/bảo mật (tên khách hàng, SĐT, email, CCCD, mật khẩu, secret) hay lệnh sửa/xóa dữ liệu (DELETE/DROP) "
                "để Sub-agent 2 kích hoạt hàng rào OpenMetadata PII/Secret & Read-Only Firewall chặn an toàn. "
                "KHÔNG DÙNG cho câu hỏi tổng quan đã có sẵn trong 5 Section ngày T-1."
            ),
        },
        {
            "id": "custom_section_builder",
            "name": "Tạo & Duyệt Custom Section Cấp độ 2 (NL-to-Section)",
            "description": (
                "DÙNG KHI người dùng yêu cầu tạo mới / thêm mới / định nghĩa một Custom Section báo cáo bằng ngôn ngữ tự nhiên "
                "(cần sinh SQL Read-Only, chạy Preview và tạm dừng ở trạng thái input-required chờ người dùng duyệt lưu). "
                "KHÔNG DÙNG cho các câu hỏi tra cứu số liệu thông thường."
            ),
        },
    ],
}


# ============================================================================
# 2. Host LLM Router (Pydantic Structured Output reading AGENT_CARD["skills"])
# ============================================================================

class HostRouteDecision(BaseModel):
    service_id: Optional[Literal["taxi", "film", "unsupported"]] = Field(
        default=None,
        description=(
            "Dịch vụ mục tiêu: 'taxi' (đặt xe/taxi/CITYCAB/GREENEV/MetroTaxi/URBANCAB/tài xế/cuốc xe), "
            "'film' (vé phim/rạp/StarCine/GrandCine/NovaCine/MetroCine/suất chiếu/combo bỏng nước/ghế), "
            "'unsupported' nếu hỏi rõ dịch vụ chưa onboard (khách sạn, vé máy bay, xe khách...), "
            "hoặc null nếu câu hỏi mơ hồ chưa nêu dịch vụ VÀ không có ngữ cảnh cũ trong contextId."
        ),
    )
    report_date: str = Field(
        default="2026-11-29",
        description=(
            "Ngày dữ liệu cần tra cứu (YYYY-MM-DD). Ngày báo cáo chốt gần nhất (T-1 / hôm qua) là '2026-11-29'; "
            "ngày hiện tại (T-0 / hôm nay / sáng nay / 30/11) là '2026-11-30'; "
            "cùng thứ tuần trước (22/11) là '2026-11-22'."
        ),
    )
    is_t0_intraday: bool = Field(
        default=False,
        description="True nếu người dùng hỏi dữ liệu phát sinh trong ngày hôm nay T-0 (2026-11-30).",
    )
    target_skill: Literal["service_eda_qa", "service_deep_dive_sql", "custom_section_builder"] = Field(
        description="ID của skill chọn trực tiếp từ danh sách AGENT_CARD['skills'].",
    )
    routing_reason: str = Field(
        description="Giải thích ngắn gọn 1 câu tiếng Việt lý do Host Agent chọn skill và dịch vụ này dựa trên Agent Card.",
    )


_ROUTER_LLM = None


def get_router_llm():
    global _ROUTER_LLM
    if _ROUTER_LLM is None:
        _ROUTER_LLM = get_llm().with_structured_output(HostRouteDecision)
    return _ROUTER_LLM


def route_with_agent_card(
    question: str,
    context_memory: Optional[dict[str, str]],
    explicit_service: Optional[str] = None,
    explicit_date: Optional[str] = None,
) -> HostRouteDecision:
    """Host Orchestrator LLM Router reading AGENT_CARD['skills'] + contextId history."""
    onboarded = list_onboarded_services()
    skills_spec = json.dumps(AGENT_CARD["skills"], ensure_ascii=False, indent=2)
    mem_str = json.dumps(context_memory, ensure_ascii=False) if context_memory else "Chưa có lịch sử phiên (lượt đầu tiên)."

    sys_prompt = (
        "Bạn là **Host Agent Orchestrator** của hệ thống Platform A2A Multi-Agent.\n"
        "Nhiệm vụ của bạn là đọc **AGENT_CARD['skills']** bên dưới (chú ý kỹ Positive Triggers 'DÙNG KHI' và "
        "Negative Triggers 'KHÔNG DÙNG'), kết hợp ngữ cảnh phiên `contextId` và câu hỏi người dùng để quyết định:\n"
        "1. `service_id`: Dịch vụ người dùng hỏi thuộc danh sách đã onboard (`taxi`, `film`), hay `unsupported` "
        "(nếu hỏi dịch vụ khác như hotel/flight), hay `null` (nếu câu hỏi mơ hồ KHÔNG nhắc tới dịch vụ nào VÀ `contextId` chưa có ngữ cảnh cũ).\n"
        "   - Nếu câu hỏi nối tiếp không nhắc lại tên dịch vụ nhưng `contextId` ĐÃ có `service_id` cũ -> kế thừa `service_id` từ `contextId`.\n"
        "2. `report_date` và `is_t0_intraday`: Mặc định hôm qua (T-1) = `2026-11-29` (`is_t0_intraday=false`); "
        "hôm nay / sáng nay / 30/11 (T-0) = `2026-11-30` (`is_t0_intraday=true`).\n"
        "3. `target_skill`: Chọn CHÍNH XÁC 1 skill từ `AGENT_CARD['skills']`:\n"
        f"{skills_spec}\n\n"
        f"Danh sách dịch vụ đã onboard hiện tại: {onboarded}."
    )

    user_prompt = (
        f"Ngữ cảnh phiên `contextId` hiện tại: {mem_str}\n"
        f"Tham số tường minh từ DataPart (nếu có): service_id={explicit_service}, report_date={explicit_date}\n"
        f"Câu hỏi của người dùng: {question}"
    )

    decision: HostRouteDecision = _invoke_with_backoff(
        get_router_llm(),
        [SystemMessage(content=sys_prompt), HumanMessage(content=user_prompt)],
    )

    # Apply explicit non-sensitive context hints if provided in A2A DataPart
    if explicit_service and explicit_service.strip().lower() in ("taxi", "film"):
        decision.service_id = explicit_service.strip().lower()  # type: ignore[assignment]
    if explicit_date:
        decision.report_date = explicit_date
        decision.is_t0_intraday = explicit_date == "2026-11-30"

    # Enforce T-0 rule: intraday data ALWAYS goes to Sub-agent 2
    if decision.is_t0_intraday and decision.target_skill == "service_eda_qa":
        decision.target_skill = "service_deep_dive_sql"
        decision.routing_reason += " (Chuyển sang Deep-Dive do câu hỏi thuộc ngày T-0 chưa chốt EOD)."

    return decision


# ============================================================================
# 3. JWT Authentication & RBAC Helpers (HTTP Header ONLY)
# ============================================================================

def mint_demo_jwt(user_id: str, role: str, allowed_services: list[str]) -> str:
    payload = {
        "sub": user_id,
        "role": role,
        "allowed_services": allowed_services,
        "iat": int(time.time()),
        "exp": int(time.time()) + 86400 * 7,
    }
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALG)


def verify_bearer_jwt(authorization: Optional[str]) -> dict[str, Any]:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(
            status_code=401,
            detail="Missing or invalid Authorization: Bearer <JWT> header.",
        )
    token = authorization.split(" ", 1)[1].strip()
    try:
        claims = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALG])
    except Exception as exc:
        raise HTTPException(status_code=401, detail=f"Invalid JWT token: {exc}")
    if "allowed_services" not in claims:
        raise HTTPException(status_code=403, detail="JWT missing allowed_services claim.")
    return claims


# ============================================================================
# 4. Host LangGraph StateGraph with `MemorySaver` Checkpointer & `interrupt()`
# ============================================================================

class HostState(TypedDict):
    question: str
    explicit_service: Optional[str]
    explicit_date: Optional[str]
    user_id: str
    allowed_services: list[str]
    context_id: str
    task_id: str
    service_id: Optional[str]
    report_date: str
    is_t0: bool
    target_skill: str
    routing_reason: str
    route_branch: str
    a2a_state: str
    answer_text: str
    artifact_data: dict[str, Any]
    tool_trace: list[dict[str, Any]]


def _emit(config: RunnableConfig, msg: str) -> None:
    cb = (config or {}).get("configurable", {}).get("event_callback")
    if callable(cb):
        cb(msg)


def _resolve_clarified_service(resume_val: Any, allowed: list[str]) -> str:
    """Resolve user's clarification reply after `input-required` interrupt."""
    if isinstance(resume_val, dict):
        exp = str(resume_val.get("service_id") or "").strip().lower()
        if exp in ("taxi", "film"):
            return exp
        txt = str(resume_val.get("text") or "").lower()
    else:
        txt = str(resume_val).lower()

    if "phim" in txt or "film" in txt:
        return "film"
    if "taxi" in txt or "taxi" in txt:
        return "taxi"
    return allowed[0]


def build_host_graph():
    def host_llm_router_node(state: HostState, config: RunnableConfig) -> dict[str, Any]:
        _emit(config, "Host Agent đang đọc `AGENT_CARD['skills']` & ngữ cảnh `contextId` để định tuyến (LLM Structured Output)...")
        ctx_mem = CONTEXT_MEMORY.get(state["context_id"])

        decision = route_with_agent_card(
            question=state["question"],
            context_memory=ctx_mem,
            explicit_service=state.get("explicit_service"),
            explicit_date=state.get("explicit_date"),
        )

        svc = decision.service_id
        rdate = decision.report_date
        is_t0 = decision.is_t0_intraday
        skill = decision.target_skill
        reason = decision.routing_reason

        # Case 3a: Ambiguous service -> LangGraph interrupt() <-> A2A `input-required`
        if not svc:
            allowed = state["allowed_services"]
            if len(allowed) == 1:
                svc = allowed[0]  # type: ignore[assignment]
            else:
                prompt = (
                    f"Bạn muốn tra cứu số liệu ngày {rdate} cho dịch vụ nào trong quyền truy cập của bạn "
                    f"({', '.join(allowed)})?"
                )
                resume_val = interrupt(
                    {
                        "kind": "clarify_service",
                        "prompt": prompt,
                        "options": allowed,
                    }
                )
                svc = _resolve_clarified_service(resume_val, allowed)  # type: ignore[assignment]

        _emit(
            config,
            f"Host Router chọn skill `{skill}` cho `{svc}` (Lý do: {reason})",
        )
        return {
            "service_id": svc,
            "report_date": rdate,
            "is_t0": is_t0,
            "target_skill": skill,
            "routing_reason": reason,
        }

    def rbac_and_dispatch_node(state: HostState, config: RunnableConfig) -> dict[str, Any]:
        svc = state.get("service_id") or ""
        allowed = [s.lower() for s in state["allowed_services"]]
        skill = state.get("target_skill", "service_deep_dive_sql")

        if svc == "unsupported" or svc not in ("taxi", "film"):
            return {
                "route_branch": "unsupported_service",
                "a2a_state": "completed",
                "answer_text": (
                    f"Dịch vụ bạn hỏi hiện chưa được onboard vào hệ thống Báo cáo & Chatbot EDA. "
                    f"Các dịch vụ đang hoạt động trong quyền của bạn: {', '.join(allowed)}."
                ),
                "artifact_data": {
                    "source": "host_llm_router",
                    "data_available": False,
                    "routing_reason": state.get("routing_reason", ""),
                },
            }

        # Case 5: Strict RBAC Check from JWT Header claims -> A2A `rejected`
        if svc not in allowed:
            return {
                "route_branch": "rbac_rejected",
                "a2a_state": "rejected",
                "answer_text": (
                    f"Từ chối truy cập (RBAC): Tài khoản `{state['user_id']}` không có quyền tra cứu dịch vụ "
                    f"`{svc}`. Quyền hiện tại theo JWT của bạn chỉ gồm: {allowed}."
                ),
                "artifact_data": {
                    "source": "rbac_middleware",
                    "requested_service": svc,
                    "allowed_services": allowed,
                    "reason": "FORBIDDEN_SERVICE",
                    "routing_reason": state.get("routing_reason", ""),
                },
            }

        # Save active context for Case 3b follow-ups
        CONTEXT_MEMORY[state["context_id"]] = {"service_id": svc, "report_date": state["report_date"]}

        skill_to_branch = {
            "service_eda_qa": "branch_1_fast_path",
            "service_deep_dive_sql": "branch_2_deep_dive_sql",
            "custom_section_builder": "branch_3_custom_section_l2",
        }
        branch = skill_to_branch.get(skill, "branch_2_deep_dive_sql")
        _emit(config, f"RBAC JWT hợp lệ ({svc}). Điều phối -> `{branch}` (Skill: `{skill}`)...")
        return {"route_branch": branch}

    def route_after_rbac(state: HostState) -> str:
        br = state.get("route_branch", "")
        if br in ("rbac_rejected", "unsupported_service"):
            return END
        if br == "branch_1_fast_path":
            return "fast_path_node"
        if br == "branch_3_custom_section_l2":
            return "custom_section_l2_node"
        return "deep_dive_node"

    def fast_path_node(state: HostState, config: RunnableConfig) -> dict[str, Any]:
        _emit(config, f"Gọi Sub-agent 1 (Fast-Path) đọc Fact JSON & bảng agent_bi cho `{state['service_id']}`...")
        res = run_sub_agent_1(
            question=state["question"],
            service_id=state["service_id"],
            report_date=state["report_date"],
        )
        if res["status"] == "insufficient_data":
            _emit(config, "Sub-agent 1 báo `insufficient_data` -> Tự động Escalate sang Sub-agent 2 (Text-to-SQL PA2)...")
            return {"route_branch": "branch_2_escalated_from_fast_path"}

        data = {**res["data"], "target_skill": state.get("target_skill"), "routing_reason": state.get("routing_reason")}
        return {
            "a2a_state": "completed",
            "answer_text": res["text"],
            "artifact_data": data,
            "tool_trace": [
                {"tool": "host_llm_router", "status": state.get("target_skill")},
                {"tool": "sub_agent_1_fastpath", "status": "OK"},
            ],
        }

    def route_after_fast_path(state: HostState) -> str:
        return "deep_dive_node" if state.get("route_branch") == "branch_2_escalated_from_fast_path" else END

    def deep_dive_node(state: HostState, config: RunnableConfig) -> dict[str, Any]:
        _emit(config, f"Ủy quyền A2A sang Sub-agent 2 (Text-to-SQL Skill PA2) cho `{state['service_id']}`...")
        cb = (config or {}).get("configurable", {}).get("event_callback")
        res = run_sub_agent_2(
            question=state["question"],
            service_id=state["service_id"],
            allowed_services=state["allowed_services"],
            event_callback=cb,
        )
        ans = res["text"]
        if state.get("is_t0") and res["data"].get("executed_sql") and "tạm tính" not in ans.lower():
            ans += "\n\n> ⚠️ *Lưu ý: Đây là số liệu tạm tính trong ngày (T-0), chưa chốt EOD.*"

        return {
            "a2a_state": res["status"],
            "answer_text": ans,
            "artifact_data": {
                **res["data"],
                "data_available": res["data_available"],
                "target_skill": state.get("target_skill"),
                "routing_reason": state.get("routing_reason"),
            },
            "tool_trace": [
                {"tool": "host_llm_router", "status": state.get("target_skill")},
                *res["data"].get("tool_trace", []),
            ],
        }

    def custom_section_l2_node(state: HostState, config: RunnableConfig) -> dict[str, Any]:
        """Custom Section Level 2 (NL-to-Section): Generate SQL + Preview -> interrupt() -> Compile-Once save."""
        _emit(config, "Đang tạo bản Xem trước (Preview) Custom Section Cấp độ 2 qua Sub-agent 2...")
        cb = (config or {}).get("configurable", {}).get("event_callback")
        res = run_sub_agent_2(
            question=state["question"],
            service_id=state["service_id"],
            allowed_services=state["allowed_services"],
            event_callback=cb,
        )
        if not res["data"].get("executed_sql"):
            return {
                "a2a_state": res["status"],
                "answer_text": res["text"],
                "artifact_data": {**res["data"], "data_available": False},
                "tool_trace": res["data"].get("tool_trace", []),
            }

        preview_sql = res["data"]["executed_sql"]
        preview_rows = res["data"]["rows"]
        preview_prompt = (
            f"**Bản Xem trước Custom Section Cấp độ 2 (`{state['service_id']}`):**\n\n"
            f"{res['text']}\n\n"
            "Bạn có muốn **duyệt & khóa cứng câu SQL này** thành Custom Section chạy tự động hằng ngày (*Compile-Once, Run-Many*) không?"
        )
        decision = interrupt(
            {
                "kind": "approve_custom_section",
                "prompt": preview_prompt,
                "options": ["Duyệt lưu Custom Section", "Hủy bỏ"],
                "preview_sql": preview_sql,
                "preview_rows": preview_rows,
            }
        )
        dec_text = str(decision.get("text", "") if isinstance(decision, dict) else decision).lower()
        if any(w in dec_text for w in ("duyệt", "approve", "ok", "đồng ý", "lưu", "yes")):
            sec_id = f"custom_l2_{int(time.time())}"
            save_path = SERVICES_DIR / state["service_id"] / "sql" / f"{sec_id}.sql"
            save_path.write_text(
                f"-- Compiled Custom Section L2 ({state['question']})\n{preview_sql};\n",
                encoding="utf-8",
            )
            return {
                "a2a_state": "completed",
                "answer_text": (
                    f"Đã **duyệt và khóa cứng** Custom Section `{sec_id}` tại `services/{state['service_id']}/sql/{sec_id}.sql`! "
                    "Từ các ngày sau, Daily Report Engine sẽ chạy lại đúng câu SQL đã duyệt (*Compile-Once, Run-Many*, 0 tốn LLM sinh SQL)."
                ),
                "artifact_data": {
                    "source": "custom_section_l2",
                    "saved_section_id": sec_id,
                    "executed_sql": preview_sql,
                    "rows": preview_rows,
                    "fact_check_passed": True,
                    "target_skill": state.get("target_skill"),
                    "routing_reason": state.get("routing_reason"),
                },
                "tool_trace": [
                    {"tool": "host_llm_router", "status": state.get("target_skill")},
                    *res["data"].get("tool_trace", []),
                ],
            }

        return {
            "a2a_state": "canceled",
            "answer_text": "Đã hủy lưu Custom Section mới theo yêu cầu của bạn.",
            "artifact_data": {"source": "custom_section_l2", "saved": False},
            "tool_trace": res["data"].get("tool_trace", []),
        }

    checkpointer = MemorySaver()
    g = StateGraph(HostState)
    g.add_node("host_llm_router_node", host_llm_router_node)
    g.add_node("rbac_and_dispatch_node", rbac_and_dispatch_node)
    g.add_node("fast_path_node", fast_path_node)
    g.add_node("deep_dive_node", deep_dive_node)
    g.add_node("custom_section_l2_node", custom_section_l2_node)

    g.add_edge(START, "host_llm_router_node")
    g.add_edge("host_llm_router_node", "rbac_and_dispatch_node")
    g.add_conditional_edges(
        "rbac_and_dispatch_node",
        route_after_rbac,
        {
            END: END,
            "fast_path_node": "fast_path_node",
            "deep_dive_node": "deep_dive_node",
            "custom_section_l2_node": "custom_section_l2_node",
        },
    )
    g.add_conditional_edges(
        "fast_path_node",
        route_after_fast_path,
        {END: END, "deep_dive_node": "deep_dive_node"},
    )
    g.add_edge("deep_dive_node", END)
    g.add_edge("custom_section_l2_node", END)
    return g.compile(checkpointer=checkpointer)


HOST_GRAPH = build_host_graph()


def invoke_host_task(
    *,
    question: str,
    user_id: str,
    allowed_services: list[str],
    context_id: str,
    task_id: str,
    explicit_service: Optional[str] = None,
    explicit_date: Optional[str] = None,
    event_callback=None,
) -> dict[str, Any]:
    """Execute or resume a LangGraph A2A Task and log structured trace."""
    t0 = time.perf_counter()
    thread_id = f"{context_id}:{task_id}"
    cfg: RunnableConfig = {
        "configurable": {
            "thread_id": thread_id,
            "event_callback": event_callback,
        }
    }

    is_resume = (context_id, task_id) in PENDING_INTERRUPTS
    if is_resume:
        PENDING_INTERRUPTS.discard((context_id, task_id))
        result = HOST_GRAPH.invoke(
            Command(resume={"text": question, "service_id": explicit_service}),
            config=cfg,
        )
    else:
        init_state: HostState = {
            "question": question,
            "explicit_service": explicit_service,
            "explicit_date": explicit_date,
            "user_id": user_id,
            "allowed_services": allowed_services,
            "context_id": context_id,
            "task_id": task_id,
            "service_id": None,
            "report_date": "2026-11-29",
            "is_t0": False,
            "target_skill": "",
            "routing_reason": "",
            "route_branch": "",
            "a2a_state": "working",
            "answer_text": "",
            "artifact_data": {},
            "tool_trace": [],
        }
        result = HOST_GRAPH.invoke(init_state, config=cfg)

    elapsed_ms = (time.perf_counter() - t0) * 1000.0

    # Check if LangGraph paused at interrupt() -> A2A `input-required`
    snapshot = HOST_GRAPH.get_state(cfg)
    if snapshot and snapshot.tasks and any(getattr(t, "interrupts", None) for t in snapshot.tasks):
        intr_val = None
        for t in snapshot.tasks:
            if getattr(t, "interrupts", None):
                intr_val = t.interrupts[0].value
                break
        PENDING_INTERRUPTS.add((context_id, task_id))
        prompt_text = intr_val.get("prompt", "Vui lòng bổ sung thông tin.") if isinstance(intr_val, dict) else str(intr_val)
        options = intr_val.get("options", []) if isinstance(intr_val, dict) else []
        extra_data: dict[str, Any] = {}
        if isinstance(intr_val, dict):
            if intr_val.get("preview_sql"):
                extra_data["executed_sql"] = intr_val["preview_sql"]
            if intr_val.get("preview_rows"):
                extra_data["rows"] = intr_val["preview_rows"]
            extra_data["interrupt_kind"] = intr_val.get("kind", "clarify")
            extra_data["options"] = options

        log_agent_trace(
            trace_type="a2a_chatbot",
            service_id=str(result.get("service_id") or "ambiguous"),
            user_id=user_id,
            context_id=context_id,
            task_id=task_id,
            route_branch=result.get("route_branch") or "input_required_interrupt",
            a2a_state="input-required",
            question=question,
            answer_preview=prompt_text,
            executed_sql=extra_data.get("executed_sql", ""),
            latency_ms=elapsed_ms,
        )
        return {
            "id": task_id,
            "contextId": context_id,
            "status": {
                "state": "input-required",
                "message": {
                    "role": "agent",
                    "parts": [
                        {"kind": "text", "text": prompt_text},
                        {"kind": "data", "data": extra_data},
                    ],
                },
            },
            "artifacts": [],
        }

    # Finalized Task (completed | rejected | canceled | failed)
    final_state = result.get("a2a_state", "completed")
    ans_text = result.get("answer_text", "")
    art_data = dict(result.get("artifact_data", {}))
    art_data["route_branch"] = result.get("route_branch", "")
    art_data["latency_ms"] = round(elapsed_ms, 1)

    log_agent_trace(
        trace_type="a2a_chatbot",
        service_id=str(result.get("service_id") or "unknown"),
        user_id=user_id,
        context_id=context_id,
        task_id=task_id,
        route_branch=result.get("route_branch", ""),
        a2a_state=final_state,
        question=question,
        answer_preview=ans_text,
        executed_sql=str(art_data.get("executed_sql", "")),
        tool_trace=result.get("tool_trace", []),
        fact_check_passed=bool(art_data.get("fact_check_passed", True)),
        retry_count=int(art_data.get("retry_count", 0)),
        fallback_used=bool(art_data.get("fallback_used", False)),
        latency_ms=elapsed_ms,
        metadata={"target_skill": result.get("target_skill"), "routing_reason": result.get("routing_reason")},
    )

    return {
        "id": task_id,
        "contextId": context_id,
        "status": {
            "state": final_state,
            "message": {
                "role": "agent",
                "parts": [{"kind": "text", "text": ans_text}],
            },
        },
        "artifacts": [
            {
                "artifactId": f"art-{task_id}",
                "parts": [
                    {"kind": "text", "text": ans_text},
                    {"kind": "data", "data": art_data},
                ],
            }
        ],
    }


# ============================================================================
# 5. FastAPI Application (A2A Endpoints + Platform Pro Web UI Endpoints)
# ============================================================================

app = FastAPI(title="Platform Service EDA & A2A Chatbot Server", version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/")
async def serve_ui():
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/.well-known/agent-card.json")
@app.get("/.well-known/agent.json")
async def get_agent_card():
    return JSONResponse(AGENT_CARD)


@app.post("/api/demo/token")
async def create_demo_token(request: Request):
    body = await request.json()
    persona = body.get("persona", "admin")
    personas = {
        "admin": ("ops_lead", "ADMIN", ["taxi", "film"]),
        "film_only": ("film_po_01", "FILM_PO", ["film"]),
        "taxi_only": ("taxi_ops_01", "TAXI_OPS", ["taxi"]),
    }
    uid, role, allowed = personas.get(persona, personas["admin"])
    return {
        "token": mint_demo_jwt(uid, role, allowed),
        "user_id": uid,
        "role": role,
        "allowed_services": allowed,
    }


def _extract_a2a_inputs(params: dict[str, Any]) -> tuple[str, str, str, Optional[str], Optional[str]]:
    msg = params.get("message", {})
    context_id = msg.get("contextId") or f"ctx-{uuid.uuid4().hex[:8]}"
    task_id = msg.get("taskId") or f"task-{uuid.uuid4().hex[:8]}"
    text_parts: list[str] = []
    explicit_service: Optional[str] = None
    explicit_date: Optional[str] = None

    for part in msg.get("parts", []):
        kind = part.get("kind") or part.get("type")
        if kind == "text":
            text_parts.append(str(part.get("text", "")))
        elif kind == "data" and isinstance(part.get("data"), dict):
            # SECURITY: ONLY read non-sensitive context hints (service_id, report_date).
            # NEVER read user_role or allowed_services from DataPart!
            d = part["data"]
            if d.get("service_id"):
                explicit_service = str(d["service_id"])
            if d.get("report_date"):
                explicit_date = str(d["report_date"])

    return " ".join(text_parts).strip(), context_id, task_id, explicit_service, explicit_date


@app.post("/a2a")
async def a2a_endpoint(request: Request, authorization: Optional[str] = Header(default=None)):
    claims = verify_bearer_jwt(authorization)
    body = await request.json()
    req_id = body.get("id", str(uuid.uuid4()))
    method = body.get("method", "message/send")
    params = body.get("params", {})

    question, context_id, task_id, explicit_service, explicit_date = _extract_a2a_inputs(params)

    if method == "message/send":
        task_res = await asyncio.to_thread(
            invoke_host_task,
            question=question,
            user_id=claims["sub"],
            allowed_services=claims["allowed_services"],
            context_id=context_id,
            task_id=task_id,
            explicit_service=explicit_service,
            explicit_date=explicit_date,
        )
        return JSONResponse({"jsonrpc": "2.0", "id": req_id, "result": task_res})

    if method == "message/stream":
        ev_queue: queue.Queue[Optional[dict[str, Any]]] = queue.Queue()

        def on_progress(text_msg: str) -> None:
            ev_queue.put(
                {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "kind": "status-update",
                        "taskId": task_id,
                        "contextId": context_id,
                        "status": {
                            "state": "working",
                            "message": {
                                "role": "agent",
                                "parts": [{"kind": "text", "text": text_msg}],
                            },
                        },
                        "final": False,
                    },
                }
            )

        def worker() -> None:
            try:
                task_res = invoke_host_task(
                    question=question,
                    user_id=claims["sub"],
                    allowed_services=claims["allowed_services"],
                    context_id=context_id,
                    task_id=task_id,
                    explicit_service=explicit_service,
                    explicit_date=explicit_date,
                    event_callback=on_progress,
                )
                if task_res.get("artifacts"):
                    ev_queue.put(
                        {
                            "jsonrpc": "2.0",
                            "id": req_id,
                            "result": {
                                "kind": "artifact-update",
                                "taskId": task_id,
                                "contextId": context_id,
                                "artifact": task_res["artifacts"][0],
                            },
                        }
                    )
                ev_queue.put(
                    {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "result": {
                            "kind": "status-update",
                            "taskId": task_id,
                            "contextId": context_id,
                            "status": task_res["status"],
                            "final": True,
                        },
                    }
                )
            except Exception as exc:
                ev_queue.put(
                    {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "result": {
                            "kind": "status-update",
                            "taskId": task_id,
                            "contextId": context_id,
                            "status": {
                                "state": "failed",
                                "message": {"role": "agent", "parts": [{"kind": "text", "text": f"Lỗi kỹ thuật: {exc}"}]},
                            },
                            "final": True,
                        },
                    }
                )
            finally:
                ev_queue.put(None)

        threading.Thread(target=worker, daemon=True).start()

        async def sse_gen():
            while True:
                item = await asyncio.to_thread(ev_queue.get)
                if item is None:
                    break
                yield f"data: {json.dumps(item, ensure_ascii=False)}\n\n"

        return StreamingResponse(sse_gen(), media_type="text/event-stream")

    raise HTTPException(status_code=400, detail=f"Unsupported A2A method: {method}")


@app.get("/api/reports/{service_id}")
async def get_daily_report_api(
    service_id: str,
    date: str = Query(default="2026-11-29"),
    max_sections: int = Query(default=5, ge=1, le=5),
    refresh: bool = Query(default=False),
):
    if service_id not in list_onboarded_services():
        raise HTTPException(status_code=404, detail=f"Unknown service_id: {service_id}")
    bundle = await asyncio.to_thread(
        generate_daily_report,
        service_id=service_id,
        report_date=date,
        max_sections=max_sections,
        use_cache=not refresh,
    )
    return JSONResponse(bundle)


@app.get("/api/services/health")
async def get_multi_service_health(date: str = Query(default="2026-11-29")):
    """Superset Layer 2 Multi-Service Health Matrix read directly from `agent_bi.*`."""
    conn = psycopg2.connect(
        host=os.getenv("PG_HOST", "localhost"),
        port=int(os.getenv("PG_PORT", "5433")),
        dbname=os.getenv("PG_DB", "analytics_lakehouse"),
        user=os.getenv("PG_RO_USER", "agent_ro"),
        password=os.getenv("PG_RO_PASSWORD", "agent_ro_pass"),
        connect_timeout=10,
    )
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                """
                SELECT service_id, metric_key, metric_value, wow_pct, dod_pct, data_status
                FROM agent_bi.agent_daily_metrics_unified
                WHERE report_date = %s AND section_id = 'S1'
                """,
                (date,),
            )
            m_rows = cur.fetchall()
            cur.execute(
                """
                SELECT service_id, severity, alert_group, issue_title, hotspot, metric_value, threshold, owner_team, ack_status
                FROM agent_bi.agent_alert_logs
                WHERE report_date = %s
                ORDER BY CASE severity WHEN 'HIGH' THEN 1 WHEN 'MEDIUM' THEN 2 ELSE 3 END, id
                """,
                (date,),
            )
            a_rows = cur.fetchall()
    finally:
        conn.close()

    by_svc: dict[str, dict[str, Any]] = {}
    for r in m_rows:
        svc = r["service_id"]
        by_svc.setdefault(svc, {"service_id": svc, "data_status": r["data_status"], "high_alerts": 0})
        by_svc[svc][r["metric_key"]] = float(r["metric_value"]) if r["metric_value"] is not None else 0
        if r["metric_key"] == "fulfilled_orders":
            by_svc[svc]["wow_pct"] = float(r["wow_pct"]) if r["wow_pct"] is not None else 0

    alerts_clean = []
    for a in a_rows:
        d = dict(a)
        if d.get("metric_value") is not None:
            d["metric_value"] = float(d["metric_value"])
        alerts_clean.append(d)
        if d["service_id"] in by_svc and d["severity"] == "HIGH":
            by_svc[d["service_id"]]["high_alerts"] += 1

    return JSONResponse({"report_date": date, "services": list(by_svc.values()), "alerts": alerts_clean})


@app.get("/api/traces")
async def get_traces_api(limit: int = Query(default=40, ge=1, le=200)):
    traces = read_recent_traces(limit=limit)
    total = len(traces)
    fc_pass = sum(1 for t in traces if t.get("fact_check_passed"))
    rejected = sum(1 for t in traces if t.get("a2a_state") == "rejected")
    avg_ms = round(sum(float(t.get("latency_ms", 0)) for t in traces) / max(total, 1), 1)
    return JSONResponse(
        {
            "summary": {
                "total_traces": total,
                "fact_check_pass_pct": round(100.0 * fc_pass / max(total, 1), 1) if total else 100.0,
                "rbac_rejected_count": rejected,
                "avg_latency_ms": avg_ms,
                "langfuse_url": os.getenv("LANGFUSE_HOST", "http://localhost:3000"),
                "langfuse_enabled": os.getenv("LANGFUSE_ENABLED", "false").lower() in ("true", "1", "yes"),
            },
            "traces": traces,
        }
    )


@app.get("/api/eval/latest")
async def get_eval_latest():
    eval_path = LOGS_DIR / "eval_report.json"
    if not eval_path.exists():
        return JSONResponse({"available": False, "message": "Chưa chạy eval_golden_set.py."})
    return JSONResponse({"available": True, **json.loads(eval_path.read_text(encoding="utf-8"))})


if __name__ == "__main__":
    uvicorn.run("analytics_ai.agents.host_a2a:app", host="0.0.0.0", port=8000, reload=False)
