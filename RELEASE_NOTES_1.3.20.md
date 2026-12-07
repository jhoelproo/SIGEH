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

## Base de datos
- La base local de cada estación pasa del esquema 19 al 20 al abrir SIGEH.
  - Antes de migrar se crea un respaldo verificado, como en las migraciones anteriores.
  - Después de migrar, esa estación ya no puede volver a abrir una versión 1.3.19 o anterior.
- El directorio central de pacientes recibe la columna `birth_date` (`ALTER TABLE ... ADD COLUMN IF NOT EXISTS`). No cambia ningún dato existente.
