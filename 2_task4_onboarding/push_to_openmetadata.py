"""Step 2.4: Push standardized metadata, PII/Secret tags, and Business Glossary to OpenMetadata.

Targets OpenMetadata v2.1.0 REST API (`OPENMETADATA_BASE_URL` in `.env`, default `http://localhost:8585/api/v1`).
Reads `2_task4_onboarding/output/standardized_metadata.json` produced by `standardize_agent.py`.
"""

from __future__ import annotations

import base64
import json
import os
from pathlib import Path
from typing import Any
from urllib.parse import quote

import requests
from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(REPO_ROOT / ".env")

BASE_URL = os.getenv("OPENMETADATA_BASE_URL", "http://localhost:8585/api/v1").rstrip("/")
OM_EMAIL = os.getenv("OPENMETADATA_EMAIL", "admin@open-metadata.org")
OM_PASSWORD = os.getenv("OPENMETADATA_PASSWORD", "admin")
OM_JWT_TOKEN = os.getenv("OPENMETADATA_JWT_TOKEN", "").strip()
SERVICE_NAME = os.getenv("OPENMETADATA_SERVICE_NAME", "vnpay_lakehouse")
DB_NAME = os.getenv("OPENMETADATA_DB_NAME", "vnpay_lakehouse")

STD_JSON_PATH = Path(__file__).resolve().parent / "output" / "standardized_metadata.json"


