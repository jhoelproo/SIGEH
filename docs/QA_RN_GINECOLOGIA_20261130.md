# RN y reenvío a Ginecología — QA del 30/11/2026

## Implementación

- `ADMISION_PYSIDE6_V15/facturacion_tabs_pyside6.py`: conserva `RN- NOMBRE DE LA MADRE` en la atención, el historial y la hoja PDF, incluso después de editar y reabrir. La ficha utilizada para autocompletar conserva el nombre y los datos de contacto de la madre. Las preferencias antiguas que permitían ocultar el prefijo se sustituyen por una explicación de esta regla.
- `admission_demographics.py`, `patient_directory.py`, `admission_hybrid.py`: separan el nombre de presentación de la atención del nombre del directorio de pacientes. Las correcciones centrales conservan el prefijo de las atenciones RN y la réplica de otra estación mantiene esta separación.
- `ADMISION_PYSIDE6_V15/derivaciones_gineco.py`: permite volver a encolar una derivación; conserva su identificador de envío conocido y actualiza sus datos. El acuse de un envío anterior no elimina una corrección más reciente de la cola. Solo entrega atenciones activas que continúan en Ginecología.
- `ADMISION_PYSIDE6_V15/facturacion_tabs_pyside6.py`: añade «Reenviar a Ginecología» al historial y al menú contextual. Verifica permiso, selección, estado, especialidad, configuración de envío e identidad central de la fila. La preparación se ejecuta en segundo plano, con auditoría y transacción local. Al corregir una atención de General a Ginecología, la encola en esa misma transacción. Si vuelve a General, retira el envío pendiente.
- `admission_v15_adapter.py`: aplica la guarda de escritura autenticada al nuevo método de reenvío.
- Pruebas: `tests/test_rn_gineco_history.py`, `tests/test_derivaciones_gineco.py`, `tests/test_recent_demographics_postgres.py`.

Se preservan las opciones de Admisión: activar/desactivar envío y los modos «Solo imprimir», «Solo enviar» y «Enviar e imprimir». Reenviar no crea una atención nueva ni imprime otra hoja. Un fallo de entrega conserva el envío pendiente.

## Pruebas

- RN: guardado y edición, normalización de prefijos, nombre materno en el directorio local y central, contactos, réplica en una segunda estación, reapertura y lectura del texto del PDF realmente generado.
- Ginecología: cambio de especialidad, las combinaciones de configuración, reenvío manual, identificador conservado, datos corregidos, fallo de red y reintento, auditoría y rollback, acuse concurrente, anuladas y cambio de vuelta a General.
- Interfaz y permisos: selección vacía, filas de mensaje, números visibles coincidentes con UUID distintos, identidad local incorrecta, trabajador en segundo plano, errores visibles y guarda autenticada de escritura denegada/permitida.
- Integración: SQLite real y PostgreSQL temporal desechable en localhost; ningún ensayo de envío contra el sistema clínico de producción.
- Regresión: suite completa recolectada y resultados consolidados con las repeticiones necesarias. Se comprobaron los 4.119 identificadores de prueba, sin casos faltantes ni sobrantes.

## Resultados

| Comprobación | Resultado |
|---|---|
| Casos con resultado final PASS | 4.118 |
| Casos con resultado final FAIL | 0 |
| Omitidos | 1 |
| Suite relacionada de RN/Admisión/Ginecología | 180 PASS |
| Módulo final de la nueva funcionalidad y permisos | 26 PASS |

El omitido es `test_real_capacity_dry_run_preserves_operational_counts`, una integración de capacidad que exige activación explícita; este cambio no modifica ese mantenimiento.

La primera ejecución paralela tuvo errores de arranque de los PostgreSQL temporales por su límite de 30 segundos, pruebas que inspeccionaban una versión anterior del código en memoria y un fallo de disposición Qt dependiente del orden de ejecución. Se repitieron los módulos afectados con el código estable y menor carga. Las seis pruebas de ventana principal pasaron en procesos Qt independientes a 96 DPI, sin cambiar sus aserciones ni modificar el diseño de Facturación. Los seis casos del historial también pasaron a 1024, 1280 y 1920 píxeles, en claro y oscuro. El resultado consolidado no representa una única ejecución inicial sin incidencias.

Evidencia: `output/rn-gineco-qa-results.json`, `output/rn-gineco-consolidation.log`, XML de la suite, `output/rn-gineco-retest-final.xml`, `output/rn-gineco-regression-verified.xml`, `output/rn-gineco-viewport-processes.log` y `output/rn-gineco-security-tests-final.xml`. Tres identificadores de parámetros generan UUID aleatorios al recolectar; se normalizó exclusivamente ese UUID para contrastar la colección con el XML, conservando el número de casos.

## Cobertura

Coverage.py con ramas reales, sobre código de producción modificado:

