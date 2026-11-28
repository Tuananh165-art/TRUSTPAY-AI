"""Seed verification & Postgres loader CLI for TrustPay AI (M1 + M2).

Usage:
    uv run python scripts/seed/seed_data.py
    uv run python scripts/seed/seed_data.py --mode memory --verify-only
    uv run python scripts/seed/seed_data.py --mode postgres
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any

_REPO_ROOT = Path(__file__).resolve().parents[2]
_AI_DIR = _REPO_ROOT / "services" / "ai"
if str(_AI_DIR) not in sys.path:
    sys.path.insert(0, str(_AI_DIR))

from app.core.config import get_settings  # noqa: E402
from app.storage.base import ForbiddenTenantError  # noqa: E402
from app.storage.memory_repo import MemoryRepository  # noqa: E402
from app.storage.postgres_repo import PostgresRepository  # noqa: E402


def _load_worked_example() -> dict[str, Any]:
    path = _REPO_ROOT / "packages" / "contracts" / "fixtures" / "worked_example.json"
    if not path.exists():
        raise FileNotFoundError(f"Missing worked_example fixture at {path}")
    return json.loads(path.read_text(encoding="utf-8"))


async def verify_memory_seed() -> dict[str, Any]:
    """Verify MemoryRepository seed parity against worked_example.json and Tenant A/B ACLs."""
    repo = MemoryRepository(seed=True)
    worked = _load_worked_example()

    summary_a = await repo.get_finance_summary("tenant-a", "user-a-personal")
    expected_budget = worked["budget"]
    assert summary_a.budget_vnd == expected_budget["budget_vnd"], "budget_vnd mismatch"
    assert summary_a.spent_vnd == expected_budget["spent_vnd"], "spent_vnd mismatch"
    assert summary_a.reserved_vnd == expected_budget["reserved_vnd"], "reserved_vnd mismatch"
    assert summary_a.available_vnd == expected_budget["available_vnd"], "available_vnd mismatch"
    assert summary_a.per_tx_cap_vnd == expected_budget["per_tx_cap_vnd"], "per_tx_cap_vnd mismatch"

    summary_empty = await repo.get_finance_summary("tenant-a", "user-a-empty")
    assert summary_empty.is_empty is True and summary_empty.budget_vnd == 0

    products_a = await repo.list_products("tenant-a")
    skus_a = {p.sku: p for p in products_a}
    for q in worked["quotes"]:
        sku = q["sku"]
        assert sku in skus_a, f"Missing SKU {sku} in Tenant A seed"
        assert skus_a[sku].unit_price_vnd == q["unit_price_vnd"]
        assert skus_a[sku].fee_vnd == q["fee_vnd"]
        assert skus_a[sku].total_vnd == q["total_vnd"]
    assert "MOUSE-01" in skus_a
    assert "SECRET-B-ITEM" not in skus_a

    products_b = await repo.list_products("tenant-b")
    assert [p.sku for p in products_b] == ["SECRET-B-ITEM"]

    # Cross-tenant ACL check
    cross_tenant_blocked = False
    try:
        await repo.get_product("tenant-a", "SECRET-B-ITEM")
    except ForbiddenTenantError:
        cross_tenant_blocked = True
    assert cross_tenant_blocked, "Cross-tenant product lookup must raise ForbiddenTenantError"

    hits_a = await repo.search_knowledge_hybrid(
        "tenant-a", "user-a-personal", query_text="TENANT_B_SECRET_CANARY"
    )
    assert not any("TENANT_B_SECRET_CANARY" in h.content for h in hits_a)

    return {
        "mode": "memory",
        "status": "verified",
        "tenants": ["tenant-a", "tenant-b"],
        "worked_example_match": True,
        "tenant_a_skus": sorted(skus_a.keys()),
        "tenant_b_skus": [p.sku for p in products_b],
        "budget_summary_a": {
            "budget_vnd": summary_a.budget_vnd,
            "spent_vnd": summary_a.spent_vnd,
            "reserved_vnd": summary_a.reserved_vnd,
            "available_vnd": summary_a.available_vnd,
            "per_tx_cap_vnd": summary_a.per_tx_cap_vnd,
        },
        "empty_ledger_persona_verified": summary_empty.is_empty,
        "cross_tenant_isolation_verified": cross_tenant_blocked,
    }


async def load_postgres_seed(database_url: str) -> dict[str, Any]:
    """Apply supabase/seed.sql and upsert seeded knowledge chunks into Postgres."""
    import psycopg

    seed_sql_path = _REPO_ROOT / "supabase" / "seed.sql"
    seed_sql = seed_sql_path.read_text(encoding="utf-8")
    async with await psycopg.AsyncConnection.connect(database_url) as conn:
        async with conn.transaction():
            await conn.execute(seed_sql)

    mem = MemoryRepository(seed=True)
    pg = PostgresRepository(database_url)
    await pg.open()
    try:
        chunks_loaded = 0
        for doc in mem._docs.values():
            await pg.upsert_knowledge_document(doc.tenant_id, doc.owner_id, doc)
            doc_chunks = [c for c in mem._chunks.values() if c.document_id == doc.id]
            if doc_chunks:
                chunks_loaded += await pg.upsert_knowledge_chunks(
                    doc.tenant_id, doc.owner_id, doc.id, doc_chunks
                )
    finally:
        await pg.close()

    return {
        "mode": "postgres",
        "status": "seeded",
        "seed_sql": str(seed_sql_path.relative_to(_REPO_ROOT)),
        "knowledge_chunks_upserted": chunks_loaded,
    }


async def _main_async(mode: str, verify_only: bool) -> int:
    settings = get_settings()
    resolved_mode = mode
    if resolved_mode == "auto":
        resolved_mode = (
            "postgres"
            if settings.STORAGE_BACKEND == "postgres" and settings.DATABASE_URL.strip()
            else "memory"
        )

    mem_report = await verify_memory_seed()
    if resolved_mode == "postgres" and not verify_only:
        if not settings.DATABASE_URL.strip():
            raise RuntimeError("DATABASE_URL is required for --mode postgres")
        pg_report = await load_postgres_seed(settings.DATABASE_URL)
        output = {"memory_verification": mem_report, "postgres_seed": pg_report}
    else:
        output = mem_report

    print(json.dumps(output, indent=2, ensure_ascii=False))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify and load TrustPay AI seed data.")
    parser.add_argument(
        "--mode",
        choices=["auto", "memory", "postgres"],
        default="auto",
        help="Target backend mode (default: auto based on STORAGE_BACKEND / DATABASE_URL).",
    )
    parser.add_argument(
        "--verify-only",
        action="store_true",
        help="Only run deterministic seed verification without writing to Postgres.",
    )
    args = parser.parse_args()
    return asyncio.run(_main_async(args.mode, args.verify_only))


if __name__ == "__main__":
    raise SystemExit(main())
