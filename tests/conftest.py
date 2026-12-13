from pathlib import Path

import pytest

_SLOW_LIST = Path(__file__).with_name("slow_tests.txt")
_TIERS = ("all", "core", "slow")


def _slow_entries() -> frozenset[str]:
    if not _SLOW_LIST.exists():
        return frozenset()
    lines = _SLOW_LIST.read_text(encoding="utf-8").splitlines()
    return frozenset(line.strip() for line in lines if line.strip() and not line.startswith("#"))


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--test-tier",
        choices=_TIERS,
        default="all",
        help="core: skip tests listed in tests/slow_tests.txt; slow: run only those",
    )


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    slow = _slow_entries()
    for item in items:
        for group in ("unit", "contract", "integration"):
            if group in item.path.parts:
                item.add_marker(getattr(pytest.mark, group))
        node = item.nodeid
        if node.partition("::")[0] in slow or node in slow:
            item.add_marker(pytest.mark.slow)
    tier = config.getoption("--test-tier")
    if tier == "all":
        return
    want_slow = tier == "slow"
    kept = [item for item in items if (item.get_closest_marker("slow") is not None) == want_slow]
    dropped = [item for item in items if (item.get_closest_marker("slow") is not None) != want_slow]
    if dropped:
        config.hook.pytest_deselected(items=dropped)
        items[:] = kept
