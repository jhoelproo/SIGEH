"""Shared presentation accents; stored text, actions and states stay unchanged."""

import re

from PySide6.QtCore import QEvent, QObject, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QFont, QFontMetrics, QPainter, QPalette, QPen
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QWidget,
)

from app_icons import APP_ICONS
from sigeh_visual_theme import visual_theme_tokens


ACCENTS = {
    "blue": (
        "#65c3ff",
        "#075da8",
        "#10334f",
        "#e2f2ff",
        "#168bff",
        "#0565cd",
        "billing_receipts",
    ),
    "green": (
        "#70eaa0",
        "#116d36",
        "#103c2a",
        "#e2f7e9",
        "#1bab56",
        "#08783c",
        "verify",
    ),
    "amber": (
        "#ffce66",
        "#845300",
        "#493616",
        "#fff3d4",
        "#b77809",
        "#875402",
        "history",
    ),
    "purple": (
        "#d3acff",
        "#7137a8",
        "#32234b",
        "#f1e8ff",
        "#8a4fe0",
        "#5d2eb7",
        "billing_reports",
    ),
    "red": ("#ff98a1", "#a92736", "#48242d", "#ffe8eb", "#de4050", "#ac2035", "delete"),
    # Low-noise secondary actions (refresh, edit, open) in both themes.
    "neutral": (
        "#d5e1ee",
        "#2b3f55",
        "#1b2c3e",
        "#eef3f8",
        "#7d93aa",
        "#4a6076",
        "billing_receipts",
    ),
}


def accent_colors(tone, dark):
    foreground, light_foreground, background, light_background, start, end, icon = (
        ACCENTS.get(tone, ACCENTS["blue"])
    )
    return {
        "foreground": foreground if dark else light_foreground,
        "background": background if dark else light_background,
        "start": start,
        "end": end,
        "icon": icon,
    }


def _mix(first, second, amount):
    """Blend two opaque colours; ``amount`` is the share of ``second``."""
    one, two = QColor(first), QColor(second)
    return QColor(
        round(one.red() + (two.red() - one.red()) * amount),
        round(one.green() + (two.green() - one.green()) * amount),
        round(one.blue() + (two.blue() - one.blue()) * amount),
    ).name()


def action_palette(tone, dark, *, filled=True):
    """Resting/hover/pressed colours of an accent action.

    Filled actions sit on the darker end of the tone so white text keeps
    WCAG AA; the gradient is a barely visible 6 % lift, not a glossy ramp.
    Outline actions keep their tinted surface and a quiet tone border.
    """
    colors = accent_colors(tone, dark)
    if filled:
        base = colors["end"]
        return {
            "foreground": "#ffffff",
            "top": _mix(base, "#ffffff", 0.06),
            "background": base,
            "border": base,
            "hover": _mix(base, "#000000", 0.10),
            "pressed": _mix(base, "#000000", 0.22),
            "hover_text": "#ffffff",
        }
    surface = colors["background"]
    return {
        "foreground": colors["foreground"],
        "top": surface,
        "background": surface,
        "border": _mix(surface, colors["start"], 0.45),
        "hover": _mix(surface, colors["start"], 0.12),
        "pressed": _mix(surface, colors["start"], 0.20),
        "hover_text": colors["foreground"],
    }


def action_styles(tone, dark, *, filled=True, compact=False):
    colors = accent_colors(tone, dark)
    tokens = visual_theme_tokens(bool(dark))
    palette = action_palette(tone, dark, filled=filled)
    background = (
        "qlineargradient(x1:0,y1:0,x2:0,y2:1,"
        f"stop:0 {palette['top']},stop:1 {palette['background']})"
        if filled
        else palette["background"]
    )
    padding, height = ("3px 8px", 20) if compact else ("7px 12px", 22)
    return f"""
    QPushButton, QToolButton {{ background: {background}; color: {palette["foreground"]};
        border: 1px solid {palette["border"]}; border-radius: 7px;
        padding: {padding}; min-height: {height}px; font-weight: 700; }}
    QPushButton:hover:enabled, QToolButton:hover:enabled {{
        background: {palette["hover"]}; color: {palette["hover_text"]}; }}
    QPushButton:pressed:enabled, QToolButton:pressed:enabled {{
        background: {palette["pressed"]}; color: {palette["hover_text"]}; }}
    QPushButton:checked {{ background: {colors["end"]}; color: white;
        border-color: {colors["end"]}; }}
    QPushButton:focus, QToolButton:focus {{ border: 2px solid {tokens["border_focus"]}; }}
    QPushButton:disabled, QToolButton:disabled {{ background: {tokens["input_disabled_bg"]};
        color: {tokens["text_disabled"]}; border-color: {tokens["input_disabled_bg"]}; }}
    """


