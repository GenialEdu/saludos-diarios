#!/usr/bin/env python3
"""Publica la tarjeta `-pinterest.png` del día como pin en Pinterest.

Dos modos:
    (por defecto)  tarjeta del DESAFÍO  → docs/desafios/{fecha}/{tipo}-pinterest.png
    --saludo       tarjeta del SALUDO   → docs/historial/{fecha}/evangelio-pinterest.png

- Título SEO calculado con la fecha y la temporada litúrgica
  («Evangelio de hoy 19 de diciembre · Adviento día 12»).
- Descripción con el mensaje del día, palabras clave y hashtags.
- Enlace a la checklist de la temporada (desafío) o al sitio (saludo).
- Guardia anti-duplicados: busca si ya existe un pin con la fecha de hoy
  Y el modo correspondiente en el tablero antes de publicar.

Requiere `PINTEREST_ACCESS_TOKEN` (secreto de GitHub) con permisos
`pins:write`, `boards:read` y `user_accounts:read`.
Tablero: `PINTEREST_BOARD_NAME` (por defecto «Un paso diario con Jesús»).

Uso:
    python scripts/publicar_pinterest.py [--fecha YYYY-MM-DD] [--saludo] [--dry-run]
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import date
from pathlib import Path

import requests

from desafios_diario import TIPOS_DESAFIO, desafios_hoy, hoy_mx
from desafios_imagen import MESES, fecha_larga

# Base configurable: mientras la app esté en nivel Trial, Pinterest rechaza
# crear pins en producción (HTTP 403) y exige el Sandbox (api-sandbox).
API = os.environ.get("PINTEREST_API_BASE", "").rstrip("/") or \
    "https://api.pinterest.com/v5"
SITE = "https://genialedu.github.io/saludos-diarios"
DOCS = Path(__file__).resolve().parent.parent / "docs"
TOKEN = os.environ.get("PINTEREST_ACCESS_TOKEN", "")
BOARD_NAME = os.environ.get("PINTEREST_BOARD_NAME", "").strip() or \
    "Un paso diario con Jesús"

HASHTAGS = {
    "adviento": "#Adviento #FeCatolica",
    "cuaresma": "#Cuaresma #FeCatolica",
    "semanasanta": "#SemanaSanta #FeCatolica",
    "ordinario": "#TiempoOrdinario #FeCatolica",
}

# Token de cada modo: la guardia anti-duplicados exige fecha + token, para que
# el pin del saludo (07:30) no bloquee al del desafío (20:00) del mismo día.
TOKEN_DESAFIO = "desafío y oración cada mañana"
TOKEN_SALUDO = "mensaje y oración cada mañana"


def log(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


def _api(method: str, path: str, **kwargs) -> dict:
    r = requests.request(
        method, f"{API}{path}",
        headers={"Authorization": f"Bearer {TOKEN}",
                 "Content-Type": "application/json"},
        timeout=60, **kwargs)
    if not r.ok:
        raise RuntimeError(f"{method} {path} → HTTP {r.status_code}: "
                           f"{r.text[:300]}")
    return r.json() if r.text else {}


def titulo_pin(tipo: str, ch: dict, idx: int, f: date) -> str:
    base = f"Evangelio de hoy {f.day} de {MESES[f.month - 1]}"
    if tipo in ("adviento", "cuaresma"):
        return f"{base} · {TIPOS_DESAFIO[tipo][0]} día {idx + 1}"
    if tipo == "semanasanta":
        return f"{base} · {ch.get('title') or 'Semana Santa'}"
    return f"{base} · Tiempo Ordinario"


def descripcion_pin(tipo: str, ch: dict, f: date) -> str:
    resumen = str(ch.get("explanation") or ch.get("original") or "").strip()
    tags = HASHTAGS.get(tipo, "#FeCatolica")
    desc = (f"{resumen} {fecha_larga(f.isoformat())}. "
            f"Un paso diario con Jesús: Evangelio del día, {TOKEN_DESAFIO}. "
            f"{tags}")
    return desc[:800]


# ------------------------------------------------------------------ modo saludo
def datos_saludo(f: date) -> dict | None:
    """Lee meta.json del saludo; devuelve los datos del evangelio o None."""
    meta_path = DOCS / "historial" / f.isoformat() / "meta.json"
    if not meta_path.exists():
        return None
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    ev = next((m for m in meta.get("mensajes", []) if m.get("tipo") == "evangelio"),
              None)
    if not ev:
        return None
    return {"meta": meta, "ev": ev}


def titulo_saludo(f: date, temporada: str) -> str:
    base = f"Evangelio de hoy {f.day} de {MESES[f.month - 1]}"
    temp = (temporada or "Tiempo Ordinario").strip()
    return f"{base} · {temp}" if temp.lower() != "tiempo ordinario" else \
        f"{base} · Oración del día"


def descripcion_saludo(f: date, temporada: str, ev: dict) -> str:
    frase = str(ev.get("frase") or "").strip()
    cuerpo = str(ev.get("cuerpo") or "").strip()
    ref = str(ev.get("referencia") or "").strip()
    temp = (temporada or "").strip().lower()
    if temp == "tiempo ordinario":
        tags = HASHTAGS["ordinario"]
    else:
        tags = HASHTAGS.get(temp.replace(" ", ""), "#FeCatolica")
    cita = f"«{frase}» ({ref}). " if frase else ""
    desc = (f"{cita}{cuerpo} {fecha_larga(f.isoformat())}. "
            f"Un paso diario con Jesús: Evangelio del día, {TOKEN_SALUDO}. "
            f"{tags}")
    return desc[:800]


def pin_saludo(f: date) -> dict | None:
    """Construye el pin del saludo; None si no hay datos hoy."""
    d = datos_saludo(f)
    if not d:
        return None
    temporada = str(d["meta"].get("temporada") or "")
    ev = d["ev"]
    return {
        "imagen": f"{SITE}/historial/{f.isoformat()}/evangelio-pinterest.png",
        "titulo": titulo_saludo(f, temporada),
        "desc": descripcion_saludo(f, temporada, ev),
        "enlace": f"{SITE}/historial.html",
        "token": TOKEN_SALUDO,
    }


def encontrar_tablero() -> str:
    """board_id del tablero (debe existir; crearlo a mano en Pinterest)."""
    r = _api("GET", "/boards", params={"permission": "write", "page_size": 50})
    for b in r.get("items") or []:
        if str(b.get("name", "")).strip().lower() == BOARD_NAME.strip().lower():
            return str(b["id"])
    nombres = ", ".join(b.get("name", "?") for b in (r.get("items") or []))
    raise RuntimeError(
        f"No encontré el tablero «{BOARD_NAME}». "
        f"Tableros disponibles: {nombres or 'ninguno'}. "
        "Créalo en Pinterest o ajusta PINTEREST_BOARD_NAME.")


def ya_publicado(board_id: str, marca: str, token: str) -> bool:
    """¿Ya hay un pin de este modo hoy? Exige fecha Y token en la descripción."""
    r = _api("GET", f"/boards/{board_id}/pins", params={"limit": 50})
    return any(marca in str(p.get("description") or "")
               and token in str(p.get("description") or "")
               for p in r.get("items") or [])


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--fecha", default="",
                        help="fecha YYYY-MM-DD (por defecto, hoy en México)")
    parser.add_argument("--saludo", action="store_true",
                        help="publica el pin del saludo (no el del desafío)")
    parser.add_argument("--dry-run", action="store_true",
                        help="imprime el pin sin publicar")
    args = parser.parse_args()

    hoy = date.fromisoformat(args.fecha) if args.fecha else hoy_mx()
    marca = fecha_larga(hoy.isoformat())  # para la guardia anti-duplicados

    if args.saludo:
        pin = pin_saludo(hoy)
        if not pin:
            log(f"[pinterest] {hoy.isoformat()}: sin saludo hoy; nada que publicar")
            return 0
        imagen, titulo, desc, enlace = (pin["imagen"], pin["titulo"],
                                        pin["desc"], pin["enlace"])
        token = pin["token"]
    else:
        pendientes = desafios_hoy(hoy)
        if not pendientes:
            log(f"[pinterest] {hoy.isoformat()}: sin desafío hoy; nada que publicar")
            return 0
        tipo, ch, idx = pendientes[0]  # en Ramos (2 desafíos) publicamos el primero
        imagen = f"{SITE}/desafios/{hoy.isoformat()}/{tipo}-pinterest.png"
        titulo = titulo_pin(tipo, ch, idx, hoy)
        desc = descripcion_pin(tipo, ch, hoy)
        enlace = TIPOS_DESAFIO.get(tipo, (tipo, "", SITE))[2]
        token = TOKEN_DESAFIO

    if args.dry_run:
        print(f"tablero: {BOARD_NAME}")
        print(f"titulo:  {titulo}")
        print(f"enlace:  {enlace}")
        print(f"imagen:  {imagen}")
        print(f"desc:    {desc}")
        return 0

    if not TOKEN:
        log("[pinterest] falta PINTEREST_ACCESS_TOKEN; nada que publicar")
        return 0

    board_id = encontrar_tablero()
    if ya_publicado(board_id, marca, token):
        log(f"[pinterest] pin ({'saludo' if args.saludo else 'desafío'}) "
            f"de {hoy.isoformat()} ya publicado; se omite")
        return 0

    # La API descarga la imagen desde el sitio: verifica que ya esté publicada.
    img = requests.head(imagen, timeout=30)
    if not img.ok:
        log(f"[pinterest] imagen aún no publicada ({img.status_code}): {imagen}")
        return 1

    r = _api("POST", "/pins", json={
        "board_id": board_id,
        "title": titulo,
        "description": desc,
        "link": enlace,
        "media_source": {"source_type": "image_url", "url": imagen},
    })
    log(f"[pinterest] pin publicado ✅ id={r.get('id')}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:
        log(f"[pinterest] error: {e}")
        sys.exit(1)
