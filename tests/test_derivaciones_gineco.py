import io
import json
import os
import sqlite3
from contextlib import closing
from datetime import datetime
from email.message import Message
from types import SimpleNamespace
from unittest.mock import Mock
from urllib.error import HTTPError, URLError

import pytest

from ADMISION_PYSIDE6_V15 import derivaciones_gineco as enlace


def test_arranque_real_prepara_bandeja_para_una_base_nueva_y_una_existente(
    tmp_path, monkeypatch
):
    from pathlib import Path
    from admission_v15_adapter import DEFAULT_V15_ROOT, _load_v15_modules

    monkeypatch.setenv("EMERGENCIAS_DATA_DIR", str(tmp_path))
    clase = _load_v15_modules(Path(DEFAULT_V15_ROOT)).database_class
    gestor = clase(
        db_name=str(tmp_path / "prueba.db"), session_context=SimpleNamespace()
    )
    assert not gestor.modo_salida_gineco(1)
    with closing(sqlite3.connect(gestor.db_name)) as db:
        db.execute("drop table gineco_envio")
    gestor._init_db()
    assert gestor.enviar_derivaciones_pendientes(lambda: True) == 0


@pytest.fixture
def cola(monkeypatch):
    monkeypatch.setenv("GINECO_PROYECTO", "a" * 20)
    monkeypatch.setenv("GINECO_TOKEN_ADMISION", "estacion-ficticia")
    with closing(sqlite3.connect(":memory:")) as db:
        db.executescript("""
            create table atenciones(id integer primary key, estado text, hoja text default 'GINECOLOGIA');
            insert into atenciones(id,estado) values(1,'ACTIVA'),(2,'ANULADA');
        """)
        enlace.preparar_bandeja(db)
        enlace.preparar_bandeja(db)
        yield db


def paciente(hora="12:30 PM", modo=enlace.SOLO_ENVIAR):
    return {
        enlace.PREFERENCIA: modo,
        "Nombre": "Nombre ficticio",
        "Fecha": "17/11/2026",
        "Hora": hora,
        "Edad_num": 0,
        "Unidad": "Años",
        "NSS": "N/S",
    }


@pytest.mark.parametrize(
    ("hora", "esperada"),
    [
        ("12:30 AM", "00:30"),
        ("12:30 PM", "12:30"),
        ("05:30 PM", "17:30"),
        ("19:30", "19:30"),
    ],
)
def test_hora_edades_y_envio_sin_identificadores(cola, hora, esperada):
    enlace.encolar(cola, 1, "GINECOLOGIA", paciente(hora))
    enlace.encolar(cola, 2, "GINECOLOGIA", paciente())
    enviados = []
    assert enlace.entregar_pendientes(cola, enviados.append) == 1
    sobre = json.loads(enviados[0])
    assert sobre["llegada"] == f"2026-11-17T{esperada}:00"
    assert sobre["visita"] == 1
    assert sobre["campos"]["edad"] == "0"
    assert sobre["campos"]["nss"] == sobre["campos"]["cedula"] == ""
    assert enlace.entregar_pendientes(cola, enviados.append) == 0


def test_fallo_reintento_y_rollback(cola):
    p = dict(
        paciente(),
        Unidad="Meses",
        NSS="001002003",
        Motivo="Consulta",
        Prioridad="Ordinaria",
    )
    enlace.encolar(cola, 1, "GINECOLOGIA", p)
    cola.commit()
    enviar = Mock(side_effect=TimeoutError)
    with pytest.raises(TimeoutError):
        enlace.entregar_pendientes(cola, enviar)
    registro = json.loads(enviar.call_args.args[0])
    assert "edad" not in registro["campos"]
    assert registro["campos"]["nss"] == p["NSS"]
    assert "motivo" not in registro["campos"]
    assert registro["prioridad"] == ""
    enviar.side_effect = None
    assert enlace.entregar_pendientes(cola, enviar) == 1
    assert enviar.call_args_list[0] == enviar.call_args_list[1]
    enlace.encolar(cola, 2, "GINECOLOGIA", p)
    cola.rollback()
    assert cola.execute("select count(*) from gineco_envio").fetchone() == (1,)


@pytest.mark.parametrize("modo", [*enlace.MODOS, None, "Desconocido"])
def test_cada_modo_persiste_aun_sin_credenciales(cola, monkeypatch, modo):
    monkeypatch.delenv("GINECO_PROYECTO")
    enlace.encolar(cola, 1, "GENERAL", paciente(modo=modo))
    assert cola.execute("SELECT COUNT(*) FROM gineco_envio").fetchone() == (0,)
    enlace.encolar(cola, 1, "GINECOLOGIA", paciente(modo=modo))
    guardado, sobre = cola.execute("SELECT modo, sobre FROM gineco_envio").fetchone()
    assert guardado == (modo if modo in enlace.MODOS else enlace.SOLO_IMPRIMIR)
    envia = modo in (enlace.SOLO_ENVIAR, enlace.ENVIAR_E_IMPRIMIR)
    assert bool(sobre) == envia
    assert enlace.entregar_pendientes(cola, Mock()) == int(envia)
    assert cola.execute("SELECT modo, sobre FROM gineco_envio").fetchone() == (
        guardado,
        None,
    )


