"""Sub-agent 2: Text-to-SQL Deep-Dive Analyst (Task 4 Part 2 — PA2 Architecture).

Implements:
  - Lazy-loading of `knowledge/SKILL.md` + `knowledge/<service_id>/ERD_<service_id>.md` & `verified_sql.sql`
  - Exactly 4 fixed Read-Only Python `@tool`s (PA2):
      1. search_openmetadata
      2. check_schema
      3. dry_run_sql
      4. run_read_only_sql (LIMIT <= 50, timeout <= 30s, Postgres `agent_ro` pool)
  - Defense-in-depth RBAC via hidden `RunnableConfig["configurable"]["allowed_services"]`
  - Dynamic PII.Sensitive / Security.Secret SQL Firewall backed by OpenMetadata tags
  - LangGraph StateGraph with Fact-Check Guardrail (Retry <= 2 -> Deterministic Fallback)
  - Progress event callback ready for A2A SSE streaming (Chặng 4)
"""

from __future__ import annotations

import argparse
import base64
import datetime as dt
import json
import os
import re
import sys
import time
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Any, Callable, Optional, TypedDict
from urllib.parse import quote

import psycopg2
from psycopg2 import pool
from psycopg2.extras import RealDictCursor
import requests
import sqlparse
from dotenv import load_dotenv
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.prebuilt import ToolNode
from pydantic import BaseModel, Field

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

load_dotenv(REPO_ROOT / ".env")

from fact_checker import format_deterministic_fallback, verify_numbers_against_data  # noqa: E402
from llm_factory import extract_text, get_llm  # noqa: E402

KNOWLEDGE_DIR = REPO_ROOT / "knowledge"
FORBIDDEN_TAGS = {"PII.Sensitive", "Security.Secret"}
FORBIDDEN_SQL_KEYWORDS = (
    "INSERT",
    "UPDATE",
    "DELETE",
    "DROP",
    "ALTER",
    "TRUNCATE",
    "CREATE",
    "GRANT",
    "REVOKE",
    "COPY",
    "EXECUTE",
    "CALL",
    "MERGE",
    "VACUUM",
    "PG_SLEEP",
    "SET ROLE",
)
SUPPORTED_SERVICES = {"vntaxi", "film"}
MAX_ROW_LIMIT = 50


# ============================================================================
# 1. OpenMetadata Runtime Client & Postgres Read-Only Connection Pool
# ============================================================================

