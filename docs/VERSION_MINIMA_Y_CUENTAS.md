# Versión mínima de cliente, cuentas y otros controles del servidor

Cambios derivados de la auditoría de SIGEH v1.3.18 (hallazgos S2, S3, M1, U2–U4,
F2 y R1/S5). Este documento explica qué cambia para el personal y qué debe hacer
el administrador.

## Versión mínima de cliente (M1)

La base central guarda la versión mínima permitida en la tabla
`sigeh_client_policy`. La crea la propia aplicación al preparar el esquema, con
el valor `0.0.0`, que no bloquea a nadie.

- Una estación con una versión inferior a la mínima no puede iniciar sesión.
  Verá el mensaje *"Esta estación usa SIGEH X y el hospital exige al menos la
  versión Y. Actualice SIGEH antes de iniciar sesión."*
- El actualizador también rechaza un paquete cuyo manifest declare un
  `minimum_supported_version` superior a la versión instalada.

### Cómo subir la versión mínima

1. Confirme que **todas** las estaciones ya ejecutan la versión nueva. Revise
   `lanzador_log.txt` en cada equipo o el historial de sesiones.
2. Ejecute en la base central:

   ```sql
   UPDATE sigeh_client_policy
      SET minimum_version = '1.3.19', updated_at = NOW(), updated_by = '<su usuario>'
    WHERE singleton = 1;
   ```

3. Para volver atrás, ponga de nuevo la versión anterior (o `0.0.0`).

Desde el código, `client_security.set_minimum_client_version` no acepta una
versión superior a la de la estación que la aplica. Así se evita dejar fuera a
todo el hospital por un error al escribirla.

### Contraseñas más robustas tras subir el mínimo

Mientras la versión mínima sea inferior a `1.3.19`, las contraseñas se siguen
guardando en el formato antiguo (PBKDF2 de 120 000 iteraciones), porque es el
único que entienden los clientes anteriores. Cuando el mínimo llega a `1.3.19`,
cada inicio de sesión correcto vuelve a cifrar la contraseña con el formato
actual (`pbkdf2_sha256$600000$…`). No hace falta pedir a nadie que la cambie.

## Cuentas (S2 y S3)

- Solo un administrador **activo** puede crear administradores, cambiar roles,
  activar o desactivar cuentas, restablecer contraseñas y eliminar usuarios.
  El servidor vuelve a leer al administrador dentro de la transacción; no basta
  con los datos de sesión guardados en la estación.
- Un administrador no puede eliminar su propia cuenta.
- Al desactivar una cuenta se cierran todas sus sesiones abiertas.
- Las contraseñas nuevas deben tener al menos 10 caracteres.
- Tras 5 intentos fallidos, la cuenta queda bloqueada 15 minutos. El bloqueo
  afecta tanto al inicio de sesión como a la recuperación por pregunta de
  seguridad. Un administrador puede desbloquearla antes restableciendo la
  contraseña.

## Actualizador (U2, U3 y U4)

- Se conserva solo el respaldo de la última versión instalada correctamente, en
  `%LOCALAPPDATA%\SIGEH\updates\backup\<versión>`. El respaldo ya no copia
  `recibos/`, `reportes/` ni `respaldos/`: esos datos se quedan en la
  instalación y se verifican byte a byte en cada actualización.
- La carpeta `downloads` conserva solo el paquete en uso. Las copias del
  actualizador en `%TEMP%\SIGEH-Updater` se borran cuando tienen más de un día.
- Si la copia de la versión nueva se interrumpe (por disco lleno, un archivo
  bloqueado o un movimiento entre unidades), la carpeta a medias se aparta como
  `.SIGEH-failed-<fecha>` y se restaura la versión anterior.
- Si la instalación está en uso (por ejemplo, un PDF abierto en un visor), el
  actualizador espera hasta 30 segundos. Si sigue bloqueada, deja la versión
  anterior intacta y la vuelve a abrir. Durante la hora siguiente, el lanzador
  abre la versión local sin reintentar la misma actualización, para no entrar en
  un ciclo. El motivo queda en `%LOCALAPPDATA%\SIGEH\updates\actualizador.log`
  y en `ultimo_fallo.json`.

## Facturación (F2)

- El servidor comprueba en **todos** los recibos, también los de ARS, que el
  subtotal de cada ítem sea precio × cantidad y que el total sea la sala más los
  ítems.
- Si un administrador cambia el recargo de medicamentos mientras otra estación
  prepara un recibo, el guardado se rechaza y hay que volver a agregar los
  medicamentos para recalcular su precio. Las filas que vienen de un recibo ya
  guardado conservan su precio original al editarlo. Los recibos que se
  hicieron sin conexión y se sincronizan después también conservan el precio
  impreso.

## Reportes (R1 y S5)

- Solo un administrador activo puede eliminar reportes del historial.
- Al eliminar un reporte solo se borra el PDF con ese nombre dentro de la
  carpeta `reportes` de la instalación, nunca una ruta de otra ubicación
  guardada en la base de datos.
