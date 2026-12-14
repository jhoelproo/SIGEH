"""Catalog and receipt presentation; existing model values/actions stay intact."""

from PySide6.QtCore import QEvent, QObject, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QApplication,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from app_icons import APP_ICONS
from catalog_item_presentation import display_case
from senasa_plan import PLAN_PREFIX, is_plan_line
from sigeh_visual_theme import visual_theme_tokens


CATEGORY_COLORS = {
    "Medicamentos": ("#67c8ff", "#103d60"),
    "Materiales": ("#ffc068", "#513712"),
    "Laboratorios": ("#ff7bb3", "#4f1837"),
    "Imágenes": ("#e9a0ff", "#442259"),
    "Procedimientos": ("#69e2d9", "#114744"),
    "Honorarios": ("#dfa1ff", "#422052"),
}

# Light badges keep one hue per category with AA text on a pale surface.
CATEGORY_COLORS_LIGHT = {
    "Medicamentos": ("#0B5A8C", "#E1F0FB"),
    "Materiales": ("#7A4A00", "#FCEFD9"),
    "Laboratorios": ("#9C1F56", "#FBE6EF"),
    "Imágenes": ("#7A2E99", "#F3E6FA"),
    "Procedimientos": ("#0E6660", "#DFF4F2"),
    "Honorarios": ("#6A2C8A", "#F1E6F8"),
}


def category_colors(raw, dark):
    """(foreground, background) of a receipt category badge."""
    table = CATEGORY_COLORS if dark else CATEGORY_COLORS_LIGHT
    category = next((name for name in table if name in raw), raw.strip())
    fallback = ("#b9cbdd", "#20384d") if dark else ("#24384D", "#E8EFF6")
    return category, table.get(category, fallback)


def items_palette(dark):
    """(panel, heading, text, muted, border) taken from the shared tokens."""
    t = visual_theme_tokens(bool(dark))
    return (
        t["panel_bg"],
        t["table_header_bg"],
        t["text_primary"],
        t["text_muted"],
        t["border_subtle"],
    )


