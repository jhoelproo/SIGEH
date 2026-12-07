# SIGEH 1.3.16: QA de publicación, 02/12/2026

## Implementación

Incluye RN en PDF e historial conservando el nombre materno para autocompletar, reenvío desde el historial y encolado automático al corregir la especialidad a Ginecología. Respeta las preferencias de salida de Admisión. La lógica, archivos modificados y límites están detallados en [QA de RN y Ginecología](QA_RN_GINECOLOGIA_20261130.md).

Para el lanzamiento se actualizan `sigeh_product.py`, `version_config.json`, la expectativa de versión en `tests/test_sigeh_update.py` y las notas `RELEASE_1.3.16.md`.

## Pruebas y resultados

- Regresión funcional previa: 4.118 PASS y un omitido opcional, con consolidación e aislamiento Qt descritos en el informe anterior.
- Suite de publicación 1.3.16: **178 PASS, 0 FAIL, 0 errores, 0 omitidos**. Incluye la funcionalidad nueva, permisos, compatibilidad, paquete completo, incremental, preservación y descarga HTTP.
- La primera ejecución detectó una expectativa literal de 1.3.15 en la prueba de identidad; se actualizó a 1.3.16 y se repitió la suite completa de publicación.
- Instalación incremental real en directorio temporal, desde el paquete publicado 1.3.15: **PASS**. Base comprobada contra su digest publicado en GitHub.
- Archivos del resultado contrastados con el manifiesto completo: **1819 PASS**.
- Estado local preservado comprobado: **7 entradas PASS**.
- Smoke tests: **6 PASS**, actualizador, lanzador, Admisión, PDF, visor y reportes.
- Acceso central desde el ejecutable actualizado: **3 comprobaciones PASS**, con configuración cifrada, consulta de conexión y lectura de usuarios activos. No se crearon pacientes ni se enviaron derivaciones de prueba a producción.

Comando de la suite: `py -3.14 -m pytest -q tests/test_incremental_update.py tests/test_release_packaging_fresh_install.py tests/test_release_password_compatibility.py tests/test_rn_gineco_history.py tests/test_derivaciones_gineco.py tests/test_sigeh_update.py tests/test_update_first_hop.py tests/test_update_gate_v104.py tests/test_update_http_integration.py tests/test_update_preparation.py --junit-xml=output/v1316-release-tests.xml`.

## Cobertura y calidad

- Líneas de producción modificadas en la funcionalidad: **98,6 %**, ramas: **95,8 %**; funciones de nombres, encolado y reenvío: **100 %**. Medición Coverage.py descrita en el informe funcional; el lanzamiento solo cambia constantes de versión.
- Lint y tipos comparados con HEAD en los siete módulos de producción modificados: **PASS, cero errores nuevos**. Formatter en los helpers y las pruebas nuevas: **PASS**; los archivos heredados mantienen su formato. `git diff --check`: **PASS**.
- Complejidad de funciones nuevas: máximo **10**, PASS. Duplicación nueva: **cero bloques**, PASS. Seguridad funcional y Bandit del cambio: **cero hallazgos nuevos**, PASS.
- La distribución pública se verificó sin base operacional, credenciales, logs ni archivos temporales. Conserva el actualizador probado y la configuración cifrada instalada.

## Build y paquetes

- Build: **PASS**. `py -3.14 -m PyInstaller --noconfirm --distpath output/v1316-dist --workpath output/gineco-pausa-build build_app.spec`, con `SIGEH_SUMATRA_PDF` apuntando al SumatraPDF validado.
- Empaquetado y QA: **PASS**. `py -3.14 output/v1316-package-qa.py`.
- Paquete completo SHA-256: `83361a5e81e64534332a489955dc72fe66d98cecf3bcb0b5000661ab27b632fe`.
- Incremental 1.3.15 a 1.3.16: **20282019 bytes**, SHA-256 `0996aff13614d099368998d15547e5dd85538d94f8355726569afc16f1377510`.
- Los ejecutables congelados se contrastaron con sus fuentes finales antes de validar la instalación.

Evidencia local: `output/v1316-release-tests.xml`, `output/v1316-code-quality.log`, `output/v1316-build.log`, `output/v1316-package-qa.log` y `output/v1316-package-qa.json`.

## Quality gates

| Gate | Estado |
|---|---|
| Funcionalidad, unitarias, integración, límites y regresión aplicables | PASS |
| Cobertura funcional, lint, tipos y análisis estático | PASS, alcance documentado |
| Formatter aplicable, complejidad y duplicación nueva | PASS |
| Build, paquete completo e incremental | PASS |
| Preservación, smoke y lectura central del ejecutable | PASS |
| Seguridad y QA local final | PASS |
| Pruebas clínicas destructivas en producción | N/A |

Las comprobaciones posteriores de los cinco assets, tag y canal estable se registran separadamente en `output/v1316-published.json` y `output/v1316-live-channel.log` al publicar.

## Problemas pendientes

Los RN antiguos cuyo prefijo ya fue eliminado requieren corrección manual. La recepción clínica real en Ginecología requiere verificación al instalar con el envío habilitado. La prueba Qt heredada dependiente del orden se ejecutó en procesos independientes, según el informe funcional.

Cuatro pasadas: funcionalidad PASS; regresiones PASS; clean code PASS; QA del build y la instalación PASS.

ESTADO FINAL: APROBADO PARA ENTREGA
