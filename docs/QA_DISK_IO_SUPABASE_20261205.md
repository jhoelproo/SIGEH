# Reducción de carga de PostgreSQL en SIGEH — 05/12/2026

## IMPLEMENTACIÓN

- `supabase/migrations/20261205132044_reduce_billing_disk_io.sql` añade un índice parcial sobre los relevos confirmados de un turno y un índice sobre los ítems de cada recibo. Migración aplicada a Facturacion Hospital. Los dos índices están listos, válidos y registran uso. Su tamaño combinado observado es 499.712 bytes. El archivo local coincide con la versión registrada por Supabase.
- `CALCULOS_QT.py` evita repetir cuatro veces la regla de herencia dentro de la cola operativa y reutiliza las respuestas vacías durante la vigencia de la caché de búsqueda. Un cierre con una captura ya guardada sigue disponible para recuperar su PDF o impresión, sin volver a consultar sus pacientes ni lanzar una actualización de Facturación cuando no hubo cambios centrales de la proyección.
- `billing_inheritance_scope.py` permite resolver la coincidencia del relevo con el turno cerrado sin depender de la fila exterior para la búsqueda en auditoría. `billing_closure_recovery.py` informa si el cierre necesita capturar su estado.
- Se conserva el orden y el alcance por turno, la exclusión de recibos y atenciones no elegibles, la revisión central de permisos y bloqueos, y la recuperación de reportes. El SQL desplegado realiza DDL aditivo, sin modificar filas operativas ni introducir tareas de mantenimiento periódicas.

## MEDICIÓN

