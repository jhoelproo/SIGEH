# Permisos mínimos en la base central (Supabase)

Recomendación 7 de la revisión de diciembre de 2026. Va junto con la rotación de contraseña de [SEGURIDAD_CONEXION_Y_ROTACION_DB.md](SEGURIDAD_CONEXION_Y_ROTACION_DB.md).

## El riesgo

Supabase publica una API REST para el esquema `public`. Cualquiera que tenga la URL del proyecto y la clave pública (`anon`) puede usarla. Por defecto, las tablas nuevas de ese esquema quedan con permisos para los roles `anon` y `authenticated`.

SIGEH no usa esa API para sus datos: se conecta directo a PostgreSQL. Algunas migraciones ya activan RLS: lotes ARS, versiones de documentos de recibos, materiales y recomendaciones. El resto de las tablas (pacientes, atenciones, recibos…) puede quedar expuesto si no tiene RLS.

## Qué hacer

Los scripts están en `ops/supabase/`. SIGEH nunca los ejecuta solo. Úsalos en el editor SQL de Supabase, conectado con **el mismo usuario que usa SIGEH** (normalmente `postgres`).

1. **Auditar, sin cambiar nada:** ejecuta `01_auditar_accesos.sql`.
   - La sección 3 dice cuántas tablas puede leer la API pública.
   - La sección 4 lista las funciones que la API puede llamar. Si alguna figura como `invoker` y usa tablas de SIGEH, no sigas: revísala primero. La derivación a Ginecología usa la función `enviar_derivacion`. Si es `definer`, como en la prueba, sigue funcionando.
2. **Cerrar la API pública:** ejecuta `02_cerrar_api_publica.sql`.
   - Quita a `anon` y `authenticated` los permisos sobre tablas, vistas y secuencias de `public` y `sigeh_recommendations`.
   - Activa RLS sin políticas en las tablas de las que este usuario es dueño. El dueño ignora RLS, así que SIGEH funciona igual. Cualquier otro rol ve 0 filas, aunque alguien le dé permisos por error.
   - Hace que las tablas nuevas no vuelvan a nacer abiertas.
   - No toca funciones ni tablas de otro dueño. Estas últimas se listan en los avisos (`NOTICE`) para revisarlas.
   - Se puede ejecutar más de una vez.
3. **Comprobar:** abre SIGEH, registra una atención de prueba y emite un recibo. Vuelve a ejecutar el paso 1: la sección 3 debe decir `0`.
4. **Rotar la contraseña** según la otra guía, si aún no se hizo.

## Deshacer

Para una tabla concreta:

```sql
ALTER TABLE public.<tabla> DISABLE ROW LEVEL SECURITY;
GRANT SELECT ON public.<tabla> TO anon;  -- solo si de verdad se necesita
```

## Validado

- **PASS:** `tests/test_supabase_api_lockdown_postgres.py`, en PostgreSQL desechable, con un dueño sin superusuario y los roles `anon`/`authenticated` simulados.
  - La API pierde el acceso a tablas, vistas y secuencias.
  - Una función `definer` sigue llamable.
  - La tabla de otro dueño no cambia.
  - SIGEH sigue leyendo, escribiendo y agregando columnas.
  - Una tabla nueva nace cerrada, y un permiso dado por error devuelve 0 filas.
- **NO VERIFICADO:** el proyecto real de Supabase. Ejecutarlo allí lo haces tú, empezando por la auditoría.

## Pendiente (fase 2)

Un usuario propio de SIGEH, sin los privilegios amplios de `postgres` y dueño solo de las tablas de SIGEH. Requiere:
- traspasar la propiedad de todas las tablas;
- crear el usuario en el *pooler* de Supabase;
- cambiar la URL de conexión en la estación.

Conviene hacerlo después de cerrar la API, con la base ya auditada.
