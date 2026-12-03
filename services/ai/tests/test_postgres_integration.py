"""Database integration checks; require a disposable PostgreSQL target."""

from __future__ import annotations

import os
import json
import secrets
import uuid
from datetime import datetime, timezone
from pathlib import Path

import psycopg
import pytest
from psycopg.conninfo import make_conninfo
from psycopg.sql import Literal, SQL
from psycopg.types.json import Jsonb

pytestmark = pytest.mark.integration


class _FixedDimensionEmbedder:
    def __init__(self, dimensions: int) -> None:
        self.dimensions = dimensions

    async def embed_texts(self, texts: list[str]):
        from app.llm.base import EmbeddingResult

        return EmbeddingResult(
            vectors=[[0.01] * self.dimensions for _ in texts],
            dimensions=self.dimensions,
            model_id="synthetic-test-embedding",
            provider_mode="mock",
        )


def test_runtime_role_is_subject_to_rls() -> None:
    admin_dsn = os.getenv("TRUSTPAY_TEST_ADMIN_DSN")
    if not admin_dsn:
        pytest.skip("TRUSTPAY_TEST_ADMIN_DSN is not configured")

    suffix = uuid.uuid4().hex[:12]
    tenant_a = f"tp-tenant-a-{suffix}"
    tenant_b = f"tp-tenant-b-{suffix}"
    user_a = f"tp-user-a-{suffix}"
    user_b = f"tp-user-b-{suffix}"

    with psycopg.connect(admin_dsn, autocommit=True) as admin:
        try:
            admin.execute(
                "INSERT INTO public.tenants (id, slug, name) VALUES (%s, %s, %s), (%s, %s, %s)",
                (tenant_a, tenant_a, "Synthetic tenant A", tenant_b, tenant_b, "Synthetic tenant B"),
            )
            admin.execute(
                "INSERT INTO public.profiles (id, display_name) VALUES (%s, %s), (%s, %s)",
                (user_a, "Synthetic user A", user_b, "Synthetic user B"),
            )
            consented_at = datetime.now(timezone.utc)
            admin.execute(
                "INSERT INTO public.user_memories "
                "(id, tenant_id, user_id, scope, memory_key, memory_value, provenance, consent_recorded_at) "
                "VALUES (%s, %s, %s, 'preference', 'topic', %s, 'synthetic consent fixture', %s), "
                "(%s, %s, %s, 'preference', 'topic', %s, 'synthetic consent fixture', %s)",
                (
                    f"memory-a-{suffix}", tenant_a, user_a, Jsonb({"label": "A"}), consented_at,
                    f"memory-b-{suffix}", tenant_b, user_b, Jsonb({"label": "B"}), consented_at,
                ),
            )
            password = secrets.token_urlsafe(32)
            admin.execute(
                SQL("ALTER ROLE trustpay_runtime PASSWORD {}").format(Literal(password))
            )
            runtime_dsn = make_conninfo(
                admin_dsn, user="trustpay_runtime", password=password
            )

            with psycopg.connect(runtime_dsn) as runtime:
                identity = runtime.execute(
                    "SELECT session_user, current_user, rolsuper, rolbypassrls "
                    "FROM pg_roles JOIN (SELECT session_user, current_user) AS actors "
                    "ON pg_roles.rolname = actors.current_user"
                ).fetchone()
                assert identity == ("trustpay_runtime", "trustpay_runtime", False, False)
                runtime.commit()

                with runtime.transaction():
                    runtime.execute(
                        "SELECT set_config('app.current_tenant_id', %s, true)",
                        (tenant_a,),
                    )
                    runtime.execute(
                        "SELECT set_config('app.current_user_id', %s, true)",
                        (user_a,),
                    )
                    visible = runtime.execute(
                        "SELECT id FROM public.tenants WHERE id = ANY(%s) ORDER BY id",
                        ([tenant_a, tenant_b],),
                    ).fetchall()
                    assert visible == [(tenant_a,)]
                    memories = runtime.execute(
                        "SELECT tenant_id, user_id, memory_value FROM public.user_memories "
                        "WHERE id = ANY(%s)",
                        ([f"memory-a-{suffix}", f"memory-b-{suffix}"],),
                    ).fetchall()
                    assert memories == [(tenant_a, user_a, {"label": "A"})]

                with runtime.transaction():
                    runtime.execute(
                        "SELECT set_config('app.current_tenant_id', %s, true)",
                        (tenant_b,),
                    )
                    runtime.execute(
                        "SELECT set_config('app.current_user_id', %s, true)",
                        (user_b,),
                    )
                    visible = runtime.execute(
                        "SELECT id FROM public.tenants WHERE id = ANY(%s) ORDER BY id",
                        ([tenant_a, tenant_b],),
                    ).fetchall()
                    assert visible == [(tenant_b,)]
                    memories = runtime.execute(
                        "SELECT tenant_id, user_id, memory_value FROM public.user_memories "
                        "WHERE id = ANY(%s)",
                        ([f"memory-a-{suffix}", f"memory-b-{suffix}"],),
                    ).fetchall()
                    assert memories == [(tenant_b, user_b, {"label": "B"})]

                with runtime.transaction():
                    visible = runtime.execute(
                        "SELECT id FROM public.tenants WHERE id = ANY(%s) ORDER BY id",
                        ([tenant_a, tenant_b],),
                    ).fetchall()
                    assert visible == []
                    memories = runtime.execute(
                        "SELECT id FROM public.user_memories WHERE id = ANY(%s)",
                        ([f"memory-a-{suffix}", f"memory-b-{suffix}"],),
                    ).fetchall()
                    assert memories == []
        finally:
            admin.execute(
                "DO $$ BEGIN IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'trustpay_runtime') "
                "THEN EXECUTE 'ALTER ROLE trustpay_runtime PASSWORD NULL'; END IF; END $$"
            )
            admin.execute(
                "DELETE FROM public.tenants WHERE id = ANY(%s)",
                ([tenant_a, tenant_b],),
            )
            admin.execute(
                "DELETE FROM public.profiles WHERE id = ANY(%s)",
                ([user_a, user_b],),
            )


