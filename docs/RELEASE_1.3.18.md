# SIGEH 1.3.18

- Facturación carga los pacientes del turno actual y los heredados con una consulta más ligera. La búsqueda reutiliza las respuestas vacías durante la breve vigencia de su caché.
- Al recuperar un cierre que ya tiene sus datos guardados, SIGEH continúa con el PDF o la impresión sin volver a consultar las atenciones del turno.
- Los índices de Supabase ya están activos y benefician también a los equipos con 1.3.17. Esta versión incorpora el ahorro adicional del código de escritorio.

Reinicia desde `SIGEH.exe` para actualizar. Está disponible la actualización incremental desde 1.3.17 y el paquete completo para Windows.