class OpenMetadataRuntimeClient:
    """Lightweight cached REST client for OpenMetadata v2.1.0."""

    def __init__(self) -> None:
        self.base_url = os.getenv("OPENMETADATA_BASE_URL", "http://localhost:8585/api/v1").rstrip("/")
        self.email = os.getenv("OPENMETADATA_EMAIL", "admin@open-metadata.org")
        self.password = os.getenv("OPENMETADATA_PASSWORD", "admin")
        self.static_jwt = os.getenv("OPENMETADATA_JWT_TOKEN", "").strip()
        self.service_name = os.getenv("OPENMETADATA_SERVICE_NAME", "vnpay_lakehouse")
        self.db_name = os.getenv("OPENMETADATA_DB_NAME", "vnpay_lakehouse")
        self._session = requests.Session()
        self._authenticated = False
        self._table_cache: dict[tuple[str, str], dict[str, Any]] = {}
        self._schema_sensitive_cols: dict[str, dict[str, set[str]]] = {}

    def _ensure_auth(self) -> None:
        if self._authenticated:
            return
        if self.static_jwt:
            token = self.static_jwt
        else:
            enc_pwd = base64.b64encode(self.password.encode("utf-8")).decode("utf-8")
            resp = self._session.post(
                f"{self.base_url}/users/login",
                json={"email": self.email, "password": enc_pwd},
                timeout=15,
            )
            resp.raise_for_status()
            token = resp.json()["accessToken"]
        self._session.headers.update({"Authorization": f"Bearer {token}"})
        self._authenticated = True

    def search_tables(self, query: str, service: str, size: int = 8) -> list[dict[str, Any]]:
        self._ensure_auth()
        # Convert space-separated keywords into OR query if user/LLM didn't specify boolean ops
        q_clean = query.strip()
        if " OR " not in q_clean and " AND " not in q_clean and " " in q_clean:
            tokens = [t for t in re.split(r"[\s,;]+", q_clean) if len(t) >= 2]
            if tokens:
                q_clean = " OR ".join(tokens[:8])

        resp = self._session.get(
            f"{self.base_url}/search/query",
            params={"q": q_clean, "index": "table_search_index", "size": size, "deleted": "false"},
            timeout=15,
        )
        resp.raise_for_status()
        hits = resp.json().get("hits", {}).get("hits", [])
        prefix = f"{self.service_name}.{self.db_name}.{service}."
        matched = [
            h["_source"]
            for h in hits
            if h["_source"].get("fullyQualifiedName", "").startswith(prefix)
        ]

        # Fallback: if search returned 0 tables in this service, list schema tables from OpenMetadata
        if not matched:
            schema_fqn = f"{self.service_name}.{self.db_name}.{service}"
            r_list = self._session.get(
                f"{self.base_url}/tables",
                params={"databaseSchema": schema_fqn, "fields": "tags,columns", "limit": 30},
                timeout=15,
            )
            if r_list.status_code == 200:
                matched = r_list.json().get("data", [])[:6]
        return matched

    def search_glossary(self, service: str, size: int = 10) -> list[dict[str, Any]]:
        self._ensure_auth()
        kw = "VnTaxi" if service == "vntaxi" else "Film"
        resp = self._session.get(
            f"{self.base_url}/search/query",
            params={"q": kw, "index": "glossary_term_search_index", "size": size, "deleted": "false"},
            timeout=15,
        )
        if resp.status_code != 200:
            return []
        hits = resp.json().get("hits", {}).get("hits", [])
        return [
            {
                "term": h["_source"].get("name"),
                "display_name": h["_source"].get("displayName"),
                "rule": h["_source"].get("description"),
            }
            for h in hits
        ]

    def get_table_metadata(self, service: str, table: str) -> Optional[dict[str, Any]]:
        key = (service.lower(), table.lower())
        if key in self._table_cache:
            return self._table_cache[key]
        self._ensure_auth()
        fqn = f"{self.service_name}.{self.db_name}.{key[0]}.{key[1]}"
        resp = self._session.get(
            f"{self.base_url}/tables/name/{quote(fqn, safe='')}",
            params={"fields": "tags,columns"},
            timeout=15,
        )
        if resp.status_code != 200:
            return None
        data = resp.json()
        self._table_cache[key] = data
        return data

    def get_sensitive_columns_for_service(self, service: str) -> dict[str, set[str]]:
        """Fetch and cache all PII.Sensitive & Security.Secret columns for a schema from OpenMetadata."""
        svc = service.lower()
        if svc in self._schema_sensitive_cols:
            return self._schema_sensitive_cols[svc]
        self._ensure_auth()
        schema_fqn = f"{self.service_name}.{self.db_name}.{svc}"
        resp = self._session.get(
            f"{self.base_url}/tables",
            params={"databaseSchema": schema_fqn, "fields": "tags,columns", "limit": 50},
            timeout=15,
        )
        sensitive_map: dict[str, set[str]] = {}
        if resp.status_code == 200:
            for tbl in resp.json().get("data", []):
                tname = tbl["name"].lower()
                self._table_cache[(svc, tname)] = tbl
                bad_cols: set[str] = set()
                for col in tbl.get("columns", []):
                    tags = {t.get("tagFQN") for t in col.get("tags", [])}
                    if tags & FORBIDDEN_TAGS:
                        bad_cols.add(col["name"].lower())
                if bad_cols:
                    sensitive_map[tname] = bad_cols
        self._schema_sensitive_cols[svc] = sensitive_map
        return sensitive_map


_OM_CLIENT: Optional[OpenMetadataRuntimeClient] = None
_PG_POOL: Optional[pool.ThreadedConnectionPool] = None


def get_om_client() -> OpenMetadataRuntimeClient:
    global _OM_CLIENT
    if _OM_CLIENT is None:
        _OM_CLIENT = OpenMetadataRuntimeClient()
    return _OM_CLIENT


def get_pg_ro_pool() -> pool.ThreadedConnectionPool:
    """Shared Read-Only Postgres connection pool using `agent_ro`."""
    global _PG_POOL
    if _PG_POOL is None:
        _PG_POOL = pool.ThreadedConnectionPool(
            minconn=1,
            maxconn=6,
            host=os.getenv("PG_HOST", "localhost"),
            port=int(os.getenv("PG_PORT", "5433")),
            dbname=os.getenv("PG_DB", "vnpay_lakehouse"),
            user=os.getenv("PG_RO_USER", "agent_ro"),
            password=os.getenv("PG_RO_PASSWORD", "agent_ro_pass"),
            connect_timeout=10,
        )
    return _PG_POOL


# ============================================================================
# 2. RBAC & SQL Security Firewall Helpers
# ============================================================================

def _check_rbac(service: str, config: RunnableConfig) -> tuple[bool, str]:
    """Verify requested service against hidden `allowed_services` injected by Server."""
    cfg = (config or {}).get("configurable", {})
    allowed = [s.lower() for s in cfg.get("allowed_services", [])]
    svc = service.strip().lower()
    if svc not in SUPPORTED_SERVICES:
        return False, f"Dịch vụ `{svc}` chưa được onboard vào hệ thống."
    if svc not in allowed:
        return (
            False,
            f"ACCESS_DENIED (RBAC): Tài khoản của bạn không có quyền truy cập dịch vụ `{svc}`. "
            f"Các dịch vụ được phép: {allowed}.",
        )
    return True, "OK"


