import pytest
from hypothesis import given
from hypothesis import strategies as st
from stdnum.in_ import gstin as reference

from invoice_audit.gst.gstin import check_character, check_gstin
from invoice_audit.gst.states import STATES, parse_state

LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"

bodies = st.builds(
    lambda state, pan, digits, last, entity: f"{state}{pan}{digits}{last}{entity}Z",
    st.sampled_from([code for code in STATES if code not in {"97"}]),
    st.text(LETTERS, min_size=5, max_size=5),
    st.integers(min_value=1, max_value=9999).map(lambda n: f"{n:04d}"),
    st.sampled_from(LETTERS),
    st.sampled_from("123456789" + LETTERS),
)


@given(bodies)
def test_check_character_agrees_with_python_stdnum(body: str) -> None:
    from stdnum import luhn

    full = body + check_character(body)
    assert luhn.is_valid(full, "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ")


def test_published_example_is_valid() -> None:
    assert reference.is_valid("27AAPFU0939F1ZV")
    assert check_gstin("27AAPFU0939F1ZV").ok


@given(bodies, st.integers(min_value=0, max_value=13), st.sampled_from("0123456789" + LETTERS))
def test_changing_one_character_is_always_caught(body: str, position: int, new: str) -> None:
    full = body + check_character(body)
    if full[position] == new:
        return
    changed = full[:position] + new + full[position + 1 :]
    assert not check_gstin(changed).ok


@pytest.mark.parametrize(
    ("value", "reason"),
    [
        ("27AAPFU0939F1Z", "14 characters"),
        ("27AAPFU0939F1ZA", "check character should be V"),
        ("99AAPFU0939F1ZV", "not a state code"),
        ("27AAPF10939F1ZV", "pattern"),
    ],
)
def test_problem_is_explained(value: str, reason: str) -> None:
    result = check_gstin(value)
    assert not result.ok
    assert reason in (result.problem or "")


@pytest.mark.parametrize(
    ("text", "code"),
    [
        ("Karnataka (29)", "29"),
        ("29-Karnataka", "29"),
        ("KARNATAKA", "29"),
        ("State Code: 7", "07"),
        ("New Delhi", "07"),
        ("33", "33"),
        ("88", None),
        ("Atlantis", None),
    ],
)
def test_parse_state(text: str, code: str | None) -> None:
    assert parse_state(text) == code
