#!/usr/bin/env python3
"""Envía la «Duda de fe» del día (apologética) a canal y suscriptores.

- Lee docs/dudas.json y busca la duda cuya `fecha` coincide con hoy: la
  rejilla la fija scripts/dudas.py (una cada 2 días desde `inicio`).
- Suscripciones en `preferencias` con clave `dudas_{chat_id}` y valor JSON
  {"activo": true} — alta con /dudas o con el deep-link ?start=dudas.
- Envío: SIEMPRE al canal (para revisión) + en privado a cada suscriptor.
- Guardia anti-reenvío: `preferencias.clave = dudas_ultimo`, para que un
  segundo disparo (cron externo + cron de GitHub) no repita el mensaje.
"""
from __future__ import annotations

import json
import os
import sys
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

from desafios_diario import SITE, _fecha_larga, log

SUPABASE_URL = os.environ.get("SUPABASE_URL", "").rstrip("/")
SUPABASE_KEY = os.environ.get("SUPABASE_KEY", "")
TELEGRAM_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "")

BASE = Path(__file__).resolve().parent.parent
JSON_DUDAS = BASE / "docs" / "dudas.json"
PAGINA = f"{SITE}/dudas/"

CLAVE_ULTIMO = "dudas_ultimo"     # guardia anti-reenvío del día
CLAVE_PREF = "dudas_"             # prefijo de las suscripciones (clave=like.dudas_*)


def headers() -> dict:
    return {"apikey": SUPABASE_KEY, "Authorization": f"Bearer {SUPABASE_KEY}"}


def duda_de(fecha: date) -> dict | None:
    try:
        datos = json.loads(JSON_DUDAS.read_text(encoding="utf-8"))
    except Exception as e:
        log(f"[dudas] no se pudo leer {JSON_DUDAS.name}: {e}")
        return None
    for d in datos.get("dudas") or []:
        if d.get("fecha") == fecha.isoformat():
            return d
    return None


def formatear(d: dict) -> str:
    lineas = [
        f"❓ <b>Duda de fe · {_fecha_larga(str(d.get('fecha', '')))}</b>",
        "",
        f"<b>{d.get('pregunta', '')}</b>",
        "",
        str(d.get("respuesta", "")).strip(),
        "",
        f"📖 {d.get('referencia', '')}",
    ]
    fuente = d.get("fuente") or {}
    if fuente.get("url"):
        lineas += ["", f"🔍 Leer más: {fuente.get('titulo', '')}",
                   fuente["url"]]
    lineas += [
        "",
        f"¿Tienes otra duda? Suscríbete y respóndele al bot: {PAGINA}",
        "",
        "— Hecho con fe por ♥ JJ Genial Labs",
    ]
    return "\n".join(lineas)


def suscriptores(fecha: str) -> list[int]:
    """chat_ids suscritos a las dudas de fe (excluye la clave de guardia)."""
    if not (SUPABASE_URL and SUPABASE_KEY):
        return []
    try:
        r = requests.get(
            f"{SUPABASE_URL}/rest/v1/preferencias"
            "?clave=like.dudas_*&select=clave,valor",
            headers=headers(), timeout=30)
        r.raise_for_status()
    except Exception as e:
        log(f"[dudas] error leyendo suscripciones: {e}")
        return []
    chats = []
    for row in r.json():
        clave = str(row.get("clave") or "")
        if clave == CLAVE_ULTIMO:
            continue
        try:
            estado = json.loads(row.get("valor") or "{}")
            if estado.get("activo"):
                chats.append(int(clave.split("_", 1)[1]))
        except Exception:
            continue
    return chats


def _envio_de(fecha: str) -> dict | None:
    """{'canal': bool, 'suscriptores': bool} enviado hoy; None = ilegible."""
    if not (SUPABASE_URL and SUPABASE_KEY):
        return None
    try:
        r = requests.get(
            f"{SUPABASE_URL}/rest/v1/preferencias?clave=eq.{CLAVE_ULTIMO}&select=valor",
            headers=headers(), timeout=30)
        if not r.ok:
            log(f"[dudas] estado de envíos ilegible (HTTP {r.status_code})")
            return None
        filas = r.json()
    except Exception as e:
        log(f"[dudas] estado de envíos ilegible: {e}")
        return None
    if not filas:
        return {"canal": False, "suscriptores": False}
    try:
        d = json.loads(filas[0].get("valor") or "{}")
    except Exception:
        return {"canal": False, "suscriptores": False}
    if d.get("fecha") != fecha:
        return {"canal": False, "suscriptores": False}
    return {"canal": bool(d.get("canal")),
            "suscriptores": bool(d.get("suscriptores"))}


def _guardar_envio(fecha: str, canal: bool, priv: bool) -> None:
    if not (SUPABASE_URL and SUPABASE_KEY):
        return
    try:
        requests.post(
            f"{SUPABASE_URL}/rest/v1/preferencias",
            headers={**headers(),
                     "Prefer": "return=minimal, resolution=merge-duplicates"},
            params={"on_conflict": "clave"},
            json={"clave": CLAVE_ULTIMO,
                  "valor": json.dumps({"fecha": fecha, "canal": canal,
                                       "suscriptores": priv})},
            timeout=30)
    except Exception as e:
        log(f"[dudas] error guardando estado de envíos: {e}")


def enviar_telegram(chat_id: str | int, texto: str) -> bool:
    if not TELEGRAM_TOKEN:
        log("[dudas] falta TELEGRAM_BOT_TOKEN")
        return False
    try:
        r = requests.post(
            f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage",
            json={"chat_id": chat_id, "text": texto, "parse_mode": "HTML"},
            timeout=30)
        return r.ok
    except Exception as e:
        log(f"[dudas] error enviando a {chat_id}: {e}")
        return False


def hoy_mx() -> date:
    """Hoy en hora del centro de México (los runners de CI van en UTC)."""
    return datetime.now(ZoneInfo("America/Mexico_City")).date()


def main() -> int:
    hoy = hoy_mx()
    duda = duda_de(hoy)
    if not duda:
        log(f"[dudas] {hoy.isoformat()}: hoy no toca duda (rejilla cada 2 días)")
        return 0

    if not all([SUPABASE_URL, SUPABASE_KEY, TELEGRAM_TOKEN]):
        log("[dudas] faltan variables de entorno; nada que enviar")
        return 0

    fecha = hoy.isoformat()
    estado = _envio_de(fecha)
    if estado is None:
        log("[dudas] sin estado verificable; NO se envía nada para evitar duplicados")
        return 0

    texto = formatear(duda)
    log(f"[dudas] {fecha}: «{str(duda.get('pregunta', ''))[:60]}…»")

    if estado["canal"]:
        log("[dudas] ya enviado hoy al canal, se omite")
    elif TELEGRAM_CHAT_ID and enviar_telegram(TELEGRAM_CHAT_ID, texto):
        log("[dudas] enviado al canal ✅")
        estado["canal"] = True
        _guardar_envio(fecha, True, estado["suscriptores"])
    else:
        log("[dudas] FALLO envío al canal")

    if estado["suscriptores"]:
        log("[dudas] ya enviado hoy a suscriptores, se omite")
        return 0
    chats = suscriptores(fecha)
    ok = 0
    for chat in chats:
        if enviar_telegram(chat, texto):
            ok += 1
        else:
            log(f"[dudas] FALLO suscriptor {chat}")
    _guardar_envio(fecha, estado["canal"], True)
    log(f"[dudas] suscriptores: {ok}/{len(chats)} ✅")
    return 0


if __name__ == "__main__":
    sys.exit(main())