def test_actualizacion_conserva_derivaciones_previas():
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("CREATE TABLE gineco_envio (visita INTEGER PRIMARY KEY, sobre TEXT)")
        db.executemany("INSERT INTO gineco_envio VALUES (?,?)", [(1, None), (2, "{}")])
        enlace.preparar_bandeja(db)
        enlace.preparar_bandeja(db)
        assert db.execute(
            "SELECT sobre,modo FROM gineco_envio ORDER BY visita"
        ).fetchall() == [
            (None, enlace.SOLO_ENVIAR),
            ("{}", enlace.SOLO_ENVIAR),
        ]


def test_preferencia_se_recupera_al_reabrir_admision(tmp_path, monkeypatch):
    from ADMISION_PYSIDE6_V15 import facturacion_tabs_pyside6 as admision

    monkeypatch.setattr(admision, "APP_SETTINGS_PATH", tmp_path / "prefs.json")
    assert (
        enlace.modo_configurado(admision.cargar_app_settings()) == enlace.SOLO_IMPRIMIR
    )
    for modo in enlace.MODOS:
        assert admision.guardar_app_settings({enlace.PREFERENCIA: modo})
        assert enlace.modo_configurado(admision.cargar_app_settings()) == modo


def test_transporte_acotado(monkeypatch):
    monkeypatch.setenv("GINECO_PROYECTO", "a" * 20)
    monkeypatch.setenv("GINECO_CLAVE_PUBLICA", "sb_publishable_control")
    monkeypatch.delenv("GINECO_TOKEN_ADMISION", raising=False)
    with pytest.raises(ValueError):
        enlace.enviar("{}")
    monkeypatch.setenv("GINECO_TOKEN_ADMISION", "ficticio")
    salida = Mock()
    respuesta = SimpleNamespace(status=204)
    from contextlib import nullcontext

    salida.open.return_value = nullcontext(respuesta)
    monkeypatch.setattr(enlace, "build_opener", lambda *args: salida)
    pendiente_antiguo = json.dumps(
        {
            "id": "estable",
            "prioridad": "Ordinaria",
            "campos": {"motivo": "Sintético", "nombre": "Prueba"},
        }
    )
    enlace.enviar(pendiente_antiguo)
    peticion = salida.open.call_args.args[0]
    assert peticion.full_url.endswith(".supabase.co/rest/v1/rpc/enviar_derivacion")
    assert json.loads(peticion.data) == {
        "id": "estable",
        "prioridad": "",
        "campos": {"nombre": "Prueba"},
    }
    assert peticion.get_header("X-gineco-estacion") == "ficticio"
    respuesta.status = 201
    with pytest.raises(HTTPError):
        enlace.enviar("{}")
    assert (
        enlace.SinRedireccion().redirect_request(None, None, None, None, None, None)
        is None
    )


def test_dos_visitas_se_entregan_con_la_conexion_real_de_sigeh(tmp_path, monkeypatch):
    from sqlite_write_coordinator import connect_local_sqlite

    monkeypatch.setenv("GINECO_PROYECTO", "a" * 20)
    monkeypatch.setenv("GINECO_TOKEN_ADMISION", "QA")
    with closing(connect_local_sqlite(tmp_path / "varias.db", operation="qa")) as db:
        db.executescript("""
            create table atenciones(id integer primary key, estado text, hoja text default 'GINECOLOGIA');
            insert into atenciones(id,estado) values(1,'ACTIVA'),(2,'ACTIVA');
        """)
        enlace.preparar_bandeja(db)
        for visita in (1, 2):
            enlace.encolar(db, visita, "GINECOLOGIA", paciente())
        db.commit()
        enviadas = []
        assert enlace.entregar_pendientes(db, enviadas.append) == 2
        assert [json.loads(s)["visita"] for s in enviadas] == [1, 2]
        assert enlace.entregar_pendientes(db, enviadas.append) == 0


@pytest.mark.parametrize("modo", [*enlace.MODOS, None])
@pytest.mark.parametrize("impresion_estado", ["NO_APLICA", "ENVIADO_A_IMPRESORA"])
def test_salida_local_o_derivada_notifica_a_facturacion(
    modo, impresion_estado, monkeypatch
):
    from ADMISION_PYSIDE6_V15 import facturacion_tabs_pyside6 as admision

    app = Mock()
    app.db.modo_salida_gineco.return_value = modo
    app._should_print_immediate_attention.return_value = False
    app._obtener_trabajo_salida_seguro.return_value = {
        "excel_estado": "COMPLETADO",
        "impresion_estado": impresion_estado,
    }
    app._procesar_excel_salida.return_value = ""
    app._procesar_impresion_salida.return_value = ""
    app._output_payloads = {}
    app._render_immediate_attention_pdf.return_value = SimpleNamespace(
        should_print=False, pdf_path="ficticio.pdf"
    )
    monkeypatch.setattr(admision, "programar_limpieza_pdf_temporal", Mock())
    app._post_to_ui.side_effect = lambda accion: accion()
    app._finalizar_salida_atencion.side_effect = lambda resultado: (
        admision.App._finalizar_salida_atencion(app, resultado)
    )
    admision.App._procesar_salida_atencion(
        app, 41, "GINECOLOGIA", {}, {}, abrir_pdf_final=True
    )
    if modo == enlace.SOLO_ENVIAR:
        app._render_immediate_attention_pdf.assert_not_called()
        app._procesar_impresion_salida.assert_not_called()
        app._open_immediate_attention_pdf.assert_not_called()
    else:
        app._render_immediate_attention_pdf.assert_called_once()
        assert app._render_immediate_attention_pdf.call_args.kwargs["should_print"] is (
            modo is not None and impresion_estado != "ENVIADO_A_IMPRESORA"
        )
        app._procesar_impresion_salida.assert_called_once()
        app._open_immediate_attention_pdf.assert_called_once_with(
            app._render_immediate_attention_pdf.return_value
        )
    app.db.notify_detail_sheet_generated.assert_called_once_with(41)
    app._release_output_inflight.assert_called_once_with(41)


