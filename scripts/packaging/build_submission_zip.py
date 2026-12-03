"""Build clean MoMo Tech Contest 2026 source submission ZIP (strictly <= 100 MB, 0 secrets)."""

from __future__ import annotations

import re
import sys
import zipfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
DIST_DIR = REPO_ROOT / "dist"
OUTPUT_ZIP = DIST_DIR / "TRUSTPAY-AI-TD26-TEFAMP.zip"
MAX_ZIP_BYTES = 100 * 1024 * 1024

EXCLUDE_DIRS = {
    ".git",
    ".venv",
    "venv",
    "node_modules",
    ".next",
    "dist",
    "build",
    "out",
    ".turbo",
    "__pycache__",
    ".pytest_cache",
    ".ruff_cache",
    ".mypy_cache",
    "htmlcov",
    "playwright-report",
    "test-results",
    ".cache",
    "tmp",
}

EXCLUDE_FILES = {
    ".env",
    ".env.local",
    ".DS_Store",
    "Thumbs.db",
}

EXCLUDE_EXTS = {
    ".pyc",
    ".pyo",
    ".mp4",
    ".webm",
    ".db",
    ".sqlite",
    ".sqlite3",
    ".log",
    ".tsbuildinfo",
}

SECRET_PATTERNS = [
    re.compile(r"tvly-(?:dev|prod)-[A-Za-z0-9_-]{12,}"),
    re.compile(r"AIzaSy[0-9A-Za-z_-]{20,}"),
    re.compile(r"lsv2_pt_[A-Za-z0-9_-]{20,}"),
    re.compile(r"ts_[A-Za-z0-9_-]{20,}"),
    re.compile(r"sb_secret_[A-Za-z0-9_-]{12,}"),
]


def _should_exclude(rel_path: Path) -> bool:
    for part in rel_path.parts:
        if part in EXCLUDE_DIRS:
            return True
    name = rel_path.name
    if name in EXCLUDE_FILES or (name.startswith(".env.") and name != ".env.example"):
        return True
    if rel_path.suffix.lower() in EXCLUDE_EXTS:
        return True
    if rel_path.as_posix().startswith("data/uploads/"):
        return True
    return False


def _load_real_env_secrets() -> list[str]:
    env_path = REPO_ROOT / ".env"
    if not env_path.exists():
        return []
    example_path = REPO_ROOT / ".env.example"
    example_text = example_path.read_text(encoding="utf-8", errors="ignore") if example_path.exists() else ""
    secrets: list[str] = []
    for line in env_path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        val = v.strip().strip('"').strip("'")
        if (
            val
            and len(val) >= 16
            and val not in example_text
            and not any(
                marker in k.upper() for marker in ("URL", "MODE", "BACKEND", "MODEL", "DIM", "ENV", "HOURS")
            )
        ):
            secrets.append(val)
    return secrets


def build_zip() -> int:
    DIST_DIR.mkdir(parents=True, exist_ok=True)
    if OUTPUT_ZIP.exists():
        OUTPUT_ZIP.unlink()

    real_secrets = _load_real_env_secrets()
    files_added = 0
    leaked_secrets: list[str] = []

    with zipfile.ZipFile(OUTPUT_ZIP, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for path in sorted(REPO_ROOT.rglob("*")):
            if not path.is_file():
                continue
            rel = path.relative_to(REPO_ROOT)
            if _should_exclude(rel):
                continue

            if real_secrets and path.stat().st_size <= 2 * 1024 * 1024:
                try:
                    text = path.read_text(encoding="utf-8", errors="ignore")
                    if any(sec in text for sec in real_secrets):
                        leaked_secrets.append(rel.as_posix())
                except OSError:
                    pass

            zf.write(path, arcname=rel.as_posix())
            files_added += 1

    if leaked_secrets:
        OUTPUT_ZIP.unlink(missing_ok=True)
        print(f"ERROR: Secret pattern detected in files: {leaked_secrets}", file=sys.stderr)
        return 1

    size_bytes = OUTPUT_ZIP.stat().st_size
    size_mb = size_bytes / (1024 * 1024)
    with zipfile.ZipFile(OUTPUT_ZIP, "r") as zf:
        names = set(zf.namelist())
        if "README.md" not in names:
            print("ERROR: README.md missing at ZIP root!", file=sys.stderr)
            return 1
        if ".env" in names:
            print("ERROR: .env accidentally included in ZIP!", file=sys.stderr)
            return 1

    if size_bytes > MAX_ZIP_BYTES:
        print(f"ERROR: ZIP exceeds 100 MB limit ({size_mb:.2f} MB)", file=sys.stderr)
        return 1

    print(f"SUBMISSION_ZIP_OK path={OUTPUT_ZIP} files={files_added} size_mb={size_mb:.2f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(build_zip())