@pytest.mark.asyncio
async def test_ingest_version_rollback_pg(monkeypatch: pytest.MonkeyPatch) -> None:
    admin_dsn = os.getenv("TRUSTPAY_TEST_ADMIN_DSN")
    if not admin_dsn:
        pytest.skip("TRUSTPAY_TEST_ADMIN_DSN is not configured")

    from app.rag.ingestion import IngestionService
    from app.core.errors import ValidationAppError
    from app.storage.postgres_repo import PostgresRepository

    suffix = uuid.uuid4().hex[:12]
    tenant_id = f"tp-ingest-tenant-{suffix}"
    user_id = f"tp-ingest-user-{suffix}"
    doc_v1 = f"tp-ingest-v1-{suffix}"
    doc_v2 = f"tp-ingest-v2-{suffix}"

    with psycopg.connect(admin_dsn, autocommit=True) as admin:
        admin.execute(
            "INSERT INTO public.tenants (id, slug, name) VALUES (%s, %s, %s)",
            (tenant_id, tenant_id, "Synthetic ingestion tenant"),
        )
        admin.execute(
            "INSERT INTO public.profiles (id, display_name) VALUES (%s, %s)",
            (user_id, "Synthetic ingestion user"),
        )
        admin.execute(
            "INSERT INTO public.memberships (tenant_id, user_id, role, status) "
            "VALUES (%s, %s, 'merchant', 'active')",
            (tenant_id, user_id),
        )
        password = secrets.token_urlsafe(32)
        admin.execute(
            SQL("ALTER ROLE trustpay_runtime PASSWORD {}").format(Literal(password))
        )
        runtime_dsn = make_conninfo(
            admin_dsn, user="trustpay_runtime", password=password
        )

    repo = PostgresRepository(runtime_dsn, min_size=1, max_size=1)
    ingestor = IngestionService(repo, _FixedDimensionEmbedder(768))
    try:
        v1 = await ingestor.ingest_document(
            tenant_id=tenant_id,
            owner_id=user_id,
            doc_id=doc_v1,
            title="Synthetic policy v1",
            content="Synthetic policy says the retained warranty is six months.",
            source_uri=f"kb://{tenant_id}/policy",
            version=1,
        )
        assert v1.chunk_count > 0
        with psycopg.connect(admin_dsn) as admin:
            rows_before_reingest = admin.execute(
                "SELECT (SELECT count(*) FROM public.knowledge_documents WHERE tenant_id = %s), "
                "(SELECT count(*) FROM public.knowledge_chunks WHERE tenant_id = %s)",
                (tenant_id, tenant_id),
            ).fetchone()

        duplicate = await ingestor.ingest_document(
            tenant_id=tenant_id,
            owner_id=user_id,
            doc_id=doc_v1,
            title="Synthetic policy v1",
            content="Synthetic policy says the retained warranty is six months.",
            source_uri=f"kb://{tenant_id}/policy",
            version=1,
        )
        assert duplicate.skipped is True
        assert duplicate.chunk_count == 0
        with psycopg.connect(admin_dsn) as admin:
            rows_after_reingest = admin.execute(
                "SELECT (SELECT count(*) FROM public.knowledge_documents WHERE tenant_id = %s), "
                "(SELECT count(*) FROM public.knowledge_chunks WHERE tenant_id = %s)",
                (tenant_id, tenant_id),
            ).fetchone()
        assert rows_after_reingest == rows_before_reingest

        with pytest.raises(ValidationAppError, match="database requires 768"):
            await IngestionService(repo, _FixedDimensionEmbedder(767)).ingest_document(
                tenant_id=tenant_id,
                owner_id=user_id,
                doc_id=doc_v2,
                title="Synthetic policy v2 malformed embedding",
                content="Synthetic policy changes the retained warranty to twelve months.",
                source_uri=f"kb://{tenant_id}/policy",
                version=2,
            )

        write_chunks = repo._upsert_knowledge_chunks

        async def fail_after_chunk_write(cur, scoped_tenant, scoped_owner, scoped_doc, chunks):
            await write_chunks(cur, scoped_tenant, scoped_owner, scoped_doc, chunks)
            raise RuntimeError("synthetic chunk write failure")

        with monkeypatch.context() as patcher:
            patcher.setattr(repo, "_upsert_knowledge_chunks", fail_after_chunk_write)
            with pytest.raises(RuntimeError, match="synthetic chunk write failure"):
                await ingestor.ingest_document(
                    tenant_id=tenant_id,
                    owner_id=user_id,
                    doc_id=doc_v2,
                    title="Synthetic policy v2",
                    content="Synthetic policy changes the retained warranty to twelve months.",
                    source_uri=f"kb://{tenant_id}/policy",
                    version=2,
                )

        with psycopg.connect(admin_dsn) as admin:
            snapshot = admin.execute(
                "SELECT d.id, d.version, d.is_latest, count(c.id) "
                "FROM public.knowledge_documents d "
                "LEFT JOIN public.knowledge_chunks c ON c.document_id = d.id "
                "WHERE d.tenant_id = %s GROUP BY d.id ORDER BY d.version",
                (tenant_id,),
            ).fetchall()
        assert snapshot == [(doc_v1, 1, True, v1.chunk_count)]

        successful_v2 = await IngestionService(
            repo, _FixedDimensionEmbedder(768)
        ).ingest_document(
            tenant_id=tenant_id,
            owner_id=user_id,
            doc_id=doc_v2,
            title="Synthetic policy v2",
            content="Synthetic policy changes the retained warranty to twelve months.",
            source_uri=f"kb://{tenant_id}/policy",
            version=2,
        )
        assert successful_v2.superseded_doc_ids == [doc_v1]
        with psycopg.connect(admin_dsn) as admin:
            snapshot = admin.execute(
                "SELECT d.id, d.version, d.is_latest, count(c.id) "
                "FROM public.knowledge_documents d "
                "LEFT JOIN public.knowledge_chunks c ON c.document_id = d.id "
                "WHERE d.tenant_id = %s GROUP BY d.id ORDER BY d.version",
                (tenant_id,),
            ).fetchall()
        assert snapshot == [
            (doc_v1, 1, False, v1.chunk_count),
            (doc_v2, 2, True, successful_v2.chunk_count),
        ]
    finally:
        await repo.close()
        with psycopg.connect(admin_dsn, autocommit=True) as admin:
            admin.execute(
                "ALTER ROLE trustpay_runtime PASSWORD NULL"
            )
            admin.execute("DELETE FROM public.tenants WHERE id = %s", (tenant_id,))
            admin.execute("DELETE FROM public.profiles WHERE id = %s", (user_id,))


