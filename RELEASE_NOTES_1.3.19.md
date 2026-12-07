# SIGEH 1.3.19

## Conexión al servidor y a las actualizaciones
- Se corrige el fallo de algunas computadoras que no podían conectarse a las actualizaciones ni al servidor principal y necesitaban el reparador.
- La configuración de conexión se comparte entre todos los usuarios de Windows de la estación:
  - Se guarda una copia sellada para el equipo en `%PROGRAMDATA%\SIGEH`.
  - Otro usuario de Windows, u otra carpeta de SIGEH en la misma PC, se conecta sin el reparador.
  - El archivo `database_url.bundle` ya no se borra al arrancar.
  - Uno nuevo, por ejemplo el del reparador, tiene prioridad sobre una copia antigua (`docs/SEGURIDAD_CONEXION_Y_ROTACION_DB.md`).
- La búsqueda de actualizaciones confía a la vez en los certificados de Windows y en los de Python. Antes cada parte usaba solo uno, y fallaba en equipos con certificados incompletos o detrás de un proxy del hospital.
- Si GitHub limita las consultas desde la red del hospital, o si se bloquea `api.github.com`, SIGEH busca la versión en la página de publicaciones de `github.com`. La actualización solo se instala si su manifiesto firmado es válido.
- Cuando no se puede comprobar una actualización, el aviso explica la causa y muestra un código (por ejemplo `RATE_LIMIT`, `TIMEOUT`, `DNS`, `TLS_CERTIFICATE`, `PROXY_AUTH`). El código también se guarda en el registro, sin datos privados.

## Cambio de turno
- La pantalla ya no se congela al cambiar de turno. El respaldo, la confirmación con el servidor central, el cierre de Facturación y el registro del turno nuevo se hacen en segundo plano. Si tardan, aparece «Aplicando cambio de turno…» con una barra de progreso.
- La impresión automática del reporte del turno saliente también se hace en segundo plano.
- El botón «Cambiar turno» ya no se queda sin responder:
  - Si el diálogo ya está abierto, lo trae al frente.
  - Si la estación quedó como secundaria, lo explica.
  - Si el cambio terminó con el diálogo cerrado, el botón vuelve a habilitarse.

## Facturación y cierres
- Un recibo confirmado justo en el relevo entra en un cierre de turno.
- Un corte de conexión no reconocido deja el recibo local pendiente de reenvío. Antes quedaba en revisión sin salida.
- El servidor valida en todos los recibos que el subtotal sea precio × cantidad y que el total sea la sala más los ítems.
- Para anular desde Admisión una atención con recibo pendiente, primero hay que quitar el recibo en Facturación.

## Seguridad y cuentas
- Solo un administrador activo puede gestionar cuentas.
- Las contraseñas nuevas deben tener al menos 10 caracteres.
- Tras 5 intentos fallidos, la cuenta se bloquea 15 minutos.
- El acceso sin conexión dura como máximo 72 horas y se revalida con el servidor.
- Solo los administradores pueden borrar reportes.
- La base central puede exigir una versión mínima de cliente. Arranca en 0.0.0, así que no bloquea a nadie (`docs/VERSION_MINIMA_Y_CUENTAS.md`).

## Actualizaciones
- Este es el primer release firmado. A partir de 1.3.19, cada estación solo instala actualizaciones con una firma Ed25519 válida (`docs/FIRMA_DE_RELEASES.md`).
- Respaldo del actualizador:
  - Se conserva solo el de la última versión instalada.
  - Si la instalación falla a medias, se restaura la versión anterior.
  - Si la carpeta está en uso, se espera 30 segundos antes de rendirse.

## Interfaz
- El sexo del paciente ya no viene marcado por defecto.
- El resumen del turno explica cuándo no hay turno activo o la carga falló, en lugar de quedarse en «Cargando».
- Textos más claros: «Verificar paciente» y «Cerrar mi sesión». Las acciones destructivas quedan separadas de las seguras.
- Mejor contraste de bordes y botones (WCAG 2.2 AA).
- En pantallas estrechas, la tabla del recibo mantiene juntas cantidad, precio y subtotal.
