"""Local catalog pagination and native row actions; no additional queries."""

from math import ceil

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QToolButton,
    QWidget,
    QSizePolicy,
    QGridLayout,
    QStyledItemDelegate,
    QFrame,
    QVBoxLayout,
)

from catalog_item_presentation import item_presentation
from sigeh_visual_theme import visual_theme_tokens
from workspace_design import release_from_layout

RECOMMENDATION_ROLE = int(Qt.ItemDataRole.UserRole) + 1267
# Shared by every row and by the headings so the name column stays aligned.
STAR_COLUMN, NAME_COLUMN = 0, 1
STAR_WIDTH = 24
PRICE_WIDTH = 84
ADD_WIDTH = 84
# Extra row height when the presentation takes a second line under the name.
DETAIL_HEIGHT = 10


def recommended_styles(dark):
    """Row, badge, diagnosis and name rules of a system recommendation."""
    t = visual_theme_tokens(bool(dark))
    return (
        f"QWidget#DesignCatalogRow {{ border-left: 4px solid {t['purple_border']}; "
        f"background: {t['purple_bg']}; border-radius: 5px; }}",
        f"color:{t['purple_text']};font-size:9px;font-weight:700;background:transparent;",
        f"color:{t['text_secondary']};font-size:10px;background:transparent;",
        f"color:{t['text_primary']};background:transparent;",
    )


class IntegratedCatalogDelegate(QStyledItemDelegate):
    """Rows are drawn exclusively by their native index widgets."""

    def paint(self, painter, option, index):
        return


class CatalogNameLabel(QLabel):
    """Keep long item names inside their column, with the full name on hover."""

    def __init__(self, name, tooltip=None):
        super().__init__()
        self.full_name = str(name)
        self.setTextFormat(Qt.PlainText)
        self.setToolTip(self.full_name if tooltip is None else str(tooltip))
        self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.setText(self.full_name)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.setText(
            self.fontMetrics().elidedText(self.full_name, Qt.ElideRight, self.width())
        )


class CatalogRow(QWidget):
    def __init__(self, item):
        super().__init__()
        self.item = item
        self.compact = None
        self.controls = ()
        self.recommended = False
        self.detailed = False
        self.setObjectName("DesignCatalogRow")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(8, 2, 6, 2)
        self.grid.setSpacing(4)
        # "×2": how many of this item the receipt already holds.  Created on
        # first use so a row outside the receipt carries no extra label.
        self.badge = None

    def set_cart_quantity(self, quantity):
        quantity = int(quantity or 0)
        if self.badge is None:
            if quantity <= 0:
                return
            self.badge = QLabel(self)
            self.badge.setObjectName("CatalogCartBadge")
            self.badge.setAlignment(Qt.AlignCenter)
            self.badge.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.badge.setVisible(quantity > 0)
        if quantity > 0:
            self.badge.setText(f"×{quantity}")
            self.badge.setToolTip(f"{quantity} en el recibo")
            self.place_badge()

    def place_badge(self):
        if len(self.controls) != 4 or self.badge is None or self.badge.isHidden():
            return
        add = self.controls[3]
        self.badge.adjustSize()
        self.badge.resize(max(self.badge.width(), 22), 16)
        corner = add.geometry().topRight()
        self.badge.move(
            corner.x() - self.badge.width() + 4, max(0, corner.y() - 7)
        )
        self.badge.raise_()

    def set_controls(self, *controls):
        self.controls = controls
        self.fit(self.width())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit(event.size().width())
        self.grid.activate()
        self.place_badge()

    def fit(self, width):
        compact = width < 340
        if not self.controls or compact == self.compact:
            return
        self.compact = compact
        for control in self.controls:
            self.grid.removeWidget(control)
        label, price, star, add = self.controls
        # The favorite star leads every row; in the narrow layout it stays
        # beside the name while price and action drop to a second line.
        self.grid.addWidget(star, 0, STAR_COLUMN, 2 if compact else 1, 1)
        self.grid.addWidget(label, 0, NAME_COLUMN, 1, 3 if compact else 1)
        for column, control in enumerate((price, add), NAME_COLUMN + 1):
            self.grid.addWidget(control, 1 if compact else 0, column)
        self.grid.setColumnStretch(NAME_COLUMN, 1)
        height = (
            (80 if compact else 64) if self.recommended else (64 if compact else 44)
        ) + (DETAIL_HEIGHT if self.detailed else 0)
        self.setMinimumHeight(height)
        self.item.setSizeHint(QSize(0, height))