def test_supabase_sql_bootstrap_parity() -> None:
    admin_dsn = os.getenv("TRUSTPAY_TEST_ADMIN_DSN")
    if not admin_dsn:
        pytest.skip("TRUSTPAY_TEST_ADMIN_DSN is not configured")

    root = Path(__file__).resolve().parents[3]
    fixture = json.loads(
        (root / "packages/contracts/fixtures/worked_example.json").read_text(
            encoding="utf-8"
        )
    )
    seed_sql = (root / "supabase/seed.sql").read_text(encoding="utf-8")
    with psycopg.connect(admin_dsn, autocommit=True) as admin:
        admin.execute(seed_sql, prepare=False)
        seeded_counts = admin.execute(
            "SELECT (SELECT count(*) FROM public.tenants), "
            "(SELECT count(*) FROM public.profiles), "
            "(SELECT count(*) FROM public.products), "
            "(SELECT count(*) FROM public.quotes), "
            "(SELECT count(*) FROM public.knowledge_documents)"
        ).fetchone()
        admin.execute(seed_sql, prepare=False)
        assert admin.execute(
            "SELECT (SELECT count(*) FROM public.tenants), "
            "(SELECT count(*) FROM public.profiles), "
            "(SELECT count(*) FROM public.products), "
            "(SELECT count(*) FROM public.quotes), "
            "(SELECT count(*) FROM public.knowledge_documents)"
        ).fetchone() == seeded_counts
        objects = admin.execute(
            "SELECT to_regclass('public.tenants'), to_regclass('public.knowledge_chunks'), "
            "to_regclass('public.merchants'), to_regclass('public.products'), "
            "to_regclass('public.quotes'), to_regclass('public.orders'), "
            "to_regclass('public.v_m2_finance_summary')"
        ).fetchone()
        assert all(objects)
        assert admin.execute(
            "SELECT to_regclass('public.budgets'), to_regclass('public.ledger_entries')"
        ).fetchone() == (None, None)
        assert admin.execute(
            "SELECT count(*) FROM public.v_m2_finance_summary"
        ).fetchone() == (0,)

        tenants = admin.execute(
            "SELECT id FROM public.tenants WHERE id = ANY(%s) ORDER BY id",
            ([fixture["tenant_id"], "tenant-b"],),
        ).fetchall()
        assert tenants == [("tenant-a",), ("tenant-b",)]

        actual_quotes = admin.execute(
            "SELECT p.sku, p.name, q.merchant_id, q.unit_price_vnd, q.fee_vnd, q.total_vnd "
            "FROM public.quotes q JOIN public.products p ON p.id = q.product_id "
            "WHERE q.tenant_id = %s AND p.sku = ANY(%s) ORDER BY p.sku",
            (fixture["tenant_id"], [q["sku"] for q in fixture["quotes"]]),
        ).fetchall()

    expected_quotes = sorted(
        (
            quote["sku"],
            quote["product_name"],
            quote["merchant_ref"],
            quote["unit_price_vnd"],
            quote["fee_vnd"],
            quote["total_vnd"],
        )
        for quote in fixture["quotes"]
    )
    assert actual_quotes == expected_quotes
    budget = fixture["budget"]
    assert budget["available_vnd"] == (
        budget["budget_vnd"] - budget["spent_vnd"] - budget["reserved_vnd"]
    )


