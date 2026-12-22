#!/usr/bin/env python3
"""Short vertical (1080×1920) para YouTube a partir de la tarjeta + audio del día.

Compone: fondo desenfocado de la tarjeta · tarjeta centrada · título arriba ·
pie de invitación abajo · audio del saludo (voz neuronal).

Requiere ffmpeg en el PATH.

Uso:
    python scripts/short_youtube.py [--fecha YYYY-MM-DD] [--tipo lectura|salmo|evangelio|santo]
                                    [--salida RUTA.mp4]
Salida por defecto: shorts/<fecha>-<tipo>.mp4
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

TZ = ZoneInfo("America/Mexico_City")
BASE = Path(__file__).resolve().parent.parent
HIST = BASE / "docs" / "historial"
ASSETS = BASE / "assets"
FUENTE = ASSETS / "fuente.ttf"
FUENTE_BOLD = ASSETS / "fuente-bold.ttf"

ANCHO, ALTO = 1080, 1920      # vertical 9:16 (Shorts / Reels / TikTok)
ANCHO_TARJETA = 960           # la tarjeta 4:5 ocupa casi todo el ancho
AVISO_SEGUNDOS = 58           # Shorts clásico: 60 s


def log(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


def duracion_mp3(archivo: Path) -> float:
    r = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", str(archivo)],
        capture_output=True, text=True)
    try:
        return float(r.stdout.strip())
    except ValueError:
        return 0.0


def construir(fecha: str, tipo: str, salida: Path) -> int:
    carpeta = HIST / fecha
    meta_path = carpeta / "meta.json"
    if not meta_path.exists():
        log(f"[short] no existe {meta_path}")
        return 1

    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    msg = next((m for m in meta.get("mensajes", []) if m.get("tipo") == tipo), None)
    if not msg:
        log(f"[short] no hay mensaje de tipo {tipo} para {fecha}")
        return 1

    jpg = carpeta / f"{tipo}.jpg"
    png = carpeta / f"{tipo}.png"
    audio = carpeta / f"{tipo}.mp3"
    imagen = jpg if jpg.exists() else (png if png.exists() else None)
    if not imagen or not audio.exists():
        log(f"[short] faltan archivos (imagen={'sí' if imagen else 'no'}, "
            f"audio={'sí' if audio.exists() else 'no'}) en {carpeta}")
        return 1

    segs = duracion_mp3(audio)
    if segs >= AVISO_SEGUNDOS:
        log(f"[short] ⚠ el audio dura {segs:.0f}s; para Shorts clásico el máximo "
            f"recomendado es {AVISO_SEGUNDOS}s")

    titulo = f"Saludo de hoy · {meta.get('fecha_larga', fecha)}"
    pie = "Un paso diario con Jesús · WhatsApp y Telegram"
    salida.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory() as tmp:
        t_titulo = Path(tmp) / "titulo.txt"
        t_pie = Path(tmp) / "pie.txt"
        t_titulo.write_text(titulo, encoding="utf-8")
        t_pie.write_text(pie, encoding="utf-8")

        filtros = (
            # fondo: tarjeta escala a cubrir 1080×1920 + desenfoque
            f"[0:v]scale={ANCHO}:{ALTO}:force_original_aspect_ratio=increase,"
            f"crop={ANCHO}:{ALTO},boxblur=24:4[bg];"
            # tarjeta nítida centrada
            f"[0:v]scale={ANCHO_TARJETA}:-2[fg];"
            f"[bg][fg]overlay=(W-w)/2:(H-h)/2-40[v];"
            f"[v]drawtext=fontfile={FUENTE_BOLD}:textfile={t_titulo}:"
            f"fontsize=46:fontcolor=white:borderw=3:bordercolor=black@0.55:"
            f"x=(w-text_w)/2:y=120[t];"
            f"[t]drawtext=fontfile={FUENTE}:textfile={t_pie}:"
            f"fontsize=36:fontcolor=white:borderw=3:bordercolor=black@0.55:"
            f"x=(w-text_w)/2:y=1790[out]"
        )
        cmd = [
            "ffmpeg", "-y", "-v", "error",
            "-loop", "1", "-framerate", "30", "-i", str(imagen),
            "-i", str(audio),
            "-filter_complex", filtros,
            "-map", "[out]", "-map", "1:a",
            "-c:v", "libx264", "-preset", "medium", "-crf", "20",
            "-pix_fmt", "yuv420p", "-r", "30",
            "-c:a", "aac", "-b:a", "160k",
            "-af", "loudnorm=I=-16:TP=-1.5:LRA=11",
            "-movflags", "+faststart", "-shortest",
            str(salida),
        ]
        r = subprocess.run(cmd)
        if r.returncode != 0:
            log("[short] ffmpeg falló")
            return r.returncode

    mb = salida.stat().st_size / 1e6
    log(f"[short] {salida} listo · {segs:.0f}s · {mb:.1f} MB")
    return 0


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--fecha", default="")
    p.add_argument("--tipo", default="evangelio",
                   choices=["lectura", "salmo", "evangelio", "santo"])
    p.add_argument("--salida", default="")
    a = p.parse_args()

    fecha = a.fecha.strip() or datetime.now(TZ).date().isoformat()
    salida = Path(a.salida) if a.salida else BASE / "shorts" / f"{fecha}-{a.tipo}.mp4"
    return construir(fecha, a.tipo, salida)


if __name__ == "__main__":
    sys.exit(main())
