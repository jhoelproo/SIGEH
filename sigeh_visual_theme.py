"""Single visual token authority shared by all SIGEH executables."""

from __future__ import annotations


def apply_diagnosis_popup_theme(view, is_dark):
    from PySide6.QtGui import QColor, QPalette

    tokens = visual_theme_tokens(bool(is_dark))
    palette = view.palette()
    for role, key in (
        (QPalette.Base, "popup_bg"),
        (QPalette.Window, "popup_bg"),
        (QPalette.Text, "text_primary"),
        (QPalette.WindowText, "text_primary"),
        (QPalette.Highlight, "selection_bg"),
        (QPalette.HighlightedText, "selection_text"),
    ):
        palette.setColor(role, QColor(tokens[key]))
    view.setPalette(palette)
    view.viewport().setPalette(palette)
    view.viewport().setAutoFillBackground(True)
    view.setStyleSheet(
        f"QAbstractItemView {{background:{tokens['popup_bg']};"
        f"color:{tokens['text_primary']};border:1px solid {tokens['border']};"
        f"selection-background-color:{tokens['selection_bg']};"
        f"selection-color:{tokens['selection_text']};outline:0;}}"
        "QAbstractItemView::item {min-height:28px;padding:4px 8px;}"
    )
    view.viewport().setStyleSheet(
        f"background:{tokens['popup_bg']};color:{tokens['text_primary']};"
    )


BUTTON_ROLE_KEYS = {
    "success": "success",
    "danger": "danger",
    "warning": "warning",
    "info": "primary",
    "report": "primary",
    "primary": "primary",
    "neutral": "neutral",
    "secondary": "secondary",
}


def button_role_styles(role, is_dark=False):
    """(role key, stylesheet) of a semantic push button.

    The single implementation behind ``CALCULOS_QT.set_button_role`` and the
    small dialogs that cannot import the main window module.
    """
    tokens = visual_theme_tokens(bool(is_dark))
    role_key = BUTTON_ROLE_KEYS.get(str(role or "").lower(), "primary")
    base = tokens[f"button_{role_key}_bg"]
    hover = tokens[f"button_{role_key}_hover"]
    text = tokens[f"button_{role_key}_text"]
    pressed = (
        tokens["button_primary_hover"] if role_key != "neutral" else tokens["border_strong"]
    )
    border = (
        f"1px solid {tokens['border']}" if role_key in {"neutral", "secondary"} else "none"
    )
    return role_key, (
        f"QPushButton {{ background-color: {base}; color: {text}; "
        f"border: {border}; border-radius: 8px; padding: 8px 14px; "
        "min-height: 20px; font-weight: 700; }"
        f"QPushButton:hover {{ background-color: {hover}; }}"
        f"QPushButton:pressed {{ background-color: {pressed}; padding-top: 9px; padding-bottom: 7px; }}"
        f"QPushButton:focus {{ outline: none; border: 2px solid {tokens['border_focus']}; }}"
        f"QPushButton:disabled {{ background-color: {tokens['input_disabled_bg']}; "
        f"color: {tokens['text_disabled']}; border-color: {tokens['border']}; }}"
    )


def apply_button_role(button, role, *, is_dark=False):
    role_key, styles = button_role_styles(role, is_dark)
    button.setProperty("visualRole", role_key)
    button.setStyleSheet(styles)


def owner_is_dark(widget):
    """Theme of the nearest owner that knows it (page, history or window)."""
    seen = 0
    while widget is not None and seen < 32:
        seen += 1
        for name in ("_monthly_design_dark", "is_dark_mode"):
            value = getattr(widget, name, None)
            if isinstance(value, bool):
                return value
        main_window = getattr(widget, "main_window", None)
        if isinstance(getattr(main_window, "is_dark_mode", None), bool):
            return main_window.is_dark_mode
        parent = getattr(widget, "parentWidget", None)
        widget = parent() if callable(parent) else None
    return False