- Líneas: **73/74 — 98,6 %**.
- Ramas: **23/24 — 95,8 %**.
- Funciones de nombres, encolado y reenvío: **53/53 líneas y 18/18 ramas — 100 %**.
- La línea restante es el texto del aviso RN; la rama restante corresponde a editar una atención que ya era de Ginecología sin transición de especialidad.

Evidencia: `output/rn-gineco-boundaries-coverage.json` y `output/rn-gineco-critical-coverage.log`. El informe se limita a los seis módulos de producción cambiados, pues la suite también ejecuta código dinámico denominado `pyscript`, que no tiene un archivo fuente físico.

## Calidad

- Ruff: **PASS, cero hallazgos nuevos** frente a HEAD en los seis módulos modificados; helpers y módulo de pruebas final pasan su comprobación directa.
- Formatter: **PASS** con `ruff format --check` en `admission_demographics.py`, `derivaciones_gineco.py` y el nuevo módulo de pruebas. Los archivos heredados grandes conservan su formato existente; no tienen una configuración de formatter del proyecto. `git diff --check`: **PASS**.
- Mypy: **PASS, cero errores nuevos** frente a HEAD. Se compararon ambos resultados con archivos sombra; no se declara que el código heredado carezca de errores.
- Análisis estático y seguridad: **PASS**, sintaxis compilada y cero hallazgos nuevos de Bandit frente a HEAD.
- Complejidad: **PASS**, máximo 10 en las funciones nuevas; límite aplicable <= 10.
- Duplicación: **PASS**, dos bloques heredados antes y después, cero bloques nuevos detectados por Pylint.

Evidencia: `output/rn-gineco-quality-final.log`, `output/rn-gineco-security-final.log`, `output/rn-gineco-duplication-comparison.log`.

## Build

Comando:

```powershell
$env:SIGEH_SUMATRA_PDF='C:/Users/ampar/Documents/Codex/sigeh-login-hotfix/SumatraPDF.exe'
py -3.14 -m PyInstaller --noconfirm --distpath output/rn-gineco-dist --workpath output/gineco-pausa-build build_app.spec
```

Resultado: **PASS**. Evidencia: `output/rn-gineco-build-final.log`.

## QA

- Funcionalidad: **PASS** en pruebas automatizadas, persistencia y PDF real.
- Regresión: **PASS** con consolidación e aislamiento de Qt descritos arriba.
- Revisión visual: **PASS**, nuevo botón visible dentro de 1024 píxeles; historial comprobado en ambos temas y tres tamaños.
- Seguridad: **PASS** en los controles modificados, consultas parametrizadas, rechazo de otra identidad y permisos de escritura.
- Smoke del ejecutable final: **PASS**, cuatro comprobaciones ejecutadas: arranque, paquete de Admisión, generación PDF y visor. Se verificó que los nueve módulos congelados relevantes corresponden a las fuentes finales. Evidencia: `output/rn-gineco-smoke-final.log`; comando: `py -3.14 output/rn-gineco-smoke.py`.
- Envío real hasta el sistema de Ginecología del hospital: **NO VERIFICADO**. Se probó el contrato existente con transporte simulado y sus respuestas/errores, sin insertar pacientes de prueba en producción.

## Quality gates

| Gate | Estado |
|---|---|
| Funcionalidad, unitarias, integración local, límites y regresión | PASS |
| Cobertura del cambio y funciones críticas | PASS |
| Formatter aplicable, lint, tipos y análisis estático | PASS, alcance indicado arriba |
| Complejidad y duplicación nueva | PASS |
| Seguridad de los cambios | PASS |
| Build final | PASS |
| Smoke final | PASS |
| QA final | PASS |
| Publicación y QA clínico contra producción | N/A — no forman parte de esta implementación local |

## Problemas pendientes

- Las atenciones antiguas cuyo prefijo RN fue eliminado por versiones anteriores no permiten identificar de forma fiable que eran de recién nacido. Al corregirlas debe introducirse `RN- NOMBRE DE LA MADRE`; no se infiere ni se transforma masivamente el historial.
- La aceptación de la entrega real al sistema del hospital debe comprobarse al instalar la siguiente versión con el enlace configurado y habilitado.
- La prueba heredada de cambio de tamaño Qt presenta dependencia de estado al compartir proceso; sus aserciones pasan bajo el aislamiento de proceso documentado.

## Cuatro pasadas finales

1. Funcionalidad: PASS — cada requisito contrastado con persistencia, PDF e historial, reenvío y cambio de especialidad.
2. Regresiones: PASS — colección completa contrastada con sus resultados y las repeticiones documentadas.
3. Clean code: PASS — separación de nombres, reutilización del transporte existente, transacciones y auditoría; métricas de complejidad, duplicación y análisis sin deterioro nuevo.
4. QA: PASS — pruebas, cobertura, revisión visual, permisos, build y cuatro smoke tests del ejecutable final.

ESTADO FINAL: APROBADO PARA ENTREGA
