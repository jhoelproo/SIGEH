# -*- mode: python ; coding: utf-8 -*-

import json
import os
import shutil
import sys
from importlib.util import find_spec
from pathlib import Path
from zipfile import ZipFile

from PyInstaller.config import CONF
from PyInstaller.utils.hooks import collect_data_files, collect_submodules


ROOT = Path(SPECPATH).resolve()
ASSETS = ROOT / "assets"
PDF_ENGINE = ROOT / "pdf_engine"
REPORT_ENGINE = ROOT / "report_engine"
ADMISSION_SOURCE = ROOT / "admission_source"
ADMISSION_CORE = ADMISSION_SOURCE / "emergency_core"
SUMATRA_PDF = Path(
    os.environ.get("SIGEH_SUMATRA_PDF", ADMISSION_SOURCE / "SumatraPDF.exe")
).resolve()
V15_PACKAGE = "ADMISION_PYSIDE6_V15"
V15_SOURCE = (ROOT / V15_PACKAGE).resolve()
V15_ASSETS = V15_SOURCE / "assets"
V15_TEMPLATES = V15_SOURCE / "HOJAS"
V15_MODULE_FILES = tuple(
    V15_SOURCE / name
    for name in (
        "__init__.py",
        "admission_context.py",
        "admission_widget.py",
        "derivaciones_gineco.py",
        "facturacion_tabs_pyside6.py",
        "project_bootstrap.py",
        "qt_compat.py",
    )
)
V15_AVAILABLE = (
    V15_SOURCE.is_dir()
    and V15_ASSETS.is_dir()
    and V15_TEMPLATES.is_dir()
    and all(path.is_file() for path in V15_MODULE_FILES)
)
# La identidad institucional se entrega una sola vez desde assets/logo.jpg.
# V15 mantiene sus SVG funcionales bajo assets/; su LOGO_PATH se adapta en
# admission_v15_adapter.py antes de construir la interfaz.
V15_IMAGE_FILES = ()
ADMISSION_VALIDATION_MIGRATION = (
    ROOT / "migrations" / "20260801_admission_validation_history.sql"
)
BILLING_ADMISSION_BRIDGE_MIGRATION = (
    ROOT / "migrations" / "20260828_billing_admission_bridge_identity.sql"
)
BILLING_BYPASS_REVIEW_MIGRATION = (
    ROOT / "migrations" / "20260830_billing_bypass_authorization_review.sql"
)
ARS_HONORARIUM_MIGRATION = (
    ROOT / "migrations" / "20260820_ars_honorarium_prompt.sql"
)
PRIMARY_LEASE_MIGRATION = (
    ROOT / "migrations" / "20260820_admission_primary_lease_generation.sql"
)
DIAGNOSIS_RECOMMENDATIONS_MIGRATION = (
    ROOT / "migrations" / "20261024170830_diagnosis_recommendations.sql"
)


def collect_embedded_tcl_tk_data():
    """Bundle Tcl/Tk explicitly when Python ships its Tcl library as a zip.

    Python 3.14's Windows distribution stores Tcl in ``libtcl*.zip``.  The
    generic PyInstaller tkinter hook expects an unpacked ``_tcl_data`` tree,
    so the launcher fails before executing our self-test if that tree is not
    materialized.  The build work directory is used deliberately: source and
    user data remain untouched.
    """
    tcl_root = Path(sys.base_prefix) / "tcl"
    archive = next(iter(sorted(tcl_root.glob("libtcl*.zip"))), None)
    tk_data = tcl_root / "tk9.0"
    if archive is None or not tk_data.is_dir():
        raise FileNotFoundError(
            "No se encontraron los recursos Tcl/Tk requeridos por Python para el empaquetado."
        )
    extract_root = Path(CONF["workpath"]).resolve() / "embedded_tcl_data"
    init_file = extract_root / "init.tcl"
    if not init_file.is_file():
        extract_root.mkdir(parents=True, exist_ok=True)
        with ZipFile(archive) as source_archive:
            for member in source_archive.infolist():
                relative = Path(member.filename)
                if not relative.parts or relative.parts[0] != "tcl_library":
                    continue
                destination = extract_root.joinpath(*relative.parts[1:])
                if member.is_dir():
                    destination.mkdir(parents=True, exist_ok=True)
                    continue
                destination.parent.mkdir(parents=True, exist_ok=True)
                with source_archive.open(member) as source, destination.open("wb") as target:
                    shutil.copyfileobj(source, target)
    return [(str(extract_root), "_tcl_data"), (str(tk_data), "_tk_data")]


