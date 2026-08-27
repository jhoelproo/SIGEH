import json
import sqlite3
from contextlib import closing
from types import SimpleNamespace
from unittest.mock import Mock
from urllib.error import HTTPError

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
    assert not gestor.derivada_a_gineco(1)
    with closing(sqlite3.connect(gestor.db_name)) as db:
        db.execute("drop table gineco_envio")
    gestor._init_db()
    assert gestor.enviar_derivaciones_pendientes() == 0


@pytest.fixture
def cola():
    with closing(sqlite3.connect(":memory:")) as db:
        db.executescript("""
            create table atenciones(id integer primary key, estado text);
            insert into atenciones values(1,'ACTIVA'),(2,'ANULADA');
        """)
        enlace.preparar_bandeja(db)
        enlace.preparar_bandeja(db)
        yield db


def paciente(hora="12:30 PM"):
    return {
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


def test_sin_vinculo_guarda_solo_ginecologia_y_entrega_al_vincular(cola, monkeypatch):
    opciones = {}
    monkeypatch.setattr(
        enlace, "leer_configuracion", lambda nombre: opciones.get(nombre, "")
    )
    enlace.encolar(cola, 1, "GENERAL", paciente())
    assert enlace.entregar_pendientes(cola) == 0
    enlace.encolar(cola, 1, "GINECOLOGIA", paciente())
    cola.commit()
    with pytest.raises(ValueError, match="configurar"):
        enlace.entregar_pendientes(cola)

    opciones.update(
        GINECO_PROYECTO="a" * 20,
        GINECO_CLAVE_PUBLICA="sb_publishable_control",
        GINECO_TOKEN_ADMISION="rol-ficticio",
    )
    from contextlib import nullcontext

    red = Mock()
    red.open.return_value = nullcontext(SimpleNamespace(status=204))
    monkeypatch.setattr(enlace, "build_opener", lambda *args: red)
    assert enlace.entregar_pendientes(cola) == 1
    assert enlace.entregar_pendientes(cola) == 0
    red.open.assert_called_once()


def test_transporte_acotado_limpia_sobres_de_la_beta_anterior(monkeypatch):
    from contextlib import nullcontext

    monkeypatch.setenv("GINECO_PROYECTO", "a" * 20)
    monkeypatch.setenv("GINECO_CLAVE_PUBLICA", "sb_publishable_control")
    monkeypatch.setenv("GINECO_TOKEN_ADMISION", "ficticio")
    salida = Mock()
    respuesta = SimpleNamespace(status=204)
    salida.open.return_value = nullcontext(respuesta)
    monkeypatch.setattr(enlace, "build_opener", lambda *args: salida)
    anterior = '{"id":"original","prioridad":"Alta","campos":{"motivo":"texto antiguo","nombre":"Paciente de prueba"}}'
    enlace.enviar(anterior)
    peticion = salida.open.call_args.args[0]
    assert peticion.full_url.endswith(".supabase.co/rest/v1/rpc/enviar_derivacion")
    assert json.loads(peticion.data) == {
        "id": "original",
        "prioridad": "",
        "campos": {"nombre": "Paciente de prueba"},
    }
    assert peticion.get_header("X-gineco-estacion") == "ficticio"
    respuesta.status = 201
    with pytest.raises(HTTPError):
        enlace.enviar(anterior)
    assert (
        enlace.SinRedireccion().redirect_request(None, None, None, None, None, None)
        is None
    )


@pytest.mark.skipif(enlace.os.name != "nt", reason="Registro de Windows")
def test_configuracion_del_usuario_se_detecta_sin_reiniciar_windows(monkeypatch):
    import winreg
    from contextlib import nullcontext

    nombre = "GINECO_TOKEN_ADMISION"
    monkeypatch.delenv(nombre, raising=False)
    monkeypatch.setattr(winreg, "OpenKey", lambda *_: nullcontext("perfil"))
    leer = Mock(side_effect=[FileNotFoundError(), ("enlace-instalado", winreg.REG_SZ)])
    monkeypatch.setattr(winreg, "QueryValueEx", leer)
    assert enlace.leer_configuracion(nombre) == ""
    assert enlace.leer_configuracion(nombre) == "enlace-instalado"
    leer.assert_called_with("perfil", nombre)
    monkeypatch.setenv(nombre, "configuracion-explicita")
    assert enlace.leer_configuracion(nombre) == "configuracion-explicita"


def test_dos_visitas_se_entregan_con_la_conexion_real_de_sigeh(tmp_path, monkeypatch):
    from sqlite_write_coordinator import connect_local_sqlite

    monkeypatch.setenv("GINECO_PROYECTO", "a" * 20)
    monkeypatch.setenv("GINECO_TOKEN_ADMISION", "QA")
    with closing(connect_local_sqlite(tmp_path / "varias.db", operation="qa")) as db:
        db.executescript("""
            create table atenciones(id integer primary key, estado text);
            insert into atenciones values(1,'ACTIVA'),(2,'ACTIVA');
        """)
        enlace.preparar_bandeja(db)
        for visita in (1, 2):
            enlace.encolar(db, visita, "GINECOLOGIA", paciente())
        db.commit()
        enviadas = []
        assert enlace.entregar_pendientes(db, enviadas.append) == 2
        assert [json.loads(s)["visita"] for s in enviadas] == [1, 2]
        assert enlace.entregar_pendientes(db, enviadas.append) == 0


@pytest.mark.parametrize("derivada", [True, False])
def test_salida_local_o_derivada_notifica_a_facturacion(derivada, monkeypatch):
    from ADMISION_PYSIDE6_V15 import facturacion_tabs_pyside6 as admision

    app = Mock()
    app.db.derivada_a_gineco.return_value = derivada
    app.db.obtener_trabajo_salida.return_value = {"excel_estado": "COMPLETADO"}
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
    if derivada:
        app._render_immediate_attention_pdf.assert_not_called()
        app._open_immediate_attention_pdf.assert_not_called()
    else:
        app._render_immediate_attention_pdf.assert_called_once()
        app._open_immediate_attention_pdf.assert_called_once_with(
            app._render_immediate_attention_pdf.return_value
        )
    app.db.notify_detail_sheet_generated.assert_called_once_with(41)
    app._release_output_inflight.assert_called_once_with(41)


@pytest.mark.parametrize("hoja", ["GINECOLOGIA", "GENERAL"])
def test_cancelar_la_confirmacion_deja_la_visita_sin_registrar(monkeypatch, hoja):
    from ADMISION_PYSIDE6_V15 import facturacion_tabs_pyside6 as admision

    app = Mock()
    app._final_revalidation_ready = True
    app._validar_campos_o_alertar.return_value = paciente(), hoja
    app._buscar_duplicado_turno_actual.return_value = None
    monkeypatch.setattr(admision, "cargar_turno_config", lambda: {"turno": "QA"})
    confirmar_local = Mock(return_value=False)
    monkeypatch.setattr(admision.messagebox, "askyesno", confirmar_local)
    admision.App.generar_pdf(app)
    confirmar_local.assert_called_once()
    assert ("en cuanto haya conexión" in confirmar_local.call_args.args[1]) == (
        hoja == "GINECOLOGIA"
    )
    app.db.guardar_atencion.assert_not_called()


def test_consulta_programada_evita_solapamiento_y_respeta_cierre():
    from ADMISION_PYSIDE6_V15.facturacion_tabs_pyside6 import App

    app = Mock()
    app._shutdown_complete = False
    app._envio_gineco = None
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
    assert app.root.after.call_count == 3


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


def test_ginecologia_electiva_conserva_la_seleccion_ordinaria():
    from ADMISION_PYSIDE6_V15.facturacion_tabs_pyside6 import App

    app = Mock()
    app.var_embarazada.get.return_value = False
    app.var_sexo.get.return_value = "Femenino"
    app.var_ginecologia.get.return_value = True
    app.entry_edad.get.return_value = "24"
    app.unidad_edad.get.return_value = "Años"
    app.check_ginecologia.winfo_ismapped.return_value = False
    App.actualizar_embarazada(app)
    app.check_ginecologia.pack.assert_called_once()
    assert App.determinar_hoja(app) == "GINECOLOGIA"
    app.var_sexo.get.return_value = "Masculino"
    App.actualizar_embarazada(app)
    app.var_ginecologia.set.assert_called_once_with(False)
    assert App.determinar_hoja(app) == "GENERAL"
    app.var_sexo.get.return_value = "Femenino"
    app.var_ginecologia.get.return_value = False
    assert App.determinar_hoja(app) == "GENERAL"
    app.var_embarazada.get.return_value = True
    assert App.determinar_hoja(app) == "GINECOLOGIA"
