# SIGEH 1.3.21

## Respaldos
- **«Restaurar» ya no pierde cambios que aún no llegaron al servidor central.**
  - Si la estación tiene atenciones u otros cambios pendientes de enviar (incluidos los que están en conflicto), SIGEH no restaura y explica qué hacer: conectar la estación y esperar a que se envíen.
  - El aviso aparece antes de pedir la clave del administrador.
  - Antes, esos cambios quedaban solo dentro del respaldo de seguridad «antes_de_restaurar» y nunca se enviaban.
- Al restaurar un respaldo anterior, SIGEH ya no vuelve a usar números de atención o de paciente que la estación ya había usado. Antes, una atención nueva podía recibir el número de una ya enviada al servidor.
- Una base dañada que no se puede leer se puede seguir restaurando; recuperarla es la prioridad.

## Herramientas de administración
- Dentro de SIGEH, las herramientas que antes cambiaban solo esta PC ahora envían el cambio al servidor o explican por qué no están disponibles:
  - **«Normalizar ARS»** y **«Limpiar ARS cortas»** se aplican en el servidor, igual que «Reemplazar ARS». Solo el administrador puede usarlas, y requieren conexión. Las atenciones y los recibos conservan la ARS con la que se facturaron.
  - **«Quitar NSS de ficha nueva»** (Revisión NSS) borra primero el NSS en el servidor y después en la PC. Sin conexión no cambia nada.
  - **«Eliminar paciente por completo»** y **«Fusionar y eliminar duplicada»** no están disponibles dentro de SIGEH, porque el servidor conservaría los datos. El aviso explica la alternativa antes de pedir el motivo o la clave: anular las atenciones desde Historial o conservar ambas fichas.

## Reportes estadísticos
- **Los reportes por fecha incluyen las atenciones registradas antes de unir Admisión y Facturación.** Antes quedaban fuera 337 atenciones de mayo a septiembre de 2026, porque estaban guardadas con el identificador del sistema anterior.
- Las atenciones cuya fecha quedó guardada como DD/MM/AAAA también entran en los reportes por fecha. Al corregir un recibo vinculado, la fecha de la atención se guarda ya en el formato correcto.
- El resumen muestra **«Personas distintas»** junto a «Total pacientes», que sigue contando atenciones: un paciente con dos visitas cuenta dos veces en el total y una vez en personas. También aparece en la hoja «RESUMEN ESTADÍSTICO» del Excel.
- Una atención sin hora registrada se cuenta en el día operativo de su fecha. Antes se ubicaba a medianoche y caía en el día anterior.
- En el Excel del reporte y en el listado de pacientes, un nombre, una ARS o un encabezado que empieza con «=», «+», «-» o «@» se guarda como texto y no como fórmula.

## Editar paciente
- Al guardar, SIGEH compara con la versión de la ficha que se abrió. Si otra estación la modificó mientras tanto, pide recargar en lugar de sobrescribir ese cambio. Guardar varias veces seguidas desde el mismo formulario sigue funcionando.

## Historial de atenciones
- **«Editar atención» completa los datos del paciente** al escribir una cédula o un NSS: nombre, teléfono, dirección, nacionalidad, ARS, sexo y el otro documento.
  - Busca primero en la PC y, si no lo encuentra y hay conexión, en el servidor.
  - Si el documento pertenece a otra persona, pregunta antes de reemplazar el nombre.
- **«Reenviar a Ginecología»** solo aparece en las atenciones de Ginecología.
- El nombre del paciente se ve completo en «Editar atención». En la tabla, el texto recortado se ve entero al pasar el mouse.
- Se corrigió un fallo ocasional que impedía abrir ventanas como «Historial de turnos».

## Listados de ARS
- **«Confirmar como facturado (N)»** está en la pantalla principal de pacientes y en su menú contextual.
  - Confirma de una vez todos los pacientes seleccionados cuyo recibo sigue pendiente.
  - En «Añadir pacientes de la ARS» confirma todos los marcados.
  - La lista de verificación y la referencia se llenan una sola vez.
  - Los recibos que requieren corrección se muestran con el motivo y no se confirman.
- **«Corregir datos» permite agregar o cambiar el diagnóstico**, con las mismas sugerencias de Facturación, sin abrir Facturación. La corrección queda registrada.
