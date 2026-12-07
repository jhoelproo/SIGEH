# Análisis del cierre por conexión al abrir SIGEH — 03/12/2026

Este documento conserva el diagnóstico realizado antes de modificar el arranque. La corrección posterior y sus validaciones se documentan en [QA de SIGEH 1.3.17](RELEASE_1.3.17_QA.md).

## Conclusión

El síntoma aclarado por el usuario es un aviso de conexión seguido del cierre completo antes de entrar. El código actual permite ese cierre en el arranque de la base central, independientemente de GitHub. Se confirmó además un defecto reproducible: un timeout se clasifica de forma distinta por su etapa y puede perder la ruta de reintento y acceso local autorizado.

La causa de la pérdida de conexión en la computadora afectada todavía NO ESTÁ VERIFICADA: no se dispone de su registro actual ni de su versión instalada. No se atribuye el incidente a GitHub, al proveedor de internet ni a una configuración específica sin esa evidencia.

## Implementación inspeccionada

- `lanzador.py:417`: al fallar la consulta de actualización, escribe el error y llama a `launch_main_app()`. El fallo de GitHub no exige cerrar la versión instalada.
- `portable_launcher.py:173`: prepara la configuración; si no consigue recuperarla, devuelve error antes de lanzar `CALCULOS_QT.exe`.
- `CALCULOS_QT.py:39151`: comprueba la conexión con PostgreSQL y luego inicia el grupo de conexiones.
- `CALCULOS_QT.py:1797`: la creación del pool tiene `connect_timeout=8`.
- `CALCULOS_QT.py:39315`: solo considera `DB_CONFIG_RESOLVED` y `DB_NETWORK_PROBE` como `DB-PROD-001`. Un timeout posterior en `DB_POOL_READY`, por ejemplo, se clasifica como `DB-PROD-002`.
- `CALCULOS_QT.py:40370`: para `DB-PROD-001`, consulta la caché de autenticación local autorizada; si no existe, ofrece reintentar o cerrar.
- `CALCULOS_QT.py:40381`: para `DB-PROD-002`, muestra un mensaje crítico y devuelve 1; termina el programa sin la misma recuperación.

No se modificó código del producto durante este análisis. Permanecen los cambios locales del aviso único sin seguro, de la tarea anterior.

## Reproducción controlada

Se ejecutó `ApplicationBootstrapWorker.run()` con configuración sintética y transporte de PostgreSQL sustituido por mocks. Se aislaron los directorios de perfil en un temporal y se sustituyó la escritura de logs. No hubo acceso a producción.

| Caso | Error inyectado | Resultado real |
|---|---|---|
| Falla la primera comprobación | `TimeoutError: timeout expired` | `DB-PROD-001`, etapa `DB_NETWORK_PROBE` |
| Pasa la primera comprobación y falla el pool | El mismo `TimeoutError` | `DB-PROD-002`, etapa `DB_POOL_READY` |

**Dos comprobaciones PASS**: se verificaron las dos clasificaciones mediante aserciones. El retorno que provoca el cierre en el segundo caso se confirmó por lectura del manejador `main()`. No se ejecutó la sesión real del hospital ni se afirma haber reproducido su incidente concreto.

## Evidencia de red de esta computadora

En la comprobación de este análisis, usando los clientes de la aplicación y solicitudes públicas:

- API de release: HTTP 200, 0,274 s, cuota pública 60/h y 59 restantes.
- Manifiesto: HTTP 200, 0,510 s.
- Checksum: HTTP 200, 0,397 s.
- Prueba limitada del paquete: HTTP 206, 1.024 bytes leídos, 0,524 s.
- Redirección observada: `github.com` → `release-assets.githubusercontent.com`.
- Python instalado 3.14.7; Requests 2.33.1. Sin proxy detectado ni overrides CA en este proceso.

Esto demuestra disponibilidad en esta computadora durante la prueba. No demuestra disponibilidad en las máquinas del hospital ni descarta interrupciones anteriores. La prueba del paquete fue limitada; no se descargó de nuevo el ZIP completo.

## Registros disponibles

`C:/ProgramData/Hospital/LOGS/main_app.log` contiene eventos históricos de error de arranque, entre ellos:

- 14/11/2026: `DB_NETWORK_PROBE`, `OperationalError`.
- 14/11/2026: `DB_MIGRATION_CHECK`, `QueryCanceled` y `DeadlockDetected`.
- 16/11/2026: `DB_NETWORK_PROBE`, `OperationalError`.
- 16/11/2026: `DB_SCHEMA_CHECK`, `InterfaceError`.

