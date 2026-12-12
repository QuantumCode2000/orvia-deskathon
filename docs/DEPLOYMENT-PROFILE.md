# Despliegue de la demo de ORVIA

La [demo pública](http://95.111.237.54:8098/) sirve el cliente y la API desde un único contenedor Linux x86-64. El puerto del contenedor es 8077. El servicio `orvia` pertenece al proyecto Compose `orvia-deskathon`. El archivo `compose.yaml` de desarrollo queda separado.

## Datos y alcance

Cada navegador recibe una tienda con datos de ejemplo, identificada por una cookie de sesión. SQLite guarda los cambios en memoria temporal del contenedor. Las tiendas caducan a los 30 minutos de inactividad y se pierden al reiniciar. Se usa un único proceso para mantener el aislamiento y los límites de la demo. No hay migraciones ni copias de datos comerciales en este entorno.

La demo admite hasta 48 tiendas simultáneas y solo recibe texto. Se publica por HTTP. Usa datos ficticios, incluidos los mensajes que se envían a OpenRouter. Las 240 llamadas a modelos por ventana móvil de 24 horas se comparten entre visitantes e incluyen subagentes y reintentos. El contador se reinicia con el proceso. Para acotar el gasto, también se recomienda limitar la clave en el proveedor.

## Publicar una versión

Desde una copia limpia del repositorio con Docker y acceso de escritura a GHCR, ejecuta en PowerShell lo siguiente. Cada cambio requiere una etiqueta nueva. Conserva el identificador de la imagen publicada para comprobar la descarga.

```powershell
$revision = git rev-parse HEAD
$tag = "git-" + $revision.Substring(0,12)
$image = "ghcr.io/quantumcode2000/orvia-deskathon:$tag"
docker build --platform linux/amd64 --build-arg REVISION=$revision -t $image .
docker push --platform linux/amd64 $image
```

En el servidor usa un directorio privado con `compose.demo.yaml`, `deploy/runtime.example` y esta guía. Verifica el SHA-256 del paquete de estos archivos antes de extraerlo. El servidor necesita acceso de lectura a la imagen. Guarda la configuración de OpenRouter siguiendo la plantilla en `.env.production`, con permisos 600. Conserva la configuración del entorno fuera del repositorio y de la imagen.

En `.env.release` establece `ORVIA_TAG` con el valor de `$tag` y `ORVIA_PORT=8098`. Por defecto la escucha se limita a localhost. Para publicar la demo por IPv4 establece `ORVIA_BIND=0.0.0.0`. Guarda la versión previa de este archivo y del manifiesto antes de sustituirlos.

```sh
docker compose --env-file .env.release -f compose.demo.yaml config -q
docker compose --env-file .env.release -f compose.demo.yaml config --format json | python3 -c 'import json,sys; print(json.load(sys.stdin)["services"]["orvia"]["image"])'
docker compose --env-file .env.release -f compose.demo.yaml pull orvia
docker compose --env-file .env.release -f compose.demo.yaml up -d --wait orvia
docker compose --env-file .env.release -f compose.demo.yaml ps
curl -fsS http://127.0.0.1:8098/api/health
```

Verifica que el digest descargado coincide con el publicado y que la etiqueta OCI `org.opencontainers.image.revision` corresponde al commit. Desde otra red, comprueba la salud y la página principal. Abre dos sesiones independientes, ejecuta **Probar cinco tareas en un mensaje** en una y comprueba que la segunda sigue teniendo las 124 botellas iniciales.

## Revertir

Restaura el manifiesto y la etiqueta de la versión anterior, verifica el digest y repite la validación, descarga, arranque y pruebas. En una primera instalación sin versión anterior, detén solo la demo con `docker compose --env-file .env.release -f compose.demo.yaml stop orvia`. El reinicio descarta las tiendas temporales. El resto de servicios del servidor es independiente.
