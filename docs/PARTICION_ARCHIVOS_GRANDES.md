# Partir los archivos grandes, por trozos

`CALCULOS_QT.py` (unas 40.700 líneas) y `ADMISION_PYSIDE6_V15/facturacion_tabs_pyside6.py` (unas 18.400) se separan poco a poco. No se reescribe nada.

## Reglas de cada trozo

1. **Se mueve sin cambios.** El árbol AST de cada función movida debe ser idéntico al original. Se comprueba al moverla.
2. **El archivo original reexporta los nombres.** Así siguen funcionando `modulo.funcion` y las pruebas existentes. Una prueba lo verifica con `is`.
3. **Primero, funciones puras.** Antes de mover una función, confirmar que ninguna prueba la reemplaza con `monkeypatch.setattr` en el módulo grande. Si se la reemplaza allí, las demás funciones del módulo nuevo no verían el reemplazo.
4. **Se agrega a `hiddenimports`** de `build_app.spec`.
5. **Un trozo por commit**, con la suite completa en verde.

## Hecho

- `admission_identity.py`: reglas de cédula, NSS y claves de paciente, sacadas del módulo de Admisión V15.
- `database_schema.py`: el esquema base (`SCHEMA`), los índices posteriores, las migraciones `_apply_*` y `db_init`, sacados de `CALCULOS_QT.py`. Lo que sigue en `CALCULOS_QT` se llama como `app.<nombre>`.
- `receipt_saving.py`: `save_receipt_with_items`, la transacción que guarda un recibo con sus renglones, sacada de `CALCULOS_QT.py`.

## Próximos candidatos (de menor a mayor riesgo)

- Admisión V15: fechas y horas operativas (`parse_fecha_ddmmyyyy` … `turno_config_es_vigente`).
- Admisión V15: normalización de ARS (`_limpiar_texto_seguro` … `seguro_para_mostrar`).
- `CALCULOS_QT.py`: registros de errores y de arranque (`write_runtime_log`, `_sanitize_boot_log`). Usan `APP_DIR`, así que hay que revisar antes qué pruebas lo reemplazan.
