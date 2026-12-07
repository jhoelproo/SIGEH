# SIGEH 1.3.20 (borrador)

## Admisión
- El sexo vuelve a venir marcado como «Femenino» al registrar un paciente nuevo, a pedido del hospital: la gran mayoría de sus pacientes son mujeres. Se puede cambiar con un clic.
- **Fecha de nacimiento**, opcional, junto a la edad:
  - Al escribirla (DD/MM/AAAA), SIGEH calcula la edad y la bloquea. Así no queda desactualizada entre visitas.
  - Unidades: Días hasta el primer mes, Meses hasta el primer año y Años desde entonces.
  - Se guarda en la ficha del paciente. En la próxima visita se rellena sola al buscarlo por cédula o NSS.
  - Si no se conoce, la edad se escribe a mano como siempre.
  - Para corregirla, se escribe la fecha correcta en la siguiente atención y reemplaza a la anterior.
  - Una fecha imposible, futura o de más de 130 años se rechaza con un mensaje claro.
- La fecha viaja al servidor central con cada atención y llega al resto de estaciones.
  - Una estación que aún esté en 1.3.19 no la borra al editar.
- **El sexo se guarda en la ficha del paciente**, no solo en cada atención:
  - Al buscar a un paciente conocido por cédula o NSS, el sexo se marca solo.
  - Si el personal lo cambia después del autocompletado, la verificación con el servidor no lo vuelve a cambiar.
  - Un paciente sin sexo guardado deja el valor que ya estaba en el formulario (Femenino por defecto).
  - «Embarazada» no se recuerda: pertenece a cada visita y se marca cada vez.
  - Cada atención registrada actualiza el sexo de la ficha; la última atención manda.
  - Al corregir el sexo en «Editar atención», también se corrige en la ficha.
  - «Editar paciente» tiene ahora un selector de sexo:
    - Muestra el sexo guardado en la ficha. Si la ficha aún no tiene uno, muestra el de la última atención.
    - Al cambiarlo se corrige la ficha en el servidor y en las atenciones recientes (últimos 7 días o con recibo), igual que el teléfono o la dirección.
    - Dejarlo vacío no borra el sexo guardado.

## Mantenimiento
- Se retiró la Admisión antigua (Tk). Ya no se empaqueta ni se mantiene:
  - `admission_source/facturacion_tabs.py`, el paquete `admission_pyside6` e `integrated_admission.py`;
  - el respaldo que la cargaba solo con `HOSPITAL_ALLOW_LEGACY_ADMISSION_FALLBACK=1`;
  - la dependencia `ttkbootstrap` en el ejecutable.
  - Las estaciones siguen usando la Admisión actual (V15), sin cambios para el personal.
- Las reglas de identidad del paciente (clave por cédula, NSS o nombre; prefijo «RN») salen del archivo grande de Admisión a `admission_identity.py`. El comportamiento no cambia. Es el primer paso de la partición descrita en `docs/PARTICION_ARCHIVOS_GRANDES.md`.

## Soporte
- **Exportar diagnóstico**: botón nuevo en la barra superior, junto a «Buscar actualizaciones».
  - Guarda un único ZIP (`SIGEH_diagnostico_AAAAMMDD_HHMM.zip`) con la versión, el equipo, los últimos códigos de error y la parte reciente de los registros.
  - Antes de guardar se ocultan la conexión a la base, contraseñas, tokens, correos, cédulas, NSS, teléfonos y los datos de pacientes que aparezcan en los registros.
  - No incluye la base de datos local ni la configuración sellada.
  - Si una carpeta no se puede escribir, lo dice con un código y no deja archivos a medias.

## Seguridad (servidor)
- Scripts en `ops/supabase/` para cerrar la API pública de Supabase a las tablas de SIGEH. Los ejecuta el administrador; SIGEH no los aplica solo. Ver `docs/SEGURIDAD_PERMISOS_MINIMOS.md`.

## Base de datos
- La base local de cada estación pasa del esquema 19 al 20 al abrir SIGEH.
  - Antes de migrar se crea un respaldo verificado, como en las migraciones anteriores.
  - Después de migrar, esa estación ya no puede volver a abrir una versión 1.3.19 o anterior.
- La migración al esquema 20 también rellena el sexo de las fichas existentes con el de su última atención (las activas antes que las anuladas). Nunca reemplaza un sexo ya guardado.
- El directorio central de pacientes recibe las columnas `birth_date` y `sex` (`ALTER TABLE ... ADD COLUMN IF NOT EXISTS`).
  - Una única vez, el servidor rellena el sexo vacío con el de la última atención de cada paciente. Queda anotado en `admission_patient_directory_backfills` para no repetirse.
  - No cambia ningún otro dato ni la revisión de los pacientes. Las estaciones reciben el sexo por sus propias atenciones o al consultar al paciente.
