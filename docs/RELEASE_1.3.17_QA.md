# SIGEH 1.3.17 — QA de publicación, 03/12/2026

## IMPLEMENTACIÓN

- `startup_connection_recovery.py`: clasifica fallos de conexión por excepción y SQLSTATE, recorre sus causas y limita los reintentos automáticos a dos, con esperas de 1,5 y 3 segundos.
- `CALCULOS_QT.py`: conserva la recuperación ante un corte durante cualquier etapa del arranque; reinicia el pool tras un fallo transitorio y presenta Reintentar/Cerrar. Respeta la cancelación y mantiene el acceso sin conexión sujeto a la caché y autorización existentes. Los fallos reales de esquema, credenciales y TLS conservan su diagnóstico y no activan reconexión automática.
- `admission_registration_confirmation.py` y `ADMISION_PYSIDE6_V15/facturacion_tabs_pyside6.py`: reúnen los avisos del paciente sin seguro en una confirmación, conservando historial sin seguro, Excel, Facturación y los mensajes aplicables de RN, NSS, reingreso y Ginecología.
- `sigeh_product.py`, `version_config.json` y `tests/test_sigeh_update.py`: identidad 1.3.17. `tests/test_derivaciones_gineco.py` explicita desactivar el aviso sin seguro cuando evalúa confirmaciones desactivadas, sin retirar aserciones.
- Cuatro módulos nuevos de pruebas: `test_startup_recovery_policy.py`, `test_startup_connection_recovery.py`, `test_admission_registration_confirmation.py` y `test_uninsured_registration_confirmation.py`.

Se conservan los permisos, la precedencia de configuración, las credenciales protegidas, el guardado y las salidas de Admisión. No cambian el esquema ni las reglas clínicas. El análisis previo está en [diagnóstico del arranque](ANALISIS_CIERRE_POR_CONEXION_20261203.md); la validación específica del aviso está en [QA sin seguro](QA_AVISO_SIN_SEGURO_20261203.md).

## PRUEBAS

- RED del arranque: tres casos reprodujeron la pérdida de recuperación por etapa antes de corregirla. RED sin seguro: cuatro casos reprodujeron tres avisos por registro. Evidencias: `output/v1317-startup-red.log` y `output/uninsured-confirmation-red.log`.
- Unitarias: DNS, timeout, conexiones cerradas, SQLSTATE transitorios, Windows, cadenas de excepciones y ciclos; precedencia de credenciales/esquema, TLS y configuración; errores desconocidos; reintentos -1, 0, 1, 2, 3 y 4; textos sin secretos. Confirmación con preferencias activadas/desactivadas, NSS vacío e incompleto, RN y reingreso.
- Integración: worker real en primera conexión, pool y esquema; fallo al reiniciar el pool; cancelación durante una operación bloqueante; bucle de arranque hasta llegar al login; diálogo Qt real con reintento automático y cierre explícito; rechazo del acceso local no autorizado. Registro e historial sin seguro con SQLite y una sola salida.
- Regresión: todos los nodos de la colección completa de `tests` se contrastaron individualmente contra informes JUnit finales. Incluye PostgreSQL temporal en localhost, Admisión, Facturación, historiales, permisos, reportes, PDF, paquetes y actualizador.
- GUI: 12 casos de ventanas/resoluciones en procesos independientes y 88 de workspace en un proceso separado; todas las aserciones originales se conservaron. Las capturas del aviso único y del cuadro de recuperación se inspeccionaron visualmente.

## RESULTADOS

- Focalizadas: **244 PASS, 0 FAIL, 0 errores, 0 omitidas**.
- Colección completa consolidada: **4260 PASS, 0 FAIL, 0 errores, 1 omitida opcional**. Se verificaron los **4261 nodos** recogidos. Además, el resumen de pytest registra **14 subpruebas PASS**. Los informes identifican **4260 casos PASS** y un omitido.
- La omisión corresponde a `test_real_capacity_dry_run_preserves_operational_counts`, una integración de capacidad real que requiere activación explícita y no corresponde a las funciones modificadas.
- La primera ejecución se canceló por un puerto incorrecto del PostgreSQL temporal frente a pruebas antiguas con puerto fijo. Se corrigió el entorno, sin cambiar el producto.
- Un proceso masivo posterior sufrió una violación de acceso nativa de Qt durante la limpieza de un fixture de interfaz. Esa ejecución incompleta se excluyó de los resultados. Sus 2.124 nodos se repitieron: 88 de workspace en un proceso independiente y 2.036 en cuatro bloques de 509. Todos pasaron. No se desactivó ninguna prueba ni se relajaron aserciones.

Evidencia consolidada y hashes de fuente: [RELEASE_1.3.17_EVIDENCE.json](RELEASE_1.3.17_EVIDENCE.json). Reproducción: `py -3.14 output/v1317-final-full-postgres.py`, `py -3.14 output/v1317-recovery-postgres.py`, la ejecución separada de `tests/test_workspace_accents.py tests/test_workspace_design.py` y `py -3.14 output/v1317-consolidate.py`. El último comando exige que cada nodo recogido tenga un resultado final y rechaza errores o fallos.

## COBERTURA

Coverage.py real con ramas sobre las líneas ejecutables nuevas o modificadas de la lógica, sin atribuir estos porcentajes al proyecto completo:

