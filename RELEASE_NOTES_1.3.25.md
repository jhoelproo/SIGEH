# SIGEH 1.3.25

## Listados de ARS
- **«Corregir datos» ya no cambia la fecha de servicio a la de hoy.**
  - Si la fecha guardada no se podía leer, el editor ponía la fecha del día y la guardaba al aceptar.
  - Ahora esa fecha se conserva tal cual, salvo que elijas otra.
- **Al abrir un expediente, «Recibos disponibles» muestra el mes de ese expediente.**
  - El rango ya no arranca fijo en julio de 2026.
  - Si recargas el mismo expediente, se respeta el rango que hayas puesto a mano.

## Facturación
- **La reimpresión de la hoja de Emergencia General recupera la fecha de nacimiento**, también en atenciones guardadas antes de 1.3.24.

## Admisión
- **En una PC con SIGEH, Admisión ya no borra pacientes ni cambia ARS solo en esa PC.**
  - La depuración de pacientes y las herramientas globales de ARS (reemplazar, eliminar, normalizar y limpiar) se niegan con un aviso.
  - Esos cambios se hacen desde SIGEH, que los envía al servidor central.
  - Admisión instalada sola, sin SIGEH, funciona igual que antes.

## Otros
- Al exportar a Excel, si el antivirus u OneDrive bloquea el archivo un instante, SIGEH reintenta antes de pedir que cierres Excel.
- El registro de la aplicación anota cuánto tarda guardar correcciones en bloque.