Son eventos históricos de esta computadora, no la prueba del fallo actual del hospital. Muestran que mensajes de conexión e inicialización pueden corresponder a causas diferentes, no solo a falta de internet.

## Por qué puede variar entre computadoras

Factores comprobados en el diseño, cuyo papel en el incidente actual queda pendiente:

1. `database_config.py:211` da prioridad a `DATABASE_URL` del entorno. Una variable distinta en una máquina puede prevalecer sobre sus archivos locales.
2. La configuración protegida usa DPAPI del usuario de Windows; la lectura devuelve vacío si no puede descifrarla. Una copia de archivos puede no servir en otro usuario o equipo. [Documentación oficial de Microsoft](https://learn.microsoft.com/en-us/windows/win32/api/dpapi/nf-dpapi-cryptprotectdata).
3. El acceso sin conexión depende de una caché válida para el dispositivo; no todas las máquinas tienen necesariamente la misma disponibilidad local.
4. La comprobación inicial y la apertura del pool son conexiones distintas. Que una primera operación responda no garantiza que las siguientes no fallen.

No se inspeccionó la implementación de los otros sistemas del usuario. No se presupone que utilicen el mismo arranque, configuración, transporte o mecanismo de recuperación.

## Riesgos adicionales del actualizador

No explican por sí solos el cierre descrito, pero la revisión encontró:

- La búsqueda manual usa 6 s; el lanzador usa 12 s para la consulta y 20 s para manifiesto/checksum.
- No hay reintento automático general en la consulta; la descarga conserva parciales para otro intento y solo reintenta automáticamente el caso HTTP 416.
- La detección usa `urllib`, mientras la transferencia usa Requests; no hay una política unificada de diagnóstico TLS/proxy.
- El control manual descarta la excepción y muestra un aviso genérico. El lanzador agrupa errores de consulta/validación como error de red.
- Los logs del lanzador se intentan escribir junto al ejecutable; un error de escritura se descarta, sin una segunda ubicación escribible.
- La API pública de GitHub limita las consultas no autenticadas por IP. Si varios equipos comparten salida, comparten esa cuota. Esto requiere HTTP 403/429 y cabeceras de cuota del incidente para confirmarse; no se observó ese límite en la prueba actual. [Documentación oficial de GitHub](https://docs.github.com/en/rest/using-the-rest-api/rate-limits-for-the-rest-api).
- Requests y urllib pueden depender de mecanismos de confianza/configuración distintos. Una diferencia TLS sería una hipótesis, no un diagnóstico sin el error concreto. [Requests](https://requests.readthedocs.io/en/latest/user/advanced/#ssl-cert-verification), [Python](https://docs.python.org/3.14/library/urllib.request.html#urllib.request.ProxyHandler).

## Corrección recomendada

1. Clasificar los fallos transitorios por su excepción, no únicamente por la etapa. Un fallo de conexión en el pool o en una consulta de arranque debe conservar una recuperación coherente.
2. Mantener una pantalla de conexión con reintentos acotados y estado visible, en lugar de terminar el proceso por una interrupción temporal.
3. Distinguir configuración ausente/no descifrable, credenciales rechazadas, DNS, TLS, timeout y fallos reales de esquema. Conservar logs redactados en una ubicación escribible.
4. Recuperar únicamente la configuración del proyecto correcto y preservar la autenticación local ya autorizada. No elegir otra base ni saltar permisos para conseguir que el programa abra.
5. Contrastar el registro de una computadora afectada para corregir también el desencadenante de su desconexión, no solo el cierre.

## Estado de validación

| Comprobación | Estado |
|---|---|
| Lectura de la ruta GitHub → aplicación → arranque central | PASS |
| Reproducción aislada de la clasificación de timeout | PASS, dos casos |
| Consulta actual de GitHub y prueba limitada del paquete | PASS en esta computadora |
| Revisión de registros locales históricos | PASS |
| Causa concreta del incidente actual en el hospital | NO VERIFICADO |
| Corrección del programa y regresión de esa corrección | N/A — análisis, sin implementación |
| Coverage, lint, tipos y build nuevos del producto | N/A — no cambió código |

El diagnóstico confirmado es un defecto en la recuperación del arranque. El log del equipo afectado sigue siendo necesario para atribuir su fallo de conexión a una causa concreta. Puede obtenerse aun cuando SIGEH no llegue a abrir.