@pytest.mark.asyncio
async def test_pgvector_filters_scope_before_ranking() -> None:
    admin_dsn = os.getenv("TRUSTPAY_TEST_ADMIN_DSN")
    if not admin_dsn:
        pytest.skip("TRUSTPAY_TEST_ADMIN_DSN is not configured")

    from app.storage.postgres_repo import PostgresRepository

    suffix = uuid.uuid4().hex[:12]
    tenant_a, tenant_b = f"tp-vector-a-{suffix}", f"tp-vector-b-{suffix}"
    user_a, user_b = f"tp-vector-user-a-{suffix}", f"tp-vector-user-b-{suffix}"
    doc_a = f"tp-vector-private-a-{suffix}"
    doc_b = f"tp-vector-private-b-{suffix}"
    doc_stale = f"tp-vector-stale-a-{suffix}"
    doc_records = [
        (doc_a, tenant_a, user_a, True, f"kb://{tenant_a}/private-a", "Tenant A current private canary"),
        (doc_b, tenant_b, user_b, True, f"kb://{tenant_b}/private-b", "Tenant B private canary"),
        (doc_stale, tenant_a, user_a, False, f"kb://{tenant_a}/stale", "Tenant A stale private canary"),
    ]
    chunk_records = [
        (f"{doc_id}:chunk", doc_id, tenant_id, owner_id, is_latest, content)
        for doc_id, tenant_id, owner_id, is_latest, _, content in doc_records
    ]
    vector = "[" + ",".join(["1"] + ["0"] * 767) + "]"
    repo = None
    try:
        with psycopg.connect(admin_dsn, autocommit=True) as admin:
            admin.execute(
                "INSERT INTO public.tenants (id, slug, name) VALUES (%s, %s, %s), (%s, %s, %s)",
                (tenant_a, tenant_a, "Synthetic vector tenant A", tenant_b, tenant_b, "Synthetic vector tenant B"),
            )
            admin.execute(
                "INSERT INTO public.profiles (id, display_name) VALUES (%s, %s), (%s, %s)",
                (user_a, "Synthetic vector user A", user_b, "Synthetic vector user B"),
            )
            admin.execute(
                "INSERT INTO public.memberships (tenant_id, user_id, role, status) "
                "VALUES (%s, %s, 'personal', 'active'), (%s, %s, 'personal', 'active')",
                (tenant_a, user_a, tenant_b, user_b),
            )
            with admin.cursor() as cur:
                cur.executemany(
                    "INSERT INTO public.knowledge_documents "
                    "(id, tenant_id, owner_id, namespace, visibility, source_uri, source_type, "
                    "trust_class, title, content_hash, version, is_latest) "
                    "VALUES (%s, %s, %s, 'private_user', 'private', %s, 'markdown', "
                    "'TRUSTED_INTERNAL', %s, %s, 1, %s)",
                    [
                        (doc_id, tenant_id, owner_id, source_uri, title, f"sha256:{doc_id}", is_latest)
                        for doc_id, tenant_id, owner_id, is_latest, source_uri, title in doc_records
                    ],
                )
                cur.executemany(
                    "INSERT INTO public.knowledge_chunks "
                    "(id, document_id, tenant_id, owner_id, visibility, chunk_index, content, "
                    "content_hash, version, is_latest, embedding, embedding_model, embedding_dim) "
                    "VALUES (%s, %s, %s, %s, 'private', 0, %s, %s, 1, %s, %s::vector, "
                    "'synthetic-test-embedding', 768)",
                    [
                        (chunk_id, doc_id, tenant_id, owner_id, content, f"sha256:{chunk_id}", is_latest, vector)
                        for chunk_id, doc_id, tenant_id, owner_id, is_latest, content in chunk_records
                    ],
                )
            password = secrets.token_urlsafe(32)
            admin.execute(
                SQL("ALTER ROLE trustpay_runtime PASSWORD {}").format(Literal(password))
            )
            runtime_dsn = make_conninfo(
                admin_dsn, user="trustpay_runtime", password=password
            )

        repo = PostgresRepository(runtime_dsn, min_size=1, max_size=1)
        hits_a = await repo.search_knowledge_hybrid(
            tenant_a,
            user_a,
            query_text="private canary",
            query_embedding=[1.0] + [0.0] * 767,
            namespaces=["private_user"],
            include_public=False,
        )
        hits_b = await repo.search_knowledge_hybrid(
            tenant_b,
            user_b,
            query_text="private canary",
            query_embedding=[1.0] + [0.0] * 767,
            namespaces=["private_user"],
            include_public=False,
        )
        assert [hit.document_id for hit in hits_a] == [doc_a]
        assert [hit.document_id for hit in hits_b] == [doc_b]
        assert all(hit.tenant_id == tenant_a and hit.version == 1 for hit in hits_a)
        assert hits_a[0].source_uri == f"kb://{tenant_a}/private-a"
        assert hits_a[0].trust_class == "TRUSTED_INTERNAL"
    finally:
        if repo is not None:
            await repo.close()
        with psycopg.connect(admin_dsn, autocommit=True) as admin:
            admin.execute("ALTER ROLE trustpay_runtime PASSWORD NULL")
            admin.execute("DELETE FROM public.tenants WHERE id = ANY(%s)", ([tenant_a, tenant_b],))
            admin.execute("DELETE FROM public.profiles WHERE id = ANY(%s)", ([user_a, user_b],))


