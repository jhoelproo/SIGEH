# SIGEH 1.3.26

## Facturación
- **Montos del plan SENASA.** En SENASA Pensionados y SENASA Contributivo se puede añadir lo que el plan paga por encima del PDSS, para que el total del recibo coincida con el autorizado.
  - El botón «Montos del plan» abre una ventana con las columnas PDSS, Plan y Total; se copia la columna Plan de la autorización.
  - Cada monto queda como una línea «Plan SENASA: …» debajo de su cargo y llega al total, al PDF, a los reportes y al listado mensual.
  - Los precios del catálogo no cambian, y el copago no se suma.
  - Cambiar la ARS o la cobertura quita los montos del plan. El historial de acciones guarda quién los cambió.
- **La estrella de favorito está a la izquierda de cada ítem del catálogo.**
  - Se marca y se quita igual que antes; los favoritos siguen saliendo primero.
- **Los medicamentos muestran el nombre arriba y la presentación debajo**, en letra más pequeña.
  - Por ejemplo, «HIDROCORTISONA» arriba e «INYECTABLE IV/IM 100 MG · VIAL» debajo.
  - Es solo la forma de verlo: la búsqueda, los favoritos y el recibo usan el nombre completo, que también aparece al pasar el ratón.
  - Materiales y las demás categorías no cambian.
- **La lista de atenciones pendientes de facturar carga menos al servidor.**
  - Cada actualización hace una sola consulta; antes hacía dos cuando la lista había cambiado.
  - La lista muestra las mismas atenciones, en el mismo orden.
- **Corregir el paciente o la ARS de un recibo localiza la atención vinculada más rápido.**

## Turnos
- **Abrir un turno nuevo ya no recorre todo el historial de eventos** para calcular su número.
  - El índice que lo permite ya está aplicado en el servidor desde el 12/12/2026.
- **Un cierre de turno que no se puede recuperar ya no se reintenta cada 30 segundos.**
  - Cada cierre que falla espera 1, 2, 4, 8, 16 y hasta 30 minutos entre intentos.
  - Los demás cierres se entregan igual que antes, y si uno se recupera más tarde también.
  - El registro indica qué turno falla.

## Estabilidad
- Al arrancar, si Windows niega un instante la escritura del archivo de arranque, SIGEH reintenta en lugar de fallar.
- Se corrigió un cierre inesperado que podía ocurrir al actualizar el catálogo mientras se cerraba la ventana principal.
- Al preparar la base central, SIGEH ya no reescribe recibos ni importes que ya estaban bien.

## Otros
- El código de Listados de ARS, Reportes, historiales, administración y guardado de recibos se separó en módulos propios y se retiró código sin uso. No cambia el funcionamiento.
