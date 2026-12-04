# Aviso único para pacientes sin seguro — QA 03/12/2026

## IMPLEMENTACIÓN

- `admission_registration_confirmation.py`: reúne las advertencias de NSS y RN, el texto de confirmación y la decisión de mostrarla respetando las preferencias existentes.
- `ADMISION_PYSIDE6_V15/facturacion_tabs_pyside6.py`: difiere las advertencias de pacientes sin seguro hasta la confirmación final, después de la revalidación de datos y del turno. El aviso único conserva el historial sin seguro, el listado de Excel y la disponibilidad para Facturación. Añade las advertencias aplicables de RN, NSS, reingreso y envío a Ginecología al mismo mensaje.
- `tests/test_admission_registration_confirmation.py`: política, preferencias, textos y límites.
- `tests/test_uninsured_registration_confirmation.py`: ejecución real del controlador, revalidaciones, cancelación, persistencia SQLite y diálogo Qt.
- `tests/test_derivaciones_gineco.py`: la prueba de Ginecología explicita desactivar el aviso sin seguro cuando evalúa confirmaciones desactivadas. Conserva sus aserciones y se comprueban las combinaciones de ambas preferencias en las pruebas nuevas.

Se conserva el procesamiento posterior: validaciones obligatorias, permisos, rechazo de duplicados, guardado, salida hacia Excel, PDF, impresión y Ginecología. No hay cambios de esquema ni preferencias nuevas. Para pacientes asegurados se conserva el comportamiento de sus advertencias y confirmación.

## PRUEBAS

- RED: cuatro casos reprodujeron exactamente tres diálogos por registro, dos de «Revisión de datos» y uno de «Confirmación»; evidencia `output/uninsured-confirmation-red.log`.
- GREEN: un único diálogo para NSS vacío o marcas de ausencia de seguro. El contenido incluye explícitamente el historial y el listado de Excel.
- Cancelar impide guardar, iniciar la salida o limpiar el formulario y vuelve a habilitar el botón.
- Revalidación local, del paciente en servidor y del turno: el aviso se muestra una sola vez después de finalizar las comprobaciones.
- Se combinan NSS incompleto, RN, referencia de reingreso y salida pendiente hacia Ginecología sin perder sus mensajes.
- Las combinaciones de preferencias conservan el aviso si está activado; si se desactivan todas las confirmaciones y advertencias aplicables, no se fuerza una nueva.
- Límites NSS: vacío, 1, 7, 8 y 9 dígitos; banderas activadas y desactivadas. Nombre vacío, teléfono incorrecto, edad -1/131, cédula incorrecta, NSS no válido o todo ceros siguen bloqueando antes de confirmar.
- Un nuevo registro conserva su propio aviso: no se guarda una supresión global entre pacientes.
- Integración SQLite: se guarda una sola atención, aparece en el historial sin seguro y se programa una sola salida.
- GUI: diálogo Qt real aceptado mediante su botón, con todos los avisos en un solo cuadro. Captura: `output/uninsured-confirmation-dialog.png`.

## RESULTADOS

- Pruebas focalizadas: **156 PASS, 0 FAIL, 0 errores, 0 omitidas**.
- Suite relacionada completa seleccionada, 62 módulos de Admisión/pacientes/historial/salidas: **879 PASS, 0 FAIL, 0 errores, 0 omitidas**, además de 18 subtests PASS.
- Se ejecutó PostgreSQL temporal en localhost para las integraciones correspondientes. No se ejecutó QA destructivo en producción.
- Evidencia: `output/uninsured-confirmation-focused.xml`, `output/uninsured-confirmation-related.xml`, sus logs y `output/uninsured-confirmation-postgres-final.log`.

## COBERTURA

Coverage.py real con ramas, limitado a código nuevo y líneas ejecutables modificadas:

| Código | Líneas | Ramas |
|---|---:|---:|
| Política nueva | 25/25, 100 % | 14/14, 100 % |
| Integración modificada en V15 | 7/7, 100 % | 4/4, 100 % |
| Total del cambio | **32/32, 100 %** | **18/18, 100 %** |

No se atribuye esta cobertura al proyecto completo. Evidencia: `output/uninsured-confirmation-coverage.json` y `output/uninsured-confirmation-metrics.json`.

## CALIDAD

- Formatter: **PASS**, Ruff en el módulo nuevo y ambas pruebas nuevas. El archivo heredado conserva su formato; `git diff --check`: **PASS**.
- Lint: **PASS**, cero hallazgos nuevos frente a HEAD en V15; Ruff directo en los archivos nuevos también PASS.
- Tipos: **PASS**, Mypy estricto sin errores en el módulo nuevo y cero errores nuevos frente a HEAD en V15. No se afirma que los hallazgos heredados estén corregidos.
- Análisis estático y seguridad: **PASS**, Bandit sin hallazgos nuevos frente a HEAD.
- Complejidad nueva: **6, 6 y 4**, máximo **6**, PASS. Los orquestadores heredados conservan su alcance: validación baja de 45 a 39 y generación permanece en 29. Se mantiene esta excepción heredada para preservar las reglas de validación y persistencia fuera del ajuste del aviso; no se introducen funciones nuevas por encima del límite.
- Duplicación: **PASS**, dos bloques heredados antes y después; cero bloques nuevos detectados por Pylint en el conjunto comparado.
- Evidencia: `output/uninsured-confirmation-quality.log`, `output/uninsured-confirmation-security-duplication.log` y `output/uninsured-confirmation-metrics.json`.

## BUILD

**PASS**, comando:

```powershell
$env:SIGEH_SUMATRA_PDF='C:/Users/ampar/Documents/Codex/sigeh-login-hotfix/SumatraPDF.exe'
py -3.14 -m PyInstaller --noconfirm --distpath output/uninsured-confirmation-dist --workpath output/gineco-pausa-build build_app.spec
```

Evidencia: `output/uninsured-confirmation-build-final.log`, exit 0.

## QA

- **PASS**, cuatro smoke tests del ejecutable final: lanzador, paquete de Admisión con historial/configuración, PDF y visor.
- **PASS**, correspondencia del código congelado con diez módulos fuente, incluido el nuevo módulo de confirmación.
- **PASS**, revisión visual del cuadro único y sus opciones; se conserva la respuesta predeterminada de no aceptar.
- **PASS**, revisión de entradas y cancelación; no se modifican autenticación, permisos ni consultas de persistencia.
- Evidencia: `output/uninsured-confirmation-smoke.log`, comando `py -3.14 output/uninsured-confirmation-smoke.py`.

## QUALITY GATES

| Gate | Estado |
|---|---|
| Funcionalidad | PASS |
| Unit tests, integración y regresión aplicables | PASS |
| Límites y cobertura del cambio | PASS |
| Formatter aplicable, lint y tipos | PASS, alcance indicado |
| Análisis estático y seguridad | PASS |
| Complejidad nueva y duplicación | PASS, excepción heredada documentada |
| Build y smoke | PASS |
| QA final y revisión visual | PASS |
| Migración de datos | N/A — no cambia la persistencia |
| Publicación de versión | N/A — esta tarea prepara el cambio local |

## PROBLEMAS PENDIENTES

No quedan fallos abiertos en el alcance validado. El ajuste está preparado para el siguiente lanzamiento; los resultados no constituyen una instalación en los equipos del hospital.

Cuatro pasadas finales: funcionalidad PASS; regresiones PASS; clean code PASS; QA PASS.

ESTADO FINAL: APROBADO PARA ENTREGA