| Código | Líneas | Ramas |
|---|---:|---:|
| Política de recuperación | 77/77, 100 % | 38/38, 100 % |
| Integración modificada de arranque | 45/45, 100 % | 14/14, 100 % |
| Política de confirmación | 25/25, 100 % | 14/14, 100 % |
| Integración modificada de Admisión | 7/7, 100 % | 4/4, 100 % |
| Total de lógica modificada | **154/154, 100 %** | **70/70, 100 %** |

Código crítico modificado: 100 % de líneas y ramas medidas. Las constantes de versión y el JSON se verifican mediante identidad, empaquetado e instalación. Evidencias: `output/v1317-focused-coverage.json` y `output/v1317-change-metrics.json`.

## CALIDAD

- Formatter: **PASS**, Ruff en helpers y pruebas nuevas; los archivos heredados conservan su formato. `git diff --check`: **PASS**.
- Lint: **PASS**, Ruff directo en archivos nuevos y cero hallazgos nuevos frente a HEAD en producción modificada.
- Tipos: **PASS**, Mypy estricto en los dos helpers y cero errores nuevos en módulos heredados comparados con su baseline. No se afirma haber eliminado la deuda previa del repositorio.
- Análisis estático/seguridad: **PASS**, cero hallazgos nuevos de Bandit frente al baseline.
- Complejidad nueva: máximo **7**, PASS. El worker existente pasa de 6 a 7. La orquestación heredada `main` baja de 16 a 13; se conserva esta excepción al objetivo 10 para mantener el ciclo de bootstrap y login. La validación de Admisión baja de 45 a 39 y `generar_pdf` permanece en 29; no se refactorizan fuera del ajuste de confirmación.
- Duplicación: **PASS**, Pylint detectó cero bloques nuevos en el conjunto comparado, cero antes y cero después. No se estima un porcentaje para todo el repositorio.

Evidencias: `output/v1317-code-quality.log`, `output/v1317-final-new-code-quality.log`, `output/v1317-security-quality.log` y `output/v1317-legacy-complexity.json`.

## BUILD

**PASS**, exit 0:

```powershell
$env:SIGEH_SUMATRA_PDF='C:/Users/ampar/Documents/Codex/sigeh-login-hotfix/SumatraPDF.exe'
py -3.14 -m PyInstaller --noconfirm --distpath output/v1317-dist --workpath output/gineco-pausa-build build_app.spec
```

Empaquetado y QA: `py -3.14 output/v1317-package-qa.py`, **PASS**. Se verificó la equivalencia de 16 módulos congelados con sus fuentes finales.

- Completo SHA-256: `c722fdfe2fbc35de85cafa194222c43b8314f20a93acc3d7dae93b079a0ed3a3`.
- Incremental 1.3.16 → 1.3.17: **20.288.758 bytes**, SHA-256 `631cc746c8d4fc5967d94a5d2613960e7f8c549b34c9a65e7ff2d7769e54d282`.
- **1.819 archivos** contrastados con el manifiesto completo; ZIP y hashes íntegros.

Evidencias: `output/v1317-build-final.log`, `output/v1317-package-qa.log` y `output/v1317-package-qa.json`.

## QA

- Instalación incremental real en perfil temporal desde el paquete publicado 1.3.16: **PASS**.
- Conservación de estado local: **7 entradas PASS**, incluidas configuración y archivos sintéticos operacionales.
- Smoke del ejecutable actualizado: **6 PASS** — actualizador, lanzador, Admisión, PDF, visor y reportes.
- Conexión central con configuración cifrada: **3 comprobaciones PASS**, autodiagnóstico del lanzador, SELECT de conexión y lectura de usuarios activos. No se hizo QA destructivo ni se crearon pacientes de prueba en producción.
- Seguridad: permisos/caché autorizada preservados, errores de credenciales y esquema diferenciados, sin desactivar TLS ni introducir credenciales en los paquetes públicos.
- Cuatro pasadas: funcionalidad **PASS**; regresiones **PASS**; clean code **PASS**; QA **PASS**.

Los cinco assets, el tag y el canal estable se verifican al publicar, mediante `output/v1317-verify-release.py` y `output/v1317-live-channel.py`. Los resultados posteriores quedan en `output/v1317-published.json`, `output/v1317-live-channel.log` y `output/v1317-production-verification.json`.

## QUALITY GATES

| Gate | Estado |
|---|---|
| Funcionalidad | PASS |
| Unitarias, integración y regresión aplicables | PASS |
| Casos de borde y cobertura de lógica modificada | PASS |
| Formatter aplicable, lint y tipos | PASS, alcance documentado |
| Análisis estático y seguridad | PASS |
| Complejidad nueva y duplicación | PASS, excepciones heredadas documentadas |
| Build y paquetes completo/incremental | PASS |
| Preservación, smoke y lectura central | PASS |
| QA final local | PASS |
| Migración de esquema | N/A — no hay cambios de esquema |
| CI remoto | N/A — no hay workflows configurados para esta rama |
| QA destructivo en producción | N/A — no se ejecuta |

## PROBLEMAS PENDIENTES

- La causa concreta de la desconexión de la computadora afectada del hospital sigue **NO VERIFICADA** sin su registro actual. Esta versión corrige la pérdida de recuperación; una configuración ausente o unas credenciales inválidas necesitan corregirse en el equipo.
- La suite GUI masiva requiere el aislamiento de procesos descrito. No se corrigió en este lanzamiento la interacción nativa de Qt durante la limpieza de fixtures acumulados.

No quedan fallos abiertos en la funcionalidad validada. La instalación y recepción en cada computadora del hospital no se han verificado desde este equipo.

ESTADO FINAL: APROBADO PARA ENTREGA
