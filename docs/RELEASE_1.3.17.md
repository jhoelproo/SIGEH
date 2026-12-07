# SIGEH 1.3.17

## Recuperación al iniciar

- Una interrupción temporal de la conexión mantiene la opción de recuperarse, incluso si sucede después de la primera comprobación del servidor.
- Se realizan hasta dos reintentos automáticos con espera progresiva. Si la conexión sigue fallando, puedes volver a intentarlo desde el mismo aviso sin reiniciar SIGEH o elegir Cerrar.
- El aviso diferencia problemas de red, configuración, credenciales y conexión segura. Se mantienen los permisos y la caché autorizada para acceder sin conexión.

## Registro de pacientes sin seguro

- Las advertencias y la confirmación se reúnen en un solo aviso. Conserva la información sobre el historial sin seguro, el listado de Excel y Facturación, junto con los mensajes de RN, NSS, reingreso o Ginecología que correspondan.
- Se conservan las validaciones, las preferencias de confirmación, el guardado, la generación del PDF y las opciones de impresión y envío.

## Actualización

Disponible como paquete completo y actualización incremental desde 1.3.16. Reinicia desde `SIGEH.exe` para buscar la versión.

Una configuración ausente o unas credenciales rechazadas necesitan corregirse en el equipo; los reintentos no sustituyen esos datos. Esta versión corrige la recuperación del arranque y no presupone la causa de cada desconexión del hospital.
