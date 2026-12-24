"""Accents that were saved with the wrong encoding, two odd letters for each one."""

from datetime import datetime
from pathlib import Path
import re
from unittest.mock import Mock

import pytest

import CALCULOS_QT as app

ROOT = Path(__file__).resolve().parents[1]
FOLDERS = ("", "ADMISION_PYSIDE6_V15", "admission_source", "migrations", "report_engine", "tests")
TEXTS = {".py", ".sql", ".html", ".css", ".js", ".json", ".spec", ".iss", ".md"}
DAMAGED = re.compile("[\u00c2\u00c3][\u0080-\u00bf\u0152-\u02dc\u2013-\u2122]|\ufffd")


def test_no_text_that_reaches_a_person_has_damaged_letters():
    files = [
        path
        for folder in FOLDERS
        for path in (ROOT / folder).glob("**/*" if folder else "*")
        if path.suffix in TEXTS and path.is_file()
    ]
    assert ROOT / "CALCULOS_QT.py" in files
    assert [
        f"{path.relative_to(ROOT)}:{number}"
        for path in files
        for number, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1)
        if DAMAGED.search(line) and not line.lstrip().startswith(("#", '"""'))
    ] == []


@pytest.mark.parametrize("role", [app.ROLE_ADMIN, app.ROLE_AUDIT])
def test_a_receipt_without_validation_saves_a_readable_reason(monkeypatch, role):
    monkeypatch.setattr(app, "FloatingToast", Mock())
    today = datetime.now()
    form = Mock(
        _pending_ars_correction=None,
        receipt_read_only=False,
        editing_recibo_id=None,
        editing_recibo_numero=None,
        current_admission_attention=None,
        current_verification_bypass=None,
        current_user={"username": "SYNTHETIC", "role": role},
        session_id="SYNTHETIC-SESSION",
        current_ars="FUTURO",
        _last_generate_time=0,
    )
    form.coverage_combo.currentText.return_value = "Asegurado"
    form.name_edit.text.return_value = "SYNTHETIC"
    form.date_edit.date.return_value = app.QDate(today.year, today.month, today.day)
    form.dx_edit.text.return_value = "SYNTHETIC"
    form.authorization_edit.text.return_value = "123456"
    form.cart_table.rowCount.return_value = 0
    form.sala_spin.value.return_value = 500

    app.MainWindow.generate_pdf(form)

    job = form.pdf_worker.submit.call_args.args[0]
    assert job["verification_bypass"]["reason"] == (
        "Facturación administrativa sin validación previa"
    )