TCL_TK_DATAS = collect_embedded_tcl_tk_data()

REQUIRED_FILES = [
    ROOT / "CALCULOS_QT.py",
    ROOT / "app_icons.py",
    ROOT / "app_resources.py",
    ROOT / "admission_contract.py",
    ROOT / "admission_billing_consistency.py",
    ROOT / "admission_sheet_state.py",
    ROOT / "excel_artifact.py",
    ROOT / "billing_history_handoff.py",
    ROOT / "admission_specialty.py",
    ROOT / "excel_printing.py",
    ROOT / "turn_excel_delivery.py",
    ROOT / "admission_bridge.py",
    ROOT / "admission_v15_adapter.py",
    ROOT / "admission_statistical_reports.py",
    ROOT / "admission_report_tools.py",
    ROOT / "admission_report_favorites.py",
    ROOT / "admission_report_panels.py",
    ROOT / "admission_hybrid.py",
    ROOT / "admission_refresh_coordinator.py",
    ROOT / "patient_directory.py",
    ROOT / "patient_seed_tool.py",
    ROOT / "admission_database_import.py",
    ROOT / "sqlite_write_coordinator.py",
    ROOT / "offline_auth.py",
    ROOT / "private_insurance_exporter.py",
    ROOT / "lanzador.py",
    ROOT / "updater.py",
    ROOT / "database_config.py",
    ROOT / "sigeh_product.py",
    ROOT / "sigeh_update.py",
    ROOT / "update_download.py",
    ROOT / "update_payload.py",
    ROOT / "update_preparation.py",
    ROOT / "display_layout.py",
    ROOT / "historical_documents.py",
    ROOT / "receipt_documents.py",
    ROOT / "report_documents.py",
    ROOT / "responsive_validation.py",
    ADMISSION_VALIDATION_MIGRATION,
    BILLING_ADMISSION_BRIDGE_MIGRATION,
    BILLING_BYPASS_REVIEW_MIGRATION,
    ARS_HONORARIUM_MIGRATION,
    PRIMARY_LEASE_MIGRATION,
    DIAGNOSIS_RECOMMENDATIONS_MIGRATION,
    SUMATRA_PDF,
    ASSETS / "logo.jpg",
    ASSETS / "favicon.ico",
    PDF_ENGINE / "__init__.py",
    PDF_ENGINE / "renderer.py",
    PDF_ENGINE / "template.html",
    PDF_ENGINE / "styles.css",
    PDF_ENGINE / "letter_fit.js",
    REPORT_ENGINE / "__init__.py",
    REPORT_ENGINE / "data_service.py",
    REPORT_ENGINE / "excel_exporter.py",
    REPORT_ENGINE / "html_renderer.py",
    REPORT_ENGINE / "query.py",
    REPORT_ENGINE / "report_template.html",
    REPORT_ENGINE / "report_styles.css",
    ROOT / "version_config.json",
    ADMISSION_CORE / "__init__.py",
    *V15_MODULE_FILES,
    *V15_IMAGE_FILES,
    *(
        (
            V15_TEMPLATES / "EMERGENCIA GENERAL.pdf",
            V15_TEMPLATES / "EMERGENCIA GINECOLOGIA.pdf",
            V15_TEMPLATES / "EMERGENCIA PEDIATRICA.pdf",
        )
        if V15_AVAILABLE
        else ()
    ),
]
missing_files = [str(path) for path in REQUIRED_FILES if not path.is_file()]
missing_directories = []
if V15_AVAILABLE:
    missing_directories = [
        str(path) for path in (V15_ASSETS, V15_TEMPLATES) if not path.is_dir()
    ]
if missing_files or missing_directories:
    raise FileNotFoundError(
        "Faltan recursos requeridos para compilar:\n"
        + "\n".join(missing_files + missing_directories)
    )

if str(V15_SOURCE.parent) not in sys.path:
    sys.path.insert(0, str(V15_SOURCE.parent))


