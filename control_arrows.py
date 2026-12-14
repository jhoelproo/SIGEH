"""Flechas limpias para listas desplegables, fechas y campos numéricos.

Con una hoja de estilos propia Qt deja de dibujar la flecha nativa y muestra
un bisel gris al borde del control.  Aquí se generan cuatro flechas pequeñas
(arriba/abajo, activa/inactiva) con el color del tema y se devuelven las
reglas que las colocan.  No se empaqueta ningún recurso: las imágenes se
escriben una vez en la carpeta temporal del usuario.
"""

from __future__ import annotations

import tempfile
from pathlib import Path

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPen

_SIZE = 20  # Se dibuja al doble y Qt la reduce: bordes suaves a 100 % y 150 %.
_cache: dict[tuple[str, str], str] = {}


def _arrow_path(color: str, direction: str) -> str:
    """Devuelve la ruta (con "/") de la flecha pedida, creándola si falta."""
    key = (color.upper(), direction)
    if key in _cache:
        return _cache[key]
    folder = Path(tempfile.gettempdir()) / "sigeh-ui"
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"flecha-{direction}-{key[0].lstrip('#')}.png"
    if not target.is_file():
        image = QImage(_SIZE, _SIZE, QImage.Format_ARGB32_Premultiplied)
        image.fill(Qt.transparent)
        painter = QPainter(image)
        painter.setRenderHint(QPainter.Antialiasing, True)
        pen = QPen(QColor(color), 2.6)
        pen.setCapStyle(Qt.RoundCap)
        pen.setJoinStyle(Qt.RoundJoin)
        painter.setPen(pen)
        low, high = (7.0, 13.0) if direction == "abajo" else (13.0, 7.0)
        painter.drawPolyline(
            [QPointF(4.5, low), QPointF(10.0, high), QPointF(15.5, low)]
        )
        painter.end()
        if not image.save(str(target), "PNG"):
            raise OSError(f"No se pudo guardar {target}")
    _cache[key] = target.as_posix()
    return _cache[key]


def control_arrow_styles(color: str, disabled_color: str) -> str:
    """Reglas QSS de las flechas; cadena vacía si no se pudieron crear."""
    try:
        down = _arrow_path(color, "abajo")
        up = _arrow_path(color, "arriba")
        down_off = _arrow_path(disabled_color, "abajo")
        up_off = _arrow_path(disabled_color, "arriba")
    except Exception:
        # Sin flechas propias la aplicación sigue igual que antes.
        return ""
    return f"""
    QComboBox::drop-down, QDateEdit::drop-down {{
        subcontrol-origin: padding; subcontrol-position: center right;
        width: 22px; border: none; background: transparent;
    }}
    QComboBox::down-arrow, QDateEdit::down-arrow {{
        image: url("{down}"); width: 10px; height: 10px;
    }}
    QComboBox::down-arrow:disabled, QDateEdit::down-arrow:disabled {{
        image: url("{down_off}");
    }}
    QSpinBox::up-button, QDoubleSpinBox::up-button, QDateEdit::up-button {{
        subcontrol-origin: border; subcontrol-position: top right;
        width: 20px; border: none; background: transparent; margin: 2px 2px 0 0;
    }}
    QSpinBox::down-button, QDoubleSpinBox::down-button, QDateEdit::down-button {{
        subcontrol-origin: border; subcontrol-position: bottom right;
        width: 20px; border: none; background: transparent; margin: 0 2px 2px 0;
    }}
    QSpinBox::up-arrow, QDoubleSpinBox::up-arrow, QDateEdit::up-arrow {{
        image: url("{up}"); width: 9px; height: 9px;
    }}
    QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {{
        image: url("{down}"); width: 9px; height: 9px;
    }}
    QSpinBox::up-arrow:disabled, QDoubleSpinBox::up-arrow:disabled,
    QDateEdit::up-arrow:disabled {{ image: url("{up_off}"); }}
    QSpinBox::down-arrow:disabled, QDoubleSpinBox::down-arrow:disabled {{
        image: url("{down_off}");
    }}
    """


__all__ = ["control_arrow_styles"]
