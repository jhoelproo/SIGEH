-- SIGEH - cerrar la API pública de Supabase a las tablas de SIGEH.
--
-- Ejecútelo con el MISMO usuario que usa SIGEH para conectarse (normalmente
-- "postgres"), después de revisar 01_auditar_accesos.sql.
--
-- Qué hace, solo en los esquemas public y sigeh_recommendations:
--   * Quita a anon y authenticated todos los permisos sobre tablas, vistas y
--     secuencias. Son los roles que usa la API REST con la clave pública.
--   * Activa RLS (sin políticas) en las tablas cuyo dueño es este usuario.
--     El dueño ignora RLS, así que SIGEH sigue funcionando igual. Cualquier
--     otro rol queda sin acceso a las filas.
--   * Evita que las tablas nuevas vuelvan a nacer abiertas para esos roles.
--
-- Qué NO hace:
--   * No toca funciones (la derivación a Ginecología usa una función RPC).
--   * No toca tablas de otro dueño: las lista para revisarlas aparte.
--   * No cambia contraseñas ni crea usuarios.
--
-- Se puede ejecutar más de una vez. Para deshacer, vea la guía.

BEGIN;

DO $$
DECLARE
    item record;
    api_role text;
    skipped text[] := ARRAY[]::text[];
    protected integer := 0;
BEGIN
    FOR item IN
        SELECT n.nspname AS schema_name, c.relname AS object_name, c.relkind,
               c.relowner, pg_get_userbyid(c.relowner) AS owner_name
          FROM pg_class c
          JOIN pg_namespace n ON n.oid = c.relnamespace
         WHERE n.nspname IN ('public', 'sigeh_recommendations')
           AND c.relkind IN ('r', 'p', 'v', 'm', 'S')
         ORDER BY n.nspname, c.relname
    LOOP
        IF item.owner_name <> current_user THEN
            skipped := skipped || format('%I.%I (dueño %s)',
                item.schema_name, item.object_name, item.owner_name);
            CONTINUE;
        END IF;
        FOREACH api_role IN ARRAY ARRAY['anon', 'authenticated'] LOOP
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = api_role) THEN
                IF item.relkind = 'S' THEN
                    EXECUTE format('REVOKE ALL ON SEQUENCE %I.%I FROM %I',
                        item.schema_name, item.object_name, api_role);
                ELSE
                    EXECUTE format('REVOKE ALL ON TABLE %I.%I FROM %I',
                        item.schema_name, item.object_name, api_role);
                END IF;
            END IF;
        END LOOP;
        IF item.relkind IN ('r', 'p') THEN
            EXECUTE format('ALTER TABLE %I.%I ENABLE ROW LEVEL SECURITY',
                item.schema_name, item.object_name);
            protected := protected + 1;
        END IF;
    END LOOP;

    FOREACH api_role IN ARRAY ARRAY['anon', 'authenticated'] LOOP
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = api_role) THEN
            EXECUTE format(
                'ALTER DEFAULT PRIVILEGES FOR ROLE %I IN SCHEMA public '
                'REVOKE ALL ON TABLES FROM %I', current_user, api_role);
            EXECUTE format(
                'ALTER DEFAULT PRIVILEGES FOR ROLE %I IN SCHEMA public '
                'REVOKE ALL ON SEQUENCES FROM %I', current_user, api_role);
        END IF;
    END LOOP;

    RAISE NOTICE 'SIGEH: % tablas protegidas con RLS.', protected;
    IF array_length(skipped, 1) IS NOT NULL THEN
        RAISE NOTICE 'SIGEH: objetos de otro dueño sin cambios: %',
            array_to_string(skipped, ', ');
    END IF;
END
$$;

COMMIT;
