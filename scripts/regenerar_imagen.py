#!/usr/bin/env python3
"""Regenera SOLO la imagen de un mensaje, sin tocar el texto.

Lo dispara el workflow imagen.yml (a su vez desde la Edge Function
regenerar-imagen en revisar.html, o desde Actions a mano):

    python scripts/regenerar_imagen.py --fecha 2026-12-21 --tipo salmo --estilo ia

- Texto vigente: tabla mensajes de Supabase (frase, motivo, referencia).
- Metadatos litúrgicos y tarjeta: docs/historial/<fecha>/meta.json.
- Estilos: vitral (imagen normal) | ia (fotografía de Pollinations gratis).
- Sube la imagen a Storage y marca editado_en en la fila: revisar.html usa
  esa marca como señal para refrescar la vista.

Requiere: GEMINI_API_KEY, SUPABASE_URL, SUPABASE_KEY (service role).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
import generar as G  # noqa: E402

TZ = ZoneInfo("America/Mexico_City")
BUCKET = "saludos"
TIPOS = ("lectura", "salmo", "evangelio", "santo")
ESTILOS = ("vitral", "ia")


def log(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


def subir(ruta: str, contenido: bytes, ctype: str) -> str:
    url = f"{os.environ['SUPABASE_URL'].rstrip('/')}/storage/v1/object/{BUCKET}/{ruta}"
    headers = {
        "apikey": os.environ["SUPABASE_KEY"],
        "Authorization": f"Bearer {os.environ['SUPABASE_KEY']}",
        "Content-Type": ctype,
        "x-upsert": "true",
    }
    r = requests.post(url, data=contenido, headers=headers, timeout=90)
    if r.status_code >= 300:
        raise RuntimeError(f"upload {ruta} -> {r.status_code}: {r.text[:200]}")
    return f"{os.environ['SUPABASE_URL'].rstrip('/')}/storage/v1/object/public/{BUCKET}/{ruta}"


def leer_mensaje(fecha: str, tipo: str) -> dict | None:
    url = (f"{os.environ['SUPABASE_URL'].rstrip('/')}/rest/v1/mensajes"
           f"?fecha=eq.{fecha}&tipo=eq.{tipo}&select=frase,referencia,motivo,estado")
    headers = {"apikey": os.environ["SUPABASE_KEY"],
               "Authorization": f"Bearer {os.environ['SUPABASE_KEY']}"}
    r = requests.get(url, headers=headers, timeout=30)
    if not r.ok:
        raise RuntimeError(f"lectura de mensajes -> {r.status_code}: {r.text[:200]}")
    filas = r.json()
    return filas[0] if filas else None


def marcar_cambio(fecha: str, tipo: str) -> None:
    """editado_en = ahora: revisar.html lo usa para saber que la imagen cambió."""
    url = (f"{os.environ['SUPABASE_URL'].rstrip('/')}/rest/v1/mensajes"
           f"?fecha=eq.{fecha}&tipo=eq.{tipo}")
    headers = {
        "apikey": os.environ["SUPABASE_KEY"],
        "Authorization": f"Bearer {os.environ['SUPABASE_KEY']}",
        "Content-Type": "application/json",
        "Prefer": "return=minimal",
    }
    cuerpo = {"editado_en": datetime.now(TZ).isoformat()}
    r = requests.patch(url, json=cuerpo, headers=headers, timeout=30)
    if not r.ok:
        log(f"[imagen] no se pudo marcar el cambio: {r.status_code} {r.text[:160]}")


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--fecha", required=True)
    p.add_argument("--tipo", required=True, choices=TIPOS)
    p.add_argument("--estilo", default="vitral", choices=ESTILOS)
    a = p.parse_args()

    if not re.match(r"^\d{4}-\d{2}-\d{2}$", a.fecha):
        log("[imagen] fecha inválida (se espera YYYY-MM-DD)")
        return 1
    for var in ("GEMINI_API_KEY", "SUPABASE_URL", "SUPABASE_KEY"):
        if not os.environ.get(var):
            log(f"[imagen] falta la variable {var}")
            return 1

    meta_path = G.HIST / a.fecha / "meta.json"
    if not meta_path.exists():
        log(f"[imagen] no existe {meta_path}")
        return 1
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    fila_meta = next((m for m in meta.get("mensajes", []) if m.get("tipo") == a.tipo), None)
    if not fila_meta:
        log(f"[imagen] meta.json no tiene mensaje de tipo {a.tipo}")
        return 1

    fila = leer_mensaje(a.fecha, a.tipo)
    frase = (fila or {}).get("frase") or fila_meta.get("frase", "")
    referencia = (fila or {}).get("referencia") or fila_meta.get("referencia", "")
    motivo = (fila or {}).get("motivo") or fila_meta.get("motivo", "fe")
    # La "tarjeta" (mensaje de la imagen) no está en Supabase: va en meta.json.
    mensaje = fila_meta.get("tarjeta") or frase

    color_hex = G._color_temporada(meta.get("temporada", ""), meta.get("color", ""))
    log(f"[imagen] {a.fecha}/{a.tipo} estilo={a.estilo} motivo={motivo!r}")
    datos = {
        "saludo": G.ENCABEZADO,
        "mensaje": mensaje,
        "frase": frase,
        "referencia": referencia,
        "fecha_larga": meta.get("fecha_larga", a.fecha),
        "dia_n": G.contador.dia_n(date.fromisoformat(a.fecha)),
    }

    svg = None
    respaldo = G._svg_respaldario(color_hex)
    if a.estilo == "ia":
        # Misma semilla que la corrida diaria: regenerar devuelve la misma
        # escena (si el servicio está caído, se reintenta y si no, se avisa).
        semilla = int(hashlib.md5(f"{a.fecha}{a.tipo}".encode()).hexdigest()[:8], 16)
        arte = G.generar_arte_ia(motivo, meta.get("temporada", ""), semilla)
        if arte is None:
            log("[imagen] sin escena IA disponible; vuelve a intentarlo en unos minutos")
            return 1
        final = G.componer_imagen(arte, datos)
    else:
        svg = G.generar_svg(motivo, meta.get("temporada", ""), color_hex)
        final = G.componer_imagen(G.renderizar_svg(svg, respaldo=respaldo), datos)

    carpeta = G.HIST / a.fecha
    carpeta.mkdir(parents=True, exist_ok=True)
    sufijo = "_ia" if a.estilo == "ia" else ""
    final.save(carpeta / f"{a.tipo}{sufijo}.png", optimize=True)
    final.save(carpeta / f"{a.tipo}{sufijo}.jpg", quality=82, optimize=True)
    if svg is not None:
        (carpeta / f"{a.tipo}.svg").write_text(svg, encoding="utf-8")

    # Pinterest solo para la imagen normal del evangelio (2º pin del día).
    if a.tipo == "evangelio" and a.estilo == "vitral":
        pin = G.componer_imagen(G.renderizar_svg(svg, respaldo=respaldo), datos,
                                ancho=G.ANCHO_PIN, alto=G.ALTO_PIN,
                                banda=G.BANDA_PIN)
        pin.save(carpeta / "evangelio-pinterest.png", optimize=True)

    # A Storage (la ruta pública es la misma de siempre: la URL no cambia).
    jpg = carpeta / f"{a.tipo}{sufijo}.jpg"
    url = subir(f"{a.fecha}/{jpg.name}", jpg.read_bytes(), "image/jpeg")
    log(f"[imagen] subido a Storage: {url}")

    marcar_cambio(a.fecha, a.tipo)
    log(f"[imagen] listo: {a.fecha}/{a.tipo} ({a.estilo})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