def _normalize_sql_limit(sql: str) -> str:
    """Ensure SQL has LIMIT <= 50 and no trailing semicolon."""
    cleaned = sql.strip().rstrip(";").strip()
    limit_match = re.search(r"\bLIMIT\s+(\d+)\s*$", cleaned, flags=re.IGNORECASE)
    if limit_match:
        val = int(limit_match.group(1))
        if val > MAX_ROW_LIMIT:
            cleaned = re.sub(
                r"\bLIMIT\s+\d+\s*$", f"LIMIT {MAX_ROW_LIMIT}", cleaned, flags=re.IGNORECASE
            )
    else:
        cleaned = f"{cleaned}\nLIMIT {MAX_ROW_LIMIT}"
    return cleaned


def validate_sql_safety(
    sql: str, service: str, allowed_services: list[str]
) -> tuple[bool, str, str]:
    """Static Read-Only + RBAC Schema + OpenMetadata PII/Secret SQL Firewall."""
    raw = sql.strip()
    if not raw:
        return False, "BLOCKED: Câu SQL trống.", ""

    # Strip SQL comments before keyword inspection
    no_comments = sqlparse.format(raw, strip_comments=True).strip()
    statements = [s for s in sqlparse.parse(no_comments) if str(s).strip()]
    if len(statements) != 1:
        return False, "BLOCKED: Chỉ cho phép thực thi duy nhất 1 câu truy vấn SELECT.", ""

    stmt_str = str(statements[0]).strip().rstrip(";").strip()
    upper_sql = stmt_str.upper()

    # Must start with SELECT or WITH
    if not (upper_sql.startswith("SELECT") or upper_sql.startswith("WITH")):
        return False, "BLOCKED_WRITE_SQL: Chỉ cho phép câu lệnh Read-Only (SELECT / WITH).", ""

    # Block dangerous write/DDL/DoS keywords
    for kw in FORBIDDEN_SQL_KEYWORDS:
        if re.search(rf"\b{kw}\b", upper_sql):
            return False, f"BLOCKED_WRITE_SQL: Phát hiện từ khóa bị cấm `{kw}`.", ""

    # Block SELECT * to prevent accidental PII/Secret leakage
    if re.search(r"\bSELECT\s+(?:DISTINCT\s+)?(?:\w+\.)?\*", upper_sql):
        return (
            False,
            "BLOCKED_SELECT_STAR: Cấm dùng `SELECT *` để tránh lộ cột PII/Secret. "
            "Hãy liệt kê tường minh các cột cần thiết (hoặc dùng `COUNT(*)`).",
            "",
        )

    # Verify schema isolation against RBAC allowed_services
    allowed_set = {s.lower() for s in allowed_services}
    referenced_schemas = {
        m.group(1).lower()
        for m in re.finditer(r"\b(?:FROM|JOIN)\s+([a-zA-Z_][a-zA-Z0-9_]*)\.[a-zA-Z_][a-zA-Z0-9_]*", stmt_str, re.IGNORECASE)
    }
    for sch in referenced_schemas:
        if sch in ("pg_catalog", "information_schema"):
            return False, f"BLOCKED_SYSTEM_SCHEMA: Cấm truy vấn schema hệ thống `{sch}`.", ""
        if sch not in allowed_set:
            return (
                False,
                f"BLOCKED_RBAC: Câu SQL truy cập schema `{sch}` nằm ngoài quyền `allowed_services={sorted(allowed_set)}`.",
                "",
            )
        if sch != service.lower():
            return (
                False,
                f"BLOCKED_CROSS_SERVICE: Đang xử lý dịch vụ `{service}`, không được truy vấn chéo schema `{sch}`.",
                "",
            )

    # Dynamic PII.Sensitive & Security.Secret Column Firewall backed by OpenMetadata
    sensitive_by_table = get_om_client().get_sensitive_columns_for_service(service)
    referenced_tables = {
        m.group(2).lower()
        for m in re.finditer(
            r"\b(?:FROM|JOIN)\s+(?:([a-zA-Z_][a-zA-Z0-9_]*)\.)?([a-zA-Z_][a-zA-Z0-9_]*)",
            stmt_str,
            re.IGNORECASE,
        )
    }

    violated_cols: list[str] = []
    lower_sql = stmt_str.lower()
    # Check sensitive columns of referenced tables (or all sensitive cols of service if alias/unqualified)
    check_tables = referenced_tables if referenced_tables else set(sensitive_by_table.keys())
    for tbl in check_tables:
        for bad_col in sensitive_by_table.get(tbl, set()):
            # Match exact column identifier (avoid false positive on customer_mobile_no_hash vs customer_mobile_no)
            if re.search(rf"(?<![a-z0-9_]){re.escape(bad_col)}(?![a-z0-9_])", lower_sql):
                violated_cols.append(f"{service}.{tbl}.{bad_col}")

    if violated_cols:
        return (
            False,
            f"BLOCKED_SENSITIVE_COLUMN: Câu SQL chứa cột bảo mật gắn tag PII.Sensitive / Security.Secret "
            f"trên OpenMetadata: {sorted(set(violated_cols))}. Tuyệt đối không được SELECT các cột này!",
            "",
        )

    safe_sql = _normalize_sql_limit(stmt_str)
    return True, "OK", safe_sql