class CatalogWorkspace:
    def __init__(self, window, backend):
        self.window = window
        self.backend = backend
        self.page = 0
        self.page_size = 13
        for widget in window.source_lists.values():
            widget.setItemDelegate(IntegratedCatalogDelegate(widget))
            widget.setSpacing(0)
            widget.setFrameShape(QFrame.NoFrame)
            widget.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            widget.setStyleSheet("QListWidget::item { padding: 0; border: none; }")
            widget.setUniformItemSizes(False)
            widget.itemSelectionChanged.connect(
                lambda widget=widget: self.mark_selection(widget)
            )
        self.quantity = window.qty.parentWidget()
        self.quantity.setObjectName("CatalogQuantityControls")
        self.quantity.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Preferred)
        release_from_layout(self.quantity)
        window.catalog_layout.itemAt(0).layout().addWidget(self.quantity)
        self.header = self.column_headings()
        window.catalog_layout.insertWidget(1, self.header)
        self.footer = QHBoxLayout()
        self.counter = QLabel()
        self.previous = QPushButton("‹")
        self.next = QPushButton("›")
        self.size = QComboBox()
        self.size.addItems(["8", "13", "20"])
        self.size.setCurrentText("13")
        for control in (self.previous, self.next):
            control.setAutoDefault(False)
            control.setFixedWidth(32)
        self.previous.clicked.connect(lambda: self.move(-1))
        self.next.clicked.connect(lambda: self.move(1))
        self.size.currentTextChanged.connect(self.size_changed)
        self.footer.addWidget(self.counter, 1)
        # The keyboard "Añadir" shares the pager line: one more item row fits.
        keyboard_add = getattr(window, "btn_add", None)
        if keyboard_add is not None:
            release_from_layout(keyboard_add)
            self.footer.addWidget(keyboard_add)
        for control in (self.previous, self.next, self.size):
            self.footer.addWidget(control)
        window.catalog_layout.addLayout(self.footer)
        window.tabs.currentChanged.connect(lambda: self.show_page(0))

    def column_headings(self):
        header = QWidget()
        header.setObjectName("CatalogColumnHeadings")
        grid = QGridLayout(header)
        grid.setContentsMargins(8, 0, 6, 0)
        grid.setSpacing(4)
        name = QLabel("Nombre del ítem")
        name.setObjectName("CatalogNameHeading")
        price = QLabel("Precio (RD$)")
        price.setFixedWidth(PRICE_WIDTH)
        price.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        favorite = QWidget()
        favorite.setObjectName("CatalogFavoriteHeading")
        favorite.setFixedWidth(STAR_WIDTH)
        actions = QWidget()
        actions.setFixedWidth(ADD_WIDTH)
        grid.addWidget(favorite, 0, STAR_COLUMN)
        grid.addWidget(name, 0, NAME_COLUMN)
        grid.addWidget(price, 0, NAME_COLUMN + 1)
        grid.addWidget(actions, 0, NAME_COLUMN + 2)
        grid.setColumnStretch(NAME_COLUMN, 1)
        return header

    def current_list(self):
        return self.window.source_lists[self.window.get_current_category()]

    def mark_selection(self, widget):
        for index in range(widget.count()):
            item = widget.item(index)
            row = widget.itemWidget(item)
            if row is not None:
                row.setProperty("selected", item.isSelected())
                row.style().unpolish(row)
                row.style().polish(row)
                row.update()

    def reorder(self, widget):
        items = [widget.takeItem(0) for _ in range(widget.count())]
        favorites = self.backend.CATALOG_FAVORITE_ROLE

        def key(item):
            payload = item.data(Qt.UserRole)
            name = (
                str(payload[0])
                if isinstance(payload, (tuple, list)) and len(payload) == 2
                else item.text()
            )
            suggestion = item.data(RECOMMENDATION_ROLE) or {}
            return (
                not bool(suggestion),
                suggestion.get("rank", 0),
                not bool(item.data(favorites)),
                name.casefold(),
            )

        for item in sorted(items, key=key):
            widget.addItem(item)

    def size_changed(self, value):
        self.page_size = int(value)
        self.show_page(0)

    def move(self, offset):
        self.show_page(self.page + offset)

    def filled(self, widget):
        labels = getattr(self.window, "recommendation_labels", {})
        for index in range(widget.count()):
            item = widget.item(index)
            payload = item.data(Qt.UserRole)
            if not (isinstance(payload, (tuple, list)) and len(payload) == 2):
                continue
            name, _price = payload
            category = item.data(self.backend.CATALOG_CATEGORY_ROLE)
            item.setData(RECOMMENDATION_ROLE, labels.get((category, name)))
        self.reorder(widget)
        if widget is self.current_list():
            self.show_page(0)
        else:
            self.render_page(widget, 0)

    def show_page(self, page):
        widget = self.current_list()
        pages = max(1, ceil(widget.count() / self.page_size))
        self.page = max(0, min(int(page), pages - 1))
        self.render_page(widget, self.page)
        if widget.count():
            widget.setCurrentItem(widget.item(self.page * self.page_size))
        else:
            widget.clearSelection()
        first = self.page * self.page_size + 1 if widget.count() else 0
        last = min(widget.count(), (self.page + 1) * self.page_size)
        self.counter.setText(
            f"{first}–{last} de {widget.count()} · Página {self.page + 1}/{pages}"
        )
        self.previous.setEnabled(self.page > 0)
        self.next.setEnabled(self.page + 1 < pages)
        widget.scrollToTop()

    def render_page(self, widget, page):
        for index in range(widget.count()):
            item = widget.item(index)
            visible = page * self.page_size <= index < (page + 1) * self.page_size
            item.setHidden(not visible)
            if visible and widget.itemWidget(item) is None:
                item.setSizeHint(QSize(0, 44))
                widget.setItemWidget(item, self.row_widget(widget, item))

    def row_widget(self, widget, item):
        payload = item.data(Qt.UserRole)
        if not (isinstance(payload, (tuple, list)) and len(payload) == 2):
            # Message rows ("Cargando…", "Sin resultados") carry no item data;
            # unpacking them raised inside a Qt slot and stopped the page.
            message = QLabel(item.text())
            message.setObjectName("CatalogMessage")
            message.setAlignment(Qt.AlignCenter)
            return message
        row = CatalogRow(item)
        name, price = payload
        # Display only: the stored name, the search and the receipt keep the
        # full text; the list shows dose and dosage form on a second line.
        title, presentation = item_presentation(
            item.data(self.backend.CATALOG_CATEGORY_ROLE), name
        )
        label = CatalogNameLabel(title, tooltip=name)
        label.setObjectName("CatalogItemName")
        label.setAttribute(Qt.WA_TransparentForMouseEvents)
        detail = None
        if presentation:
            row.detailed = True
            detail = CatalogNameLabel(presentation, tooltip=name)
            detail.setObjectName("CatalogItemDetail")
            detail.setAttribute(Qt.WA_TransparentForMouseEvents)
        suggestion = item.data(RECOMMENDATION_ROLE)
        if suggestion:
            label = self.recommended_label(
                row,
                label,
                suggestion,
                dark=bool(getattr(self.window, "is_dark_mode", True)),
                detail=detail,
            )
        elif detail is not None:
            label = self.name_column(label, detail)
        price_label = QLabel(f"RD$ {float(price):,.2f}")
        price_label.setObjectName("CatalogPrice")
        price_label.setToolTip(price_label.text())
        price_label.setAttribute(Qt.WA_TransparentForMouseEvents)
        price_label.setFixedWidth(PRICE_WIDTH)
        price_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        star = QToolButton()
        star.setObjectName("DesignStar")
        star.setFixedWidth(STAR_WIDTH)
        favorite = bool(item.data(self.backend.CATALOG_FAVORITE_ROLE))
        star.setText("★" if favorite else "☆")
        star.setToolTip("Quitar de favoritos" if favorite else "Agregar a favoritos")
        star.clicked.connect(
            lambda: widget.favoriteToggled.emit(str(name), float(price), not favorite)
        )
        add = QPushButton("+  Añadir")
        add.setFixedWidth(ADD_WIDTH)
        add.setToolTip(f"Añadir {name} al recibo")
        add.setObjectName("DesignAdd")
        add.setProperty("preserveOriginalIcons", True)
        add.setAutoDefault(False)
        add.clicked.connect(lambda: self.add(widget, item))
        row.set_controls(label, price_label, star, add)
        row.set_cart_quantity(
            self.cart_quantities().get((item.data(self.backend.CATALOG_CATEGORY_ROLE), name), 0)
        )
        return row

    def cart_quantities(self):
        """``{(category, name): quantity}`` for the items now in the receipt."""
        window = self.window
        table = getattr(window, "cart_table", None)
        if table is None:
            return {}
        quantities = {}
        for index in range(table.rowCount()):
            category, name = table.item(index, 0), table.item(index, 1)
            if category is None or name is None:
                continue
            # The category cell reads "<emoji> Medicamentos".
            key = (category.text().split(" ", 1)[-1].strip(), name.text())
            quantities[key] = quantities.get(key, 0) + window._cart_quantity_value(index)
        return quantities

    def refresh_cart_badges(self):
        quantities = self.cart_quantities()
        for widget in self.window.source_lists.values():
            for index in range(widget.count()):
                item = widget.item(index)
                row = widget.itemWidget(item)
                payload = item.data(Qt.UserRole)
                if isinstance(row, CatalogRow) and isinstance(payload, (tuple, list)):
                    category = item.data(self.backend.CATALOG_CATEGORY_ROLE)
                    row.set_cart_quantity(quantities.get((category, payload[0]), 0))

    @staticmethod
    def name_column(*labels):
        """Stack the name with its quieter lines; clicks fall through to the row."""
        column = QWidget()
        column.setObjectName("CatalogNameColumn")
        column.setMinimumWidth(0)
        column.setAttribute(Qt.WA_TransparentForMouseEvents)
        layout = QVBoxLayout(column)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(1)
        layout.addStretch(1)
        for label in labels:
            layout.addWidget(label)
        layout.addStretch(1)
        return column

    @staticmethod
    def recommended_label(row, name_label, suggestion, dark=True, detail=None):
        row.recommended = True
        row.setProperty("recommendation", True)
        column = QWidget()
        column.setMinimumWidth(0)
        layout = QVBoxLayout(column)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(1)
        badge = QLabel("Recomendado por el sistema")
        diagnosis = CatalogNameLabel("Para: " + "; ".join(suggestion["diagnoses"]))
        row.recommendation_labels = (badge, diagnosis, name_label)
        CatalogWorkspace.paint_recommended(row, dark)
        layout.addWidget(badge)
        layout.addWidget(name_label)
        if detail is not None:
            layout.addWidget(detail)
        layout.addWidget(diagnosis)
        return column

    @staticmethod
    def paint_recommended(row, dark):
        row_style, badge_style, diagnosis_style, name_style = recommended_styles(dark)
        row.setStyleSheet(row_style)
        badge, diagnosis, name_label = row.recommendation_labels
        badge.setStyleSheet(badge_style)
        diagnosis.setStyleSheet(diagnosis_style)
        name_label.setStyleSheet(name_style)

    def apply_theme(self, dark):
        """Repaint visible recommendations; other rows follow the card sheet."""
        for widget in self.window.source_lists.values():
            for index in range(widget.count()):
                row = widget.itemWidget(widget.item(index))
                if getattr(row, "recommendation_labels", None):
                    self.paint_recommended(row, dark)

    def add(self, widget, item):
        widget.setCurrentItem(item)
        category = item.data(self.backend.CATALOG_CATEGORY_ROLE)
        self.window.add_selected_item(category_override=category)
