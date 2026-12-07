# SIGEH 1.3.18 · QA de publicación

## IMPLEMENTACIÓN

La versión incorpora el ajuste de cola de Facturación y recuperación de cierres validado en [el informe de Disk I/O](QA_DISK_IO_SUPABASE_20261205.md). Allí constan los archivos modificados, las mediciones y los dos índices ya activos en producción. Para publicar se actualizó la identidad en `sigeh_product.py`, `version_config.json` y su prueba. El actualizador mantiene el procedimiento de conservación de la configuración y los archivos locales.

## PRUEBAS Y RESULTADOS

- Regresión de la optimización: **957 PASS**, una omisión opcional de capacidad y 18 subpruebas PASS. El informe de Disk I/O documenta la repetición del módulo heredado y el alcance de los 69 módulos.
- Suite del código final 1.3.18: **181 PASS**, cero fallos, errores u omisiones. Incluye cola, cierres, actualización, integración con PostgreSQL temporal, seguridad y compatibilidad del paquete. Evidencia en `output/v1318-tests.log` y `output/v1318-tests.xml`.
- Se comprobó la identidad y el SHA-256 de la base 1.3.17 contra el asset publicado en GitHub antes de generar el incremental.

## COBERTURA Y CALIDAD

- Lógica modificada medida con Coverage.py: **11/11 líneas y 8/8 ramas (100 %)**. Las condiciones SQL se prueban en PostgreSQL.
- Ruff, Mypy, Bandit, duplicación y formato aplicable: **PASS** en el alcance indicado en el informe del cambio. El ajuste de versión pasó su comprobación diferencial de lint y tipos.
- Complejidad Radon: recuperación y aviso máximo **4**, caché **10**. Se conserva la excepción heredada de complejidad **14** de la consulta operativa.

## BUILD Y QA

- **Build PASS**. `py -3.14 -m PyInstaller --noconfirm --distpath output/v1318-dist --workpath output/disk-io-build-work build_app.spec`, con SumatraPDF configurado. Evidencia en `output/v1318-build.log`.
- `py -3.14 output/v1318-package-qa.py` **PASS**. Paquete completo e incremental 1.3.17 → 1.3.18, código congelado contrastado con **18 módulos fuente**, **1819 archivos** validados contra el manifiesto y **7 entradas** locales conservadas.
- Smoke tests del ejecutable actualizado: **6 PASS**. Comprobaciones con la base central: **3 PASS**, de solo lectura.
- Paquete completo SHA-256 `bfd098d1f46a5a6c2e110db50d8a5eed56dcced4e05747bccb893184153eba3c`. Incremental de **20288705 bytes**, SHA-256 `36a63d1815c308d061036c53b46861d61b672937eab606f7361734f7ba4a1020`.
- Publicación verificada por separado en `output/v1318-published.json` y `output/v1318-live-channel.log`.

## QUALITY GATES

| Gate | Estado |
|---|---|
| Funcionalidad, unitarias, límites, integración y regresión aplicable | PASS |
| Cobertura, formato, lint, tipos, análisis, complejidad y duplicación | PASS, alcance documentado |
| Build, paquete completo e instalación incremental | PASS |
| Preservación, smoke y conexión central | PASS |
| Seguridad del paquete y QA final | PASS |
| Ejecución de DDL durante la actualización de escritorio | N/A, los índices ya se aplicaron por separado |
| Automatización CI en esta rama | N/A, sin workflows de release |

## PROBLEMAS PENDIENTES

La tendencia del saldo diario de Disk I/O requiere una jornada de operación comparable. Esta comprobación es independiente del build y de la publicación.

Cuatro pasadas ejecutadas: funcionalidad, regresión, clean code y QA.

ESTADO FINAL: APROBADO PARA ENTREGA