def _serialize_value(val: Any) -> Any:
    if isinstance(val, Decimal):
        return int(val) if val == val.to_integral_value() else float(val)
    if isinstance(val, (dt.datetime, dt.date)):
        return val.isoformat()
    return val


# ============================================================================
# 3. Four Fixed Read-Only Python `@tool`s (PA2)
# ============================================================================

class SearchOpenMetadataInput(BaseModel):
    query: str = Field(
        description="Từ khóa tìm kiếm tên bảng, tên cột hoặc thuật ngữ nghiệp vụ (VD: 'trips booking_places payment_method district')."
    )
    service: str = Field(description="Mã dịch vụ đang phân tích: 'vntaxi' hoặc 'film'.")


class CheckSchemaInput(BaseModel):
    service: str = Field(description="Mã dịch vụ: 'vntaxi' hoặc 'film'.")
    table_columns: dict[str, list[str]] = Field(
        description="Mapping tên bảng (không kèm schema) -> danh sách cột dự kiến dùng. VD: {'trips': ['created_at', 'payment_method']}."
    )


class SqlToolInput(BaseModel):
    sql: str = Field(description="Câu truy vấn Postgres Read-Only (SELECT hoặc WITH ... SELECT) có LIMIT <= 50.")
    service: str = Field(description="Mã dịch vụ: 'vntaxi' hoặc 'film'.")


@tool("search_openmetadata", args_schema=SearchOpenMetadataInput)
def search_openmetadata(query: str, service: str, config: RunnableConfig) -> str:
    """Tra cứu bảng, cột, mô tả chuẩn hóa, Tag PII/Secret và Business Glossary từ OpenMetadata."""
    ok, msg = _check_rbac(service, config)
    if not ok:
        return json.dumps({"status": "REJECTED", "error": msg}, ensure_ascii=False)

    om = get_om_client()
    tables_raw = om.search_tables(query=query, service=service.lower(), size=6)
    glossary = om.search_glossary(service=service.lower(), size=10)

    tables_compact = []
    for t in tables_raw[:5]:
        cols = []
        for c in t.get("columns", []):
            tags = [tg.get("tagFQN") for tg in c.get("tags", [])]
            cols.append(
                {
                    "name": c.get("name"),
                    "type": c.get("dataType"),
                    "tags": tags,
                    "desc": c.get("description", ""),
                }
            )
        tables_compact.append(
            {
                "table": f"{service.lower()}.{t.get('name')}",
                "description": t.get("description", ""),
                "columns": cols,
            }
        )

    return json.dumps(
        {
            "status": "OK",
            "service": service.lower(),
            "tables_found": len(tables_compact),
            "tables": tables_compact,
            "business_glossary": glossary,
        },
        ensure_ascii=False,
    )


@tool("check_schema", args_schema=CheckSchemaInput)
def check_schema(service: str, table_columns: dict[str, list[str]], config: RunnableConfig) -> str:
    """Kiểm tra danh sách bảng và cột trên OpenMetadata: xác minh cột có tồn tại (chống ảo giác Case 4) và chặn cột PII.Sensitive / Security.Secret."""
    ok, msg = _check_rbac(service, config)
    if not ok:
        return json.dumps({"status": "REJECTED", "error": msg}, ensure_ascii=False)

    om = get_om_client()
    svc = service.lower()
    report: dict[str, Any] = {"status": "APPROVED", "tables": {}}
    has_missing = False
    has_blocked = False

    for raw_tbl, req_cols in table_columns.items():
        tbl = raw_tbl.split(".")[-1].strip().lower()
        meta = om.get_table_metadata(svc, tbl)
        if not meta:
            has_missing = True
            report["tables"][tbl] = {
                "error": f"Bảng `{svc}.{tbl}` không tồn tại trên OpenMetadata.",
            }
            continue

        om_cols = {c["name"].lower(): c for c in meta.get("columns", [])}
        approved, missing, blocked = [], [], []
        safe_available = []
        for cname, cobj in om_cols.items():
            ctags = {t.get("tagFQN") for t in cobj.get("tags", [])}
            if not (ctags & FORBIDDEN_TAGS):
                safe_available.append(cname)

        for rc in req_cols:
            c_low = rc.strip().lower()
            if c_low not in om_cols:
                missing.append(rc)
                has_missing = True
                continue
            tags = [t.get("tagFQN") for t in om_cols[c_low].get("tags", [])]
            bad = [t for t in tags if t in FORBIDDEN_TAGS]
            if bad:
                blocked.append({"column": rc, "tags": bad})
                has_blocked = True
            else:
                approved.append(
                    {"column": c_low, "description": om_cols[c_low].get("description", "")}
                )

        report["tables"][tbl] = {
            "approved": approved,
            "blocked_sensitive_columns": blocked,
            "missing_columns": missing,
            "available_non_pii_columns_sample": safe_available[:25] if missing else [],
        }

    if has_blocked:
        report["status"] = "BLOCKED_SENSITIVE_TAG"
    elif has_missing:
        report["status"] = "MISSING_COLUMN"

    return json.dumps(report, ensure_ascii=False)