@pytest.mark.asyncio
async def test_pgvector_revision_filter_before_ranking() -> None:
    admin_dsn = os.getenv("TRUSTPAY_TEST_ADMIN_DSN")
    if not admin_dsn:
        pytest.skip("TRUSTPAY_TEST_ADMIN_DSN is not configured")

    from app.storage.postgres_repo import PostgresRepository

    suffix = uuid.uuid4().hex[:12]
    tenant_id, user_id = f"tp-revision-{suffix}", f"tp-revision-user-{suffix}"
    doc_real, doc_mock = f"tp-revision-real-{suffix}", f"tp-revision-mock-{suffix}"
    vector = "[" + ",".join(["1"] + ["0"] * 767) + "]"
    repo = None
    try:
        with psycopg.connect(admin_dsn, autocommit=True) as admin:
            admin.execute(
                "INSERT INTO public.tenants (id, slug, name) VALUES (%s, %s, %s)",
                (tenant_id, tenant_id, "Synthetic embedding-revision tenant"),
            )
            admin.execute(
                "INSERT INTO public.profiles (id, display_name) VALUES (%s, %s)",
                (user_id, "Synthetic embedding-revision user"),
            )
            admin.execute(
                "INSERT INTO public.memberships (tenant_id, user_id, role, status) "
                "VALUES (%s, %s, 'personal', 'active')",
                (tenant_id, user_id),
            )
            with admin.cursor() as cur:
                cur.executemany(
                    "INSERT INTO public.knowledge_documents "
                    "(id, tenant_id, owner_id, namespace, visibility, source_uri, source_type, "
                    "trust_class, title, content_hash, version, is_latest) "
                    "VALUES (%s, %s, %s, 'private_user', 'private', %s, 'markdown', "
                    "'TRUSTED_INTERNAL', %s, %s, 1, TRUE)",
                    [
                        (doc_real, tenant_id, user_id, f"kb://{tenant_id}/real", "Real embed", f"sha256:{doc_real}"),
                        (doc_mock, tenant_id, user_id, f"kb://{tenant_id}/mock", "Mock fallback", f"sha256:{doc_mock}"),
                    ],
                )
                cur.executemany(
                    "INSERT INTO public.knowledge_chunks "
                    "(id, document_id, tenant_id, owner_id, visibility, chunk_index, content, "
                    "content_hash, version, is_latest, embedding, embedding_model, embedding_dim) "
                    "VALUES (%s, %s, %s, %s, 'private', 0, 'revision canary policy', %s, 1, TRUE, "
                    "%s::vector, %s, 768)",
                    [
                        (f"{doc_real}:chunk", doc_real, tenant_id, user_id, f"sha256:{doc_real}", vector, "real:model-a"),
                        (f"{doc_mock}:chunk", doc_mock, tenant_id, user_id, f"sha256:{doc_mock}", vector, "mock:model-b"),
                    ],
                )
            password = secrets.token_urlsafe(32)
            admin.execute(
                SQL("ALTER ROLE trustpay_runtime PASSWORD {}").format(Literal(password))
            )
            runtime_dsn = make_conninfo(
                admin_dsn, user="trustpay_runtime", password=password
            )

        repo = PostgresRepository(runtime_dsn, min_size=1, max_size=1)
        matching_revision = await repo.search_knowledge_hybrid(
            tenant_id,
            user_id,
            query_text="revision canary",
            query_embedding=[1.0] + [0.0] * 767,
            embedding_revision="real:model-a",
            namespaces=["private_user"],
            include_public=False,
        )
        unknown_revision = await repo.search_knowledge_hybrid(
            tenant_id,
            user_id,
            query_text="revision canary",
            query_embedding=[1.0] + [0.0] * 767,
            embedding_revision="real:model-c",
            namespaces=["private_user"],
            include_public=False,
        )
        assert [hit.document_id for hit in matching_revision] == [doc_real]
        assert unknown_revision == []
    finally:
        if repo is not None:
            await repo.close()
        with psycopg.connect(admin_dsn, autocommit=True) as admin:
            admin.execute("ALTER ROLE trustpay_runtime PASSWORD NULL")
            admin.execute("DELETE FROM public.tenants WHERE id = %s", (tenant_id,))
            admin.execute("DELETE FROM public.profiles WHERE id = %s", (user_id,))


