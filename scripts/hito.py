#!/usr/bin/env python3
"""Aviso de hito del contador (180 y 365 días ≈ 6 y 12 meses).

Cuando se cumple un hito, genera una imagen conmemorativa (estilo vitral,
con Gemini si hay clave, o la plantilla de respaldo), la sube a Storage y
la publica en el canal de Telegram con la invitación a compartir el logro
en las demás redes.

- Guardia anti-duplicados: preferencias.hito_ultimo = {"dia": N} (no se
  reenvía un hito ya publicado).
- Se ejecuta desde hito.yml a las 07:05 MX (junto al recordatorio 07:00) o
  a mano: python scripts/hito.py [--dry-run]

Requiere: SUPABASE_URL, SUPABASE_KEY (service role),
TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID. GEMINI_API_KEY es opcional.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
import contador  # noqa: E402
import generar as G  # noqa: E402

TZ = ZoneInfo("America/Mexico_City")
CLAVE_HITO = "hito_ultimo"
BUCKET = "saludos"


def log(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


def _headers(extra: dict | None = None) -> dict:
    h = {
        "apikey": os.environ["SUPABASE_KEY"],
        "Authorization": f"Bearer {os.environ['SUPABASE_KEY']}",
    }
    return {**h, **(extra or {})}


def leer_hito() -> int:
    """Último hito publicado (0 si nunca)."""
    try:
        r = requests.get(
            f"{os.environ['SUPABASE_URL'].rstrip('/')}/rest/v1/preferencias"
            f"?clave=eq.{CLAVE_HITO}&select=valor",
            headers=_headers(), timeout=30)
        r.raise_for_status()
        filas = r.json()
        if filas:
            return int(json.loads(filas[0].get("valor") or "{}").get("dia") or 0)
    except Exception as e:
        log(f"[hito] leyendo guardia: {e}")
    return 0


def guardar_hito(dia: int) -> None:
    try:
        requests.post(
            f"{os.environ['SUPABASE_URL'].rstrip('/')}/rest/v1/preferencias",
            headers=_headers({"Prefer": "return=minimal, resolution=merge-duplicates"}),
            params={"on_conflict": "clave"},
            json={"clave": CLAVE_HITO, "valor": json.dumps({"dia": dia})},
            timeout=30)
    except Exception as e:
        log(f"[hito] guardando guardia: {e}")


def subir(ruta: str, contenido: bytes, ctype: str) -> str:
    url = (f"{os.environ['SUPABASE_URL'].rstrip('/')}/storage/v1/object/"
           f"{BUCKET}/{ruta}")
    r = requests.post(url, data=contenido, headers=_headers(
        {"Content-Type": ctype, "x-upsert": "true"}), timeout=90)
    if r.status_code >= 300:
        raise RuntimeError(f"upload {ruta} -> {r.status_code}: {r.text[:200]}")
    return (f"{os.environ['SUPABASE_URL'].rstrip('/')}/storage/v1/object/"
            f"public/{BUCKET}/{ruta}")


def generar_imagen_hito(dia: int, fecha_larga: str) -> Path:
    """Tarjeta conmemorativa 1080×1350 en /tmp (no se commitea)."""
    hoy = datetime.now(TZ).strftime("%Y-%m-%d")
    meta_path = G.HIST / hoy / "meta.json"
    temporada, color_hex = "", "#6b4a7d"
    if meta_path.exists():
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        temporada = meta.get("temporada", "")
        color_hex = G._color_temporada(temporada, meta.get("color", ""))

    motivo = f"celebración de {dia} días de fe compartida"
    svg = G.generar_svg(motivo, temporada, color_hex)
    datos = {
        "saludo": "🎉 ¡Gracias a todos!",
        "mensaje": f"Hoy cumplimos {dia} días compartiendo la Palabra",
        "frase": "Cada día, un paso más con Jesús",
        "referencia": "",
        "fecha_larga": fecha_larga,
        "dia_n": dia,
    }
    final = G.componer_imagen(
        G.renderizar_svg(svg, respaldo=G._svg_respaldario(color_hex)), datos)
    salida = Path("/tmp") / f"hito-{dia}.jpg"
    final.save(salida, quality=85, optimize=True)
    return salida


def publicar(dia: int, imagen_url: str | None, fecha_larga: str) -> None:
    api = f"https://api.telegram.org/bot{os.environ['TELEGRAM_BOT_TOKEN']}"
    chat = os.environ["TELEGRAM_CHAT_ID"]
    caption = (
        f"🎉 <b>¡{dia} días compartiendo la Palabra!</b>\n\n"
        f"Gracias por caminar con nosotros cada día. "
        f"Comparte este logro con quien quieras: "
        f"<a href='https://genialedu.github.io/saludos-diarios/'>"
        f"un paso diario con Jesús</a> ❤️\n\n"
        f"📅 {fecha_larga}\n— Hecho con fe por ♥ JJ Genial Labs"
    )
    if imagen_url:
        r = requests.post(f"{api}/sendPhoto", json={
            "chat_id": chat, "photo": imagen_url, "caption": caption,
            "parse_mode": "HTML"}, timeout=60)
        if r.ok:
            log(f"[hito] publicado con imagen (Día {dia}) ✅")
            return
        log(f"[hito] sendPhoto falló ({r.status_code}); intento solo texto")
    r = requests.post(f"{api}/sendMessage", json={
        "chat_id": chat, "text": caption, "parse_mode": "HTML"}, timeout=30)
    r.raise_for_status()
    log(f"[hito] publicado solo texto (Día {dia}) ✅")


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--dry-run", action="store_true",
                   help="no envía ni guarda; solo imprime qué haría")
    a = p.parse_args()

    faltan = [v for v in ("SUPABASE_URL", "SUPABASE_KEY",
                          "TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID")
              if not os.environ.get(v)]
    if faltan:
        log(f"[hito] faltan {', '.join(faltan)}")
        return 0

    hoy = datetime.now(TZ).date()
    dia = contador.dia_n(hoy)
    if not contador.es_hito(dia):
        log(f"[hito] Día {dia}: no es hito (180/365); nada que hacer")
        return 0
    previo = leer_hito()
    if previo >= dia:
        log(f"[hito] hito {dia} ya publicado (guardia={previo}); se omite")
        return 0

    fecha_larga = hoy.strftime("%d/%m/%Y")
    try:
        meta_path = G.HIST / hoy.isoformat() / "meta.json"
        if meta_path.exists():
            fecha_larga = json.loads(
                meta_path.read_text(encoding="utf-8")).get("fecha_larga",
                                                           fecha_larga)
    except Exception:
        pass

    log(f"[hito] Día {dia}: ¡hito {180 if dia % 180 == 0 else 365}! "
        "generando aviso…")
    if a.dry_run:
        log(f"[hito] dry-run: enviaría imagen + caption a {fecha_larga}")
        return 0

    imagen_url = None
    try:
        ruta = generar_imagen_hito(dia, fecha_larga)
        imagen_url = subir(f"hitos/hito-{dia}.jpg", ruta.read_bytes(),
                           "image/jpeg")
        log(f"[hito] imagen subida: {imagen_url}")
    except Exception as e:
        log(f"[hito] imagen no disponible ({e}); se avisa solo con texto")

    try:
        publicar(dia, imagen_url, fecha_larga)
    except Exception as e:
        log(f"[hito] falló publicación: {e}")
        return 1
    guardar_hito(dia)
    return 0


if __name__ == "__main__":
    sys.exit(main())
