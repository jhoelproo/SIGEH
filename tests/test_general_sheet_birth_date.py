"""Birth date on the printed admission sheet: General only, synthetic patients."""

import importlib

import pytest
from PySide6.QtPdf import QPdfDocument
from PySide6.QtWidgets import QApplication


def _module():
    return importlib.import_module("ADMISION_PYSIDE6_V15.facturacion_tabs_pyside6")


def _patient(**extra):
    data = {
        "Nombre": "PACIENTE PRUEBA NACIMIENTO",
        "Edad_num": 36,
        "Unidad": "Años",
        "Fecha": "08/12/2026",
        "Hora": "08:00 AM",
        "Sexo": "Femenino",
        "Dirección": "DIRECCION DE PRUEBA",
        "Nacionalidad": "DOMINICANA",
        "Aseguradora (ARS)": "SIN SEGURO",
        "NSS": "",
        "Cédula": "",
        "Teléfono": "",
    }
    data.update(extra)
    return data


def _first_page_text(path):
    application = QApplication.instance() or QApplication([])
    document = QPdfDocument()
    assert document.load(path) == QPdfDocument.Error.None_
    try:
        return document, document.getAllText(0).text()
    finally:
        assert application is not None


@pytest.fixture
def pdf(tmp_path, monkeypatch):
    module = _module()
    monkeypatch.setattr(module.tempfile, "tempdir", str(tmp_path))

    def build(sheet, **extra):
        path = module.crear_pdf_temporal(sheet, _patient(**extra), mostrar_error=False)
        assert path
        return path

    return build


def test_general_sheet_prints_the_birth_date_on_its_line(pdf):
    document, text = _first_page_text(pdf("GENERAL", FechaNacimiento="1990-03-05"))
    try:
        assert "05/03/1990" in text
        # Same row as Sexo/Edad/Cédula, right after "Fecha de Nacimiento:".
        found = _text_bounds(document, "05/03/1990")
        assert found, "la fecha no se encontró en la página"
        x, y = found[0]
        assert 290 <= x <= 330
        assert 215 <= y <= 240  # Qt measures from the top: 792 - 560 - ascent
    finally:
        document.close()


def _text_bounds(document, needle):
    import time

    from PySide6.QtCore import QModelIndex
    from PySide6.QtPdf import QPdfSearchModel

    model = QPdfSearchModel()
    model.setDocument(document)
    model.setSearchString(needle)
    deadline = time.monotonic() + 3
    while model.rowCount(QModelIndex()) == 0 and time.monotonic() < deadline:
        QApplication.processEvents()
        time.sleep(0.01)
    results = []
    for index in range(model.rowCount(QModelIndex())):
        link = model.resultAtIndex(index)
        if link.page() == 0 and link.rectangles():
            rect = link.rectangles()[0]
            results.append((rect.left(), rect.top()))
    return results


def test_general_sheet_without_birth_date_leaves_the_line_empty(pdf):
    document, text = _first_page_text(pdf("GENERAL"))
    document.close()
    assert "PACIENTE PRUEBA NACIMIENTO" in text
    assert "1990" not in text


@pytest.mark.parametrize("sheet", ["GINECOLOGIA", "PEDIATRIA"])
def test_gynaecology_and_paediatrics_never_print_the_birth_date(pdf, sheet):
    document, text = _first_page_text(pdf(sheet, FechaNacimiento="1990-03-05"))
    document.close()
    assert "PACIENTE PRUEBA NACIMIENTO" in text
    assert "05/03/1990" not in text
    assert "1990" not in text


def test_unusable_birth_date_is_not_printed(pdf):
    document, text = _first_page_text(pdf("GENERAL", FechaNacimiento="sin dato"))
    document.close()
    assert "sin dato" not in text


def test_reprint_from_history_keeps_the_stored_birth_date():
    module = _module()
    data = module.App._snapshot_a_datos(
        None,
        {
            "fecha": "08/12/2026",
            "hora": "08:00 AM",
            "nombre": "PACIENTE",
            "fecha_nacimiento": "1990-03-05",
        },
    )
    assert data["FechaNacimiento"] == "1990-03-05"
    assert module.App._snapshot_a_datos(
        None, {"fecha": "", "hora": "", "nombre": ""}
    )["FechaNacimiento"] == ""
