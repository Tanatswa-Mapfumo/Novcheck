"""Report policy selection is explicit, immutable and legacy by default."""

from dataclasses import FrozenInstanceError

import pytest

from novelty_harness.application.models import ReportCompilationRequest
from novelty_harness.ports.reporting import ReportPorts
from novelty_harness.reporting.models import ReportOptions


def test_report_request_preserves_old_positional_fields_and_v2_default():
    options = ReportOptions()
    ports = ReportPorts()
    request = ReportCompilationRequest(options, ports, "recorded-attempt")
    assert request.options is options
    assert request.ports is ports
    assert request.attempt_token == "recorded-attempt"
    assert request.bundle_version == "p8-bundle-v2"


@pytest.mark.parametrize("version", ["p8-bundle-v1", "p8-bundle-v2", "p8-bundle-v3"])
def test_report_policy_requires_an_explicit_supported_selection(version):
    request = ReportCompilationRequest(ReportOptions(), bundle_version=version)
    assert request.bundle_version == version
    with pytest.raises(FrozenInstanceError):
        request.bundle_version = "p8-bundle-v2"


@pytest.mark.parametrize("version", ["", "p8-bundle-v4", True, None])
def test_report_request_rejects_unsupported_policy_before_compilation(version):
    with pytest.raises(ValueError, match="bundle policy"):
        ReportCompilationRequest(ReportOptions(), bundle_version=version)