def find_playwright_browser():
    """Localiza el Chromium Headless Shell de la versión instalada."""
    playwright_spec = find_spec("playwright")
    if playwright_spec is None or not playwright_spec.submodule_search_locations:
        raise RuntimeError("Playwright no está instalado en el Python usado para compilar.")

    playwright_dir = Path(next(iter(playwright_spec.submodule_search_locations))).resolve()
    manifest_path = playwright_dir / "driver" / "package" / "browsers.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    browser_info = next(
        browser
        for browser in manifest["browsers"]
        if browser["name"] == "chromium-headless-shell"
    )
    revision = str(browser_info["revision"])
    folder_names = (
        f"chromium_headless_shell-{revision}",
        f"chromium-headless-shell-{revision}",
    )

    browser_roots = []
    configured_root = os.environ.get("PLAYWRIGHT_BROWSERS_PATH")
    if configured_root == "0":
        browser_roots.append(playwright_dir / "driver" / "package" / ".local-browsers")
    elif configured_root:
        browser_roots.append(Path(configured_root).expanduser())

    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        browser_roots.append(Path(local_app_data) / "ms-playwright")
    browser_roots.append(playwright_dir / "driver" / "package" / ".local-browsers")

    browser_dir = next(
        (
            root / folder_name
            for root in browser_roots
            for folder_name in folder_names
            if (root / folder_name).is_dir()
        ),
        None,
    )
    if browser_dir is None:
        raise FileNotFoundError(
            "No se encontró Chromium Headless Shell para Playwright "
            f"(revisión {revision}). Instálalo con el mismo Python del build: "
            "python -m playwright install chromium"
        )
    return browser_dir


PLAYWRIGHT_BROWSER = find_playwright_browser()
PLAYWRIGHT_DATAS = collect_data_files("playwright")
PLAYWRIGHT_HIDDEN_IMPORTS = collect_submodules("playwright")
OPENPYXL_DATAS = collect_data_files("openpyxl")
OPENPYXL_HIDDEN_IMPORTS = collect_submodules("openpyxl")
ADMISSION_CORE_HIDDEN_IMPORTS = [
    f"emergency_core.{path.stem}"
    for path in sorted(ADMISSION_CORE.glob("*.py"))
    if path.stem != "__init__"
]
V15_HIDDEN_IMPORTS = collect_submodules(V15_PACKAGE) if V15_AVAILABLE else []


def collect_qt_icu_runtime():
    """Place the ICU ABI used by QtCore beside Qt6Core.dll on Windows.

    Keeping these DLLs only at the frozen application's internal root lets
    Windows prefer an incompatible system ICU and produces WinError 127 while
    importing PySide6.QtCore on other PCs.
    """
    if os.name != "nt":
        return []
    system32 = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32"
    runtime = tuple(system32 / name for name in ("icu.dll", "icuuc.dll", "icuin.dll"))
    if all(path.is_file() for path in runtime):
        return [(str(path), "PySide6") for path in runtime]
    raise FileNotFoundError(
        "No se encontro el runtime ICU de Windows compatible con QtCore."
    )


QT_ICU_BINARIES = collect_qt_icu_runtime()

