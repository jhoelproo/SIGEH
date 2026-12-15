# Trabajo en SIGEH

La rama de integración es **develop**. La rama main representa el código estable.
La rama histórica codex/sigeh-login-hotfix-139 queda como referencia durante la transición.
Usa una rama nueva desde develop por incidencia (feature/, fix/, perf/ o release/).
Abre el PR hacia develop con su número de incidencia y la evidencia de pruebas.
Para urgencias crea hotfix/ desde main y reincorpora el arreglo a develop.

## Revisión entre Claude y Codex

Quien implementa documenta el caso reproducible, el riesgo y los resultados.
El otro asistente revisa el diff y las pruebas de forma independiente, solo con datos ficticios.
Clasifica los hallazgos por impacto, indica archivo, línea, evidencia y prueba faltante.
El autor resuelve los hallazgos y solicita otra revisión del último commit.
La revisión independiente se registra en el PR. La autorización de producción corresponde al responsable del hospital.

## Seguimiento

Abre una incidencia sin datos personales. Una incidencia abierta sin etiqueta de etapa está pendiente.
Usa una sola etapa a la vez entre en desarrollo, en revisión, en pruebas y producción.
Usa etiquetas adicionales para emergencia, bug, enhancement, optimización, base de datos, rediseño y deuda técnica.
Cierra la incidencia al confirmar la publicación. No confundir una integración con una instalación en el hospital.

## Publicación

1. Congela release/X.Y.Z y comprueba las pruebas en Windows y PostgreSQL temporal.
2. Compila en un entorno limpio y firma localmente como indica [la guía](docs/FIRMA_DE_RELEASES.md).
3. Verifica el contenido con verify_release.py, publica como preliminar y registra el SHA compilado.
4. Ensaya actualización completa y delta, arranque, desconexión, impresión, estaciones mixtas y recuperación en equipos de prueba.
5. Tras la aprobación, integra el árbol exacto en main mediante PR. Ejecuta el flujo manual de promoción desde main con la versión y el SHA compilado. Si el árbol cambió, vuelve a preparar y probar el candidato.
6. Verifica el canal estable y la versión de las estaciones. Ante incidentes detén la distribución y prepara un hotfix compatible con el esquema. No reviertas datos ni migres hacia atrás de forma automática.

La excepción administrativa de emergencia exige registrar el motivo y completar las validaciones pendientes. No subir llaves privadas ni datos reales.
