# SIGEH 1.3.28

Sustituye a la 1.3.27, que se retiró, e incluye todos sus cambios (ver `RELEASE_NOTES_1.3.27.md`).

## Arranque
- **SIGEH vuelve a abrir.** La 1.3.27 se cerraba al iniciar si un ítem del catálogo tenía el signo «+» en el nombre (por ejemplo, «AMOXICILINA+CLAVULANICO»).

## Cambio de turno
- **Un auxiliar que llega de relevo ya puede cambiar el turno después de que el saliente cierre sesión.**
  - Antes su computadora quedaba como «Secundaria», con el botón apagado, y solo un administrador podía continuar.
  - Ahora el botón se activa. Al pulsarlo, SIGEH avisa de que esa computadora pasará a ser la principal y pide confirmación.
  - Iniciar sesión sigue sin cambiar nada: el representante y el turno solo cambian al confirmar el relevo.
  - Funciona en la misma computadora o en otra. También se activa si la principal lleva más de 30 minutos sin conexión.
- Mientras la estación principal siga abierta en otra computadora, el botón continúa apagado. Al pasar el ratón por encima, explica el motivo.
- El Facturador de Auditoría sigue sin poder cambiar el turno.
