"""WCAG 2.2 AA contrast of the shared theme tokens (UX phase 1)."""

from __future__ import annotations

import pytest

from sigeh_visual_theme import visual_theme_tokens

BUTTONS = ("primary", "secondary", "neutral", "success", "warning", "danger")


def luminance(color):
    channels = [int(color.lstrip("#")[i : i + 2], 16) / 255 for i in (0, 2, 4)]
    linear = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def ratio(foreground, background):
    high, low = sorted((luminance(foreground), luminance(background)), reverse=True)
    return (high + 0.05) / (low + 0.05)


@pytest.mark.parametrize("dark", (True, False), ids=("oscuro", "claro"))
@pytest.mark.parametrize("state", ("bg", "hover"))
@pytest.mark.parametrize("kind", BUTTONS)
def test_button_text_stays_readable_while_hovered(dark, state, kind):
    tokens = visual_theme_tokens(dark)
    assert ratio(tokens[f"button_{kind}_text"], tokens[f"button_{kind}_{state}"]) >= 4.5


@pytest.mark.parametrize("dark", (True, False), ids=("oscuro", "claro"))
@pytest.mark.parametrize("background", ("input_bg", "panel_bg", "content_bg"))
def test_field_borders_are_visible(dark, background):
    tokens = visual_theme_tokens(dark)
    assert ratio(tokens["border"], tokens[background]) >= 3.0
