# SIGEH 1.3.21 (borrador)

## Respaldos
- **«Restaurar» ya no pierde cambios que aún no llegaron al servidor central.**
  - Si la estación tiene atenciones u otros cambios pendientes de enviar (incluidos los que están en conflicto), SIGEH no restaura y explica qué hacer: conectar la estación y esperar a que se envíen.
  - El aviso aparece antes de pedir la clave del administrador.
  - Antes, esos cambios quedaban solo dentro del respaldo de seguridad «antes_de_restaurar» y nunca se enviaban.
- Al restaurar un respaldo anterior, SIGEH ya no vuelve a usar números de atención o de paciente que la estación ya había usado. Antes, una atención nueva podía recibir el número de una ya enviada al servidor.
- Una base dañada que no se puede leer se puede seguir restaurando; recuperarla es la prioridad.
