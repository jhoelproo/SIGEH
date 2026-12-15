"""Characterization shared by the desktop and the isolated readiness policy."""

import pytest

import CALCULOS_QT as app


@pytest.mark.parametrize("compact", [True, False])
@pytest.mark.parametrize(
    ("assigned", "authorization", "bypass", "editing", "state", "ready"),
    [
        (False, "", False, False, "preliminary", False),
        (False, "1234", False, False, "preliminary", False),
        (True, "", False, False, "validated", False),
        (True, "1234", False, False, "ready", True),
        (False, "", True, False, "validated", False),
        (False, "123", True, False, "ready", True),
        (False, "1234", True, False, "ready", True),
        (True, "", False, True, "validated", False),
        (False, "1234", True, True, "ready", True),
    ],
)
def test_states(assigned, authorization, bypass, editing, state, ready, compact):
    actual = app.billing_readiness_presentation(
        patient_validated=assigned,
        authorization=authorization,
        privileged_unlinked=bypass,
        editing=editing,
        low_height=compact,
    )
    assert actual[:2] == (state, ready)
    assert actual[2].strip()


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("-1", 4),
        ("0", 4),
        ("3", 4),
        ("4", 4),
        ("5", 5),
        ("19", 19),
        ("20", 20),
        ("21", 20),
        ("invalid", 4),
    ],
)
def test_limits(monkeypatch, value, expected):
    monkeypatch.setenv("SIGEH_AUTHORIZATION_MIN_DIGITS", value)
    assert app.authorization_min_digits() == expected