main_datas = [
    (str(ASSETS / "logo.jpg"), "assets"),
    (str(ASSETS / "favicon.ico"), "assets"),
    (str(PDF_ENGINE / "template.html"), "pdf_engine"),
    (str(PDF_ENGINE / "styles.css"), "pdf_engine"),
    (str(PDF_ENGINE / "letter_fit.js"), "pdf_engine"),
    (str(REPORT_ENGINE / "report_template.html"), "report_engine"),
    (str(REPORT_ENGINE / "report_styles.css"), "report_engine"),
    (str(ROOT / "version_config.json"), "."),
    (str(ADMISSION_VALIDATION_MIGRATION), "migrations"),
    (str(BILLING_ADMISSION_BRIDGE_MIGRATION), "migrations"),
    (str(BILLING_BYPASS_REVIEW_MIGRATION), "migrations"),
    (str(ARS_HONORARIUM_MIGRATION), "migrations"),
    (str(PRIMARY_LEASE_MIGRATION), "migrations"),
    (str(DIAGNOSIS_RECOMMENDATIONS_MIGRATION), "migrations"),
    (str(ADMISSION_CORE), "admission_source/emergency_core"),
    # V15 busca SumatraPDF directamente en sys._MEIPASS. En onedir este
    # destino queda en _internal/SumatraPDF.exe y permite imprimir sin una
    # instalación externa ni una ruta absoluta del equipo de desarrollo.
    (str(SUMATRA_PDF), "."),
    *[(str(source_path), V15_PACKAGE) for source_path in V15_IMAGE_FILES],
    *([(str(V15_ASSETS), f"{V15_PACKAGE}/assets")] if V15_AVAILABLE else []),
    *([(str(V15_TEMPLATES), f"{V15_PACKAGE}/HOJAS")] if V15_AVAILABLE else []),
    # V15 resuelve plantillas e identidad desde sys._MEIPASS al ejecutarse
    # empaquetada; se incluyen también en la raíz interna sin cambiar V15.
    *([(str(V15_TEMPLATES), "HOJAS")] if V15_AVAILABLE else []),
    *[(str(source_path), ".") for source_path in V15_IMAGE_FILES],
    (
        str(PLAYWRIGHT_BROWSER),
        f"playwright-browsers/{PLAYWRIGHT_BROWSER.name}",
    ),
] + PLAYWRIGHT_DATAS + OPENPYXL_DATAS + TCL_TK_DATAS

main_hidden_imports = sorted(
    set(
        [
            "pdf_engine",
            "pdf_engine.renderer",
            "psycopg2",
            "psycopg2.extras",
            "psycopg2.pool",
            "docx",
            "dotenv",
            "playwright.sync_api",
            "openpyxl",
            "historical_documents",
            "receipt_documents",
            "report_documents",
            # V15 se congela como paquete Python desde la raíz actual. Los
            # recursos físicos de V15 se agregan exclusivamente en ``datas``.
            "logging.handlers",
            "PyPDF2",
            "admission_hybrid",
            "admission_billing_consistency",
            "admission_sheet_state",
            "excel_artifact",
            "billing_history_handoff",
            "admission_specialty",
            "excel_printing",
            "turn_excel_delivery",
            "gui_blocking_work",
            "network_trust",
            "patient_birth_date",
            "admission_identity",
            "admission_projection_identity",
            "catalog_item_presentation",
            "control_arrows",
            "diagnostic_export",
            "database_schema",
            "receipt_saving",
            "senasa_plan",
            "senasa_plan_dialog",
            "admission_refresh_coordinator",
            "recommendation_config_events",
            "patient_directory",
            "patient_seed_tool",
            "admission_database_import",
            "offline_auth",
            "tkinter",
        ]
        + PLAYWRIGHT_HIDDEN_IMPORTS
        + OPENPYXL_HIDDEN_IMPORTS
        + ADMISSION_CORE_HIDDEN_IMPORTS
        + V15_HIDDEN_IMPORTS
    )
)


main_analysis = Analysis(
    [str(ROOT / "CALCULOS_QT.py")],
    pathex=[str(ROOT), str(ADMISSION_SOURCE), str(V15_SOURCE.parent)],
    binaries=QT_ICU_BINARIES,
    datas=main_datas,
    hiddenimports=main_hidden_imports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
main_analysis.datas = [
    entry
    for entry in main_analysis.datas
    if not (
        str(entry[0]).casefold().endswith((".log", ".pyc", ".pyo"))
        or any(
            part.casefold() == "__pycache__"
            for part in Path(str(entry[0])).parts
        )
    )
]
main_pyz = PYZ(main_analysis.pure)
main_exe = EXE(
    main_pyz,
    main_analysis.scripts,
    [],
    exclude_binaries=True,
    name="CALCULOS_QT",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=[str(ASSETS / "favicon.ico")],
)


launcher_analysis = Analysis(
    [str(ROOT / "lanzador.py")],
    pathex=[str(ROOT)],
    binaries=[],
    datas=[],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
launcher_pyz = PYZ(launcher_analysis.pure)
launcher_exe = EXE(
    launcher_pyz,
    launcher_analysis.scripts,
    [],
    exclude_binaries=True,
    name="SIGEH",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=[str(ASSETS / "favicon.ico")],
)


distribution = COLLECT(
    launcher_exe,
    main_exe,
    launcher_analysis.binaries,
    launcher_analysis.datas,
    main_analysis.binaries,
    main_analysis.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="SIGEH",
)