def items_styles(dark):
    t = visual_theme_tokens(bool(dark))
    panel, heading, text, muted, border = items_palette(dark)
    return f"""
    QWidget#BillingCatalogCard, QWidget#BillingReceiptCard {{
        background: {panel}; border: 1px solid {border}; border-radius: 9px;
    }}
    QGroupBox#BillingItemsWorkspace, QGroupBox#BillingCartContents {{
        border: none; margin: 0; padding: 0; background: transparent;
    }}
    QSplitter#ReceiptCatalogSplitter::handle {{ background: transparent; }}
    QLabel#BillingItemsHeading {{ color: {text}; font-size: 12pt;
        font-weight: 700; border: none; background: transparent; padding: 4px 0;
    }}
    QLabel#BillingItemsCaption {{ color: {muted}; font-size: 8pt;
        border: none; background: transparent; padding-bottom: 5px;
    }}
    QLabel#BillingItemCount {{ color: {t["accent_soft_text"]}; background: {t["accent_soft_bg"]};
        border: 1px solid {t["accent_soft_border"]}; border-radius: 6px; padding: 4px 8px;
    }}
    QWidget#CatalogColumnHeadings {{ background: {heading};
        border-bottom: 1px solid {border}; min-height: 30px;
    }}
    QWidget#CatalogColumnHeadings QLabel {{ color: {text};
        background: transparent; border: none; font-size: 8pt; font-weight: 700;
    }}
    QWidget#DesignCatalogRow {{ background: {panel};
        border: 1px solid {border}; border-radius: 7px; margin: 2px 1px;
    }}
    QWidget#DesignCatalogRow:hover {{ border-color: {t["border_focus"]}; }}
    QWidget#DesignCatalogRow[selected="true"] {{ background: {t["selection_bg"]};
        border: 1px solid {t["border_focus"]}; border-radius: 7px;
    }}
    QWidget#DesignCatalogRow QLabel#CatalogCartBadge {{ background: {t["button_success_bg"]};
        color: {t["text_on_accent"]}; border: none; border-radius: 8px;
        padding: 0 5px; font-size: 8pt; font-weight: 800;
    }}
    QWidget#DesignCatalogRow QLabel {{ background: transparent; border: none;
        color: {text}; padding: 0; font-size: 9pt;
    }}
    QWidget#DesignCatalogRow[selected="true"] QLabel {{ color: {t["selection_text"]}; }}
    QLabel#CatalogItemName {{ font-weight: 600; }}
    QWidget#CatalogNameColumn {{ background: transparent; border: none; }}
    QWidget#DesignCatalogRow QLabel#CatalogItemDetail {{
        color: {t["text_secondary"]}; font-size: 8pt; font-weight: 400;
    }}
    QWidget#DesignCatalogRow[selected="true"] QLabel#CatalogItemDetail {{
        color: {t["selection_text"]};
    }}
    QWidget#DesignCatalogRow QLabel#CatalogPrice {{ color: {t["accent"]}; font-weight: 700; }}
    QWidget#DesignCatalogRow[selected="true"] QLabel#CatalogPrice {{
        color: {t["selection_text"]};
    }}
    QPushButton#BillingPlanAmounts {{ background: {t["accent_soft_bg"]};
        color: {t["accent_soft_text"]}; min-height: 25px; padding: 0 9px;
        border: 1px solid {t["accent_soft_border"]}; border-radius: 6px; font-weight: 700;
    }}
    QPushButton#BillingPlanAmounts:hover, QPushButton#BillingPlanAmounts:focus {{
        border-color: {t["border_focus"]};
    }}
    QPushButton#BillingPlanAmounts:disabled {{ color: {muted}; }}
    QPushButton#DesignAdd {{ background: {t["accent_soft_bg"]}; color: {t["accent_soft_text"]};
        min-height: 25px; padding: 0; border: 1px solid {t["accent_soft_border"]};
        border-radius: 5px; font-weight: 700;
    }}
    QPushButton#DesignAdd:hover {{ background: {t["button_primary_bg"]};
        color: {t["button_primary_text"]}; border-color: {t["button_primary_bg"]};
    }}
    QToolButton#DesignStar {{ color: {t["warning"]}; border: none;
        background: transparent; padding: 0; font-size: 17pt;
    }}
    QWidget#DesignCatalogRow[selected="true"] QToolButton#DesignStar {{ color: #FFD54A; }}
    QWidget#BillingSummaryCard {{ background: {panel}; border: 1px solid {border};
        border-radius: 8px;
    }}
    QLabel#BillingMedicationSubtotal {{ background: {t["info_bg"]}; color: {t["info_text"]};
        border: 1px solid {border}; border-radius: 7px; padding: 9px; font-weight: 600;
    }}
    QLabel#BillingMaterialSubtotal {{ background: {t["warning_bg"]}; color: {t["warning_text"]};
        border: 1px solid {border}; border-radius: 7px; padding: 9px; font-weight: 600;
    }}
    QLabel#DesignTotal {{ background: {t["total_bg"]}; color: {t["total_text"]};
        border: 1px solid {t["total_border"]}; border-radius: 7px; padding: 9px; font-weight: 800;
    }}
    """


def catalog_list_styles(dark):
    panel, _heading, text, _muted, _border = items_palette(dark)
    return f"""
    QListWidget {{ background: {panel}; color: {text}; border: none; padding: 0; }}
    QListWidget::item {{ padding: 0; margin: 0; border: none; background: transparent; }}
    QListWidget::item:selected {{ background: transparent; border: none; }}
    """


def category_tabs_styles(dark):
    t = visual_theme_tokens(bool(dark))
    _panel, heading, text, _muted, border = items_palette(dark)
    return (
        f"QTabBar::tab {{ padding:7px 5px; min-width:74px; font-size:8pt; "
        f"border:1px solid {border}; border-radius:5px; background:{heading}; color:{text}; }}"
        f"QTabBar::tab:selected {{ background:{t['button_primary_bg']}; "
        f"color:{t['button_primary_text']}; border-color:{t['button_primary_bg']}; }}"
    )