def style_action(button, tone, dark, *, filled=True, compact=False):
    button.setProperty("accentTone", tone)
    colors = accent_colors(tone, dark)
    button.setProperty(
        "semanticIconColor", "#ffffff" if filled else colors["foreground"]
    )
    button.setStyleSheet(action_styles(tone, dark, filled=filled, compact=compact))


def status_tone(text):
    value = str(text or "").casefold()
    for words, tone in (
        (("no facturado", "error", "rechazado", "cancelado"), "red"),
        (("facturado",), "blue"),
        (("listo", "completo", "pagado", "enviado"), "green"),
        (("exonerado", "histórico"), "purple"),
        (("revisar", "pendiente", "preliminar"), "amber"),
    ):
        if any(word in value for word in words):
            return tone
    return "blue"


def style_status_label(label, dark):
    colors = accent_colors(status_tone(label.text()), dark)
    label.setStyleSheet(
        f"color:{colors['foreground']};background:{colors['background']};"
        f"border:1px solid {colors['start']};border-radius:9px;"
        "padding:6px 9px;font-weight:800;"
    )


class WorkspaceRowDelegate(QStyledItemDelegate):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.dark = True

    def styled_option(self, option, index):
        styled = QStyleOptionViewItem(option)
        self.initStyleOption(styled, index)
        styled.backgroundBrush = QBrush(Qt.NoBrush)
        tokens = visual_theme_tokens(self.dark)
        styled.palette.setColor(QPalette.Text, QColor(tokens["text_primary"]))
        styled.palette.setColor(
            QPalette.HighlightedText, QColor(tokens["selection_text"])
        )
        return styled

    def paint(self, painter, option, index):
        styled = self.styled_option(option, index)
        style = option.widget.style() if option.widget else QApplication.style()
        style.drawControl(QStyle.CE_ItemViewItem, styled, painter, option.widget)


class StatusBadgeDelegate(WorkspaceRowDelegate):
    def paint(self, painter, option, index):
        styled = self.styled_option(option, index)
        text = styled.text
        styled.text = ""
        style = option.widget.style() if option.widget else QApplication.style()
        style.drawControl(QStyle.CE_ItemViewItem, styled, painter, option.widget)
        if not text:
            return
        colors = accent_colors(status_tone(text), self.dark)
        rect = QRectF(option.rect).adjusted(7, 7, -7, -7)
        if rect.height() > 22:
            rect.setTop(rect.center().y() - 11)
            rect.setHeight(22)
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setClipRect(option.rect)
        painter.setBrush(QColor(colors["background"]))
        painter.setPen(QPen(QColor(_mix(colors["background"], colors["start"], 0.55)), 1))
        painter.drawRoundedRect(rect, 11, 11)
        font = QFont("Segoe UI", 8)
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(QColor(colors["foreground"]))
        display = QFontMetrics(font).elidedText(
            text, Qt.ElideRight, max(0, int(rect.width()) - 8)
        )
        painter.drawText(rect, Qt.AlignCenter, display)
        painter.restore()


def metric_parts(text):
    lines = str(text or "").split("\n", 1)
    first, second = lines[0], lines[1] if len(lines) > 1 else ""
    number = re.compile(r"^(?:RD\$\s*|Facturados:\s*)?\d[\d,.]*")
    match = number.match(first)
    candidate, caption = (first, second) if match else (second, first)
    match = number.match(candidate)
    if not match:
        return "—", caption, candidate
    value = match.group().removeprefix("Facturados:").strip()
    detail = candidate[match.end() :].removeprefix(" recibos").strip(" ·")
    return value, caption, detail


