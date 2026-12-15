"""Centralized path definitions for the Analytics AI Hub monorepo."""

from __future__ import annotations

from pathlib import Path

# src/analytics_ai/paths.py -> parents[2] is repository root
REPO_ROOT = Path(__file__).resolve().parents[2]
SRC_DIR = REPO_ROOT / "src" / "analytics_ai"
WEB_DIR = SRC_DIR / "web"

INFRA_SQL_DIR = REPO_ROOT / "infra" / "postgres" / "init"
SERVICES_DIR = REPO_ROOT / "services"
KNOWLEDGE_DIR = REPO_ROOT / "knowledge"
DATA_SCHEMAS_DIR = REPO_ROOT / "data_schemas"
DOCS_DIR = REPO_ROOT / "docs"

RUNTIME_DIR = REPO_ROOT / ".runtime"
LOGS_DIR = RUNTIME_DIR / "logs"
CACHE_DIR = RUNTIME_DIR / "cache"
ONBOARDING_OUT_DIR = RUNTIME_DIR / "onboarding"
