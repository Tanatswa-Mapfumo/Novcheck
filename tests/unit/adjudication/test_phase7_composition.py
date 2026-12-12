"""Factory selection is explicit; legacy composition and positional fields stay valid."""

from dataclasses import FrozenInstanceError

import pytest

from novelty_harness.application.execution_budget import partition_targets
from novelty_harness.ports.adjudication import Phase7BatchRoles, Phase7Ports, Phase7TargetRoles


class UnusedRole:
    async def propose(self, *args, **kwargs):
        pytest.fail("composition must not dispatch semantic work")

    async def judge(self, *args, **kwargs):
        pytest.fail("composition must not dispatch semantic work")

    @property
    def model_config_id(self):
        return "recorded-unused-role"


class UnusedFactory:
    def bind(self, *, repository, packet):
        pytest.fail("constructing ports must not bind or dispatch")


def legacy_ports():
    role = UnusedRole()
    return Phase7Ports(role, role, role, role, role)


def direct_batch():
    role = UnusedRole()
    return Phase7BatchRoles(role, role, partition_targets(("mcu_a",)), object())


def test_legacy_ports_preserve_defaults_and_existing_positional_batch_slot():
    ports = legacy_ports()
    assert ports.batch_roles is None
    assert ports.batch_roles_factory is None
    assert ports.target_roles == {}
    role = UnusedRole()
    batch = direct_batch()
    positional = Phase7Ports(role, role, role, role, role, None, None, None, None, {}, batch)
    assert positional.batch_roles is batch
    assert positional.batch_roles_factory is None


def test_factory_is_explicit_immutable_and_does_not_bind_during_configuration():
    factory = UnusedFactory()
    role = UnusedRole()
    ports = Phase7Ports(role, role, role, role, role, batch_roles_factory=factory)
    assert ports.batch_roles_factory is factory
    assert ports.batch_roles is None and ports.target_roles == {}
    with pytest.raises(FrozenInstanceError):
        ports.batch_roles_factory = UnusedFactory()


def test_optional_budget_plan_observer_preserves_legacy_default_without_recording():
    assert legacy_ports().execution_budget is None

    class Plans:
        def record(self, plan):
            pytest.fail("port construction must not compute or emit a budget plan")

    role = UnusedRole()
    sink = Plans()
    ports = Phase7Ports(role, role, role, role, role, execution_budget=sink)
    assert ports.execution_budget is sink


@pytest.mark.parametrize(
    "selection", ["direct_factory", "factory_targets", "direct_targets", "all"]
)
def test_every_mixed_factory_direct_and_target_composition_is_rejected(selection):
    role = UnusedRole()
    options = {}
    if selection in {"direct_factory", "direct_targets", "all"}:
        options["batch_roles"] = direct_batch()
    if selection in {"direct_factory", "factory_targets", "all"}:
        options["batch_roles_factory"] = UnusedFactory()
    if selection in {"factory_targets", "direct_targets", "all"}:
        options["target_roles"] = {"mcu_a": Phase7TargetRoles(role, role)}
    with pytest.raises(ValueError, match="composition"):
        Phase7Ports(role, role, role, role, role, **options)