class MetricTextPainter(QObject):
    def __init__(self, label):
        super().__init__(label)
        self.dark = True
        self.compact = False
        label.setMinimumHeight(62)
        label.installEventFilter(self)

    def eventFilter(self, watched, event):
        if event.type() != QEvent.Paint:
            return False
        value, caption, detail = metric_parts(watched.text())
        painter = QPainter(watched)
        tokens = visual_theme_tokens(self.dark)
        foreground, muted = tokens["text_primary"], tokens["text_muted"]
        if self.compact:
            self.paint_compact(painter, watched, value, caption, foreground, muted)
            painter.end()
            return True
        font = QFont("Segoe UI", 20)
        font.setBold(True)
        while (
            font.pointSize() > 10
            and QFontMetrics(font).horizontalAdvance(value) > watched.width()
        ):
            font.setPointSize(font.pointSize() - 1)
        painter.setFont(font)
        painter.setPen(QColor(foreground))
        painter.drawText(
            watched.rect().adjusted(0, 0, 0, -29), Qt.AlignLeft | Qt.AlignVCenter, value
        )
        font.setPointSize(9)
        font.setBold(False)
        painter.setFont(font)
        painter.setPen(QColor(muted))
        caption_rect = watched.rect().adjusted(0, 34, 0, -13)
        painter.drawText(
            caption_rect,
            Qt.AlignLeft | Qt.AlignVCenter,
            QFontMetrics(font).elidedText(caption, Qt.ElideRight, watched.width()),
        )
        painter.drawText(
            watched.rect().adjusted(0, 49, 0, 0),
            Qt.AlignLeft | Qt.AlignVCenter,
            QFontMetrics(font).elidedText(detail, Qt.ElideRight, watched.width()),
        )
        painter.end()
        return True

    @staticmethod
    def paint_compact(painter, watched, value, caption, foreground, muted):
        """One value over one caption: the KPI strip keeps ~50 px of height."""
        font = QFont("Segoe UI", 13)
        font.setBold(True)
        while (
            font.pointSize() > 9
            and QFontMetrics(font).horizontalAdvance(value) > watched.width()
        ):
            font.setPointSize(font.pointSize() - 1)
        half = watched.height() // 2 + 2
        painter.setFont(font)
        painter.setPen(QColor(foreground))
        painter.drawText(
            watched.rect().adjusted(0, 0, 0, -(watched.height() - half)),
            Qt.AlignLeft | Qt.AlignBottom,
            value,
        )
        font = QFont("Segoe UI", 8)
        painter.setFont(font)
        painter.setPen(QColor(muted))
        painter.drawText(
            watched.rect().adjusted(0, half, 0, 0),
            Qt.AlignLeft | Qt.AlignTop,
            QFontMetrics(font).elidedText(caption, Qt.ElideRight, watched.width()),
        )


class MetricCard(QWidget):
    def __init__(self, label, tone):
        super().__init__()
        self.tone = tone
        self.setObjectName("DesignMetricCard")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setProperty("accentTone", tone)
        self.body = QHBoxLayout(self)
        self.body.setContentsMargins(12, 9, 12, 9)
        self.body.setSpacing(10)
        self.icon = QLabel()
        self.icon.setAlignment(Qt.AlignCenter)
        self.icon.setFixedSize(42, 42)
        self.body.addWidget(self.icon)
        label.setObjectName("DesignMetricValue")
        label.setMinimumWidth(0)
        label.setWordWrap(True)
        self.body.addWidget(label, 1)
        self.painter = MetricTextPainter(label)
        self.set_theme(True)

    def set_compact(self, compact=True):
        """Shrink the card into one KPI cell of a horizontal strip."""
        compact = bool(compact)
        self.painter.compact = compact
        label = self.painter.parent()
        label.setMinimumHeight(34 if compact else 62)
        self.body.setContentsMargins(*((9, 5, 9, 5) if compact else (12, 9, 12, 9)))
        self.body.setSpacing(8 if compact else 10)
        self.icon.setFixedSize(*((30, 30) if compact else (42, 42)))
        self.set_theme(self.painter.dark)

    def set_theme(self, dark):
        colors = accent_colors(self.tone, dark)
        tokens = visual_theme_tokens(bool(dark))
        compact = self.painter.compact
        self.setStyleSheet(
            f"QWidget#DesignMetricCard {{ background:{tokens['panel_bg']};"
            f"border:1px solid {tokens['border_subtle']};border-radius:10px; }}"
            "QLabel#DesignMetricValue {background:transparent;border:none;padding:0;}"
        )
        border = _mix(colors["background"], colors["start"], 0.45)
        self.icon.setStyleSheet(
            f"background:{colors['background']};border:1px solid {border};"
            f"border-radius:{8 if compact else 11}px;"
        )
        size = 18 if compact else 26
        self.icon.setPixmap(
            APP_ICONS.icon(colors["icon"], size=size, color=colors["foreground"]).pixmap(
                size, size
            )
        )
        self.painter.dark = bool(dark)
        self.update()

    def add_action(self, button):
        button.setFixedWidth(24)
        self.body.addWidget(button)


def apply_metric_theme(container, dark):
    for card in container.findChildren(MetricCard):
        card.set_theme(dark)


def table_styles(dark):
    t = visual_theme_tokens(bool(dark))
    quiet = t["border_subtle"]
    return f"""
    QTableWidget {{background:{t["table_bg"]};alternate-background-color:{t["table_alt_bg"]};
        color:{t["text_primary"]};gridline-color:{quiet};border:1px solid {quiet};
        border-radius:8px;selection-background-color:{t["selection_bg"]};
        selection-color:{t["selection_text"]};}}
    QTableWidget QHeaderView::section {{background:{t["table_header_bg"]};
        color:{t["text_primary"]};border:0;border-right:1px solid {quiet};
        border-bottom:1px solid {quiet};padding:8px 5px;font-weight:700;}}
    QTableWidget::item {{padding:5px;}}
    """
