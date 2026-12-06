# Firma de releases SIGEH (Ed25519)

Corresponde al hallazgo U1 de la auditoría de v1.3.18. Antes, cualquiera que
pudiera publicar un release en GitHub podía instalar código en todas las
estaciones, porque el checksum viajaba junto al ZIP.

## Cómo funciona

- Cada release incluye `SIGEH-<v>-manifest.json.sig`: la firma Ed25519 en
  base64 de los bytes exactos del manifest.
- La aplicación descarga manifest y firma y verifica con las claves públicas
  de `sigeh_product.UPDATE_SIGNING_PUBLIC_KEYS`. Solo después usa el SHA-256
  del manifest para validar el ZIP y los deltas.
- Sin firma, con una firma de otra clave o con un manifest alterado, la
  actualización se rechaza.
- Mientras `UPDATE_SIGNING_PUBLIC_KEYS` esté vacío, la aplicación rechaza
  todas las actualizaciones.

## Una sola vez: crear la clave

En la máquina donde preparas los releases, fuera de la carpeta del repositorio:

```powershell
$env:SIGEH_RELEASE_SIGNING_PASSPHRASE = Read-Host 'Frase de la clave'
python release_signing.py keygen --out D:\claves-sigeh\sigeh-release.pem
```

1. El comando imprime una línea `"<clave pública>",`. Pégala dentro de
   `UPDATE_SIGNING_PUBLIC_KEYS` en `sigeh_product.py` y haz commit. La clave
   pública no es secreta.
2. Guarda `sigeh-release.pem` y la frase en un lugar seguro con respaldo, por
   ejemplo un gestor de contraseñas y una USB cifrada. Nunca en GitHub.
3. Si pierdes la clave privada, no podrás publicar más actualizaciones para
   las estaciones que solo confían en esa clave. En ese caso hay que
   reinstalar a mano una versión con una clave nueva.

## Cada release

```powershell
$env:SIGEH_RELEASE_SIGNING_PASSPHRASE = Read-Host 'Frase de la clave'
python release_packaging.py --dist dist/SIGEH --updater dist/SIGEH_Updater.exe `
  --output release --version <v> --signing-key D:\claves-sigeh\sigeh-release.pem
```

- El empaquetado escribe `SIGEH-<v>-manifest.json.sig` junto al manifest.
- El empaquetado falla si la clave no corresponde a una clave pública fijada.
- Sube la firma como asset del release, junto al ZIP, el `.sha256` y el
  manifest.
- Para firmar un manifest ya generado:
  `python release_signing.py sign <manifest> --key <pem>`.

## Transición

- Las instalaciones v1.3.18 o anteriores no verifican firmas e instalan el
  primer release firmado como cualquier otro.
- A partir de ese release, cada estación exige la firma.
- Para rotar la clave: añade la pública nueva junto a la vieja, publica un
  release firmado con la vieja y, después, firma con la nueva y retira la vieja.