@pytest.mark.parametrize("hoja", ["GINECOLOGIA", "GENERAL"])
def test_cancelar_la_confirmacion_deja_la_visita_sin_registrar(monkeypatch, hoja):
    from ADMISION_PYSIDE6_V15 import facturacion_tabs_pyside6 as admision

    app = Mock()
    app.app_settings = {
        enlace.PREFERENCIA: enlace.SOLO_ENVIAR,
        enlace.PREFERENCIA_ENVIO: True,
    }
    app._final_revalidation_ready = True
    app._begin_sheet_operational_validation.return_value = False
    app._generation_turn_config.return_value = {"turno": "QA"}
    app._validar_campos_o_alertar.return_value = paciente(), hoja
    app._buscar_duplicado_turno_actual.return_value = None
    monkeypatch.setattr(enlace, "habilitada", lambda: True)
    confirmar_local = Mock(return_value=False)
    monkeypatch.setattr(admision.messagebox, "askyesno", confirmar_local)
    admision.App.generar_pdf(app)
    confirmar_local.assert_called_once()
    assert ("enviará a Ginecología" in confirmar_local.call_args.args[1]) is (
        hoja == "GINECOLOGIA"
    )
    app.db.guardar_atencion.assert_not_called()


def test_consulta_programada_evita_solapamiento_y_respeta_cierre():
    from ADMISION_PYSIDE6_V15.facturacion_tabs_pyside6 import App

    app = Mock()
    app._shutdown_complete = False
    app._envio_gineco = None
    app.app_settings = {enlace.PREFERENCIA_ENVIO: False}
    App._sincronizar_ginecologia(app)
    app._start_worker.assert_not_called()
    app.app_settings[enlace.PREFERENCIA_ENVIO] = True
    App._sincronizar_ginecologia(app)
    app._start_worker.assert_called_once_with(
        app._entregar_ginecologia, name="envio-ginecologia"
    )
    app._envio_gineco.is_alive.return_value = True
    App._sincronizar_ginecologia(app)
    assert app._start_worker.call_count == 1
    app._envio_gineco.is_alive.return_value = False
    App._sincronizar_ginecologia(app)
    assert app._start_worker.call_count == 2
    app._shutdown_complete = True
    App._sincronizar_ginecologia(app)
    assert app.root.after.call_count == 4


def test_entrega_informa_error_recuperacion_y_bandeja_vacia():
    from ADMISION_PYSIDE6_V15.facturacion_tabs_pyside6 import App

    app = Mock()
    app._post_to_ui.side_effect = lambda accion: accion()
    app.db.enviar_derivaciones_pendientes.side_effect = [OSError(), 2, 0]
    for _ in range(3):
        App._entregar_ginecologia(app)
    assert [aviso.args[1] for aviso in app.set_status.call_args_list] == [
        "warning",
        "ok",
    ]


@pytest.mark.parametrize(
    ("sexo", "embarazada", "edad", "esperada"),
    [
        ("Femenino", True, "24", "GINECOLOGIA"),
        ("Femenino", False, "24", "GENERAL"),
        ("Masculino", True, "24", "GENERAL"),
        ("Femenino", False, "15", "PEDIATRIA"),
    ],
)
def test_solo_embarazada_activa_ginecologia(sexo, embarazada, edad, esperada):
    from ADMISION_PYSIDE6_V15.facturacion_tabs_pyside6 import App

    app = Mock()
    app.var_embarazada.get.return_value = embarazada
    app.var_sexo.get.return_value = sexo
    app.entry_edad.get.return_value = edad
    app.unidad_edad.get.return_value = "Años"
    assert App.determinar_hoja(app) == esperada


@pytest.mark.parametrize("etapa", ["PDF", "Impresión"])
def test_fallo_local_de_hoja_conserva_el_registro_y_reporta_etapa(etapa):
    from ADMISION_PYSIDE6_V15 import facturacion_tabs_pyside6 as admision

    app = Mock()
    app._obtener_trabajo_salida_seguro.return_value = {"excel_estado": "COMPLETADO"}
    app._render_immediate_attention_pdf.return_value = None
    app._procesar_excel_salida.return_value = ""
    app._procesar_impresion_salida.return_value = ""
    error = "Fallo de prueba"
    if etapa == "PDF":
        app._render_immediate_attention_pdf.side_effect = RuntimeError(error)
    else:
        app._procesar_impresion_salida.return_value = error
    app._post_to_ui.side_effect = lambda action: action()

    admision.App._procesar_salida_atencion(app, 41, "GENERAL", {}, {})

    resultado = app._finalizar_salida_atencion.call_args.args[0]
    assert resultado["atencion_id"] == 41
    assert resultado["errores"] == {etapa: error}
    app.db.modo_salida_gineco.assert_not_called()