def receipt_table_styles(dark):
    t = visual_theme_tokens(bool(dark))
    panel, heading, text, _muted, border = items_palette(dark)
    return f"""
    QTableWidget {{ background: {panel}; alternate-background-color: {panel};
        color: {text}; border: 1px solid {border}; border-radius: 7px;
        gridline-color: {border}; selection-background-color: {t["selection_bg"]};
        selection-color: {t["selection_text"]};
    }}
    QTableWidget::item {{ padding: 6px; border: none; }}
    QHeaderView::section {{ background: {heading}; color: {text};
        border: none; border-right: 1px solid {border};
        border-bottom: 1px solid {border}; padding: 9px 3px;
        font-size: 8pt; font-weight: 700;
    }}
    QHeaderView {{ background: {panel}; border: none; }}
    QTableCornerButton::section {{ background: {heading}; border: none; }}
    QWidget#CartQuantityHolder, QWidget#CartDeleteHolder {{ background: transparent; }}
    QSpinBox#CartQuantitySpin {{ background: {t["input_bg"]}; color: {text};
        border: 1px solid {t["border"]}; border-radius: 0; padding: 0; min-height: 0;
    }}
    QToolButton#CartQuantityUp, QToolButton#CartQuantityDown {{
        background: {heading}; color: {text}; border: 1px solid {t["border"]};
        border-radius: 3px; padding: 0; font-size: 11pt;
    }}
    QToolButton#CartQuantityUp:hover, QToolButton#CartQuantityDown:hover {{
        background: {t["button_primary_bg"]}; color: {t["button_primary_text"]};
    }}
    QToolButton#CartDeleteButton {{ background: {t["danger_soft_bg"]};
        border: 1px solid {t["danger_soft_border"]}; border-radius: 5px; padding: 0;
    }}
    QToolButton#CartDeleteButton:hover {{ background: {t["button_danger_bg"]}; }}
    """


def receipt_money_text(text):
    """Shows a cell amount as "RD$ 1,234.00" whether it holds "$" or "RD$"."""
    value = str(text or "").strip()
    if value.startswith("RD$"):
        value = value[3:]
    elif value.startswith("$"):
        value = value[1:]
    else:
        return str(text or "")
    return f"RD$ {value.strip()}"


class ReceiptPresentationDelegate(QStyledItemDelegate):
    def __init__(self, table):
        super().__init__(table)
        self.dark = True

    def paint(self, painter, option, index):
        if index.column() == 0:
            self.paint_category(painter, option, str(index.data() or ""))
            return
        clean = QStyleOptionViewItem(option)
        self.initStyleOption(clean, index)
        if index.column() == 2:
            clean.text = ""
        elif index.column() == 1:
            # Same reading as the catalog; the stored name (and the PDF) keep
            # the original text.
            if is_plan_line(clean.text):
                concept = clean.text[len(PLAN_PREFIX):]
                clean.text = PLAN_PREFIX + display_case(concept)
            else:
                clean.text = display_case(clean.text)
        elif index.column() in (3, 4):
            clean.text = receipt_money_text(clean.text)
            clean.font.setBold(index.column() == 4)
            clean.displayAlignment = Qt.AlignRight | Qt.AlignVCenter
        style = option.widget.style() if option.widget else QApplication.style()
        style.drawControl(QStyle.CE_ItemViewItem, clean, painter, option.widget)

    def paint_category(self, painter, option, raw):
        category, (foreground, background) = category_colors(raw, self.dark)
        painter.save()
        painter.setRenderHint(painter.RenderHint.Antialiasing)
        rect = QRectF(option.rect.adjusted(5, 0, -5, 0))
        rect.setTop(rect.center().y() - 12)
        rect.setHeight(24)
        painter.setPen(QColor(foreground))
        painter.setBrush(QColor(background))
        painter.drawRoundedRect(rect, 11, 11)
        font = option.font
        font.setPointSizeF(8)
        painter.setFont(font)
        text = painter.fontMetrics().elidedText(
            category, Qt.ElideRight, int(rect.width()) - 8
        )
        painter.drawText(rect.adjusted(4, 0, -4, 0), Qt.AlignCenter, text)
        painter.restore()