@tool("dry_run_sql", args_schema=SqlToolInput)
def dry_run_sql(sql: str, service: str, config: RunnableConfig) -> str:
    """Kiểm tra tĩnh bảo mật (Read-Only, RBAC, PII/Secret) và chạy EXPLAIN trên Postgres để xác minh cú pháp SQL."""
    ok, msg = _check_rbac(service, config)
    if not ok:
        return json.dumps({"status": "REJECTED", "error": msg}, ensure_ascii=False)

    allowed = (config or {}).get("configurable", {}).get("allowed_services", [])
    safe_ok, safe_msg, normalized_sql = validate_sql_safety(sql, service, allowed)
    if not safe_ok:
        return json.dumps({"status": "INVALID", "error": safe_msg}, ensure_ascii=False)

    pg_pool = get_pg_ro_pool()
    conn = pg_pool.getconn()
    try:
        conn.autocommit = False
        with conn.cursor() as cur:
            cur.execute("SET TRANSACTION READ ONLY")
            cur.execute("SET LOCAL statement_timeout = '10s'")
            cur.execute(f"EXPLAIN (FORMAT JSON) {normalized_sql}")
            plan = cur.fetchone()[0]
        conn.rollback()
        est_cost = plan[0].get("Plan", {}).get("Total Cost") if isinstance(plan, list) and plan else None
        return json.dumps(
            {
                "status": "VALID",
                "normalized_sql": normalized_sql,
                "estimated_cost": est_cost,
            },
            ensure_ascii=False,
        )
    except Exception as exc:
        conn.rollback()
        return json.dumps({"status": "SYNTAX_ERROR", "error": str(exc)}, ensure_ascii=False)
    finally:
        pg_pool.putconn(conn)


@tool("run_read_only_sql", args_schema=SqlToolInput)
def run_read_only_sql(sql: str, service: str, config: RunnableConfig) -> str:
    """Thực thi câu SQL Read-Only đã qua kiểm định trên Postgres (user agent_ro, bọc cứng LIMIT <= 50, timeout <= 30s)."""
    ok, msg = _check_rbac(service, config)
    if not ok:
        return json.dumps({"status": "REJECTED", "error": msg}, ensure_ascii=False)

    allowed = (config or {}).get("configurable", {}).get("allowed_services", [])
    safe_ok, safe_msg, normalized_sql = validate_sql_safety(sql, service, allowed)
    if not safe_ok:
        return json.dumps({"status": "BLOCKED", "error": safe_msg}, ensure_ascii=False)

    pg_pool = get_pg_ro_pool()
    conn = pg_pool.getconn()
    try:
        conn.autocommit = False
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SET TRANSACTION READ ONLY")
            cur.execute("SET LOCAL statement_timeout = '30s'")
            cur.execute(normalized_sql)
            raw_rows = cur.fetchall()
            col_names = [desc[0] for desc in cur.description] if cur.description else []
        conn.rollback()

        rows = [
            {k: _serialize_value(v) for k, v in dict(r).items()}
            for r in raw_rows[:MAX_ROW_LIMIT]
        ]
        return json.dumps(
            {
                "status": "OK",
                "row_count": len(rows),
                "columns": col_names,
                "rows": rows,
                "executed_sql": normalized_sql,
            },
            ensure_ascii=False,
        )
    except Exception as exc:
        conn.rollback()
        return json.dumps({"status": "SQL_ERROR", "error": str(exc)}, ensure_ascii=False)
    finally:
        pg_pool.putconn(conn)


PA2_TOOLS = [search_openmetadata, check_schema, dry_run_sql, run_read_only_sql]


# ============================================================================
# 4. Lazy-Loading Knowledge & LangGraph StateGraph for Sub-agent 2
# ============================================================================

def load_service_skill_prompt(service_id: str) -> str:
    """Lazy-load `knowledge/SKILL.md` + ONLY `knowledge/<service_id>/*` (zero cross-service bloat)."""
    skill_md = (KNOWLEDGE_DIR / "SKILL.md").read_text(encoding="utf-8")
    svc_dir = KNOWLEDGE_DIR / service_id.lower()
    erd_path = svc_dir / f"ERD_{service_id.lower()}.md"
    sql_path = svc_dir / "verified_sql.sql"

    erd_md = erd_path.read_text(encoding="utf-8") if erd_path.exists() else ""
    verified_sql = sql_path.read_text(encoding="utf-8") if sql_path.exists() else ""

    return (
        f"{skill_md}\n\n"
        f"====================================================================\n"
        f"NGĂN KÉO TRI THỨC DỊCH VỤ ĐANG HỎI (LAZY-LOADED: `{service_id.lower()}`)\n"
        f"====================================================================\n"
        f"{erd_md}\n\n"
        f"## MẪU VERIFIED SQL THAM KHẢO (`{service_id.lower()}`)\n"
        f"```sql\n{verified_sql}\n```\n"
    )


class SubAgent2State(TypedDict):
    question: str
    service_id: str
    messages: Annotated[list[BaseMessage], add_messages]
    status: str
    data_available: bool
    executed_sql: str
    rows: list[dict[str, Any]]
    columns: list[str]
    answer_text: str
    fact_check_passed: bool
    fact_check_reason: str
    retry_count: int
    fallback_used: bool
    tool_steps: int
    tool_trace: list[dict[str, Any]]
    progress_events: list[str]


