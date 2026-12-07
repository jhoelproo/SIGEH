import json
from pathlib import Path
from zipfile import ZipFile

import pytest

from database_config import write_bundled_database_url
from release_packaging import prepare_release, sha256_file


def _write_distribution(root: Path) -> Path:
    root.mkdir()
    (root / "SIGEH.exe").write_bytes(b"launcher")
    (root / "CALCULOS_QT.exe").write_bytes(b"main")
    internal = root / "_internal"
    internal.mkdir()
    (root / "version_config.json").write_text("{}", encoding="utf-8")
    (internal / "version_config.json").write_text("{}", encoding="utf-8")
    return root


@pytest.mark.parametrize(
    ("internal", "with_bundle"), [(True, False), (True, True), (False, True)]
)
def test_release_never_embeds_a_database_bundle(tmp_path: Path, internal, with_bundle):
    """Audit S4: the bundle key is public, so no channel may ship a bundle."""
    dist = _write_distribution(tmp_path / "dist")
    updater = tmp_path / "updater.exe"
    updater.write_bytes(b"updater")
    bundle = tmp_path / "database_url.bundle"
    write_bundled_database_url(bundle, "postgresql://user:pass@central/hospital")

    with pytest.raises(ValueError, match="retirado"):
        prepare_release(
            dist,
            updater,
            tmp_path / "release",
            version="1.0.10",
            internal_deployment=internal,
            backend_bundle=bundle if with_bundle else None,
        )
    assert not (tmp_path / "release").exists() or not any(
        (tmp_path / "release").iterdir()
    )


def test_release_rejects_python_cache_artifacts(tmp_path: Path):
    dist = _write_distribution(tmp_path / "dist")
    updater = tmp_path / "updater.exe"
    updater.write_bytes(b"updater")
    cache = dist / "_internal" / "module" / "__pycache__"
    cache.mkdir(parents=True)
    (cache / "runtime.cpython-314.pyc").write_bytes(b"compiled-cache")

    with pytest.raises(ValueError, match="archivos runtime"):
        prepare_release(
            dist,
            updater,
            tmp_path / "release",
            version="1.1.1",
        )


@pytest.mark.parametrize(
    "relative_path",
    ("lanzador_log.txt", "_internal/lanzador_log.txt", "_internal/LANZADOR_LOG.TXT"),
)
def test_release_rejects_launcher_logs(tmp_path: Path, relative_path: str):
    dist = _write_distribution(tmp_path / "dist")
    updater = tmp_path / "updater.exe"
    updater.write_bytes(b"updater")
    runtime_log = dist / relative_path
    runtime_log.write_text("synthetic launcher diagnostic", encoding="utf-8")
    release = tmp_path / "release"

    with pytest.raises(ValueError, match="archivos runtime"):
        prepare_release(dist, updater, release, version="1.2.10")

    assert not release.exists()


def test_public_release_archive_has_no_bootstrap_credentials(tmp_path: Path):
    dist = _write_distribution(tmp_path / "dist")
    updater = tmp_path / "updater.exe"
    updater.write_bytes(b"updater")

    result = prepare_release(dist, updater, tmp_path / "release", version="1.0.10")

    assert result["archive"].name == "SIGEH-1.0.10-windows-x64.zip"
    with ZipFile(result["archive"]) as archive:
        names = set(archive.namelist())
        assert not any(name.endswith("database_url.bundle") for name in names)
        assert not any(
            name.endswith((".db", ".sqlite", ".log", ".env")) for name in names
        )

    manifest = json.loads(result["manifest"].read_text(encoding="utf-8"))
    assert manifest["distribution_channel"] == "public"
    assert manifest["backend_bootstrap"] == "external_provisioning"
    assert manifest["published_at"] == manifest["packaged_at"]
    assert manifest["sha256"] == sha256_file(result["archive"])
    component_names = set(manifest["components"])
    assert component_names == {"SIGEH.exe", "CALCULOS_QT.exe", "SIGEH_Updater.exe"}

    files = json.loads(result["file_manifest"].read_text(encoding="utf-8"))
    listed = {item["relative_path"] for item in files["files"]}
    assert listed == names
    assert all(len(item["sha256"]) == 64 for item in files["files"])
