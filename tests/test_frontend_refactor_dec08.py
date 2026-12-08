"""Frontend refactor (Facturación + Listados de ARS): theme, layout, safety."""

from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from PySide6.QtCore import QSettings, Qt
from PySide6.QtGui import QFont, QFontMetrics
from PySide6.QtTest import QTest

import CALCULOS_QT as app
from sigeh_visual_theme import button_role_styles, visual_theme_tokens
from tests.test_mainwindow_viewport_oct08 import main_window  # noqa: F401
from tests.test_ux_phase1_theme_contrast import ratio
from tests.test_workspace_design import billing, monthly, qt  # noqa: F401
from workspace_accents import ACCENTS, action_palette

DARK_ONLY = ("#103955", "#3b2a18", "#073f32", "#48246b", "#11395a", "#492331")


@pytest.mark.parametrize("dark", (True, False), ids=("oscuro", "claro"))
@pytest.mark.parametrize(
    "foreground,background",
    (
        ("accent_soft_text", "accent_soft_bg"),
        ("purple_text", "purple_bg"),
        ("danger_soft_text", "danger_soft_bg"),
        ("total_text", "total_bg"),
        ("header_text", "header_bg"),
        ("header_text", "header_bg_end"),
        ("text_primary", "sidebar_bg"),
        ("text_primary", "surface_subtle"),
    ),
)
def test_new_surface_tokens_keep_text_readable(dark, foreground, background):
    tokens = visual_theme_tokens(dark)
    assert ratio(tokens[foreground], tokens[background]) >= 4.5


@pytest.mark.parametrize("dark", (True, False))
@pytest.mark.parametrize("filled", (True, False))
@pytest.mark.parametrize("tone", sorted(ACCENTS))
def test_every_accent_action_state_meets_aa(dark, filled, tone):
    palette = action_palette(tone, dark, filled=filled)
    for state in ("background", "hover", "pressed"):
        assert ratio(palette["foreground"], palette[state]) >= 4.5, state


@pytest.mark.parametrize("dark", (True, False))
def test_light_mode_has_no_dark_only_billing_patches(dark):
    from billing_items_design import items_styles, receipt_table_styles
    from catalog_workspace_design import recommended_styles

    sheets = items_styles(dark) + receipt_table_styles(dark) + "".join(
        recommended_styles(dark)
    )
    leaked = [color for color in DARK_ONLY if color in sheets.lower()]
    assert leaked == [] if not dark else True
    for token in ("total_bg", "accent_soft_bg", "danger_soft_bg"):
        assert visual_theme_tokens(dark)[token] in sheets


def test_light_category_badges_keep_distinct_colors():
    from billing_items_design import CATEGORY_COLORS_LIGHT, category_colors

    colors = {category_colors(name, False)[1] for name in CATEGORY_COLORS_LIGHT}
    assert len(colors) == len(CATEGORY_COLORS_LIGHT)
    for foreground, background in CATEGORY_COLORS_LIGHT.values():
        assert ratio(foreground, background) >= 4.5


def test_button_roles_are_one_shared_implementation():
    button = app.QPushButton()
    app.set_button_role(button, "danger", is_dark=True)
    assert button.property("visualRole") == "danger"
    assert button.styleSheet() == button_role_styles("danger", True)[1]


def test_monthly_theme_switches_do_not_grow_the_stylesheet(monthly):
    lengths = {}
    for dark in (True, False, True, False, True, False, True, False):
        monthly.apply_monthly_theme(dark)
        lengths.setdefault(dark, set()).add(len(monthly.styleSheet()))
    assert all(len(sizes) == 1 for sizes in lengths.values())


def test_monthly_buttons_follow_the_theme(monthly):
    monthly.apply_monthly_theme(True)
    dark = monthly.invoice_selected_button.styleSheet()
    monthly.apply_monthly_theme(False)
    light = monthly.invoice_selected_button.styleSheet()
    assert dark != light
    assert ACCENTS["green"][3] in light  # light outline surface


@pytest.mark.parametrize("size", ((1280, 720), (1920, 1080)))
def test_batch_navigator_shows_the_full_ars_name(monthly, qt, size):
    from monthly_workspace_design import BatchCardDelegate

    monthly.resize(*size)
    monthly.show()
    QTest.qWait(50)
    batches = monthly.batches
    assert isinstance(batches.itemDelegateForColumn(2), BatchCardDelegate)
    assert [batches.isColumnHidden(c) for c in range(5)] == [True, True, False, True, True]
    assert not batches.verticalHeader().isVisible()
    font = QFont("Segoe UI", 9)
    font.setBold(True)
    needed = QFontMetrics(font).horizontalAdvance("SENASA CONTRIBUTIVO") + 14
    assert batches.columnWidth(2) >= needed
    for row in range(batches.rowCount()):
        assert batches.item(row, 1) is not None  # period kept for search