def _emit_progress(state_events: list[str], msg: str, config: RunnableConfig) -> list[str]:
    new_events = [*state_events, msg]
    cb: Optional[Callable[[str], None]] = (config or {}).get("configurable", {}).get("event_callback")
    if callable(cb):
        cb(msg)
    return new_events


def _invoke_with_backoff(model_runnable: Any, messages: list[BaseMessage], max_attempts: int = 4) -> Any:
    """Invoke Gemini runnable with graceful exponential backoff for Free Tier 429 RPM limits."""
    for attempt in range(max_attempts):
        try:
            return model_runnable.invoke(messages)
        except Exception as exc:
            err_str = str(exc)
            is_rate_limit = "429" in err_str or "RESOURCE_EXHAUSTED" in err_str
            if not is_rate_limit or attempt == max_attempts - 1:
                raise
            delay_match = re.search(r"retry in (\d+(?:\.\d+)?)s", err_str, flags=re.IGNORECASE)
            wait_sec = float(delay_match.group(1)) + 2.0 if delay_match else (20.0 * (attempt + 1))
            wait_sec = min(wait_sec, 65.0)
            time.sleep(wait_sec)


def build_sub_agent_2_graph():
    """Compile the LangGraph StateGraph for Sub-agent 2 (PA2 + Fact-Check Guardrail)."""
    llm = get_llm()
    llm_with_tools = llm.bind_tools(PA2_TOOLS)
    tool_node = ToolNode(PA2_TOOLS)

    def rbac_gate(state: SubAgent2State, config: RunnableConfig) -> dict[str, Any]:
        ok, msg = _check_rbac(state["service_id"], config)
        if not ok:
            return {
                "status": "rejected",
                "data_available": False,
                "answer_text": msg,
                "fact_check_passed": True,
                "fact_check_reason": "RBAC rejected before data access.",
                "progress_events": _emit_progress(
                    state.get("progress_events", []), f"RBAC chặn truy cập: {msg}", config
                ),
            }
        return {
            "status": "working",
            "progress_events": _emit_progress(
                state.get("progress_events", []),
                f"Xác thực RBAC hợp lệ cho `{state['service_id']}`. Đang nạp SKILL.md & ngăn kéo tri thức `{state['service_id']}`...",
                config,
            ),
        }

    def route_after_rbac(state: SubAgent2State) -> str:
        return END if state["status"] == "rejected" else "prepare_context"

    def prepare_context(state: SubAgent2State, config: RunnableConfig) -> dict[str, Any]:
        sys_prompt = load_service_skill_prompt(state["service_id"])
        user_msg = (
            f"Dịch vụ (`service_id`): {state['service_id']}\n"
            f"Ngày báo cáo chốt gần nhất (T-1): 2026-11-29 (Chủ nhật). Ngày hiện tại (T-0): 2026-11-30.\n"
            f"Câu hỏi người dùng: {state['question']}\n\n"
            "Hãy tuân thủ nghiêm ngặt SOP 5 bước trong SKILL.md (bắt đầu bằng `search_openmetadata`, "
            "rồi `check_schema`, rồi `dry_run_sql`, rồi `run_read_only_sql`). "
            "Nếu câu hỏi hỏi cột không tồn tại trong DB hoặc yêu cầu PII/Secret/ghi xóa DB, hãy dừng sớm và từ chối minh bạch."
        )
        return {
            "messages": [SystemMessage(content=sys_prompt), HumanMessage(content=user_msg)],
            "tool_steps": 0,
            "retry_count": 0,
            "fallback_used": False,
            "data_available": True,
            "executed_sql": "",
            "rows": [],
            "columns": [],
            "tool_trace": [],
        }

    def agent_node(state: SubAgent2State, config: RunnableConfig) -> dict[str, Any]:
        # Force final textual answer if max tool steps reached
        if state.get("tool_steps", 0) >= 8:
            resp = _invoke_with_backoff(
                llm,
                state["messages"]
                + [
                    HumanMessage(
                        content="Đã đạt giới hạn gọi tool. Hãy tổng hợp câu trả lời cuối cùng ngắn gọn từ kết quả đã có."
                    )
                ],
            )
            return {"messages": [resp], "answer_text": extract_text(resp)}

        resp = _invoke_with_backoff(llm_with_tools, state["messages"])
        out: dict[str, Any] = {"messages": [resp]}
        if not getattr(resp, "tool_calls", None):
            out["answer_text"] = extract_text(resp)
        return out

    def route_after_agent(state: SubAgent2State) -> str:
        last_msg = state["messages"][-1]
        if isinstance(last_msg, AIMessage) and getattr(last_msg, "tool_calls", None):
            return "tools_node"
        return "fact_check_node"

    def run_tools_node(state: SubAgent2State, config: RunnableConfig) -> dict[str, Any]:
        last_ai = state["messages"][-1]
        calls = getattr(last_ai, "tool_calls", []) or []
        events = list(state.get("progress_events", []))
        for c in calls:
            cname = c.get("name", "")
            label_map = {
                "search_openmetadata": "Đang tra cứu OpenMetadata (bảng/cột & Business Glossary)...",
                "check_schema": "Đang chạy check_schema xác minh cột & chặn PII/Secret...",
                "dry_run_sql": "Đang kiểm thử cú pháp & Read-Only (dry_run_sql / EXPLAIN)...",
                "run_read_only_sql": "Đang chạy truy vấn Read-Only (LIMIT 50) trên Postgres...",
            }
            events = _emit_progress(events, label_map.get(cname, f"Đang gọi tool `{cname}`..."), config)

        tool_res = tool_node.invoke({"messages": state["messages"]}, config=config)
        new_msgs: list[BaseMessage] = tool_res.get("messages", [])

        trace = list(state.get("tool_trace", []))
        executed_sql = state.get("executed_sql", "")
        rows = list(state.get("rows", []))
        columns = list(state.get("columns", []))

        for idx, tm in enumerate(new_msgs):
            if isinstance(tm, ToolMessage):
                call_args = calls[idx].get("args", {}) if idx < len(calls) else {}
                parsed_out: Any = tm.content
                try:
                    parsed_out = json.loads(tm.content) if isinstance(tm.content, str) else tm.content
                except Exception:
                    pass
                trace.append(
                    {
                        "tool": tm.name,
                        "args": call_args,
                        "status": parsed_out.get("status") if isinstance(parsed_out, dict) else "RAW",
                    }
                )
                if tm.name == "run_read_only_sql" and isinstance(parsed_out, dict) and parsed_out.get("status") == "OK":
                    executed_sql = parsed_out.get("executed_sql", executed_sql)
                    rows = parsed_out.get("rows", [])
                    columns = parsed_out.get("columns", [])

        return {
            "messages": new_msgs,
            "tool_steps": state.get("tool_steps", 0) + 1,
            "tool_trace": trace,
            "executed_sql": executed_sql,
            "rows": rows,
            "columns": columns,
            "progress_events": events,
        }

    def fact_check_node(state: SubAgent2State, config: RunnableConfig) -> dict[str, Any]:
        answer = state.get("answer_text", "")
        rows = state.get("rows", [])
        events = _emit_progress(
            state.get("progress_events", []),
            "Đang chạy Fact-Check Guardrail đối chiếu 100% số liệu...",
            config,
        )

        # Case 4 / Security Refusal (no SQL executed)
        if not state.get("executed_sql"):
            refusal_hints = (
                "không lưu",
                "không có cột",
                "không được phép",
                "bảo mật",
                "pii",
                "secret",
                "từ chối",
                "chỉ đọc",
                "read-only",
                "không hỗ trợ",
            )
            is_refusal = any(h in answer.lower() for h in refusal_hints)
            return {
                "status": "completed",
                "data_available": not is_refusal,
                "fact_check_passed": True,
                "fact_check_reason": "No SQL executed (transparent refusal or metadata-only reply).",
                "progress_events": events,
            }

        fc = verify_numbers_against_data(
            answer_text=answer,
            ground_truth_data=rows,
            question=state["question"],
        )
        if fc["passed"]:
            return {
                "status": "completed",
                "data_available": True,
                "fact_check_passed": True,
                "fact_check_reason": fc["reason"],
                "progress_events": events,
            }

        return {
            "fact_check_passed": False,
            "fact_check_reason": fc["reason"],
            "progress_events": events,
        }

    def route_after_fact_check(state: SubAgent2State) -> str:
        if state.get("fact_check_passed"):
            return END
        if state.get("retry_count", 0) < 2:
            return "rewrite_node"
        return "fallback_node"

    def rewrite_node(state: SubAgent2State, config: RunnableConfig) -> dict[str, Any]:
        attempt = state.get("retry_count", 0) + 1
        events = _emit_progress(
            state.get("progress_events", []),
            f"Fact-Check phát hiện lệch số — yêu cầu LLM viết lại (lần {attempt}/2)...",
            config,
        )
        fix_prompt = (
            f"[FACT-CHECK GUARDRAIL FAILED]: {state.get('fact_check_reason')}.\n"
            f"Bảng kết quả gốc duy nhất từ Postgres (`DataPart`):\n"
            f"{json.dumps(state.get('rows', []), ensure_ascii=False)}\n\n"
            "Hãy viết lại câu trả lời tiếng Việt súc tích, CHỈ dùng đúng các con số xuất hiện nguyên vẹn "
            "trong bảng JSON trên (tuyệt đối không tự tính nhẩm thêm tỷ số/số ngoài bảng)."
        )
        resp = _invoke_with_backoff(llm, state["messages"] + [HumanMessage(content=fix_prompt)])
        new_text = extract_text(resp)
        return {
            "messages": [HumanMessage(content=fix_prompt), resp],
            "answer_text": new_text,
            "retry_count": attempt,
            "progress_events": events,
        }

    def fallback_node(state: SubAgent2State, config: RunnableConfig) -> dict[str, Any]:
        safe_text = format_deterministic_fallback(state.get("rows", []), state["service_id"])
        events = _emit_progress(
            state.get("progress_events", []),
            "Kích hoạt Fallback an toàn 100% từ DataPart (0% ảo giác số liệu).",
            config,
        )
        return {
            "status": "completed",
            "answer_text": safe_text,
            "fact_check_passed": True,
            "fact_check_reason": "Deterministic fallback rendered directly from Postgres rows.",
            "fallback_used": True,
            "progress_events": events,
        }

    graph = StateGraph(SubAgent2State)
    graph.add_node("rbac_gate", rbac_gate)
    graph.add_node("prepare_context", prepare_context)
    graph.add_node("agent_node", agent_node)
    graph.add_node("tools_node", run_tools_node)
    graph.add_node("fact_check_node", fact_check_node)
    graph.add_node("rewrite_node", rewrite_node)
    graph.add_node("fallback_node", fallback_node)

    graph.add_edge(START, "rbac_gate")
    graph.add_conditional_edges("rbac_gate", route_after_rbac, {END: END, "prepare_context": "prepare_context"})
    graph.add_edge("prepare_context", "agent_node")
    graph.add_conditional_edges(
        "agent_node", route_after_agent, {"tools_node": "tools_node", "fact_check_node": "fact_check_node"}
    )
    graph.add_edge("tools_node", "agent_node")
    graph.add_conditional_edges(
        "fact_check_node",
        route_after_fact_check,
        {END: END, "rewrite_node": "rewrite_node", "fallback_node": "fallback_node"},
    )
    graph.add_edge("rewrite_node", "fact_check_node")
    graph.add_edge("fallback_node", END)

    return graph.compile()


