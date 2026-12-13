"""Run one test tier file by file, several files at a time.

Development aid only. Formal acceptance still uses ``scripts/verify.py``.

    uv run python scripts/run_test_tier.py            # core tier, 4 files at a time
    uv run python scripts/run_test_tier.py --jobs 2   # fewer at once on a busy machine
    uv run python scripts/run_test_tier.py --tier slow --jobs 1

Tests listed in ``tests/slow_tests.txt`` carry the ``slow`` marker. The core tier
is every offline test without it; the slow tier is the rest. Each file runs in
its own pytest process with ``--test-tier``, so ``addopts`` (socket block,
``-m 'not network'``) apply unchanged. The same works by hand:
``uv run pytest --test-tier=core``.
"""

import argparse
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TIERS = ("core", "slow")
NO_TESTS_COLLECTED = 5


@dataclass(frozen=True, slots=True)
class FileResult:
    path: str
    code: int
    seconds: float
    summary: str


def _test_files() -> list[str]:
    return sorted(p.relative_to(ROOT).as_posix() for p in (ROOT / "tests").rglob("test_*.py"))


def _run(path: str, tier: str) -> FileResult:
    started = time.monotonic()
    completed = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--test-tier", tier, path],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    lines = [line for line in completed.stdout.splitlines() if line.strip()]
    summary = lines[-1] if lines else completed.stderr.strip()[-200:]
    return FileResult(path, completed.returncode, time.monotonic() - started, summary)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tier", choices=TIERS, default="core")
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("paths", nargs="*", help="test files; default: all under tests/")
    args = parser.parse_args()
    paths: list[str] = args.paths or _test_files()
    started = time.monotonic()
    failed: list[FileResult] = []
    with ThreadPoolExecutor(max_workers=max(1, args.jobs)) as pool:
        futures = [pool.submit(_run, path, args.tier) for path in paths]
        for future in as_completed(futures):
            result = future.result()
            if result.code == NO_TESTS_COLLECTED:
                continue
            print(f"{result.seconds:8.1f}s  {result.path}  {result.summary}", flush=True)
            if result.code != 0:
                failed.append(result)
    print(f"\n{args.tier} tier: {len(paths)} files in {time.monotonic() - started:.0f}s")
    for result in failed:
        print(f"FAILED  {result.path}  {result.summary}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
