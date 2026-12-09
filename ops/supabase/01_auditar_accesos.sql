-- SIGEH - auditoría de accesos a la base central (solo lectura).
-- Se ejecuta en el editor SQL de Supabase o con psql. No cambia nada.
-- Muestra qué tablas de SIGEH pueden leer o escribir los roles públicos de
-- Supabase (anon y authenticated), que usan la API REST con la clave pública.

-- 1. Rol con el que se ejecuta y sus atributos.
SELECT current_user AS rol_actual,
       r.rolsuper AS superusuario,
       r.rolcreaterole AS crea_roles,
       r.rolbypassrls AS ignora_rls
  FROM pg_roles r
 WHERE r.rolname = current_user;

-- 2. Tablas de SIGEH: dueño, RLS y permisos de los roles públicos.
WITH public_roles AS (
    SELECT rolname FROM pg_roles WHERE rolname IN ('anon', 'authenticated')
)
SELECT n.nspname AS esquema,
       c.relname AS tabla,
       pg_get_userbyid(c.relowner) AS dueno,
       c.relrowsecurity AS rls_activa,
       string_agg(DISTINCT p.rolname || ':' || priv.privilege, ', ')
           FILTER (WHERE has_table_privilege(p.rolname, c.oid, priv.privilege))
           AS permisos_publicos
  FROM pg_class c
  JOIN pg_namespace n ON n.oid = c.relnamespace
  CROSS JOIN (VALUES ('SELECT'), ('INSERT'), ('UPDATE'), ('DELETE'), ('TRUNCATE')) AS priv(privilege)
  LEFT JOIN public_roles p ON TRUE
 WHERE c.relkind IN ('r', 'p', 'v', 'm')
   AND n.nspname IN ('public', 'sigeh_recommendations')
 GROUP BY n.nspname, c.relname, c.relowner, c.relrowsecurity
 ORDER BY (string_agg(DISTINCT p.rolname || ':' || priv.privilege, ', ')
           FILTER (WHERE has_table_privilege(p.rolname, c.oid, priv.privilege))) IS NULL,
          n.nspname, c.relname;

-- 3. Resumen: cuántas tablas están expuestas a la API pública.
SELECT count(*) FILTER (WHERE NOT c.relrowsecurity
                          AND EXISTS (SELECT 1 FROM pg_roles p
                                       WHERE p.rolname IN ('anon', 'authenticated')
                                         AND has_table_privilege(p.rolname, c.oid, 'SELECT')))
           AS tablas_legibles_por_api_publica,
       count(*) AS tablas_totales
  FROM pg_class c
  JOIN pg_namespace n ON n.oid = c.relnamespace
 WHERE c.relkind IN ('r', 'p')
   AND n.nspname IN ('public', 'sigeh_recommendations');

-- 4. Funciones que la API pública puede llamar (por ejemplo, la derivación a
--    Ginecología). Si alguna es "invoker" (no "definer") y usa tablas de SIGEH,
--    NO aplique 02_cerrar_api_publica.sql sin revisarla antes: quedaría sin acceso.
SELECT n.nspname AS esquema,
       p.proname AS funcion,
       CASE WHEN p.prosecdef THEN 'definer' ELSE 'invoker' END AS se_ejecuta_como,
       pg_get_userbyid(p.proowner) AS dueno
  FROM pg_proc p
  JOIN pg_namespace n ON n.oid = p.pronamespace
 WHERE n.nspname IN ('public', 'sigeh_recommendations')
   AND EXISTS (SELECT 1 FROM pg_roles r
                WHERE r.rolname IN ('anon', 'authenticated')
                  AND has_function_privilege(r.rolname, p.oid, 'EXECUTE'))
 ORDER BY n.nspname, p.proname;
