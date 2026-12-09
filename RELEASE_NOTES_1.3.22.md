# SIGEH 1.3.22

## Pacientes
- **Vuelve a funcionar el autocompletado desde el servidor al escribir la cédula o el NSS**, en Admisión y en «Editar atención».
  - Desde 1.3.20, una PC con 1.3.20 o 1.3.21 no encontraba en el servidor los pacientes registrados en otra PC.
  - Esa PC además dejaba de sincronizar, aunque la barra mostrara «Sincronizado».
  - La causa eran dos columnas nuevas del directorio de pacientes (fecha de nacimiento y sexo) que SIGEH no creaba en el servidor.
- Al iniciar, SIGEH comprueba que el servidor tenga esas columnas y las crea si faltan.
- Se completa una sola vez el sexo de los pacientes que ya tenían atenciones, tomado de su última atención, como debía hacer 1.3.20.
- Las atenciones registradas en una PC afectada que no habían llegado al servidor se envían al sincronizar de nuevo.