class OpenMetadataClient:
    def __init__(self, base_url: str) -> None:
        self.base_url = base_url
        self.session = requests.Session()
        self.token = self._authenticate()
        self.session.headers.update({"Authorization": f"Bearer {self.token}"})

    def _authenticate(self) -> str:
        if OM_JWT_TOKEN:
            return OM_JWT_TOKEN
        encoded_pwd = base64.b64encode(OM_PASSWORD.encode("utf-8")).decode("utf-8")
        resp = self.session.post(
            f"{self.base_url}/users/login",
            json={"email": OM_EMAIL, "password": encoded_pwd},
            timeout=15,
        )
        if resp.status_code != 200:
            raise RuntimeError(
                f"OpenMetadata login failed ({resp.status_code}): {resp.text[:300]}"
            )
        token = resp.json().get("accessToken")
        if not token:
            raise RuntimeError("OpenMetadata login succeeded but returned no accessToken.")
        return token

    def ensure_security_secret_tag(self) -> None:
        """Ensure Classification `Security` and Tag `Security.Secret` exist."""
        r_cls = self.session.post(
            f"{self.base_url}/classifications",
            json={
                "name": "Security",
                "displayName": "Security",
                "description": "Phân loại bảo mật dữ liệu VNPAY (mật khẩu, secret key, thông tin cấm AI truy xuất).",
                "mutuallyExclusive": False,
            },
            timeout=15,
        )
        if r_cls.status_code not in (200, 201, 409):
            print(f"  [WARN] Create classification Security: {r_cls.status_code} {r_cls.text[:200]}")

        r_tag = self.session.post(
            f"{self.base_url}/tags",
            json={
                "classification": "Security",
                "name": "Secret",
                "displayName": "Secret",
                "description": "Khóa bí mật / mật khẩu tích hợp hệ thống — CẤM TUYỆT ĐỐI AI Agent truy xuất (Hard Gate 100%).",
                "style": {"color": "#E53935"},
            },
            timeout=15,
        )
        if r_tag.status_code not in (200, 201, 409):
            print(f"  [WARN] Create tag Security.Secret: {r_tag.status_code} {r_tag.text[:200]}")
        else:
            print("[OK] Tag `Security.Secret` is ready on OpenMetadata.")

    def patch_entity(self, endpoint: str, entity_id: str, ops: list[dict[str, Any]]) -> bool:
        resp = self.session.patch(
            f"{self.base_url}/{endpoint}/{entity_id}",
            headers={"Content-Type": "application/json-patch+json"},
            data=json.dumps(ops, ensure_ascii=False).encode("utf-8"),
            timeout=20,
        )
        if resp.status_code not in (200, 201):
            print(f"  [WARN] PATCH {endpoint}/{entity_id} failed ({resp.status_code}): {resp.text[:250]}")
            return False
        return True

    def update_database_and_schemas(self, payload: dict[str, Any]) -> None:
        # Update Database description
        db_fqn = f"{SERVICE_NAME}.{DB_NAME}"
        r_db = self.session.get(
            f"{self.base_url}/databases/name/{quote(db_fqn, safe='')}", timeout=15
        )
        if r_db.status_code == 200:
            db_id = r_db.json()["id"]
            self.patch_entity(
                "databases",
                db_id,
                [{"op": "add", "path": "/description", "value": payload["database_description"]}],
            )
            print(f"[OK] Updated Database description: {db_fqn}")

        # Update Schema descriptions
        for schema_name, desc in payload["schema_descriptions"].items():
            schema_fqn = f"{SERVICE_NAME}.{DB_NAME}.{schema_name}"
            r_sc = self.session.get(
                f"{self.base_url}/databaseSchemas/name/{quote(schema_fqn, safe='')}", timeout=15
            )
            if r_sc.status_code == 200:
                sc_id = r_sc.json()["id"]
                self.patch_entity(
                    "databaseSchemas",
                    sc_id,
                    [{"op": "add", "path": "/description", "value": desc}],
                )
                print(f"[OK] Updated Schema description: {schema_fqn}")

    def update_tables_and_columns(self, payload: dict[str, Any]) -> tuple[int, int, int]:
        updated_tables = 0
        updated_columns = 0
        tagged_columns = 0

        for schema_name, tbl_map in payload["services"].items():
            for tbl_name, tbl_meta in tbl_map.items():
                fqn = f"{SERVICE_NAME}.{DB_NAME}.{schema_name}.{tbl_name}"
                resp = self.session.get(
                    f"{self.base_url}/tables/name/{quote(fqn, safe='')}",
                    params={"fields": "tags,columns"},
                    timeout=15,
                )
                if resp.status_code != 200:
                    print(f"  [SKIP] Table not found on OpenMetadata: {fqn} ({resp.status_code})")
                    continue

                om_table = resp.json()
                table_id = om_table["id"]
                om_cols = om_table.get("columns", [])
                std_col_lookup = {c["name"].lower(): c for c in tbl_meta["columns"]}

                ops: list[dict[str, Any]] = [
                    {"op": "add", "path": "/description", "value": tbl_meta["description"]}
                ]

                table_col_updates = 0
                table_tag_updates = 0

                for idx, om_col in enumerate(om_cols):
                    cname = om_col["name"].lower()
                    std_c = std_col_lookup.get(cname)
                    if not std_c:
                        continue

                    ops.append(
                        {
                            "op": "add",
                            "path": f"/columns/{idx}/description",
                            "value": std_c["description"],
                        }
                    )
                    table_col_updates += 1

                    if std_c.get("tags"):
                        tag_objs = [
                            {
                                "tagFQN": tag_fqn,
                                "source": "Classification",
                                "labelType": "Automated",
                                "state": "Confirmed",
                            }
                            for tag_fqn in std_c["tags"]
                        ]
                        ops.append(
                            {
                                "op": "add",
                                "path": f"/columns/{idx}/tags",
                                "value": tag_objs,
                            }
                        )
                        table_tag_updates += 1

                if self.patch_entity("tables", table_id, ops):
                    updated_tables += 1
                    updated_columns += table_col_updates
                    tagged_columns += table_tag_updates

        return updated_tables, updated_columns, tagged_columns

    def push_glossary(self, glossary_cfg: dict[str, Any]) -> int:
        g_name = glossary_cfg["name"]
        r_g = self.session.put(
            f"{self.base_url}/glossaries",
            json={
                "name": g_name,
                "displayName": glossary_cfg["displayName"],
                "description": glossary_cfg["description"],
            },
            timeout=15,
        )
        if r_g.status_code not in (200, 201):
            print(f"  [WARN] Upsert Glossary {g_name} failed ({r_g.status_code}): {r_g.text[:250]}")
            return 0
        print(f"[OK] Upserted Business Glossary: {g_name}")

        term_ok = 0
        for term in glossary_cfg["terms"]:
            r_t = self.session.put(
                f"{self.base_url}/glossaryTerms",
                json={
                    "glossary": g_name,
                    "name": term["name"],
                    "displayName": term["displayName"],
                    "description": term["description"],
                },
                timeout=15,
            )
            if r_t.status_code in (200, 201):
                term_ok += 1
            else:
                print(
                    f"  [WARN] Upsert GlossaryTerm {term['name']} failed "
                    f"({r_t.status_code}): {r_t.text[:200]}"
                )
        return term_ok


def main() -> None:
    if not STD_JSON_PATH.exists():
        raise FileNotFoundError(
            f"Missing {STD_JSON_PATH}. Run standardize_agent.py first."
        )

    payload = json.loads(STD_JSON_PATH.read_text(encoding="utf-8"))
    print(f"[INFO] Connecting to OpenMetadata at {BASE_URL} ...")
    client = OpenMetadataClient(BASE_URL)
    print("[OK] Authenticated with OpenMetadata REST API.")

    client.ensure_security_secret_tag()
    client.update_database_and_schemas(payload)
    tbl_cnt, col_cnt, tag_cnt = client.update_tables_and_columns(payload)
    term_cnt = client.push_glossary(payload["glossary"])

    print("=" * 72)
    print("[DONE] OpenMetadata Metadata Enrichment Complete!")
    print(f"       Tables updated         : {tbl_cnt}")
    print(f"       Columns described      : {col_cnt}")
    print(f"       PII/Secret cols tagged : {tag_cnt}")
    print(f"       Glossary terms synced  : {term_cnt}")
    print("=" * 72)


if __name__ == "__main__":
    main()
