# Estado de estaciones

En Administración de usuarios → Estaciones, el administrador ve equipos conocidos por las sesiones y por los informes de las versiones compatibles. La comparación toma como referencia la versión de la consola. Sin informe significa que no se ha recibido telemetría, incluso si la estación tiene actividad. Una señal de más de tres minutos puede indicar que la aplicación está cerrada o que se perdió la comunicación. Los pendientes corresponden a Admisión. Un guion indica un dato no disponible.

El canal pertenece al perfil local de Windows. Estable sigue GitHub Latest. Beta y Desarrollo admiten además versiones preliminares más recientes cuyo **título de publicación** empieza exactamente por `[BETA] ` o `[DEV] `, respectivamente, entre las 15 publicaciones más recientes. Usar etiquetas vX.Y.Z numéricas únicas, con paquete, firma y manifiesto públicos. Un candidato sin prefijo nunca se instala automáticamente como prueba. Al retirar una versión, quitar el prefijo además de marcarla preliminar. La configuración no instala versiones anteriores. No distribuir candidatos en equipos asistenciales.

La prueba de instalación valida el lanzador, el catálogo con un signo + y la apertura de Admisión sin iniciar sesión. Si falla antes de aceptar el arranque, se recupera la carpeta anterior con sus documentos. No se revierten migraciones ni se interpreta una caída posterior de Internet como una instalación fallida.

## Datos operativos

Tras una comprobación de sesión válida, un trabajador en segundo plano intenta publicar como máximo una vez cada 120 segundos por proceso. Usa una transacción independiente y crea la tabla pública sigeh_station_status con RLS y acceso reservado al propietario en la primera ejecución. La cuenta de la aplicación debe poder crearla y leerla. Si no tiene permiso o no hay conexión, la facturación continúa. No depende de nuevas extensiones ni de tareas programadas.

Se conserva una fila por identificador local, con nombre del equipo, versión y primera observación de esa versión, momento de la señal, versión del lanzador, etapa del error, latencia, canal, pendientes y métricas agregadas. No se guardan consultas, excepciones ni pacientes. El percentil 95 incluye hasta 64 ejecuciones por operación desde el inicio del proceso. La consulta de sesión incluye el viaje a la base, no mide únicamente tiempo del servidor. Los objetivos de rendimiento son referencias internas.

Antes de distribuir, validar en un entorno aislado las estaciones de versiones mixtas, el cierre de turno y la impresión. Para revertir los cambios de aplicación conservar la tabla, que las versiones anteriores no consultan.
