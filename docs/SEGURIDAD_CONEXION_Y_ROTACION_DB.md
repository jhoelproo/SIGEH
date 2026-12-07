# Conexión a la base central: rotación y sellado por estación

Corresponde al hallazgo S4 de la auditoría de v1.3.18.

## Qué cambió

- `database_url.bundle` cifraba la URL con una clave que está en el código
  público. Cualquiera con el archivo y el repositorio podía leer usuario y
  contraseña de PostgreSQL.
- Ya no se genera ningún paquete con la URL incrustada.
  `release_packaging.py` rechaza `--internal-deployment` y `--backend-bundle`.
- Cada estación guarda la URL en `database_url.protected`, cifrada con DPAPI
  para el equipo (`CRYPTPROTECT_LOCAL_MACHINE`). Cualquier usuario de Windows
  de esa estación puede leerla; en otra máquina no sirve.
- Además, el lanzador guarda una copia de estación en
  `%PROGRAMDATA%\SIGEH\database_url.protected`, también sellada para el
  equipo. Así, otro usuario de Windows u otra carpeta de instalación en la
  misma PC se conecta sin usar el reparador.
- Orden de lectura: variable `DATABASE_URL` del proceso, `database_url.bundle`
  (raíz y `_internal`), copia DPAPI de la instalación, copia de estación en
  `%PROGRAMDATA%`, `.env` y, por último, la recuperación del lanzador (respaldo
  del perfil o instalación anterior).
- El bundle va primero para que uno nuevo, por ejemplo el que instala el
  reparador tras una rotación, gane sobre una copia sellada antigua. Cuando se
  lee, SIGEH actualiza la copia de la instalación y la de estación.
- `database_url.bundle` **ya no se borra**. Borrarlo dejaba sin conexión a los
  demás usuarios de Windows de la estación y a las carpetas sincronizadas con
  otra PC, porque la copia DPAPI solo abre en el equipo donde se selló.

### Riesgo residual de la copia de estación

- La copia en `%PROGRAMDATA%` la puede leer cualquier proceso local de esa PC.
  No es más débil que el bundle, que ya se puede descifrar con el código
  público. Sí es más débil que el sellado por usuario.
- Windows deja crear archivos en `%PROGRAMDATA%` a usuarios sin privilegios.
  Un usuario local malicioso que cree la carpeta `SIGEH` antes que nadie podría
  dejar una URL suya. Solo se usaría en una estación sin bundle ni copia de
  instalación válida.
- Mitigación: tras instalar, un administrador puede limitar la escritura en
  `%PROGRAMDATA%\SIGEH` a Administradores y SYSTEM, dejando lectura para
  Usuarios.

## Por qué hay que rotar la contraseña

La migración protege el disco de cada estación desde ahora. No protege las
copias del bundle que ya circularon: ZIP internos, respaldos, USB o correos.
Hay que considerar esa contraseña comprometida y cambiarla.

## Procedimiento de rotación

Hazlo en una ventana sin turnos críticos. Las estaciones siguen facturando sin
conexión mientras tanto (ventana de 72 h).

1. **Prepara la URL nueva** sin escribirla en archivos ni en chats:
   `postgresql://<usuario>:<contraseña-nueva>@<host>:<puerto>/<base>?sslmode=require`
2. **Cambia la contraseña en el servidor:**
   - Supabase: *Project Settings → Database → Reset database password*.
   - PostgreSQL propio: `ALTER ROLE <usuario> WITH PASSWORD '<nueva>';`
     desde una sesión de administrador.
3. **Borra el bundle viejo de cada estación.** Elimina `database_url.bundle`
   en la carpeta de instalación y en `_internal`, y también
   `%PROGRAMDATA%\SIGEH\database_url.protected`. Si quedara el bundle viejo,
   ganaría sobre la URL nueva.
   - Alternativa: instalar un bundle nuevo con el reparador. En ese caso pasa
     directamente al paso 5.
4. **Sella la URL nueva en cada estación.** Abre PowerShell en la carpeta de
   instalación, con cualquier usuario de Windows de la estación. Ejecútalo una
   sola vez:

   ```powershell
   $env:DATABASE_URL = Read-Host 'URL nueva'
   $env:SIGEH_SEAL_DATABASE_URL = '1'
   .\SIGEH.exe
   ```

   Al abrir, SIGEH guarda la URL en `database_url.protected` (DPAPI) y en la
   copia de estación de `%PROGRAMDATA%`. Cierra esa ventana de PowerShell: las
   variables solo existían en ese proceso.
5. **Comprueba** que SIGEH abre con normalidad desde el acceso directo
   habitual, sin variables y con cada usuario de Windows de la estación.
6. **Busca y elimina** las copias que queden de `database_url.bundle` y de ZIP
   `*-internal-windows-x64.zip` en servidores de archivos, USB y respaldos.
7. **Revisa los accesos** recientes en la consola de la base, si está
   disponible, para detectar conexiones de origen desconocido.

## Pendiente (proyecto aparte)

La URL sigue usando un rol con permisos amplios sobre todas las tablas. Las
mitigaciones de fondo son roles por función, funciones `SECURITY DEFINER` para
las escrituras sensibles y RLS. El primer paso, cerrar la API pública de
Supabase, está en [SEGURIDAD_PERMISOS_MINIMOS.md](SEGURIDAD_PERMISOS_MINIMOS.md).
