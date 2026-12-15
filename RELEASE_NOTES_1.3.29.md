# SIGEH 1.3.29

> **Antes de crear el primer usuario de Pediatría, actualice todas las estaciones.** Las versiones anteriores no distinguen las áreas y contarían los recibos de Pediatría en el sistema general.

## Área de Pediatría
- **Nuevo rol «facturacion de pediatria»**, con turno, conteos, historial, cierres y reportes propios.
- Dónde se cuenta cada paciente:

| Se registra en | Cuenta en general | Cuenta en Pediatría |
|---|---|---|
| Pediatría | No | Sí |
| General, con hoja pediátrica | Sí | Sí |
| General, con otra hoja | Sí | No |

- Pediatría trabaja solo con la hoja pediátrica, sin urgencia ni embarazada.
- Acepta pacientes de hasta 15 años. Desde los 16, SIGEH avisa de que corresponde al sistema general y no permite generar la hoja.
- Registra pacientes de 8:00 a. m. a 5:00 p. m. Después de esa hora se registran en el sistema general, y Pediatría puede seguir consultando y facturando los suyos.
- El turno va de 8:00 a. m. a 7:59 a. m. y se corta solo. Si un día nadie trabajó, el cierre se guarda sin imprimirse.
- Los niños registrados en el sistema general los factura el sistema general. Pediatría los ve y los cuenta, pero no puede modificar esos recibos.

## Administración y auditoría
- Al iniciar sesión pueden elegir el área: «Sistema general» o «Pediatría». Para cambiar de área hay que cerrar y volver a abrir SIGEH.
- Los listados mensuales de ARS incluyen las dos áreas y señalan los recibos de Pediatría. Se trabajan desde el sistema general.

## Sistema general
- Los usuarios actuales siguen trabajando igual.
- La primera estación que se actualice prepara la base de datos. Si la parte de Pediatría no se pudiera instalar, el sistema general sigue funcionando.
