#!/usr/bin/env python3
"""Genera la versión en audio (voz neuronal) de los mensajes aprobados/diarios.

Usa edge-tts (voces neuronales gratuitas de Microsoft, p. ej. es-MX-DaliaNeural).
Para cada mensaje del día crea un MP3 en docs/historial/<fecha>/<tipo>.mp3
y lo sube al bucket `saludos` de Supabase Storage como <fecha>/<tipo>.mp3.

Variables de entorno: SUPABASE_URL, SUPABASE_KEY (secret/service role).
Opcional: FECHA (YYYY-MM-DD), VOZ (por defecto es-MX-DaliaNeural).
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import edge_tts
import requests

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"
VOZ = os.environ.get("VOZ", "es-MX-DaliaNeural")
SUPABASE_URL = os.environ.get("SUPABASE_URL", "").rstrip("/")
SUPABASE_KEY = os.environ.get("SUPABASE_KEY", "")


def log(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


def texto_mensaje(m: dict) -> str:
    """_texto para hablar_: sin emojis ni marcas, con pausas naturales."""
    partes = [
        m.get("encabezado") or "Buenos días familia y amigos",
        (m.get("cuerpo") or "").strip(),
    ]
    if m.get("referencia"):
        partes.append("Lectura: " + m["referencia"].replace("📖", "").strip())
    partes.append(m.get("cierre") or "Bendecido día para todos")
    return ". ".join(p.strip().rstrip(".") for p in partes if p and p.strip()) + ". Hecho con fe por ♥ JJ Genial Labs."


async def generar_mp3(texto: str, salida: Path) -> list[dict]:
    """Sintetiza el MP3 y guarda las marcas de palabra junto al audio.

    Escribe <tipo>.palabras.json (inicio/duración de cada palabra en
    segundos) para que short_youtube.py sincronice los subtítulos.
    Devuelve la lista de marcas.
    """
    comm = edge_tts.Communicate(texto, VOZ, rate="+0%", volume="+0%",
                                boundary="WordBoundary")
    palabras: list[dict] = []
    with open(salida, "wb") as f:
        async for chunk in comm.stream():
            tipo = str(chunk.get("type", ""))
            if tipo == "audio":
                f.write(chunk["data"])
            elif tipo == "WordBoundary":
                palabras.append({
                    "palabra": chunk.get("text", ""),
                    "inicio": round(chunk["offset"] / 1e7, 3),
                    "dur": round(chunk.get("duration", 0) / 1e7, 3),
                })
    salida.with_name(salida.stem + ".palabras.json").write_text(
        json.dumps(palabras, ensure_ascii=False), encoding="utf-8")
    return palabras


def subir(fecha: str, tipo: str, archivo: Path) -> bool:
    if not SUPABASE_URL or not SUPABASE_KEY:
        return False
    url = f"{SUPABASE_URL}/storage/v1/object/saludos/{fecha}/{tipo}.mp3"
    headers = {
        "apikey": SUPABASE_KEY,
        "Authorization": f"Bearer {SUPABASE_KEY}",
        "Content-Type": "audio/mpeg",
        "x-upsert": "true",
    }
    r = requests.post(url, headers=headers, data=archivo.read_bytes(), timeout=90)
    if r.status_code >= 300:
        log(f"[audio] storage {fecha}/{tipo}: HTTP {r.status_code} {r.text[:160]}")
        return False
    return True


async def main() -> int:
    fecha = os.environ.get("FECHA", "").strip()
    if not fecha:
        try:
            fecha = __import__("json").loads((DOCS / "ultimo.json").read_text())["fecha"]
        except Exception:
            fecha = datetime.now(ZoneInfo("America/Mexico_City")).date().isoformat()

    meta = DOCS / "historial" / fecha / "meta.json"
    if not meta.exists():
        log(f"[audio] no existe {meta}; se omite.")
        return 0
    datos = __import__("json").loads(meta.read_text())
    mensajes = datos.get("mensajes") or []
    if not mensajes:
        log("[audio] sin mensajes; se omite.")
        return 0

    carpeta = DOCS / "historial" / fecha
    carpeta.mkdir(parents=True, exist_ok=True)
    ok = 0
    for m in mensajes:
        tipo = m.get("tipo", "evangelio")
        salida = carpeta / f"{tipo}.mp3"
        try:
            await generar_mp3(texto_mensaje(m), salida)
            sube = subir(fecha, tipo, salida)
            ok += 1
            log(f"[audio] {fecha}/{tipo}: {salida.stat().st_size} bytes"
                + (" · subido a Storage ✅" if sube else " · solo local"))
        except Exception as e:
            log(f"[audio] falló {tipo}: {e}")

    log(f"[audio] {ok}/{len(mensajes)} audios generados con voz {VOZ}.")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
