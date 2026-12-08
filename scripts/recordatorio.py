#!/usr/bin/env python3
"""Recordatorio: si a las 07:00 MX no hay nada aprobado sin enviar, avisa al bot.

Se usa desde .github/workflows/recordatorio.yml (cron 13:00 UTC = 07:00 MX).
Envía el aviso al MISMO chat del canal de Telegram por medio del bot.
"""
from __future__ import annotations

import os
import sys
from datetime import datetime, timedelta, timezone

import requests

SUPABASE_URL = os.environ.get("SUPABASE_URL", "").rstrip("/")
SUPABASE_KEY = os.environ.get("SUPABASE_KEY", "")
TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
CHAT = os.environ.get("TELEGRAM_CHAT_ID", "")

# Hora local de México (centro, UTC-6 en invierno / UTC-5 en verano).
MX_OFFSET = -6


def hoy_mx() -> str:
    ahora = datetime.now(timezone(timedelta(hours=MX_OFFSET)))
    return ahora.date().isoformat()


def main() -> int:
    faltan = [k for k, v in {
        "SUPABASE_URL": SUPABASE_URL, "SUPABASE_KEY": SUPABASE_KEY,
        "TELEGRAM_BOT_TOKEN": TOKEN, "TELEGRAM_CHAT_ID": CHAT,
    }.items() if not v]
    if faltan:
        print(f"[recordatorio] faltan {', '.join(faltan)}", file=sys.stderr)
        return 0

    fecha = hoy_mx()
    headers = {"apikey": SUPABASE_KEY, "Authorization": f"Bearer {SUPABASE_KEY}"}
    try:
        r = requests.get(
            f"{SUPABASE_URL}/rest/v1/mensajes"
            f"?fecha=eq.{fecha}&estado=eq.aprobado&enviado_en=is.null&select=tipo",
            headers=headers, timeout=30)
        r.raise_for_status()
        pendientes = r.json()
    except Exception as e:
        print(f"[recordatorio] no se pudo consultar Supabase: {e}", file=sys.stderr)
        return 1

    hoy = datetime.now(timezone(timedelta(hours=MX_OFFSET))).strftime("%d/%m/%Y")
    if pendientes:
        print(f"[recordatorio] hay {len(pendientes)} mensaje(s) aprobado(s) sin enviar; no aviso.")
        return 0

    texto = (
        f"☀️ Recordatorio {hoy}\n\n"
        "Aún no hay ningún mensaje aprobado para enviar hoy.\n"
        "Abre https://genialedu.github.io/saludos-diarios/revisar.html, elige y aprueba el saludo de hoy.\n\n"
        "— Hecho con fe por ♥ JJ Genial Labs"
    )
    try:
        r = requests.post(
            f"https://api.telegram.org/bot{TOKEN}/sendMessage",
            json={"chat_id": CHAT, "text": texto}, timeout=30)
        r.raise_for_status()
        print("[recordatorio] aviso enviado al canal ✅")
    except Exception as e:
        print(f"[recordatorio] falló el aviso: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
