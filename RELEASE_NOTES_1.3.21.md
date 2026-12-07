# SIGEH 1.3.21 (borrador)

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
- El resumen muestra **«Personas distintas»** junto a «Total pacientes», que sigue contando atenciones: un paciente con dos visitas cuenta dos veces en el total y una vez en personas. También aparece en la hoja «RESUMEN ESTADÍSTICO» del Excel.
- Una atención sin hora registrada se cuenta en el día operativo de su fecha. Antes se ubicaba a medianoche y caía en el día anterior.
- En el Excel del reporte y en el listado de pacientes, un nombre, una ARS o un encabezado que empieza con «=», «+», «-» o «@» se guarda como texto y no como fórmula.

## Editar paciente
- Al guardar, SIGEH compara con la versión de la ficha que se abrió. Si otra estación la modificó mientras tanto, pide recargar en lugar de sobrescribir ese cambio. Guardar varias veces seguidas desde el mismo formulario sigue funcionando.