@pytest.mark.parametrize(
    ("hoja", "habilitada", "aceptada"),
    [
        ("GINECOLOGIA", True, True),
        ("GINECOLOGIA", False, False),
        ("GENERAL", True, False),
    ],
)
def test_cedula_ausente_solo_es_excepcion_si_se_deriva(
    hoja, habilitada, aceptada, monkeypatch
):
    from ADMISION_PYSIDE6_V15 import facturacion_tabs_pyside6 as admision

    app = Mock()
    app.app_settings = {
        "validation_allow_missing_phone": True,
        "validation_allow_missing_cedula": False,
        "validation_warn_ars_sin_seguro": False,
        enlace.PREFERENCIA: enlace.SOLO_ENVIAR,
        enlace.PREFERENCIA_ENVIO: habilitada,
    }
    for field in ("telefono", "cedula", "nss", "direccion", "nacionalidad", "ars", "nacimiento"):
        getattr(app, f"entry_{field}").get.return_value = ""
    app.entry_nombre.get.return_value = "Paciente de prueba"
    app.entry_edad.get.return_value = "30"
    app.unidad_edad.get.return_value = "Años"
    app.var_sexo.get.return_value = "Femenino"
    app.determinar_hoja.return_value = hoja
    monkeypatch.setattr(enlace, "habilitada", lambda: habilitada)

    resultado = admision.App._validar_campos_o_alertar(app)

    if aceptada:
        datos, seleccionada = resultado
        assert seleccionada == hoja
        assert datos["Cédula"] == datos["NSS"] == ""
    else:
        assert resultado is None
        assert app._highlight_error.call_args.args[0] is app.entry_cedula


