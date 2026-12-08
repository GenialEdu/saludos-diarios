#!/usr/bin/env python3
"""Lee las reacciones del canal de Telegram y afina el estilo de la IA.

El bot (administrador del canal) recibe actualizaciones `message_reaction`.
Guarda cada reacción en public.reacciones y calcula una preferencia de tono:
si el último día recibió más ❤️ en mensajes de cierto tipo, guarda en
public.preferencias la clave `estilo` con una pista para el prompt.

No envía nada al canal; solo observa. Se ejecuta dentro del workflow diario,
antes de generar el saludo.
"""
from __future__ import annotations

import json
import os
import sys
from collections import Counter

import requests

TELEGRAM_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
SUPABASE_URL = os.environ.get("SUPABASE_URL", "").rstrip("/")
SUPABASE_KEY = os.environ.get("SUPABASE_KEY", "")

ESTILOS = {
    "lectura": "valora los mensajes que subrayan la esperanza y la preparación del corazón",
    "salmo": "valora los mensajes que transmiten consuelo y alabanza sencilla",
    "evangelio": "valora los mensajes que aplican la Palabra a la vida concreta",
    "santo": "valora los mensajes sobre el testimonio de los santos",
}


def log(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


def headers() -> dict:
    return {"apikey": SUPABASE_KEY, "Authorization": f"Bearer {SUPABASE_KEY}"}


def main() -> int:
    faltan = [k for k, v in {
        "TELEGRAM_BOT_TOKEN": TELEGRAM_TOKEN,
        "SUPABASE_URL": SUPABASE_URL, "SUPABASE_KEY": SUPABASE_KEY,
    }.items() if not v]
    if faltan:
        log(f"[reacciones] faltan {', '.join(faltan)}; se omite.")
        return 0

    # 1) Últimas reacciones vía getUpdates.
    try:
        r = requests.get(
            f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/getUpdates",
            params={"offset": -25, "timeout": 2}, timeout=15)
        r.raise_for_status()
        actualizaciones = r.json().get("result", [])
    except Exception as e:
        log(f"[reacciones] no se pudieron leer actualizaciones: {e}")
        return 0

    conteo: Counter = Counter()
    filas = []
    for up in actualizaciones:
        reaccion = up.get("message_reaction") or up.get("message_reaction_count")
        if not reaccion:
            continue
        chat = reaccion.get("chat", {})
        msg_id = reaccion.get("message_id")
        for opcion in reaccion.get("reaction", []) or []:
            emoji = opcion.get("emoji", "")
            if emoji in ("❤️", "❤", "👍", "🙏"):
                conteo[emoji] += 1
                filas.append({
                    "telegram_message_id": msg_id,
                    "emoji": emoji,
                    "user_id": reaccion.get("user", {}).get("id"),
                    "fecha": reaccion.get("date"),
                })
        _ = chat  # el canal ya está validado por el token del bot

    # 2) Guarda las reacciones vistas (idempotente por contenido simple).
    if filas:
        try:
            requests.post(f"{SUPABASE_URL}/rest/v1/reacciones",
                          headers=headers(), json=filas, timeout=30).raise_for_status()
            log(f"[reacciones] guardadas {len(filas)} reacciones.")
        except Exception as e:
            log(f"[reacciones] no se pudo guardar: {e}")

    # 3) Relaciona el mensaje más reaccionado con su tipo para afinar el prompt.
    if not filas:
        log("[reacciones] sin reacciones nuevas; se conserva el estilo actual.")
        return 0

    msg_mas = Counter(f["telegram_message_id"] for f in filas).most_common(1)[0][0]
    try:
        r = requests.get(
            f"{SUPABASE_URL}/rest/v1/mensajes"
            f"?telegram_message_id=eq.{msg_mas}&select=tipo",
            headers=headers(), timeout=30)
        tipo = (r.json() or [{}])[0].get("tipo") if r.ok else None
    except Exception:
        tipo = None

    estilo = ESTILOS.get(tipo or "", "equilibra esperanza, consuelo y aplicación práctica")
    try:
        requests.post(
            f"{SUPABASE_URL}/rest/v1/preferencias",
            headers=headers(),
            json={"clave": "estilo", "valor": estilo},
            params={"on_conflict": "clave"},
            timeout=30).raise_for_status()
        log(f"[reacciones] estilo preferido actualizado: {estilo}")
    except Exception as e:
        log(f"[reacciones] no se pudo guardar la preferencia: {e}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
