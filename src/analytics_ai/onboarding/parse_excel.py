"""Parse synthetic Excel schema workbooks (Film & CityTaxi) and align with physical Postgres DDL.

Reads 4 sample Excel workbooks from `data_schemas/` (auto-generated via
`data_schemas/generate_sample_schemas.py` if not already present):
  1. sample_film_v2_schema.xlsx -> Film V2 tables & columns (contains copy-paste Desc defects)
  2. sample_film_v1_schema.xlsx -> Film V1 legacy tables (FILM_QUERY, FILM_BOOK_TICKET_TYPE, FILM_BOOK_SEATS)
  3. sample_film_sync_sla.xlsx  -> Sync SLA / T-1 cutoff metadata
  4. sample_taxi_schema.xlsx    -> CityTaxi JSON-style schema (contains Desc defects & missing enum)

Outputs:
  .runtime/onboarding/parsed_raw_metadata.json
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import openpyxl

from analytics_ai.paths import DATA_SCHEMAS_DIR, INFRA_SQL_DIR as SEED_SQL_DIR, ONBOARDING_OUT_DIR as OUTPUT_DIR


def camel_to_snake(name: str) -> str:
    """Convert MongoDB camelCase / PascalCase field name to Postgres snake_case."""
    if name == "_id":
        return "id"
    s1 = re.sub(r"(.)([A-Z][a-z]+)", r"\1_\2", name)
    s2 = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", s1)
    return s2.lower().strip()


def parse_physical_ddl(sql_path: Path) -> dict[str, list[dict[str, str]]]:
    """Extract physical schema.table -> list of {name, data_type} from seed SQL DDL."""
    text = sql_path.read_text(encoding="utf-8")
    tables: dict[str, list[dict[str, str]]] = {}

    pattern = re.compile(
        r"CREATE\s+TABLE\s+([a-zA-Z0-9_]+\.[a-zA-Z0-9_]+)\s*\((.*?)\n\);",
        re.IGNORECASE | re.DOTALL,
    )
    for match in pattern.finditer(text):
        full_table = match.group(1).lower()
        body = match.group(2)
        cols: list[dict[str, str]] = []
        for raw_line in body.splitlines():
            line = raw_line.strip()
            if not line or line.startswith("--"):
                continue
            upper = line.upper()
            if upper.startswith(("CONSTRAINT ", "PRIMARY KEY", "UNIQUE ", "FOREIGN KEY", "CHECK ")):
                continue
            parts = line.rstrip(",").split()
            if len(parts) >= 2:
                col_name = parts[0].strip('"').lower()
                col_type = parts[1]
                cols.append({"name": col_name, "data_type": col_type})
        tables[full_table] = cols
    return tables


def parse_film_v2_excel(xlsx_path: Path) -> dict[str, dict[str, Any]]:
    """Parse `[Film] DB Structure V4.xlsx`."""
    wb = openpyxl.load_workbook(xlsx_path, data_only=True, read_only=True)
    parsed: dict[str, dict[str, Any]] = {}

    # Excel sheet name -> Postgres table name mapping
    table_alias = {
        "ORDER": "orders",
        "SESSION": "sessions",
    }

    for sheet_name in wb.sheetnames:
        ws = wb[sheet_name]
        rows = list(ws.iter_rows(values_only=True))
        if not rows:
            continue

        raw_table = sheet_name.strip()
        raw_desc = ""
        header_idx = None
        field_col = 1
        type_col = 3
        ref_field_col = 9
        ref_table_col = 10
        note_col = 11

        for idx, row in enumerate(rows[:15]):
            first = str(row[0]).strip() if row and row[0] is not None else ""
            second = str(row[1]).strip() if row and len(row) > 1 and row[1] is not None else ""
            if first.lower() == "table" and second:
                raw_table = second
            elif first.lower() == "desc" and second:
                raw_desc = second
            elif first.lower() in ("no.", "no"):
                header_idx = idx
                for c_idx, cell in enumerate(row):
                    label = str(cell).strip().lower() if cell is not None else ""
                    if label == "field":
                        field_col = c_idx
                    elif label == "type":
                        type_col = c_idx
                    elif label == "referenced field":
                        ref_field_col = c_idx
                    elif label == "referenced table":
                        ref_table_col = c_idx
                    elif label in ("note", "description", "desc"):
                        note_col = c_idx
                break

        pg_table = table_alias.get(raw_table.upper(), raw_table.lower())
        columns: dict[str, dict[str, Any]] = {}

        if header_idx is not None:
            for row in rows[header_idx + 1 :]:
                if not row or len(row) <= field_col:
                    continue
                fname = row[field_col]
                if fname is None or not str(fname).strip():
                    continue
                col_name = str(fname).strip().lower()
                col_type = str(row[type_col]).strip() if len(row) > type_col and row[type_col] else ""
                note = str(row[note_col]).strip() if len(row) > note_col and row[note_col] else ""
                ref_tbl = (
                    str(row[ref_table_col]).strip()
                    if len(row) > ref_table_col and row[ref_table_col]
                    else ""
                )
                ref_fld = (
                    str(row[ref_field_col]).strip()
                    if len(row) > ref_field_col and row[ref_field_col]
                    else ""
                )
                columns[col_name] = {
                    "raw_name": str(fname).strip(),
                    "raw_type": col_type,
                    "raw_desc": note,
                    "referenced_table": ref_tbl,
                    "referenced_field": ref_fld,
                }

        parsed[pg_table] = {
            "source_file": xlsx_path.name,
            "excel_sheet": sheet_name,
            "excel_table_name": raw_table,
            "raw_table_desc": raw_desc,
            "columns": columns,
        }

    wb.close()
    return parsed


def parse_film_v1_excel(xlsx_path: Path) -> dict[str, dict[str, Any]]:
    """Parse `Film service-Database-Description.xlsx` for Film V1 legacy tables."""
    wb = openpyxl.load_workbook(xlsx_path, data_only=True, read_only=True)
    table_descs: dict[str, str] = {}

    if "Tables" in wb.sheetnames:
        for idx, row in enumerate(wb["Tables"].iter_rows(values_only=True)):
            if idx == 0 or not row or len(row) < 3:
                continue
            tname = str(row[1]).strip() if row[1] else ""
            tdesc = str(row[2]).strip() if row[2] else ""
            if tname:
                table_descs[tname.lower()] = tdesc

    parsed: dict[str, dict[str, Any]] = {}
    for sheet_name in wb.sheetnames:
        if sheet_name.strip().lower() in ("erd", "tables"):
            continue
        ws = wb[sheet_name]
        rows = list(ws.iter_rows(values_only=True))
        if not rows:
            continue
        pg_table = sheet_name.strip().lower()
        columns: dict[str, dict[str, Any]] = {}
        for idx, row in enumerate(rows):
            if idx == 0 or not row or not row[0]:
                continue
            cname = str(row[0]).strip()
            if cname.lower() == "column name":
                continue
            ctype = str(row[1]).strip() if len(row) > 1 and row[1] else ""
            cdesc = str(row[3]).strip() if len(row) > 3 and row[3] else ""
            columns[cname.lower()] = {
                "raw_name": cname,
                "raw_type": ctype,
                "raw_desc": cdesc,
            }
        parsed[pg_table] = {
            "source_file": xlsx_path.name,
            "excel_sheet": sheet_name.strip(),
            "excel_table_name": sheet_name.strip(),
            "raw_table_desc": table_descs.get(pg_table, ""),
            "columns": columns,
        }

    wb.close()
    return parsed


def parse_film_landing_excel(xlsx_path: Path) -> dict[str, dict[str, str]]:
    """Parse `20220608_Yêu cầu đồng bộ dữ liệu Film qua Landing.xlsx` sync metadata."""
    wb = openpyxl.load_workbook(xlsx_path, data_only=True, read_only=True)
    sync_info: dict[str, dict[str, str]] = {}
    if "DB_Landing_Request" in wb.sheetnames:
        for idx, row in enumerate(wb["DB_Landing_Request"].iter_rows(values_only=True)):
            if idx < 3 or not row or len(row) < 7 or not row[1]:
                continue
            tname = str(row[1]).strip().lower()
            sync_info[tname] = {
                "table_group": str(row[2]).strip() if row[2] else "",
                "sync_frequency": str(row[5]).strip() if row[5] else "",
                "time_column": str(row[6]).strip() if row[6] else "",
                "cutoff_policy": str(row[7]).strip() if len(row) > 7 and row[7] else "",
            }
    wb.close()
    return sync_info


def parse_taxi_excel(xlsx_path: Path) -> dict[str, dict[str, Any]]:
    """Parse `20220526_CityTaxi Database Schema.xlsx` (MongoDB JSON-sample + Desc columns)."""
    wb = openpyxl.load_workbook(xlsx_path, data_only=True, read_only=True)
    table_descs: dict[str, str] = {}

    if "Danh sách bảng dữ liệu" in wb.sheetnames:
        for idx, row in enumerate(wb["Danh sách bảng dữ liệu"].iter_rows(values_only=True)):
            if idx == 0 or not row or not row[0]:
                continue
            tname = str(row[0]).strip().lower()
            tdesc = str(row[1]).strip() if len(row) > 1 and row[1] else ""
            table_descs[tname] = tdesc

    key_pattern = re.compile(r'^\s*"([A-Za-z0-9_]+)"\s*:\s*(.*)$')
    parsed: dict[str, dict[str, Any]] = {}

    for sheet_name in wb.sheetnames:
        if sheet_name == "Danh sách bảng dữ liệu":
            continue
        ws = wb[sheet_name]
        pg_table = sheet_name.strip().lower()
        columns: dict[str, dict[str, Any]] = {}
        last_col: str | None = None

        for idx, row in enumerate(ws.iter_rows(values_only=True)):
            if idx == 0 or not row:
                continue
            col0 = str(row[0]) if row[0] is not None else ""
            col1 = str(row[1]).strip() if len(row) > 1 and row[1] is not None else ""

            m = key_pattern.match(col0)
            if m:
                raw_key = m.group(1)
                sample_val = m.group(2).strip().rstrip(",")
                snake_key = camel_to_snake(raw_key)
                # Keep top-level occurrence if repeated inside nested sub-documents
                if snake_key not in columns:
                    columns[snake_key] = {
                        "raw_name": raw_key,
                        "sample_value": sample_val[:80],
                        "raw_desc": col1,
                    }
                elif col1 and not columns[snake_key]["raw_desc"]:
                    columns[snake_key]["raw_desc"] = col1
                last_col = snake_key
            elif col1 and last_col and last_col in columns:
                # Continuation description line
                existing = columns[last_col]["raw_desc"]
                columns[last_col]["raw_desc"] = f"{existing}\n{col1}".strip() if existing else col1

        parsed[pg_table] = {
            "source_file": xlsx_path.name,
            "excel_sheet": sheet_name.strip(),
            "excel_table_name": sheet_name.strip(),
            "raw_table_desc": table_descs.get(pg_table, ""),
            "columns": columns,
        }

    wb.close()
    return parsed


def build_aligned_metadata() -> dict[str, Any]:
    """Combine all 4 Excel files and align with exact physical Postgres DDL tables."""
    film_ddl = parse_physical_ddl(SEED_SQL_DIR / "01_schema_film.sql")
    taxi_ddl = parse_physical_ddl(SEED_SQL_DIR / "02_schema_taxi.sql")
    agent_bi_ddl = parse_physical_ddl(SEED_SQL_DIR / "03_schema_agent_bi.sql")

    film_v2_path = DATA_SCHEMAS_DIR / "sample_film_v2_schema.xlsx"
    film_v1_path = DATA_SCHEMAS_DIR / "sample_film_v1_schema.xlsx"
    film_sync_path = DATA_SCHEMAS_DIR / "sample_film_sync_sla.xlsx"
    taxi_path = DATA_SCHEMAS_DIR / "sample_taxi_schema.xlsx"

    if not all(p.exists() for p in (film_v2_path, film_v1_path, film_sync_path, taxi_path)):
        import importlib.util

        spec = importlib.util.spec_from_file_location(
            "generate_sample_schemas", DATA_SCHEMAS_DIR / "generate_sample_schemas.py"
        )
        if spec and spec.loader:
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            mod.generate_all()

    film_v2_raw = parse_film_v2_excel(film_v2_path)
    film_v1_raw = parse_film_v1_excel(film_v1_path)
    film_landing = parse_film_landing_excel(film_sync_path)
    taxi_raw = parse_taxi_excel(taxi_path)

    # Also capture extra Excel-only sheets with known copy-paste errors (for audit completeness)
    film_excel_audit_sheets = {
        k: {
            "excel_table_name": v["excel_table_name"],
            "raw_table_desc": v["raw_table_desc"],
        }
        for k, v in film_v2_raw.items()
        if "schedule" in v["raw_table_desc"].lower()
        or "lịch sử cập nhật" in v["raw_table_desc"].lower()
        or "cocession" in v["raw_table_desc"].lower()
    }

    aligned_services: dict[str, dict[str, Any]] = {"film": {}, "taxi": {}, "agent_bi": {}}

    # Align Film physical tables (25 tables)
    for full_name, ddl_cols in film_ddl.items():
        _, tbl = full_name.split(".")
        excel_src = film_v2_raw.get(tbl) or film_v1_raw.get(tbl) or {}
        excel_cols = excel_src.get("columns", {})
        cols_out = []
        for c in ddl_cols:
            cname = c["name"]
            ex_c = excel_cols.get(cname, {})
            cols_out.append(
                {
                    "name": cname,
                    "data_type": c["data_type"],
                    "raw_excel_name": ex_c.get("raw_name", cname.upper()),
                    "raw_desc": ex_c.get("raw_desc", ""),
                    "referenced_table": ex_c.get("referenced_table", ""),
                    "referenced_field": ex_c.get("referenced_field", ""),
                }
            )
        aligned_services["film"][tbl] = {
            "schema": "film",
            "table": tbl,
            "source_file": excel_src.get("source_file", "01_schema_film.sql"),
            "excel_table_name": excel_src.get("excel_table_name", tbl.upper()),
            "raw_table_desc": excel_src.get("raw_table_desc", ""),
            "landing_sync": film_landing.get(tbl, {}),
            "columns": cols_out,
        }

    # Align CityTaxi physical tables (8 tables)
    for full_name, ddl_cols in taxi_ddl.items():
        _, tbl = full_name.split(".")
        excel_src = taxi_raw.get(tbl) or {}
        excel_cols = excel_src.get("columns", {})
        cols_out = []
        for c in ddl_cols:
            cname = c["name"]
            ex_c = excel_cols.get(cname, {})
            cols_out.append(
                {
                    "name": cname,
                    "data_type": c["data_type"],
                    "raw_excel_name": ex_c.get("raw_name", cname),
                    "raw_desc": ex_c.get("raw_desc", ""),
                    "sample_value": ex_c.get("sample_value", ""),
                }
            )
        aligned_services["taxi"][tbl] = {
            "schema": "taxi",
            "table": tbl,
            "source_file": excel_src.get("source_file", "02_schema_taxi.sql"),
            "excel_table_name": excel_src.get("excel_table_name", tbl),
            "raw_table_desc": excel_src.get("raw_table_desc", ""),
            "columns": cols_out,
        }

    # Align agent_bi physical tables (2 tables)
    for full_name, ddl_cols in agent_bi_ddl.items():
        _, tbl = full_name.split(".")
        aligned_services["agent_bi"][tbl] = {
            "schema": "agent_bi",
            "table": tbl,
            "source_file": "03_schema_agent_bi.sql",
            "excel_table_name": tbl,
            "raw_table_desc": "",
            "columns": [
                {"name": c["name"], "data_type": c["data_type"], "raw_desc": ""}
                for c in ddl_cols
            ],
        }

    return {
        "summary": {
            "film_tables": len(aligned_services["film"]),
            "taxi_tables": len(aligned_services["taxi"]),
            "agent_bi_tables": len(aligned_services["agent_bi"]),
            "film_excel_suspect_desc_sheets": film_excel_audit_sheets,
            "taxi_booking_places_payment_method_raw": (
                taxi_raw.get("booking_places", {})
                .get("columns", {})
                .get("payment_method", {})
                .get("raw_desc", "")
            ),
        },
        "services": aligned_services,
    }


def main() -> None:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    result = build_aligned_metadata()
    out_file = OUTPUT_DIR / "parsed_raw_metadata.json"
    out_file.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")

    s = result["summary"]
    print(f"[OK] Parsed raw Excel metadata -> {out_file}")
    print(
        f"     Physical tables aligned: film={s['film_tables']}, "
        f"taxi={s['taxi_tables']}, agent_bi={s['agent_bi_tables']}"
    )
    print(
        f"     Detected suspect copy-paste table descriptions in Film V4 Excel: "
        f"{len(s['film_excel_suspect_desc_sheets'])} sheets"
    )
    for k, v in s["film_excel_suspect_desc_sheets"].items():
        print(f"       - {v['excel_table_name']}: \"{v['raw_table_desc']}\"")
    print(
        f"     Extracted CityTaxi booking_places.paymentMethod enum: "
        f"{repr(s['taxi_booking_places_payment_method_raw'])}"
    )

    # Spot-check known raw column bugs extracted directly from Excel
    spot_checks = [
        ("film", "pre_order", "bank_name"),
        ("film", "pre_order", "cinema_address"),
        ("film", "notify_sms", "content"),
        ("film", "notify_ott", "content"),
        ("taxi", "trips", "paid_time"),
        ("taxi", "trips", "payment_method"),
        ("taxi", "booking_places", "trip_id"),
        ("taxi", "booking_places", "merchant_id"),
    ]
    print("     Spot-check raw Excel column descriptions:")
    for svc, tbl, col in spot_checks:
        cols = result["services"][svc][tbl]["columns"]
        found = next((c for c in cols if c["name"] == col), {})
        print(f"       - {svc}.{tbl}.{col}: {repr(found.get('raw_desc', ''))}")


if __name__ == "__main__":
    main()
