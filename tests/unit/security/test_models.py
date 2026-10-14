import pytest

from novelty_harness.security.models import SecurityBoundaryError


def test_boundary_error_rejects_payload_shaped_codes_after_valid_control():
    error = SecurityBoundaryError(reason_code="DISCLOSURE_DENIED", boundary_id="projection")
    assert str(error) == "DISCLOSURE_DENIED"
    assert error.reason_code == "DISCLOSURE_DENIED"
    with pytest.raises(ValueError, match="invalid security boundary identifier"):
        SecurityBoundaryError(reason_code="secret value in an error", boundary_id="projection")


@pytest.mark.parametrize("field", ["reason_code", "boundary_id"])
@pytest.mark.parametrize("value", ["", "x" * 129, "https://user:secret@host", "line\nbreak"])
def test_boundary_errors_do_not_echo_invalid_payload(field, value):
    fields = dict(reason_code="DISCLOSURE_DENIED", boundary_id="projection")
    fields[field] = value
    with pytest.raises(ValueError) as rejected:
        SecurityBoundaryError(**fields)
    assert str(rejected.value) == "invalid security boundary identifier"


def test_boundary_error_has_no_raw_payload_argument():
    with pytest.raises(TypeError):
        SecurityBoundaryError(
            reason_code="DISCLOSURE_DENIED", boundary_id="projection", raw="secret"
        )