def visual_theme_tokens(is_dark=False):
    """Return the semantic visual contract shared by Billing and Admisión.

    The legacy names at the end of each palette deliberately remain aliases.
    Admisión V15 still consumes them while its Qt-compat widgets are migrated,
    but no surface is allowed to invent a second light/dark palette.
    """
    if is_dark:
        tokens = {
            "mode": "oscuro",
            "window_bg": "#0A1420",
            "content_bg": "#0D1927",
            "panel_bg": "#111E2E",
            "panel_elevated_bg": "#16283A",
            "input_bg": "#0F1B2A",
            "input_hover_bg": "#142437",
            "input_disabled_bg": "#182636",
            "table_bg": "#0F1B2A",
            "table_alt_bg": "#142235",
            "table_header_bg": "#1B3650",
            "popup_bg": "#16283A",
            "menu_bg": "#16283A",
            "tooltip_bg": "#21384D",
            "border": "#5A7690",
            "border_strong": "#6F8AA3",
            "border_focus": "#72C7F5",
            "text_primary": "#E5EEF8",
            "text_secondary": "#B8C6D6",
            "text_muted": "#AAB8C8",
            "text_disabled": "#8EA1B2",
            "text_on_accent": "#FFFFFF",
            "selection_bg": "#28577E",
            "selection_text": "#FFFFFF",
            "accent": "#49B8F2",
            "accent_hover": "#72C7F5",
            "success": "#228B5A",
            "warning": "#C88A2C",
            "danger": "#D25160",
            "info": "#2E9DC2",
            "success_bg": "#163A2D",
            "warning_bg": "#3A2E14",
            "danger_bg": "#3A2027",
            "info_bg": "#17354A",
            "success_text": "#C0F5D9",
            "warning_text": "#FFE3A3",
            "danger_text": "#FFB9C0",
            "info_text": "#D0ECFF",
            "button_primary_bg": "#1976B9",
            "button_primary_hover": "#1567A3",
            "button_primary_text": "#FFFFFF",
            "button_secondary_bg": "#233A50",
            "button_secondary_hover": "#2D4A64",
            "button_secondary_text": "#F2F6FA",
            "button_neutral_bg": "#283847",
            "button_neutral_hover": "#34495C",
            "button_neutral_text": "#F2F6FA",
            "button_success_bg": "#237A4A",
            "button_success_hover": "#1D6B41",
            "button_success_text": "#FFFFFF",
            "button_warning_bg": "#8C5A0A",
            "button_warning_hover": "#7A4E08",
            "button_warning_text": "#FFFFFF",
            "button_danger_bg": "#B83B48",
            "button_danger_hover": "#A3343F",
            "button_danger_text": "#FFFFFF",
            "checkbox_indicator_bg": "#0F1B2A",
            "checkbox_indicator_border": "#6A8299",
            "checkbox_checked_bg": "#49B8F2",
            "checkbox_checkmark": "#07111F",
            "scrollbar_track": "#0D1927",
            "scrollbar_handle": "#3F5C75",
            "scrollbar_hover": "#58728B",
            # Quiet surfaces: ``border`` stays the >=3:1 control edge, while
            # ``border_subtle`` separates cards, dividers and table grids.
            "border_subtle": "#1E344A",
            "surface_subtle": "#132234",
            "header_bg": "#0B1929",
            "header_bg_end": "#132D48",
            "header_border": "#1F3B57",
            "header_text": "#FFFFFF",
            "sidebar_bg": "#0C1826",
            "accent_soft_bg": "#15324D",
            "accent_soft_border": "#2A6294",
            "accent_soft_text": "#8CD2FF",
            "purple_bg": "#2B1F42",
            "purple_border": "#6B4CA8",
            "purple_text": "#DEC4FF",
            "danger_soft_bg": "#3A1F27",
            "danger_soft_border": "#8B3B48",
            "danger_soft_text": "#FFB4BC",
            "total_bg": "#0E3429",
            "total_border": "#1F7A59",
            "total_text": "#6BF0B8",
        }
    else:
        tokens = {
            "mode": "claro",
            "window_bg": "#EEF2F6",
            "content_bg": "#F5F8FB",
            "panel_bg": "#FFFFFF",
            "panel_elevated_bg": "#E8F0F7",
            "input_bg": "#FFFFFF",
            "input_hover_bg": "#F7FAFD",
            "input_disabled_bg": "#E5EBF1",
            "table_bg": "#FFFFFF",
            "table_alt_bg": "#F7FAFD",
            "table_header_bg": "#DCE9F5",
            "popup_bg": "#FFFFFF",
            "menu_bg": "#FFFFFF",
            "tooltip_bg": "#24364C",
            "border": "#7F92A6",
            "border_strong": "#667C93",
            "border_focus": "#1769AA",
            "text_primary": "#1F2A37",
            "text_secondary": "#405267",
            "text_muted": "#566678",
            "text_disabled": "#7C8B9A",
            "text_on_accent": "#FFFFFF",
            "selection_bg": "#276FB8",
            "selection_text": "#FFFFFF",
            "accent": "#1769AA",
            "accent_hover": "#0F5D9B",
            "success": "#237A4A",
            "warning": "#A16207",
            "danger": "#B42318",
            "info": "#0E7490",
            "success_bg": "#E6F5EC",
            "warning_bg": "#FFF3D6",
            "danger_bg": "#FDECEC",
            "info_bg": "#EDF4FD",
            "success_text": "#175C36",
            "warning_text": "#704600",
            "danger_text": "#8D1914",
            "info_text": "#17445A",
            "button_primary_bg": "#1769AA",
            "button_primary_hover": "#0F5D9B",
            "button_primary_text": "#FFFFFF",
            "button_secondary_bg": "#E8F0F7",
            "button_secondary_hover": "#D8E5F0",
            "button_secondary_text": "#25384C",
            "button_neutral_bg": "#E7EDF3",
            "button_neutral_hover": "#D5E0EA",
            "button_neutral_text": "#263238",
            "button_success_bg": "#237A4A",
            "button_success_hover": "#1A663C",
            "button_success_text": "#FFFFFF",
            "button_warning_bg": "#A16207",
            "button_warning_hover": "#975800",
            "button_warning_text": "#FFFFFF",
            "button_danger_bg": "#B42318",
            "button_danger_hover": "#8D1914",
            "button_danger_text": "#FFFFFF",
            "checkbox_indicator_bg": "#FFFFFF",
            "checkbox_indicator_border": "#61788E",
            "checkbox_checked_bg": "#1769AA",
            "checkbox_checkmark": "#FFFFFF",
            "scrollbar_track": "#E4EAF0",
            "scrollbar_handle": "#9CB0C2",
            "scrollbar_hover": "#718AA1",
            "border_subtle": "#D6E2EE",
            "surface_subtle": "#F0F5FA",
            "header_bg": "#123D6B",
            "header_bg_end": "#19528A",
            "header_border": "#0F3257",
            "header_text": "#FFFFFF",
            "sidebar_bg": "#F4F8FC",
            "accent_soft_bg": "#E6F2FC",
            "accent_soft_border": "#9CC6EA",
            "accent_soft_text": "#0F5590",
            "purple_bg": "#F3ECFD",
            "purple_border": "#C4A8F0",
            "purple_text": "#5B2EA6",
            "danger_soft_bg": "#FDECEC",
            "danger_soft_border": "#E8A5A5",
            "danger_soft_text": "#9E1C1C",
            "total_bg": "#E4F6EE",
            "total_border": "#7FC9A8",
            "total_text": "#115E3B",
        }

    tokens.update(
        {
            # Compatibility aliases for the existing billing/Admisión callers.
            "bg": tokens["window_bg"],
            "root": tokens["window_bg"],
            "text": tokens["text_primary"],
            "muted": tokens["text_muted"],
            "muted_text": tokens["text_muted"],
            "entry": tokens["input_bg"],
            "card": tokens["panel_bg"],
            "card2": tokens["panel_elevated_bg"],
            "surface": tokens["panel_elevated_bg"],
            "tree": tokens["table_bg"],
            "heading": tokens["table_header_bg"],
            "alt_bg": tokens["table_alt_bg"],
            "separator": tokens["border"],
            "sel_bg": tokens["selection_bg"],
            "selected_bg": tokens["selection_bg"],
            "sel_text": tokens["selection_text"],
            "selected_fg": tokens["selection_text"],
            "title_color": tokens["accent"],
            "button_fg": tokens["text_on_accent"],
            "button_text": tokens["text_on_accent"],
            "accent2": tokens["info"],
            "audit_bg": tokens["info_bg"],
            "audit_text": tokens["info_text"],
        }
    )
    return tokens