@pytest.mark.asyncio
async def test_postgres_fee_bound_and_stale_quote_blocks_confirm() -> None:
    admin_dsn = os.getenv("TRUSTPAY_TEST_ADMIN_DSN")
    if not admin_dsn:
        pytest.skip("TRUSTPAY_TEST_ADMIN_DSN is not configured")

    from app.storage.base import OrderItemInput, VersionConflictError
    from app.storage.postgres_repo import PostgresRepository

    suffix = uuid.uuid4().hex[:12]
    tenant_id = f"tp-commerce-{suffix}"
    buyer_id, owner_id = f"tp-buyer-{suffix}", f"tp-owner-{suffix}"
    merchant_id = f"tp-merchant-{suffix}"
    product_ids = [f"tp-product-one-{suffix}", f"tp-product-two-{suffix}"]
    repo = None
    try:
        with psycopg.connect(admin_dsn, autocommit=True) as admin:
            admin.execute(
                "INSERT INTO public.tenants (id, slug, name) VALUES (%s, %s, %s)",
                (tenant_id, tenant_id, "Synthetic commerce tenant"),
            )
            admin.execute(
                "INSERT INTO public.profiles (id, display_name) VALUES (%s, %s), (%s, %s)",
                (buyer_id, "Synthetic buyer", owner_id, "Synthetic merchant owner"),
            )
            admin.execute(
                "INSERT INTO public.memberships (tenant_id, user_id, role, status) "
                "VALUES (%s, %s, 'personal', 'active'), (%s, %s, 'merchant', 'active')",
                (tenant_id, buyer_id, tenant_id, owner_id),
            )
            admin.execute(
                "INSERT INTO public.merchants "
                "(id, tenant_id, owner_user_id, display_name, masked_account_ref) "
                "VALUES (%s, %s, %s, 'Synthetic shop', 'SYNTHETIC-***00')",
                (merchant_id, tenant_id, owner_id),
            )
            with admin.cursor() as cur:
                cur.executemany(
                    "INSERT INTO public.products "
                    "(id, tenant_id, merchant_id, sku, name, category, unit_price_vnd, fee_vnd, "
                    "stock_qty, source_uri, version) "
                    "VALUES (%s, %s, %s, %s, %s, 'synthetic', %s, %s, 3, %s, 1)",
                    [
                        (product_ids[0], tenant_id, merchant_id, "SYNTH-UNDER-CAP", "Under cap", 1_200_000, 30_000, "catalog://synthetic/under"),
                        (product_ids[1], tenant_id, merchant_id, "SYNTH-OVER-CAP", "Over cap", 1_450_000, 60_000, "catalog://synthetic/over"),
                    ],
                )
            password = secrets.token_urlsafe(32)
            admin.execute(
                SQL("ALTER ROLE trustpay_runtime PASSWORD {}").format(Literal(password))
            )
            runtime_dsn = make_conninfo(
                admin_dsn, user="trustpay_runtime", password=password
            )

        repo = PostgresRepository(runtime_dsn, min_size=1, max_size=1)
        quote_under = await repo.create_quote(tenant_id, buyer_id, "SYNTH-UNDER-CAP")
        quote_over = await repo.create_quote(tenant_id, buyer_id, "SYNTH-OVER-CAP")
        assert quote_under.total_vnd == 1_230_000
        assert quote_over.total_vnd == 1_510_000
        assert quote_over.total_vnd > 1_500_000

        with pytest.raises(VersionConflictError, match="quote"):
            await repo.create_order_draft(
                tenant_id,
                buyer_id,
                merchant_id,
                [OrderItemInput(product_id_or_sku="SYNTH-OVER-CAP")],
                quote_id=quote_under.id,
            )
        draft = await repo.create_order_draft(
            tenant_id,
            buyer_id,
            merchant_id,
            [OrderItemInput(product_id_or_sku="SYNTH-UNDER-CAP")],
            quote_id=quote_under.id,
        )
        with psycopg.connect(admin_dsn, autocommit=True) as admin:
            admin.execute(
                "UPDATE public.products SET version = 2, unit_price_vnd = unit_price_vnd + 1 "
                "WHERE id = %s",
                (product_ids[0],),
            )
        with pytest.raises(VersionConflictError, match="stale"):
            await repo.confirm_order(
                tenant_id, owner_id, draft.id, expected_version=draft.version
            )
    finally:
        if repo is not None:
            await repo.close()
        with psycopg.connect(admin_dsn, autocommit=True) as admin:
            admin.execute("ALTER ROLE trustpay_runtime PASSWORD NULL")
            admin.execute("DELETE FROM public.tenants WHERE id = %s", (tenant_id,))
            admin.execute(
                "DELETE FROM public.profiles WHERE id = ANY(%s)", ([buyer_id, owner_id],)
            )


