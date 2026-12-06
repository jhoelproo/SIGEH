# Conexión a la base central: rotación y sellado por estación

Corresponde al hallazgo S4 de la auditoría de v1.3.18.

## Qué cambió

- `database_url.bundle` cifraba la URL con una clave que está en el código
  público. Cualquiera con el archivo y el repositorio podía leer usuario y
  contraseña de PostgreSQL.
- Ya no se genera ningún paquete con la URL incrustada.
  `release_packaging.py` rechaza `--internal-deployment` y `--backend-bundle`.
- Cada estación guarda la URL en `database_url.protected`, cifrada con DPAPI
  para el usuario de Windows que ejecuta SIGEH. Ese archivo no sirve en otra
  máquina ni para otro usuario.
- Orden de lectura: variable `DATABASE_URL` del proceso, copia DPAPI de la
  estación, `database_url.bundle` heredado y por último `.env`.
- Si una estación todavía tiene `database_url.bundle`, el primer arranque lo
  sella con DPAPI y lo borra (raíz y `_internal`).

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
3. **Sella la URL nueva en cada estación.** Abre PowerShell con el usuario de
   Windows que usa SIGEH. Ejecútalo en la carpeta de instalación, una sola vez:

   ```powershell
   $env:DATABASE_URL = Read-Host 'URL nueva'
   $env:SIGEH_SEAL_DATABASE_URL = '1'
   .\SIGEH.exe
   ```

   Al abrir, SIGEH guarda la URL en `database_url.protected` (DPAPI). Cierra esa
   ventana de PowerShell: las variables solo existían en ese proceso.
4. **Comprueba** que SIGEH abre con normalidad desde el acceso directo
   habitual, sin variables.
5. **Busca y elimina** las copias que queden de `database_url.bundle` y de ZIP
   `*-internal-windows-x64.zip` en servidores de archivos, USB y respaldos.
6. **Revisa los accesos** recientes en la consola de la base, si está
   disponible, para detectar conexiones de origen desconocido.

## Pendiente (proyecto aparte)

La URL sigue usando un rol con permisos amplios sobre todas las tablas. Las
mitigaciones de fondo son roles por función, funciones `SECURITY DEFINER` para
las escrituras sensibles y RLS. Están fuera de este cambio, tal como se decidió.
