"""ADR-153: the rule of ``test_no_concrete_provider_implementations_were_added`` (the Phase 1
guards) for the web source, whose one operation has a name that guard does not know.

The rule allows a provider's operations in a Protocol and in the shared search base only.
Providers that take ``search`` from that base pass. The model provider and a few wrappers do
not, so the guard fails on main already. The web source breaks the rule too, and these tests
do not say otherwise. They hold the break to this one class with an ``ask``, behind a port."""

import ast
import inspect
from pathlib import Path

from novelty_harness.ports.web import WebSearch
from novelty_harness.providers.deepseek_web import DeepSeekWebSource

SOURCE = Path(__file__).resolve().parents[2] / "src/novelty_harness"
# As in the guard.
OPERATIONS = {"search", "generate_structured", "embed", "rank", "resolve", "resolve_passage"}


def breaks_the_rule(source: str, operations: set[str], *, shared_base: bool = False) -> set[str]:
    """The guard's own rule, naming every class instead of stopping at the first."""
    found: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.ClassDef):
            methods = {c.name for c in node.body if isinstance(c, ast.AsyncFunctionDef)}
            has = methods & operations
            protocol = any(isinstance(b, ast.Name) and b.id == "Protocol" for b in node.bases)
            if has and not protocol and not (shared_base and has == {"search"}):
                found.add(node.name)
    return found


def breakers(operations: set[str]) -> set[tuple[str, str]]:
    """By file and class, in all of the harness."""
    return {
        (path.relative_to(SOURCE).as_posix(), name)
        for path in SOURCE.rglob("*.py")
        for name in breaks_the_rule(
            path.read_text(encoding="utf-8"),
            operations,
            shared_base=path.name == "_base.py" and path.parent.name == "providers",
        )
    }


WEB_SOURCE = ("providers/deepseek_web.py", "DeepSeekWebSource")


def test_the_rule_sees_the_web_source_and_no_second_class_with_an_ask():
    assert breakers({"ask"}) == {WEB_SOURCE}
    assert WEB_SOURCE not in breakers(OPERATIONS)


def test_the_rule_lets_a_protocol_pass_and_a_second_source_not():
    method = "    async def ask(self, phrase): ...\n"
    assert not breaks_the_rule(f"class Port(Protocol):\n{method}", {"ask"})
    assert breaks_the_rule(f"class Other:\n{method}", {"ask"}) == {"Other"}


def test_the_web_source_stands_behind_its_port():
    port, source = (inspect.signature(c.ask, eval_str=True) for c in (WebSearch, DeepSeekWebSource))
    assert port == source
    named = [
        path.relative_to(SOURCE).as_posix()
        for path in SOURCE.rglob("*.py")
        if path.parent.name != "providers"
        and any(w in path.read_text(encoding="utf-8") for w in ("deepseek_web", "DeepSeekWeb"))
    ]
    assert not named