@pytest.mark.asyncio
async def test_postgres_sales_confirm_is_owner_and_idempotent() -> None:
    admin_dsn = os.getenv("TRUSTPAY_TEST_ADMIN_DSN")
    if not admin_dsn:
        pytest.skip("TRUSTPAY_TEST_ADMIN_DSN is not configured")

    from app.storage.base import (
        ForbiddenTenantError,
        IdempotencyConflictError,
        OrderItemInput,
    )
    from app.storage.postgres_repo import PostgresRepository

    suffix = uuid.uuid4().hex[:12]
    tenant_id = f"tp-sales-{suffix}"
    buyer_id, owner_id = f"tp-sales-buyer-{suffix}", f"tp-sales-owner-{suffix}"
    merchant_id, product_id = f"tp-sales-merchant-{suffix}", f"tp-sales-product-{suffix}"
    repo = None
    try:
        with psycopg.connect(admin_dsn, autocommit=True) as admin:
            admin.execute(
                "INSERT INTO public.tenants (id, slug, name) VALUES (%s, %s, %s)",
                (tenant_id, tenant_id, "Synthetic sales tenant"),
            )
            admin.execute(
                "INSERT INTO public.profiles (id, display_name) VALUES (%s, %s), (%s, %s)",
                (buyer_id, "Synthetic sales buyer", owner_id, "Synthetic sales owner"),
            )
            admin.execute(
                "INSERT INTO public.memberships (tenant_id, user_id, role, status) "
                "VALUES (%s, %s, 'personal', 'active'), (%s, %s, 'merchant', 'active')",
                (tenant_id, buyer_id, tenant_id, owner_id),
            )
            admin.execute(
                "INSERT INTO public.merchants "
                "(id, tenant_id, owner_user_id, display_name, masked_account_ref) "
                "VALUES (%s, %s, %s, 'Synthetic sales shop', 'SYNTHETIC-***11')",
                (merchant_id, tenant_id, owner_id),
            )
            admin.execute(
                "INSERT INTO public.products "
                "(id, tenant_id, merchant_id, sku, name, category, unit_price_vnd, fee_vnd, "
                "stock_qty, source_uri) VALUES (%s, %s, %s, 'SALES-01', 'Synthetic item', "
                "'synthetic', 100000, 5000, 2, 'catalog://synthetic/sales')",
                (product_id, tenant_id, merchant_id),
            )
            password = secrets.token_urlsafe(32)
            admin.execute(
                SQL("ALTER ROLE trustpay_runtime PASSWORD {}").format(Literal(password))
            )
            runtime_dsn = make_conninfo(
                admin_dsn, user="trustpay_runtime", password=password
            )

        repo = PostgresRepository(runtime_dsn, min_size=1, max_size=1)
        quote = await repo.create_quote(tenant_id, buyer_id, "SALES-01")
        draft = await repo.create_order_draft(
            tenant_id,
            buyer_id,
            merchant_id,
            [OrderItemInput(product_id_or_sku="SALES-01")],
            quote_id=quote.id,
            idempotency_key=f"draft-{suffix}",
        )
        replayed_draft = await repo.create_order_draft(
            tenant_id,
            buyer_id,
            merchant_id,
            [OrderItemInput(product_id_or_sku="SALES-01")],
            quote_id=quote.id,
            idempotency_key=f"draft-{suffix}",
        )
        assert replayed_draft.id == draft.id
        with pytest.raises(IdempotencyConflictError):
            await repo.create_order_draft(
                tenant_id,
                buyer_id,
                merchant_id,
                [OrderItemInput(product_id_or_sku=product_id)],
                quote_id=quote.id,
                idempotency_key=f"draft-{suffix}",
            )
        with pytest.raises(ForbiddenTenantError, match="merchant owner"):
            await repo.confirm_order(tenant_id, buyer_id, draft.id, expected_version=1)

        confirmed = await repo.confirm_order(
            tenant_id,
            owner_id,
            draft.id,
            expected_version=1,
            idempotency_key=f"confirm-{suffix}",
        )
        replayed_confirmation = await repo.confirm_order(
            tenant_id,
            owner_id,
            draft.id,
            expected_version=1,
            idempotency_key=f"confirm-{suffix}",
        )
        assert confirmed.status == "CONFIRMED" and confirmed.version == 2
        assert replayed_confirmation.id == confirmed.id
        assert replayed_confirmation.version == confirmed.version
        with pytest.raises(IdempotencyConflictError):
            await repo.confirm_order(
                tenant_id,
                owner_id,
                draft.id,
                expected_version=2,
                idempotency_key=f"confirm-{suffix}",
            )
    finally:
        if repo is not None:
            await repo.close()
        with psycopg.connect(admin_dsn, autocommit=True) as admin:
            admin.execute("ALTER ROLE trustpay_runtime PASSWORD NULL")
            admin.execute("DELETE FROM public.tenants WHERE id = %s", (tenant_id,))
            admin.execute(
                "DELETE FROM public.profiles WHERE id = ANY(%s)", ([buyer_id, owner_id],)
            )


@pytest.mark.asyncio
async def test_postgres_finance_stub_never_estimates_empty_ledger() -> None:
    admin_dsn = os.getenv("TRUSTPAY_TEST_ADMIN_DSN")
    if not admin_dsn:
        pytest.skip("TRUSTPAY_TEST_ADMIN_DSN is not configured")

    from app.storage.postgres_repo import PostgresRepository

    suffix = uuid.uuid4().hex[:12]
    tenant_id, user_id = f"tp-finance-{suffix}", f"tp-finance-user-{suffix}"
    repo = None
    try:
        with psycopg.connect(admin_dsn, autocommit=True) as admin:
            admin.execute(
                "INSERT INTO public.tenants (id, slug, name) VALUES (%s, %s, %s)",
                (tenant_id, tenant_id, "Synthetic empty-finance tenant"),
            )
            admin.execute(
                "INSERT INTO public.profiles (id, display_name) VALUES (%s, %s)",
                (user_id, "Synthetic empty-finance user"),
            )
            admin.execute(
                "INSERT INTO public.memberships (tenant_id, user_id, role, status) "
                "VALUES (%s, %s, 'personal', 'active')",
                (tenant_id, user_id),
            )
            password = secrets.token_urlsafe(32)
            admin.execute(
                SQL("ALTER ROLE trustpay_runtime PASSWORD {}").format(Literal(password))
            )
            runtime_dsn = make_conninfo(
                admin_dsn, user="trustpay_runtime", password=password
            )

        repo = PostgresRepository(runtime_dsn, min_size=1, max_size=1)
        for month_key in ("2026-11", "2026-12"):
            summary = await repo.get_finance_summary(
                tenant_id, user_id, month_key=month_key
            )
            entries = await repo.list_ledger_entries(
                tenant_id, user_id, month_key=month_key
            )
            assert summary.is_empty is True
            assert summary.month_key == month_key
            assert (
                summary.budget_vnd,
                summary.spent_vnd,
                summary.reserved_vnd,
                summary.available_vnd,
                summary.per_tx_cap_vnd,
            ) == (0, 0, 0, 0, 0)
            assert entries == []
    finally:
        if repo is not None:
            await repo.close()
        with psycopg.connect(admin_dsn, autocommit=True) as admin:
            admin.execute("ALTER ROLE trustpay_runtime PASSWORD NULL")
            admin.execute("DELETE FROM public.tenants WHERE id = %s", (tenant_id,))
            admin.execute("DELETE FROM public.profiles WHERE id = %s", (user_id,))


