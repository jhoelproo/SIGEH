"""Two rare startup races: a simultaneous marker write and a late catalog refresh."""

from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
import shiboken6
from PySide6.QtWidgets import QApplication, QDoubleSpinBox, QWidget

import CALCULOS_QT as app
import sigeh_product


def _refuse_first(monkeypatch, refusals):
    """Make Path.replace fail like Windows does while another writer holds the file."""
    real_replace = Path.replace
    attempts = []

    def replace(self, target):
        attempts.append(self)
        if len(attempts) <= refusals:
            raise PermissionError(5, "Access is denied")
        return real_replace(self, target)

    monkeypatch.setattr(Path, "replace", replace)
    monkeypatch.setattr(sigeh_product.time, "sleep", lambda _seconds: None)
    return attempts


def test_marker_write_waits_out_a_simultaneous_writer(tmp_path, monkeypatch):
    target = tmp_path / "sigeh_production_epoch.json"
    target.write_text('"OLD"\n', encoding="utf-8")
    attempts = _refuse_first(monkeypatch, refusals=2)

    sigeh_product._write_json(target, "EPOCH-REAL")

    assert len(attempts) == 3
    assert target.read_text(encoding="utf-8") == '"EPOCH-REAL"\n'
    assert not list(tmp_path.glob("*.tmp"))


def test_marker_write_still_reports_a_lasting_refusal(tmp_path, monkeypatch):
    target = tmp_path / "sigeh_production_epoch.json"
    target.write_text('"OLD"\n', encoding="utf-8")
    attempts = _refuse_first(monkeypatch, refusals=1000)

    with pytest.raises(PermissionError):
        sigeh_product._write_json(target, "EPOCH-REAL")

    assert len(attempts) == len(sigeh_product._REPLACE_RETRY_DELAYS) + 1
    assert target.read_text(encoding="utf-8") == '"OLD"\n'
    assert not list(tmp_path.glob("*.tmp"))


class _BillingWindowStub(QWidget):
    """Only what set_current_ars_from_cache touches on its cached path."""

    def __init__(self, applied):
        super().__init__()
        self.service_type = "EMERGENCIA"
        self.sala_spin = QDoubleSpinBox(self)
        self.sala_spin.setMaximum(1_000_000)
        self._applied = applied

    def _apply_ars_runtime_data(self, ars_name, data):
        self._applied.append((ars_name, data))


@pytest.fixture
def cached_tariff():
    QApplication.instance() or QApplication([])
    name = "ARS CARRERA DE ARRANQUE"
    tariff = {"ars_id": 1, "sala_emergencia": 500, "catalogs": {}}
    app.ARS_RUNTIME_CACHE.put(name, tariff)
    return name, tariff


def test_cached_tariff_is_applied_on_the_next_event_loop_turn(cached_tariff):
    name, tariff = cached_tariff
    applied = []
    window = _BillingWindowStub(applied)
    try:
        app.MainWindow.set_current_ars_from_cache(window, name)
        assert applied == []
        assert window.sala_spin.value() == 500
        QApplication.processEvents()
        assert [entry[0] for entry in applied] == [name]
        assert applied[0][1]["sala_emergencia"] == tariff["sala_emergencia"]
    finally:
        shiboken6.delete(window)


def test_cached_tariff_is_not_applied_to_a_destroyed_window(cached_tariff):
    name, _tariff = cached_tariff
    applied = []
    window = _BillingWindowStub(applied)
    app.MainWindow.set_current_ars_from_cache(window, name)

    shiboken6.delete(window)
    QApplication.processEvents()

    assert applied == []