def test_selector_de_admision_muestra_y_guarda_opciones(tmp_path, monkeypatch):
    from PySide6.QtCore import QEventLoop, QTimer
    from PySide6.QtWidgets import (
        QApplication,
        QCheckBox,
        QComboBox,
        QPushButton,
        QTabWidget,
    )

    from admission_v15_adapter import (
        AdmissionV15EventBus,
        AdmissionV15Factory,
        load_v15_application_module,
    )

    monkeypatch.setenv("EMERGENCIAS_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("GINECO_PROYECTO", raising=False)
    module = load_v15_application_module()
    monkeypatch.setattr(module, "APP_SETTINGS_PATH", tmp_path / "preferencias.json")
    monkeypatch.setattr(module.messagebox, "showinfo", Mock())
    qt = QApplication.instance() or QApplication([])
    host = SimpleNamespace(
        connection_factory=lambda: None,
        user={
            "id": 1,
            "username": "qa",
            "full_name": "Usuario de prueba",
            "role": "administrador",
        },
        session_id="qa-gineco",
        device_id="qa-gineco",
        device_name="QA",
        current_shift={},
        configuration={},
        logger=None,
        event_bus=AdmissionV15EventBus(),
    )
    widget = AdmissionV15Factory(
        host,
        session_checker=lambda: True,
        users_provider=lambda: [dict(host.user)],
        credential_verifier=lambda *_args: None,
    ).create_widget()
    admision = widget.admission
    try:
        assert admision.check_embarazada.text() == "Embarazada"
        assert not hasattr(admision, "check_ginecologia")
        admision._abrir_configuracion_interna()
        ventana = admision.configuracion_interna_win
        loop = QEventLoop()
        QTimer.singleShot(600, loop.quit)
        loop.exec()
        pestanas = ventana.findChildren(QTabWidget)
        general = next(
            tab
            for tab in pestanas
            if any(tab.tabText(i) == "Preferencias" for i in range(tab.count()))
        )
        general.setCurrentIndex(
            next(
                i
                for i in range(general.count())
                if general.tabText(i) == "Preferencias"
            )
        )
        preferencias = next(
            tab
            for tab in pestanas
            if any(tab.tabText(i) == "Ginecología" for i in range(tab.count()))
        )
        indice = next(
            i
            for i in range(preferencias.count())
            if preferencias.tabText(i) == "Ginecología"
        )
        preferencias.setCurrentIndex(indice)
        qt.processEvents()
        selector = preferencias.currentWidget().findChild(QComboBox)
        interruptor = preferencias.currentWidget().findChild(QCheckBox)
        assert interruptor.text() == "Habilitar envío a Ginecología"
        assert not interruptor.isChecked()
        assert not selector.isEnabled()
        interruptor.click()
        assert selector.isEnabled()
        assert not selector.isEditable()
        assert (
            tuple(selector.itemText(i) for i in range(selector.count())) == enlace.MODOS
        )
        assert selector.currentText() == enlace.SOLO_IMPRIMIR
        selector.setCurrentText(enlace.ENVIAR_E_IMPRIMIR)
        guardar = next(
            boton
            for boton in ventana.findChildren(QPushButton)
            if "Guardar preferencias" in boton.text()
        )
        guardar.click()
        assert enlace.envio_activo(module.cargar_app_settings())
        assert (
            enlace.modo_configurado(module.cargar_app_settings())
            == enlace.ENVIAR_E_IMPRIMIR
        )
        assert (
            enlace.modo_configurado(admision.app_settings) == enlace.ENVIAR_E_IMPRIMIR
        )
        interruptor.click()
        assert not selector.isEnabled()
        guardar_original = module.guardar_app_settings
        warning = Mock()
        with monkeypatch.context() as failure:
            failure.setattr(module, "guardar_app_settings", lambda _settings: False)
            failure.setattr(module.messagebox, "showwarning", warning)
            guardar.click()
        warning.assert_called_once()
        assert enlace.envio_activo(admision.app_settings)
        assert enlace.envio_activo(module.cargar_app_settings())
        assert module.guardar_app_settings is guardar_original
        guardar.click()
        assert not enlace.envio_activo(module.cargar_app_settings())
        assert (
            enlace.modo_configurado(module.cargar_app_settings())
            == enlace.ENVIAR_E_IMPRIMIR
        )
        ventana.destroy()
    finally:
        widget.shutdown()
        widget.deleteLater()


@pytest.mark.parametrize("modo", enlace.MODOS)
def test_guardar_atencion_persiste_la_salida_y_el_estado_del_documento(
    modo, tmp_path, monkeypatch
):
    from datetime import date, time
    from pathlib import Path

    from admission_v15_adapter import DEFAULT_V15_ROOT, _load_v15_modules

    monkeypatch.setenv("EMERGENCIAS_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("GINECO_TOKEN_ADMISION", raising=False)
    clase = _load_v15_modules(Path(DEFAULT_V15_ROOT)).database_class
    ahora = datetime.combine(date(2026, 11, 18), time(10))
    turno = {
        "fecha_base": ahora.date(),
        "turno_codigo": "8AM_8AM",
        "representante": "OPERADOR PRUEBA",
        "inicio_real_dt": ahora,
        "administrative_override": True,
    }
    sesion = SimpleNamespace(
        audit_actor="qa", role="administrador", session_id="prueba"
    )
    db = clase(db_name=str(tmp_path / "admision.db"), session_context=sesion)
    datos = dict(paciente("10:15", modo), Sexo="Femenino", Fecha="18/11/2026")
    atencion = db.guardar_atencion(datos, "GINECOLOGIA", turno)
    db = clase(db_name=db.db_name, session_context=sesion)

    assert db.modo_salida_gineco(atencion) == modo
    estado = "NO_APLICA" if modo == enlace.SOLO_ENVIAR else "PENDIENTE"
    salida = db.obtener_trabajo_salida(atencion)
    assert salida["pdf_estado"] == salida["impresion_estado"] == estado
    with closing(db._connect()) as conn:
        assert enlace.entregar_pendientes(conn, Mock()) == int(
            enlace.requiere_envio(modo)
        )
    assert db.modo_salida_gineco(atencion) == modo


@pytest.mark.parametrize(
    ("hoja", "modo", "vinculada", "activa", "confirmar"),
    [
        ("GINECOLOGIA", enlace.SOLO_IMPRIMIR, False, True, True),
        ("GINECOLOGIA", enlace.SOLO_ENVIAR, False, True, True),
        ("GINECOLOGIA", enlace.ENVIAR_E_IMPRIMIR, True, True, True),
        ("GENERAL", enlace.ENVIAR_E_IMPRIMIR, True, True, True),
        ("GINECOLOGIA", enlace.SOLO_ENVIAR, True, False, True),
        ("GINECOLOGIA", enlace.ENVIAR_E_IMPRIMIR, True, False, False),
        ("GINECOLOGIA", enlace.SOLO_ENVIAR, True, True, False),
    ],
)
def test_el_formulario_guarda_el_modo_configurado_al_confirmar(
    hoja, modo, vinculada, activa, confirmar, monkeypatch
):
    from ADMISION_PYSIDE6_V15 import facturacion_tabs_pyside6 as admision

    app = Mock()
    app.app_settings = {
        enlace.PREFERENCIA: modo,
        enlace.PREFERENCIA_ENVIO: activa,
        "validation_confirm_before_generate": confirmar,
        "validation_warn_ars_sin_seguro": False,
    }
    app._final_revalidation_ready = True
    app._begin_sheet_operational_validation.return_value = False
    app._generation_turn_config.return_value = {"turno": "QA"}
    app._validar_campos_o_alertar.return_value = paciente(modo=None), hoja
    app._validar_campos_o_alertar.return_value[0].pop(enlace.PREFERENCIA)
    app._buscar_duplicado_turno_actual.return_value = None
    app.db.guardar_atencion.return_value = 41
    app.db.obtener_revision_nss_atencion.return_value = None
    confirmar_local = Mock(return_value=True)
    monkeypatch.setattr(enlace, "habilitada", lambda: vinculada)
    monkeypatch.setattr(admision.messagebox, "askyesno", confirmar_local)

    admision.App.generar_pdf(app)

    app.db.guardar_atencion.assert_called_once()
    datos = app.db.guardar_atencion.call_args.args[0]
    esperado = modo if activa else enlace.SOLO_IMPRIMIR
    assert datos.get(enlace.PREFERENCIA) == (
        esperado if hoja == "GINECOLOGIA" else None
    )
    assert "Motivo" not in datos and "Prioridad" not in datos
    app._iniciar_salida_atencion.assert_called_once()
    if confirmar:
        confirmar_local.assert_called_once()
        aviso = "quedará pendiente" in confirmar_local.call_args.args[1]
        assert aviso is (
            hoja == "GINECOLOGIA" and enlace.requiere_envio(esperado) and not vinculada
        )
    else:
        confirmar_local.assert_not_called()


@pytest.mark.parametrize("switch", [None, False, True, "True", 1])
def test_solo_una_preferencia_booleana_explicitamente_activa_envia(switch):
    preferences = {enlace.PREFERENCIA: enlace.SOLO_ENVIAR}
    if switch is not None:
        preferences[enlace.PREFERENCIA_ENVIO] = switch
    assert enlace.modo_efectivo(preferences) == (
        enlace.SOLO_ENVIAR if switch is True else enlace.SOLO_IMPRIMIR
    )


def test_desactivar_pausa_el_lote_sin_perder_envios(cola):
    cola.execute("UPDATE atenciones SET estado='ACTIVA' WHERE id=2")
    for atencion in (1, 2):
        enlace.encolar(cola, atencion, "GINECOLOGIA", paciente())
    envio_activo = False
    encomiendas = []

    def enviar(sobre):
        nonlocal envio_activo
        encomiendas.append(json.loads(sobre)["visita"])
        envio_activo = False

    assert (
        enlace.entregar_pendientes(cola, enviar, puede_entregar=lambda: envio_activo)
        == 0
    )
    assert encomiendas == []
    envio_activo = True
    assert (
        enlace.entregar_pendientes(cola, enviar, puede_entregar=lambda: envio_activo)
        == 1
    )
    assert encomiendas == [1]
    envio_activo = True
    assert (
        enlace.entregar_pendientes(cola, enviar, puede_entregar=lambda: envio_activo)
        == 1
    )
    assert encomiendas == [1, 2]


def test_worker_consulta_el_interruptor_y_el_cierre_antes_de_cada_envio():
    from ADMISION_PYSIDE6_V15.facturacion_tabs_pyside6 import App

    app = Mock()
    app._shutdown_complete = False
    app.app_settings = {enlace.PREFERENCIA_ENVIO: True}
    app.db.enviar_derivaciones_pendientes.return_value = 0
    App._entregar_ginecologia(app)
    puede_entregar = app.db.enviar_derivaciones_pendientes.call_args.args[0]
    assert puede_entregar()
    app.app_settings[enlace.PREFERENCIA_ENVIO] = False
    assert not puede_entregar()
    app.app_settings[enlace.PREFERENCIA_ENVIO] = True
    app._shutdown_complete = True
    assert not puede_entregar()


def respuesta(codigo, cuerpo=b""):
    return HTTPError(
        "https://ficticio.invalid", codigo, "Ficticia", Message(), io.BytesIO(cuerpo)
    )


class Consultorio:
    """Stands in for Gynecology: answers with the error set for each visit."""

    def __init__(self, **errores):
        self.errores = {int(visita[1:]): error for visita, error in errores.items()}
        self.intentos = []
        self.recibidas = []

    def __call__(self, sobre):
        datos = json.loads(sobre)
        self.intentos.append(datos["visita"])
        error = self.errores.get(datos["visita"])
        if error is not None:
            raise error() if callable(error) else error
        self.recibidas.append(datos)

    @property
    def visitas(self):
        return [datos["visita"] for datos in self.recibidas]


@pytest.fixture
def cuatro(cola):
    cola.execute("DELETE FROM atenciones")
    for visita in (1, 2, 3, 4):
        cola.execute("INSERT INTO atenciones(id,estado) VALUES (?,'ACTIVA')", (visita,))
        enlace.encolar(cola, visita, "GINECOLOGIA", paciente())
    cola.commit()
    return cola


def test_las_pruebas_nunca_ven_el_enlace_real():
    assert not [nombre for nombre in os.environ if nombre.upper().startswith("GINECO")]
    assert not enlace.habilitada()


def test_un_rechazo_aparta_solo_a_esa_paciente(cuatro):
    falta = rb'{"code":"P0001","message":"Falta el tel\u00e9fono.\n"}'
    consultorio = Consultorio(v1=lambda: respuesta(400, falta))
    original = cuatro.execute(
        "SELECT sobre FROM gineco_envio WHERE visita=1"
    ).fetchone()[0]

    assert enlace.entregar_pendientes(cuatro, consultorio) == 3
    assert consultorio.visitas == [2, 3, 4]

    sobre, motivo, cuando = cuatro.execute(
        "SELECT sobre,rechazo,rechazado_en FROM gineco_envio WHERE visita=1"
    ).fetchone()
    assert sobre == original
    assert motivo == "Falta el teléfono."
    assert cuando
    assert not cuatro.in_transaction

    for _ in range(20):
        assert enlace.entregar_pendientes(cuatro, consultorio) == 0
    assert consultorio.intentos == [1, 2, 3, 4]

    consultorio.errores.clear()
    enlace.encolar(cuatro, 1, "GINECOLOGIA", dict(paciente(), Teléfono="8095550101"))
    assert enlace.entregar_pendientes(cuatro, consultorio) == 1
    corregida = consultorio.recibidas[-1]
    assert corregida["campos"]["telefono"] == "8095550101"
    assert corregida["id"] == json.loads(original)["id"]
    assert cuatro.execute(
        "SELECT sobre,rechazo,rechazado_en FROM gineco_envio WHERE visita=1"
    ).fetchone() == (None, None, None)


@pytest.mark.parametrize("codigo", [400, 409, 410, 413, 422, 499])
def test_los_demas_4xx_son_un_rechazo_de_la_paciente(cuatro, codigo):
    consultorio = Consultorio(v2=lambda: respuesta(codigo, b"<html>"))
    assert enlace.entregar_pendientes(cuatro, consultorio) == 3
    assert consultorio.visitas == [1, 3, 4]
    motivo = cuatro.execute(
        "SELECT rechazo FROM gineco_envio WHERE visita=2"
    ).fetchone()[0]
    assert str(codigo) in motivo


@pytest.mark.parametrize(
    "fallo",
    [
        *(lambda codigo=codigo: respuesta(codigo) for codigo in (401, 403, 404, 405)),
        *(lambda codigo=codigo: respuesta(codigo) for codigo in (408, 429)),
        *(lambda codigo=codigo: respuesta(codigo) for codigo in (500, 502, 503, 504)),
        *(lambda codigo=codigo: respuesta(codigo) for codigo in (201, 302)),
        lambda: URLError(OSError("sin red")),
        TimeoutError,
        ConnectionResetError,
    ],
    ids=[
        *("401", "403", "404", "405", "408", "429"),
        *("500", "502", "503", "504", "201", "302"),
        *("sin-red", "tiempo-agotado", "conexion-cortada"),
    ],
)
def test_un_fallo_del_enlace_detiene_la_vuelta_y_conserva_el_orden(cuatro, fallo):
    antes = cuatro.execute("SELECT * FROM gineco_envio WHERE visita>1").fetchall()
    consultorio = Consultorio(v2=fallo)
    for _ in range(2):
        with pytest.raises(OSError):
            enlace.entregar_pendientes(cuatro, consultorio)
    assert consultorio.intentos == [1, 2, 2]
    assert (
        cuatro.execute("SELECT * FROM gineco_envio WHERE visita>1").fetchall() == antes
    )
    consultorio.errores.clear()
    assert enlace.entregar_pendientes(cuatro, consultorio) == 3
    assert consultorio.visitas == [1, 2, 3, 4]


def test_un_rechazo_previo_al_corte_de_red_queda_guardado(cuatro):
    consultorio = Consultorio(v1=lambda: respuesta(422), v3=TimeoutError)
    with pytest.raises(TimeoutError):
        enlace.entregar_pendientes(cuatro, consultorio)
    assert cuatro.execute(
        "SELECT visita,sobre IS NULL,rechazo IS NULL FROM gineco_envio ORDER BY visita"
    ).fetchall() == [(1, 0, 0), (2, 1, 1), (3, 0, 1), (4, 0, 1)]


def test_mas_rechazos_que_una_vuelta_no_tapan_la_cola(cola):
    cola.execute("DELETE FROM atenciones")
    for visita in range(1, 62):
        cola.execute("INSERT INTO atenciones(id,estado) VALUES (?,'ACTIVA')", (visita,))
        enlace.encolar(cola, visita, "GINECOLOGIA", paciente())
    consultorio = Consultorio(
        **{f"v{visita}": lambda: respuesta(400) for visita in range(1, 61)}
    )
    assert enlace.entregar_pendientes(cola, consultorio) == 0
    assert enlace.entregar_pendientes(cola, consultorio) == 1
    assert consultorio.visitas == [61]


def test_una_correccion_durante_el_envio_no_hereda_el_rechazo(cuatro):
    def corregida_mientras_se_enviaba():
        enlace.encolar(
            cuatro, 1, "GINECOLOGIA", dict(paciente(), Teléfono="8095550101")
        )
        return respuesta(400)

    consultorio = Consultorio(v1=corregida_mientras_se_enviaba)
    assert enlace.entregar_pendientes(cuatro, consultorio) == 3
    consultorio.errores.clear()
    assert enlace.entregar_pendientes(cuatro, consultorio) == 1
    assert consultorio.recibidas[-1]["campos"]["telefono"] == "8095550101"


@pytest.mark.parametrize(
    ("cuerpo", "motivo"),
    [
        (b'{"message":"  NSS\\n repetido "}', "NSS repetido"),
        (json.dumps({"message": "x" * 900}).encode(), "x" * 300),
        *(
            (cuerpo, "Ginecología no aceptó los datos (respuesta 400).")
            for cuerpo in (b"", b"<html>", b"[]", b'"x"', b'{"message":null}', b"\xff")
        ),
    ],
)
def test_motivo_del_rechazo(cuerpo, motivo):
    assert enlace.motivo_del_rechazo(respuesta(400, cuerpo)) == motivo


def test_el_transporte_entrega_el_motivo_sin_usar_la_red(cuatro, monkeypatch):
    monkeypatch.setenv("GINECO_CLAVE_PUBLICA", "sb_publishable_control")
    salida = Mock()
    salida.open.side_effect = lambda *_a, **_k: (_ for _ in ()).throw(
        respuesta(400, b'{"message":"Falta el nombre."}')
    )
    monkeypatch.setattr(enlace, "build_opener", lambda *_args: salida)
    assert enlace.entregar_pendientes(cuatro) == 0
    assert salida.open.call_count == 4
    assert cuatro.execute(
        "SELECT DISTINCT rechazo FROM gineco_envio WHERE sobre IS NOT NULL"
    ).fetchall() == [("Falta el nombre.",)]


@pytest.mark.parametrize(
    "tabla",
    [
        "visita INTEGER PRIMARY KEY, sobre TEXT",
        "visita INTEGER PRIMARY KEY, sobre TEXT, modo TEXT NOT NULL DEFAULT 'Solo enviar'",
        """visita INTEGER PRIMARY KEY REFERENCES atenciones(id) ON DELETE CASCADE,
           sobre TEXT, modo TEXT NOT NULL DEFAULT 'Solo enviar', ultimo_sobre TEXT""",
    ],
    ids=["primera", "con-modo", "1.3.29"],
)
def test_una_cola_de_otra_version_abre_sin_perder_sobres(tabla):
    with closing(sqlite3.connect(":memory:")) as db:
        db.executescript(f"""
            CREATE TABLE atenciones(id INTEGER PRIMARY KEY, estado TEXT, hoja TEXT);
            INSERT INTO atenciones VALUES
                (1,'ACTIVA','GINECOLOGIA'),(2,'ACTIVA','GINECOLOGIA'),(3,'ACTIVA','GINECOLOGIA');
            CREATE TABLE gineco_envio({tabla});
        """)
        sobres = [
            (visita, enlace.crear_sobre(visita, paciente())) for visita in (1, 2, 3)
        ]
        db.executemany("INSERT INTO gineco_envio(visita,sobre) VALUES (?,?)", sobres)
        db.commit()
        enlace.preparar_bandeja(db)
        enlace.preparar_bandeja(db)
        assert (
            db.execute(
                "SELECT visita,sobre FROM gineco_envio ORDER BY visita"
            ).fetchall()
            == sobres
        )
        consultorio = Consultorio(v1=lambda: respuesta(400))
        assert enlace.entregar_pendientes(db, consultorio) == 2
        assert consultorio.recibidas == [json.loads(sobre) for _, sobre in sobres[1:]]
        # The previous version still reads and writes this table after a downgrade.
        db.execute(
            """INSERT INTO gineco_envio(visita,sobre,modo) VALUES (1,'{}','Solo enviar')
               ON CONFLICT(visita) DO UPDATE SET sobre=excluded.sobre,modo=excluded.modo"""
        )


def test_los_rechazos_se_ven_se_corrigen_y_se_reenvian(tmp_path, monkeypatch):
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QPushButton

    from ADMISION_PYSIDE6_V15 import qt_compat
    from tests.test_admission_initial_layout_20260822 import _build_admission_widget

    qt, shell, stack, _billing, widget = _build_admission_widget(
        tmp_path, monkeypatch, host_theme_is_dark=True
    )
    admision = widget.admission
    local = admision.db._database
    consultorio = Consultorio(
        v1=lambda: respuesta(400, b'{"message":"Falta el telefono."}'),
        v3=lambda: respuesta(422, b'{"message":"NSS repetido."}'),
    )
    monkeypatch.setattr(
        type(local),
        "enviar_derivaciones_pendientes",
        lambda db, puede: _entregar_con(db, consultorio, puede),
    )
    monkeypatch.setattr(admision.db._runtime, "require_write", lambda *_a, **_k: None)

    def esperar(texto):
        for _ in range(100):
            QTest.qWait(50)
            if boton.isVisible() is bool(texto):
                break
        assert (boton.isVisible() and boton.text()) == (texto or False)

    def vuelta():
        admision._start_worker(admision._entregar_ginecologia).join(10)

    def tabla():
        ventana = admision.rechazos_gineco_win
        return ventana.findChild(qt_compat.Treeview)

    def filas():
        arbol = tabla()
        return [arbol.item(item, "values") for item in arbol.get_children()]

    try:
        shell.resize(1600, 900)
        stack.setCurrentWidget(widget)
        shell.show()
        admision.app_settings[enlace.PREFERENCIA] = enlace.SOLO_ENVIAR
        admision.app_settings[enlace.PREFERENCIA_ENVIO] = True
        ahora = datetime(2026, 11, 18, 10)
        turno = {
            "fecha_base": ahora.date(),
            "turno_codigo": "8AM_8AM",
            "representante": "OPERADOR PRUEBA",
            "inicio_real_dt": ahora,
            "administrative_override": True,
        }
        registradas = {}
        for visita in (1, 2, 3, 4):
            datos = dict(
                paciente("10:15"),
                Nombre=f"PACIENTE FICTICIA {visita}",
                Sexo="Femenino",
                Fecha="18/11/2026",
                Edad_num=30,
                Hoja="GINECOLOGIA",
            )
            registradas[local.guardar_atencion(datos, "GINECOLOGIA", turno)] = datos
        assert list(registradas) == [1, 2, 3, 4]
        QTest.qWait(60)
        boton = admision.boton_rechazos_gineco
        assert not boton.isVisible()

        vuelta()
        assert consultorio.visitas == [2, 4]
        esperar("Rechazadas por Ginecología (2)")
        assert "no aceptó 2" in admision.status_var.get()

        boton.click()
        QTest.qWait(60)
        assert [(fila[0], fila[1], fila[4]) for fila in filas()] == [
            ("1", "PACIENTE FICTICIA 1", "Falta el telefono."),
            ("3", "PACIENTE FICTICIA 3", "NSS repetido."),
        ]

        local.actualizar_atencion_especifica(
            1,
            dict(registradas[1], Teléfono="8095550101"),
            motivo="Completar el telefono",
        )
        tabla().selectAll()
        reenviar = next(
            b
            for b in admision.rechazos_gineco_win.findChildren(QPushButton)
            if b.text() == "Reenviar"
        )
        del consultorio.errores[1]
        reenviar.click()
        esperar("")
        assert filas() == []

        vuelta()
        assert consultorio.visitas == [2, 4, 1]
        assert consultorio.recibidas[-1]["campos"]["telefono"] == "8095550101"
        esperar("Rechazadas por Ginecología (1)")
        assert [fila[0] for fila in filas()] == ["3"]
    finally:
        widget.shutdown()
        shell.close()
        shell.deleteLater()
        qt.processEvents()


def _entregar_con(db, consultorio, puede_entregar):
    with closing(db._connect()) as conn:
        return enlace.entregar_pendientes(
            conn, consultorio, puede_entregar=puede_entregar
        )
