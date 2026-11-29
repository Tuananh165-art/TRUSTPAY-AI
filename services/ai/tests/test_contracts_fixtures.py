"""Contract schema & fixture validation + integer VND invariant tests."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.core.contracts import (
    PaymentProposal,
    PaymentStatus,
    QuoteSnapshot,
    RequestContext,
    compute_canonical_terms_hash,
    validate_against_schema,
)
from app.core.money import MAX_SAFE_VND, validate_vnd

_REPO_ROOT = Path(__file__).resolve().parents[3]
_FIXTURES_DIR = _REPO_ROOT / "packages" / "contracts" / "fixtures"
_SCHEMAS_DIR = _REPO_ROOT / "packages" / "contracts" / "schemas"

_FIXTURE_SCHEMA_MAP: dict[str, str] = {
    "valid_proposal.json": "payment_proposal",
    "stale_proposal.json": "payment_proposal",
    "denied_proposal.json": "payment_proposal",
    "pending_payment.json": "payment_status",
    "unknown_payment.json": "payment_status",
    "paid_payment.json": "payment_status",
    "sales_a2a_quote.json": "quote_snapshot",
    "tenant_a_context.json": "request_context",
    "tenant_b_context.json": "request_context",
}


def test_all_contract_schemas_present() -> None:
    expected_schemas = {
        "agent_result",
        "approval",
        "error_envelope",
        "evidence_ref",
        "guardian_decision",
        "payment_proposal",
        "payment_status",
        "quote_snapshot",
        "request_context",
        "sse_event",
    }
    present = {p.name.removesuffix(".schema.json") for p in _SCHEMAS_DIR.glob("*.schema.json")}
    assert expected_schemas.issubset(present)


def test_every_fixture_file_validated() -> None:
    fixture_files = sorted(p.name for p in _FIXTURES_DIR.glob("*.json"))
    assert len(fixture_files) == 10

    for filename in fixture_files:
        payload = json.loads((_FIXTURES_DIR / filename).read_text(encoding="utf-8"))
        if filename == "worked_example.json":
            assert payload["tenant_id"] == "tenant-a"
            assert payload["user_id"] == "user-a-personal"
            assert payload["currency"] == "VND"
            b = payload["budget"]
            assert b["budget_vnd"] == 3_000_000
            assert b["spent_vnd"] == 600_000
            assert b["reserved_vnd"] == 100_000
            assert b["available_vnd"] == 2_300_000
            assert b["per_tx_cap_vnd"] == 1_500_000
            for q in payload["quotes"]:
                assert validate_vnd(q["unit_price_vnd"]) + validate_vnd(q["fee_vnd"]) == validate_vnd(q["total_vnd"])
            continue

        schema_name = _FIXTURE_SCHEMA_MAP[filename]
        validate_against_schema(payload, schema_name)

        if schema_name == "payment_proposal":
            PaymentProposal.model_validate(payload)
        elif schema_name == "payment_status":
            PaymentStatus.model_validate(payload)
        elif schema_name == "quote_snapshot":
            QuoteSnapshot.model_validate(payload)
        elif schema_name == "request_context":
            RequestContext.model_validate(payload)


@pytest.mark.parametrize(
    "bad_amount",
    [
        1230000.5,
        1230000.0,
        -1,
        True,
        False,
        MAX_SAFE_VND + 1,
        "1230000.5",
        None,
    ],
)
def test_integer_vnd_rejects_floats_negatives_bools_and_overflow(bad_amount: object) -> None:
    with pytest.raises((ValueError, TypeError)):
        validate_vnd(bad_amount)

    with pytest.raises((ValidationError, ValueError, TypeError)):
        PaymentStatus(
            payment_id="pay-bad-1",
            proposal_id="prop-bad-1",
            order_ref="ord-bad-1",
            state="AUTHORIZED",
            provider_mode="mock",
            amount_vnd=bad_amount,  # type: ignore[arg-type]
            currency="VND",
            updated_at="2026-11-28T10:00:00Z",
        )


def test_canonical_terms_hash_sensitivity() -> None:
    base_kwargs = dict(
        proposal_id="prop-hash-1",
        version=1,
        user_ref="user-a-personal",
        tenant_ref="tenant-a",
        order_ref="ord-1",
        merchant_ref="merchant-a-techshop",
        quote_ref="quote-1",
        quote_version=1,
        items=[
            {
                "sku": "KB-MECH-01",
                "name": "Keychron K2",
                "quantity": 1,
                "unit_price_vnd": 1_200_000,
                "line_total_vnd": 1_200_000,
            }
        ],
        subtotal_vnd=1_200_000,
        fee_vnd=30_000,
        total_vnd=1_230_000,
        expires_at="2026-12-31T16:59:59Z",
    )
    h1 = compute_canonical_terms_hash(**base_kwargs)  # type: ignore[arg-type]
    h_tampered = compute_canonical_terms_hash(
        **{**base_kwargs, "total_vnd": 1_230_001}  # type: ignore[arg-type]
    )
    assert h1 != h_tampered