def present_quantity_holder(holder):
    editor = holder.findChild(QWidget, "CartQuantitySpin")
    if editor is None:
        return
    layout = holder.layout()
    down = holder.findChild(QToolButton, "CartQuantityDown")
    up = holder.findChild(QToolButton, "CartQuantityUp")
    if down is None or up is None or layout is None:
        return
    if not holder.property("horizontalQuantity"):
        while layout.count():
            layout.takeAt(0)
        layout.addStretch(1)
        layout.addWidget(down)
        layout.addWidget(editor)
        layout.addWidget(up)
        layout.addStretch(1)
        arrow_column = holder.findChild(QWidget, "CartQuantityArrowColumn")
        if arrow_column is not None:
            arrow_column.hide()
        holder.setProperty("horizontalQuantity", True)
    layout.setContentsMargins(2, 2, 2, 2)
    layout.setSpacing(0)
    editor.setFixedSize(32, 30)
    for button, symbol in ((down, "−"), (up, "+")):
        button.setToolButtonStyle(Qt.ToolButtonTextOnly)
        button.setText(symbol)
        button.setFixedSize(24, 30)


class BillingItemsPresentation(QObject):
    def __init__(self, window):
        super().__init__(window.billing_workspace)
        self.window = window
        self.dark = True
        self.pending_resize = False
        self.heading_icons = []
        self.decorate_cards()
        self.delegate = ReceiptPresentationDelegate(window.cart_table)
        window.cart_table.setItemDelegate(self.delegate)
        window.cart_table.setWordWrap(True)
        window.cart_table.viewport().installEventFilter(self)
        window.cart_table.horizontalHeader().setMinimumSectionSize(30)
        window.cart_table.verticalHeader().setVisible(True)
        window.cart_table.verticalHeader().setFixedWidth(26)
        window.cart_table.verticalHeader().setDefaultAlignment(Qt.AlignCenter)

    def heading(self, text, parent, icon_key="billing_receipts"):
        heading = QWidget(parent)
        layout = QHBoxLayout(heading)
        layout.setContentsMargins(0, 0, 0, 6)
        icon = QLabel(heading)
        icon.setFixedSize(24, 24)
        self.heading_icons.append((icon, icon_key))
        self.paint_heading_icon(icon, icon_key)
        layout.addWidget(icon)
        label = QLabel(text, heading)
        label.setObjectName("BillingItemsHeading")
        layout.addWidget(label, 1)
        return heading

    def paint_heading_icon(self, icon, icon_key):
        color = visual_theme_tokens(self.dark)["accent"]
        icon.setPixmap(APP_ICONS.icon(icon_key, size=24, color=color).pixmap(24, 24))

    def decorate_cards(self):
        window = self.window
        window.receipt_catalog_group.setObjectName("BillingItemsWorkspace")
        window.catalog_panel.setObjectName("BillingCatalogCard")
        window.receipt_panel.setObjectName("BillingReceiptCard")
        window.catalog_layout.setContentsMargins(12, 10, 12, 10)
        window.receipt_layout.setContentsMargins(12, 10, 12, 10)
        catalog_title = window.catalog_layout.takeAt(0).widget()
        catalog_title.hide()
        catalog_title.deleteLater()
        window.catalog_layout.insertWidget(
            0,
            self.heading("Catálogo de ítems", window.catalog_panel, "billing_catalog"),
        )
        caption = QLabel("Seleccione medicamentos, materiales o servicios")
        caption.setObjectName("BillingItemsCaption")
        window.catalog_layout.insertWidget(1, caption)
        cart_group = window.cart_table.parentWidget()
        cart_group.setTitle("")
        cart_group.setObjectName("BillingCartContents")
        cart_group.layout().setContentsMargins(0, 0, 0, 0)
        self.receipt_heading = self.heading(
            "Recibo de facturación", window.receipt_panel
        )
        window.btn_plan_amounts = QPushButton("Montos del plan", window.receipt_panel)
        window.btn_plan_amounts.setObjectName("BillingPlanAmounts")
        window.btn_plan_amounts.setToolTip(
            "Añadir lo que el plan de SENASA paga además del PDSS"
        )
        window.btn_plan_amounts.setAutoDefault(False)
        window.btn_plan_amounts.hide()
        self.receipt_heading.layout().addWidget(window.btn_plan_amounts)
        window.receipt_layout.removeWidget(window.cart_count)
        window.cart_count.setObjectName("BillingItemCount")
        self.receipt_heading.layout().addWidget(window.cart_count)
        window.receipt_layout.insertWidget(0, self.receipt_heading)
        window.cart_table.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        window.receipt_layout.setStretch(window.receipt_layout.indexOf(cart_group), 1)
        self.install_summary()

    def install_summary(self):
        window = self.window
        self.summary_card = QWidget(window.receipt_panel)
        self.summary_card.setObjectName("BillingSummaryCard")
        layout = QVBoxLayout(self.summary_card)
        layout.setContentsMargins(10, 8, 10, 10)
        layout.addWidget(
            self.heading("Resumen de facturación", self.summary_card, "billing_ars")
        )
        old_grid = window.cart_summary_layout
        for label in (
            window.lbl_sub_medicamentos,
            window.lbl_sub_materiales,
            window.lbl_total,
        ):
            old_grid.removeWidget(label)
        old_grid.parent().removeItem(old_grid)
        old_grid.deleteLater()
        window.cart_summary_layout = QGridLayout()
        window.cart_summary_layout.setSpacing(8)
        layout.addLayout(window.cart_summary_layout)
        window.lbl_sub_medicamentos.setObjectName("BillingMedicationSubtotal")
        window.lbl_sub_materiales.setObjectName("BillingMaterialSubtotal")
        window.receipt_layout.addWidget(self.summary_card)

    def apply_theme(self, dark):
        self.dark = dark
        window = self.window
        window.receipt_catalog_group.setStyleSheet(items_styles(dark))
        for widget in window.source_lists.values():
            widget.setStyleSheet(catalog_list_styles(dark))
        window.tabs.setStyleSheet(category_tabs_styles(dark))
        window.cart_table.setStyleSheet(receipt_table_styles(dark))
        for icon, icon_key in self.heading_icons:
            self.paint_heading_icon(icon, icon_key)
        catalog = getattr(window, "catalog_workspace", None)
        if catalog is not None and hasattr(catalog, "apply_theme"):
            catalog.apply_theme(dark)
        self.delegate.dark = dark
        window.cart_table.viewport().update()

    def fit_catalog(self):
        tabs = self.window.tabs
        tabs.setFont(QFont("Segoe UI", 8))
        for index in range(tabs.count()):
            name = tabs.tabToolTip(index)
            if name:
                tabs.setTabText(index, name)
        tabs.setStyleSheet(category_tabs_styles(self.dark))
        from billing_responsive import fit_category_tabs

        fit_category_tabs(tabs)

    def refresh_rows(self):
        table = self.window.cart_table
        for row in range(table.rowCount()):
            holder = table.cellWidget(row, 2)
            if holder is not None:
                present_quantity_holder(holder)
        self.window.cart_count.setText(f"{table.rowCount()} ítems")

    def fit(self):
        self.pending_resize = False
        table = self.window.cart_table
        narrow = table.viewport().width() < 610
        widths = (
            {0: 96, 2: 84, 3: 80, 4: 90, 5: 48}
            if narrow
            else {0: 112, 2: 92, 3: 96, 4: 104, 5: 58}
        )
        header = table.horizontalHeader()
        table.setFont(QFont("Segoe UI", 8 if narrow else 9))
        header.moveSection(header.visualIndex(1), 0)
        table.setColumnWidth(
            1, max(30, table.viewport().width() - sum(widths.values()))
        )
        header.setSectionResizeMode(1, QHeaderView.Stretch)
        for column, width in widths.items():
            header.setSectionResizeMode(column, QHeaderView.Fixed)
            table.setColumnWidth(column, width)
        header.resizeSections()
        table.verticalHeader().setMinimumSectionSize(52)
        table.verticalHeader().setDefaultSectionSize(52)
        for row in range(table.rowCount()):
            table.setRowHeight(row, 52)
        self.refresh_rows()
        self.fit_catalog()
        from billing_responsive import fit_receipt_item_column

        fit_receipt_item_column(table)

    def eventFilter(self, watched, event):
        if event.type() in (QEvent.Resize, QEvent.Show) and not self.pending_resize:
            self.pending_resize = True
            QTimer.singleShot(0, self.fit)
        return False
