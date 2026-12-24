"""Regression checks use only disposable XLSX artifacts."""

from unittest.mock import Mock

import pytest
from openpyxl import Workbook

from admission_v15_adapter import load_v15_application_module


@pytest.fixture
def excel_module():
    return load_v15_application_module()


def test_partial_save_does_not_damage_previous_file(tmp_path, excel_module):
    v15 = excel_module
    target = tmp_path / "patients.xlsx"
    workbook = Workbook()
    workbook.save(target)
    previous = target.read_bytes()

    def partial_save(stream):
        stream.write(b"incomplete zip")
        raise OSError("simulated disk failure")

    with pytest.raises(OSError, match="disk failure"):
        v15.guardar_excel_seguro(
            Mock(save=partial_save), str(target), interactivo=False
        )
    assert target.read_bytes() == previous


@pytest.mark.parametrize("open_in_excel", [True, False])
def test_only_an_open_workbook_is_announced_as_open(
    tmp_path, monkeypatch, excel_module, open_in_excel
):
    v15 = excel_module
    monkeypatch.setattr(
        "excel_artifact.save_workbook", Mock(side_effect=PermissionError(13, "denied"))
    )
    monkeypatch.setattr(v15, "excel_canonical_in_use", lambda _path: open_in_excel)
    question = Mock(return_value=False)
    monkeypatch.setattr(v15.messagebox, "askretrycancel", question)

    assert not v15.guardar_excel_seguro(Mock(), str(tmp_path / "a.xlsx"), "exportar")

    title, text = question.call_args.args
    assert (title == "Excel abierto") is open_in_excel
    assert ("Cierre el archivo" in text) is open_in_excel
    assert "Reintentar" in text and "exportar" in text


def test_the_listing_state_survives_a_brief_lock(tmp_path, monkeypatch, excel_module):
    """The listing was already saved, yet the user was told that Excel was open."""
    import os

    v15 = excel_module
    monkeypatch.setattr(v15, "EXCEL_EXPORT_STATE_PATH", str(tmp_path / "state.json"))
    monkeypatch.setattr("excel_artifact._REPLACE_DELAY", 0)
    replace = os.replace
    refused = iter([PermissionError(13, "scanned"), PermissionError(13, "scanned")])

    def busy_twice(source, destination):
        for problem in refused:
            raise problem
        replace(source, destination)

    monkeypatch.setattr(os, "replace", busy_twice)
    v15._write_excel_export_state(revision="r1", status="SYNCED", patient_count=3)

    state = v15._read_excel_export_state()
    assert (state["excel_dataset_revision"], state["patient_count"]) == ("r1", 3)
    assert [path.name for path in tmp_path.iterdir()] == ["state.json"]


def test_corrupt_open_preserves_evidence_without_recreation(
    tmp_path, monkeypatch, excel_module
):
    v15 = excel_module
    target = tmp_path / "patients.xlsx"
    target.write_bytes(b"corrupt evidence")
    recreate = Mock()
    monkeypatch.setattr(v15, "recrear_excel_basico_por_corrupcion", recreate)
    monkeypatch.setattr(v15.messagebox, "showwarning", Mock())
    with pytest.raises(Exception):
        v15.abrir_excel_workbook_seguro(str(target))
    recreate.assert_not_called()
    assert target.read_bytes() == b"corrupt evidence"


def test_existing_corrupt_version_is_not_reported_as_empty(tmp_path, monkeypatch):
    import zipfile

    v15 = load_v15_application_module()
    monkeypatch.setattr(v15, "EXCEL_VERSIONED_DIR", str(tmp_path))
    monkeypatch.setattr(v15.messagebox, "showwarning", Mock())
    target = v15._versioned_excel_path(7, "synthetic")
    from pathlib import Path

    Path(target).write_bytes(b"evidence")
    with pytest.raises(zipfile.BadZipFile):
        v15._generate_versioned_excel(Mock(), {}, turn_id=7, transition_id="synthetic")
    assert Path(target).read_bytes() == b"evidence"