_COMPILED_GRAPH = None


def run_sub_agent_2(
    question: str,
    service_id: str,
    allowed_services: list[str],
    event_callback: Optional[Callable[[str], None]] = None,
) -> dict[str, Any]:
    """Public entrypoint for Host Orchestrator (Chặng 4) and standalone CLI/Tests."""
    global _COMPILED_GRAPH
    if _COMPILED_GRAPH is None:
        _COMPILED_GRAPH = build_sub_agent_2_graph()

    init_state: SubAgent2State = {
        "question": question,
        "service_id": service_id.strip().lower(),
        "messages": [],
        "status": "submitted",
        "data_available": True,
        "executed_sql": "",
        "rows": [],
        "columns": [],
        "answer_text": "",
        "fact_check_passed": False,
        "fact_check_reason": "",
        "retry_count": 0,
        "fallback_used": False,
        "tool_steps": 0,
        "tool_trace": [],
        "progress_events": [],
    }
    config: RunnableConfig = {
        "configurable": {
            "allowed_services": allowed_services,
            "event_callback": event_callback,
        }
    }
    final_state = _COMPILED_GRAPH.invoke(init_state, config=config)

    return {
        "status": final_state["status"],
        "service_id": final_state["service_id"],
        "data_available": final_state["data_available"],
        "text": final_state["answer_text"],
        "data": {
            "source": "adhoc_sql",
            "service_id": final_state["service_id"],
            "fact_check_passed": final_state["fact_check_passed"],
            "fact_check_reason": final_state["fact_check_reason"],
            "retry_count": final_state["retry_count"],
            "fallback_used": final_state["fallback_used"],
            "columns": final_state["columns"],
            "rows": final_state["rows"],
            "executed_sql": final_state["executed_sql"],
            "tool_trace": final_state["tool_trace"],
            "progress_events": final_state["progress_events"],
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Sub-agent 2 Text-to-SQL PA2 Interactive CLI")
    parser.add_argument("--service", required=True, choices=["vntaxi", "film"], help="Target service_id")
    parser.add_argument("--question", required=True, help="Vietnamese question to analyze")
    parser.add_argument(
        "--allowed",
        default="vntaxi,film",
        help="Comma-separated RBAC allowed_services (default: vntaxi,film)",
    )
    args = parser.parse_args()
    allowed_list = [s.strip() for s in args.allowed.split(",") if s.strip()]

    print(f"\n[USER] ({args.service}) {args.question}")
    print("-" * 76)
    res = run_sub_agent_2(
        question=args.question,
        service_id=args.service,
        allowed_services=allowed_list,
        event_callback=lambda ev: print(f"  [SSE] {ev}"),
    )
    print("-" * 76)
    print(f"[STATUS]      {res['status']} | data_available={res['data_available']} | fact_check={res['data']['fact_check_passed']}")
    print(f"[TOOLS USED]  {[t['tool'] + ':' + str(t['status']) for t in res['data']['tool_trace']]}")
    if res["data"]["executed_sql"]:
        print(f"[SQL]\n{res['data']['executed_sql']}\n")
    if res["data"]["rows"]:
        print(f"[ROWS ({len(res['data']['rows'])})] {json.dumps(res['data']['rows'][:5], ensure_ascii=False)}")
    print(f"\n[ANSWER]\n{res['text']}\n")


if __name__ == "__main__":
    main()