@pytest.mark.asyncio
async def test_postgres_task_confirmation_and_paid_reminder_consent() -> None:
    admin_dsn = os.getenv("TRUSTPAY_TEST_ADMIN_DSN")
    if not admin_dsn:
        pytest.skip("TRUSTPAY_TEST_ADMIN_DSN is not configured")

    from app.core.contracts import RequestContext
    from app.storage.base import OrderItemInput, VersionConflictError
    from app.storage.postgres_repo import PostgresRepository
    from app.tools import personal_tools

    suffix = uuid.uuid4().hex[:12]
    tenant_id = f"tp-task-{suffix}"
    user_id, owner_id = f"tp-task-user-{suffix}", f"tp-task-owner-{suffix}"
    merchant_id, product_id = f"tp-task-merchant-{suffix}", f"tp-task-product-{suffix}"
    repo = None
    try:
        with psycopg.connect(admin_dsn, autocommit=True) as admin:
            admin.execute(
                "INSERT INTO public.tenants (id, slug, name) VALUES (%s, %s, %s)",
                (tenant_id, tenant_id, "Synthetic task tenant"),
            )
            admin.execute(
                "INSERT INTO public.profiles (id, display_name) VALUES (%s, %s), (%s, %s)",
                (user_id, "Synthetic task user", owner_id, "Synthetic task merchant"),
            )
            admin.execute(
                "INSERT INTO public.memberships (tenant_id, user_id, role, status) "
                "VALUES (%s, %s, 'personal', 'active'), (%s, %s, 'merchant', 'active')",
                (tenant_id, user_id, tenant_id, owner_id),
            )
            admin.execute(
                "INSERT INTO public.merchants "
                "(id, tenant_id, owner_user_id, display_name, masked_account_ref) "
                "VALUES (%s, %s, %s, 'Synthetic task shop', 'SYNTHETIC-***22')",
                (merchant_id, tenant_id, owner_id),
            )
            admin.execute(
                "INSERT INTO public.products "
                "(id, tenant_id, merchant_id, sku, name, category, unit_price_vnd, fee_vnd, "
                "stock_qty, source_uri) VALUES (%s, %s, %s, 'TASK-01', 'Synthetic task item', "
                "'synthetic', 100000, 5000, 2, 'catalog://synthetic/task')",
                (product_id, tenant_id, merchant_id),
            )
            password = secrets.token_urlsafe(32)
            admin.execute(
                SQL("ALTER ROLE trustpay_runtime PASSWORD {}").format(Literal(password))
            )
            runtime_dsn = make_conninfo(
                admin_dsn, user="trustpay_runtime", password=password
            )

        repo = PostgresRepository(runtime_dsn, min_size=1, max_size=1)
        ctx = RequestContext(
            request_id=f"req-{suffix}",
            tenant_id=tenant_id,
            user_id=user_id,
            session_id=f"session-{suffix}",
            role="personal",
        )
        task_draft = await personal_tools.draft_task(
            ctx,
            repo,
            "Synthetic delivery follow-up",
            due_at_iso="2026-12-03T09:00:00",
            idempotency_key=f"task-draft-{suffix}",
        )
        task_id = task_draft["task"]["id"]
        with pytest.raises(VersionConflictError):
            await personal_tools.confirm_task(ctx, repo, task_id, expected_version=2)
        confirmed = await personal_tools.confirm_task(
            ctx,
            repo,
            task_id,
            expected_version=1,
            idempotency_key=f"task-confirm-{suffix}",
        )
        replayed_task = await personal_tools.confirm_task(
            ctx,
            repo,
            task_id,
            expected_version=1,
            idempotency_key=f"task-confirm-{suffix}",
        )
        assert confirmed["task"]["status"] == "CONFIRMED"
        assert replayed_task["task"] == confirmed["task"]

        quote = await repo.create_quote(tenant_id, user_id, "TASK-01")
        order = await repo.create_order_draft(
            tenant_id,
            user_id,
            merchant_id,
            [OrderItemInput(product_id_or_sku="TASK-01")],
            quote_id=quote.id,
        )
        no_consent = await personal_tools.create_paid_order_reminder(
            ctx,
            repo,
            order.id,
            f"payment-{suffix}",
            due_at_iso="2026-12-03T09:00:00+07:00",
        )
        no_eta = await personal_tools.create_paid_order_reminder(
            ctx,
            repo,
            order.id,
            f"payment-{suffix}",
            consent_confirmed=True,
        )
        assert no_consent["status"] == "consent_required"
        assert no_eta["status"] == "clarify_required"
        assert (await repo.list_reminders(tenant_id, user_id)) == []

        reminder = await personal_tools.create_paid_order_reminder(
            ctx,
            repo,
            order.id,
            f"payment-{suffix}",
            due_at_iso="2026-12-03T09:00:00+07:00",
            consent_confirmed=True,
        )
        replayed_reminder = await personal_tools.create_paid_order_reminder(
            ctx,
            repo,
            order.id,
            f"payment-{suffix}",
            due_at_iso="2026-12-03T09:00:00+07:00",
            consent_confirmed=True,
        )
        assert reminder["status"] == "completed"
        assert replayed_reminder["reminder"]["id"] == reminder["reminder"]["id"]
        assert len(await repo.list_reminders(tenant_id, user_id)) == 1
    finally:
        if repo is not None:
            await repo.close()
        with psycopg.connect(admin_dsn, autocommit=True) as admin:
            admin.execute("ALTER ROLE trustpay_runtime PASSWORD NULL")
            admin.execute("DELETE FROM public.tenants WHERE id = %s", (tenant_id,))
            admin.execute(
                "DELETE FROM public.profiles WHERE id = ANY(%s)", ([user_id, owner_id],)
            )
