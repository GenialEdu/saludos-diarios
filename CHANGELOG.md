# Registro de cambios — Saludos diarios / Shorts

Formato basado en [Keep a Changelog](https://keepachangelog.com/es-ES/1.1.0/).
Versiones con [SemVer](https://semver.org/): el número vive en el archivo `VERSION`.

## [1.0.0] - 2027-01-01

### Nuevo

- Shorts con el **desafío del día** (tipo `desafio`): voz sintetizada al momento
  y rótulo «Desafío del día» + título del reto.
- GUI de Shorts: columnas **Generar** y **Subir** por tipo (subida selectiva),
  confirmación antes de publicar, selector de voz (edge-tts), tamaño de subtítulos
  con autoajuste sin desborde y selector de fondo local específico.
- Rotación local dinámica: entra todo `pix-<tipo>-*` en `assets/fondos/`.
- Detección de textos faltantes: el GUI ofrece descargarlos (`git pull`) o
  generarlos localmente cuando no existe `docs/historial/<fecha>/meta.json`.

### Sistema

- Control de versiones en el título, la ayuda y «Acerca de».
- «Buscar actualización» (automático al abrir, solo lectura) y
  «Actualizar ahora» (`git pull --ff-only`) en ambos lanzadores.