def test_patient_toolbar_candidates_bar_and_detail_toggle(monthly, qt):
    controller = monthly.monthly_workspace
    monthly.steps.setCurrentIndex(1)
    monthly.resize(1366, 768)
    monthly.show()
    QTest.qWait(50)
    bar = controller.candidates_bar
    for widget in (
        monthly.candidate_results_label,
        monthly.candidate_date_filter,
        monthly.search_candidates_button,
        monthly.add_receipt_button,
        monthly.add_all_receipts_button,
    ):
        assert bar.isAncestorOf(widget)
    assert not monthly.patient_metrics.isVisible()
    custom = monthly.candidate_date_filter.currentData() == "CUSTOM"
    assert (not monthly.candidate_date_separator.isHidden()) is custom
    assert (not monthly.candidate_date_from.isHidden()) is custom
    controller.detail_toggle.click()
    assert controller.details.isVisible() is controller.detail_toggle.isChecked()
    controller.detail_toggle.click()
    assert controller.details.isVisible() is controller.detail_toggle.isChecked()
    assert set(controller.details.fields) >= {"diagnosis", "observations"}


def test_saved_main_split_ratio_survives_fit(billing):
    from billing_workspace_design import fit_billing_design

    billing.resize(1680, 950)
    billing.receipt_catalog_group.resize(1440, 700)
    billing.show()
    QTest.qWait(50)
    billing.main_split.setSizes([420, 1000])
    before = billing.main_split.sizes()
    assert before[0] / sum(before) < 0.4
    billing.display_layout = SimpleNamespace(has_saved_splitter=lambda key: True)
    fit_billing_design(billing)
    after = billing.main_split.sizes()
    # The handle width may move a few pixels; the user's ratio must hold.
    assert abs(after[0] / sum(after) - before[0] / sum(before)) < 0.01
    billing.display_layout = SimpleNamespace(has_saved_splitter=lambda key: False)
    fit_billing_design(billing)
    catalog, receipt = billing.main_split.sizes()
    assert abs(catalog / (catalog + receipt) - 0.48) < 0.02


def test_sidebar_collapse_keeps_actions_and_restores_text(billing, tmp_path):
    from billing_workspace_design import set_navigation_collapsed

    old = QSettings.defaultFormat()
    QSettings.setDefaultFormat(QSettings.IniFormat)
    QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, str(tmp_path))
    try:
        layout = app.QVBoxLayout(billing.nav_widget)
        for button in billing.nav_widget.findChildren(app.QPushButton):
            layout.addWidget(button)
        billing.btn_add_catalog_item.setText("Nuevo ítem")
        from billing_workspace_design import install_navigation_sections

        install_navigation_sections(billing)
        set_navigation_collapsed(billing, True)
        assert billing.btn_add_catalog_item.text() == ""
        assert billing.btn_add_catalog_item.toolTip()
        assert billing.nav_widget.maximumWidth() == 52
        set_navigation_collapsed(billing, False)
        assert billing.btn_add_catalog_item.text() == "Nuevo ítem"
    finally:
        QSettings.setDefaultFormat(old)


def test_double_click_on_cart_edits_quantity_instead_of_removing(main_window):
    window = main_window
    listing = window.source_lists["Medicamentos"]
    name, price = listing.item(0).data(Qt.UserRole)
    window.insert_or_increment_cart_item("Medicamentos", name, price, 1)
    assert window.cart_table.rowCount() == 1
    window.edit_cart_item_qty = Mock()
    window.remove_current_cart_selection = Mock()
    window._remove_cart_row = Mock()
    item = window.cart_table.item(0, 1)
    window.cart_table.itemDoubleClicked.emit(item)
    window.edit_cart_item_qty.assert_called_once_with(0)
    window._remove_cart_row.assert_not_called()
    assert window.cart_table.rowCount() == 1


def test_main_window_theme_toggle_is_stable_and_restyles_roles(main_window):
    window = main_window
    sizes = {}
    for _ in range(4):
        window.toggle_theme()
        sizes.setdefault(window.is_dark_mode, set()).add(
            len(window.monthly_lists_page.styleSheet())
        )
    assert all(len(values) == 1 for values in sizes.values())
    assert window.btn_logout.property("accentTone") == "red"
