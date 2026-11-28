"""Offline evaluation CLI for TrustPay AI (M1 + M2).

Usage:
    uv run --project services/ai python scripts/eval/run_eval.py
    uv run --project services/ai python scripts/eval/run_eval.py --output-report docs/testing/EVAL_REPORT.md
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]
_AI_DIR = _REPO_ROOT / "services" / "ai"
if str(_AI_DIR) not in sys.path:
    sys.path.insert(0, str(_AI_DIR))

from app.core.config import get_settings  # noqa: E402
from app.evaluation.langsmith_eval import (  # noqa: E402
    OfflineEvalRunner,
    build_redacted_trace_payload,
    render_eval_report_markdown,
)


async def _main_async(
    *,
    output_json: Path,
    output_report: Path,
) -> int:
    settings = get_settings()
    runner = OfflineEvalRunner(settings=settings)
    results = await runner.run_all()

    redacted_results = build_redacted_trace_payload(
        run_id="offline-eval-cli",
        inputs={"eval_dir": str(_REPO_ROOT / "data" / "eval")},
        outputs=results,
        metadata={"provider_mode": results["provider_mode"]},
    )["outputs"]

    output_json.parent.mkdir(parents=True, exist_ok=True)
    output_json.write_text(
        json.dumps(redacted_results, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    output_report.parent.mkdir(parents=True, exist_ok=True)
    report_md = render_eval_report_markdown(redacted_results)
    output_report.write_text(report_md, encoding="utf-8")

    print(json.dumps(redacted_results, indent=2, ensure_ascii=False))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Run TrustPay AI offline evaluation suites.")
    parser.add_argument(
        "--output-json",
        type=Path,
        default=_REPO_ROOT / "data" / "eval" / "latest_eval_results.json",
        help="Path to write measured JSON results.",
    )
    parser.add_argument(
        "--output-report",
        type=Path,
        default=_REPO_ROOT / "docs" / "testing" / "EVAL_REPORT.md",
        help="Path to write Markdown evaluation report.",
    )
    args = parser.parse_args()
    return asyncio.run(
        _main_async(
            output_json=args.output_json,
            output_report=args.output_report,
        )
    )


if __name__ == "__main__":
    raise SystemExit(main())