La captura muestra 0 % de margen de Disk I/O y 11 % de espacio ocupado. Al agotarse el margen de ráfaga, Supabase vuelve al rendimiento base de la instancia. [Documentación de Supabase](https://supabase.com/kb/troubleshooting/exhaust-disk-io).

En los contadores acumulados de `pg_stat_statements`, la huella de la cola operativa registraba aproximadamente 188.000 ejecuciones y 1,67 s de promedio. La recuperación de cierres registraba aproximadamente 202.000 ejecuciones y 101 ms de promedio. Los contadores acumulados no representan el I/O del día ni identifican por sí solos toda la carga física. El Historial de Admisión también registró escrituras temporales. En los registros de PostgreSQL de las 24 horas consultadas aparecieron cuatro mensajes de timeout de sentencias.

Mediciones puntuales mediante `EXPLAIN (ANALYZE, BUFFERS)` en sesiones de solo lectura, sin devolver datos de pacientes. La cola midió 101 filas en las tres ejecuciones. Los tiempos son de ejecución en PostgreSQL y los bloques incluyen accesos en caché. Los tiempos dependen de la concurrencia y no equivalen al ahorro físico de disco.

| Operación | Antes | Índices activos con 1.3.17 | Índices y código ajustado |
|---|---:|---:|---:|
| Cola actual y heredadas | 3.954 ms | 499 ms | 329 ms |
| Bloques en caché de esa consulta | 3.172.221 | 137.830 | 62.094 |
| Huella de cola actual y heredadas | 3.952 ms | 546 ms | 338 ms |
| Recuperación de cierres | 121 ms | 2 ms | 4 ms |
| Bloques en caché de recuperación de cierres | 107.409 | 1.029 | 1.025 |
| Ítems de un recibo, prueba puntual | 350 ms, 479 bloques en caché | 5,3 ms, 4 bloques en caché y 2 lecturas | 0,08 ms, 6 bloques en caché |

Evidencias locales: `output/disk-io-live-before.json`, `output/disk-io-live-db-only.json` y `output/disk-io-live-db-and-app.json`. Para el caso de ítems se eligió el último ID sin imprimirlo. El caso retornó cero ítems en las tres ejecuciones. La prueba local comprobó un recibo con cuatro ítems y que el plan usa el índice.

## PRUEBAS Y RESULTADOS

- Focalizadas: **83 PASS**, cero fallos y cero omisiones. Incluyen elegibilidad, permisos, herencia, búsqueda vacía, cierres nuevos y existentes, carrera de captura, recuperación de impresión y errores. La primera ejecución detectó una comprobación del número anterior de parámetros. Se ajustó al SQL simplificado y se mantuvo la validación de resultados en PostgreSQL.
- Regresión de 69 módulos: **957 PASS, 0 fallos finales y 1 omisión opcional de capacidad, con 18 subpruebas PASS**. El harness usa PostgreSQL desechable y la repetición del módulo de Admisión heredado incorpora su ruta de importación. Incluye recibos, cierres, historiales, elegibilidad, cachés y sincronización. Primera ejecución: 956 aprobadas, una omitida y un fallo por la ruta de importación de Admisión antigua. Repetición: 10 de 10 aprobadas. La consolidación reemplaza solo aquel caso y verifica que los 958 casos tengan un resultado. Evidencia en los JUnit `output/disk-io-related.xml` y `output/disk-io-legacy-module.xml`.
- Migración final: **1 PASS**, aplicada dos veces en PostgreSQL local con datos sintéticos. Se comprobó el mismo resultado antes y después y el uso de ambos índices por el planificador.
- Producción: ambos índices válidos, con planes y lectura de métricas comprobados. Los asesores completaron seguridad, rendimiento y salud. Se mantuvieron seis hallazgos de seguridad preexistentes, una extensión en `public` y cinco funciones con `search_path` mutable, fuera de este cambio.

## COBERTURA Y CALIDAD

- Coverage.py: **11/11 líneas ejecutables cambiadas y 8/8 ramas**. Las expresiones SQL del cambio se verificaron con PostgreSQL y no se contabilizan como ramas Python. Evidencia: `output/disk-io-metrics.json`.
- Formato aplicable y espacios en el diff: **PASS**. Ruff y Mypy comparados con la rama base: cero hallazgos nuevos. Bandit: cero hallazgos nuevos. Pylint: cero bloques de duplicación nuevos en los módulos cambiados.
- Radon: recuperación y aviso máximo **4**, caché **10**. La consulta operativa heredada conserva complejidad **14**. El ajuste se limita a sus condiciones y mantiene separados los permisos, el manejo de errores y el mapeo.

## BUILD Y QA

- Build Windows **PASS**. `py -3.14 -m PyInstaller --noconfirm --distpath output/disk-io-build-dist --workpath output/disk-io-build-work build_app.spec`, con SumatraPDF configurado.
- Smoke tests **4 PASS y 3 módulos congelados verificados**. Se verifica el código incluido en el ejecutable y se usan datos locales sintéticos para Admisión, PDF y reportes. Evidencia: `output/disk-io-frozen-smoke.log`.
- QA de seguridad: parámetros de la consulta preservados, sin cambios de acceso, sin datos de pacientes en los resultados de producción y sin QA destructivo. La migración se probó en un PostgreSQL desechable antes de aplicarla.

Cuatro pasadas ejecutadas: funcionalidad, regresiones, clean code y QA final.

## QUALITY GATES

| Gate | Estado |
|---|---|
| Funcionalidad, unitarias, integración y límites | PASS |
| Regresión aplicable | PASS, resultado consolidado |
| Cobertura, formatter, lint y tipos | PASS |
| Análisis estático, complejidad y duplicación | PASS, alcance documentado |
| Migración y planes de producción | PASS |
| Build y smoke | PASS |
| QA final | PASS |
| Publicación de nueva versión de escritorio | N/A, cambio local de SIGEH |

## PROBLEMAS PENDIENTES

- Aún se debe verificar la tendencia del saldo de Disk I/O en una jornada comparable. El estado instantáneo existente no prueba que la instancia pueda sostener el volumen futuro. El tamaño de instancia y la facturación permanecen como estaban.
- Los índices ya benefician a las estaciones existentes. El ahorro adicional del código de escritorio requiere distribuir una actualización.

ESTADO FINAL: APROBADO PARA ENTREGA
