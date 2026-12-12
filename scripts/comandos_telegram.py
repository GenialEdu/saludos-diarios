#!/usr/bin/env python3
"""Procesa comandos de Telegram para suscriptores, desafíos y cumpleaños.

Comandos:
  /start           -> suscribe a los saludos diarios (o /start adviento|cuaresma|
                      semanasanta|ordinario -> suscribe a ese desafío desde un botón web)
  /suscribir       -> suscribe al usuario
  /baja            -> da de baja de los saludos diarios
  /adviento        -> suscribe/baja del desafío diario de Adviento
  /cuaresma        -> suscribe/baja del desafío diario de Cuaresma
  /semanasanta     -> suscribe/baja del desafío diario de Semana Santa
  /ordinario       -> suscribe/baja del desafío diario de Tiempo Ordinario
  /cumpleaños      -> inicia flujo para registrar cumpleaños/onomástico
  /cumple          -> alias corto
  /mis_cumpleaños  -> lista los cumpleaños guardados del usuario
  /borrar_cumple <id> -> borra un cumpleaños propio
  /ayuda           -> lista de comandos

Ejecución:
  - Puede correrse como webhook (Edge Function) o polling (workflow programado).
  - Usa getUpdates con offset para procesar solo los nuevos.
"""
from __future__ import annotations

import json
import os
import re
import sys
from datetime import date, datetime, timedelta, timezone

import requests

TELEGRAM_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
SUPABASE_URL = os.environ.get("SUPABASE_URL", "").rstrip("/")
SUPABASE_KEY = os.environ.get("SUPABASE_KEY", "")
OFFSET_FILE = "/tmp/telegram_offset.txt"

# Comandos permitidos (solo para chats privados, no el canal)
COMANDOS = {
    "start": "suscribir",
    "suscribir": "suscribir",
    "baja": "baja",
    "cumpleaños": "cumpleanos_inicio",
    "cumple": "cumpleanos_inicio",
    "mis_cumpleaños": "mis_cumpleanos",
    "mis_cumpleanos": "mis_cumpleanos",
    "borrar_cumple": "borrar_cumple",
    "borrar_cumpleaños": "borrar_cumple",
    "adviento": "desafio_adviento",
    "cuaresma": "desafio_cuaresma",
    "semanasanta": "desafio_semanasanta",
    "semana_santa": "desafio_semanasanta",
    "ordinario": "desafio_ordinario",
    "ayuda": "ayuda",
    "help": "ayuda",
}

ESTADOS_CUMPLE = {
    "esperando_nombre": "esperando_nombre",
    "esperando_fecha": "esperando_fecha",
    "esperando_tipo": "esperando_tipo",
    "esperando_descripcion": "esperando_descripcion",
}


def log(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


def headers() -> dict:
    return {"apikey": SUPABASE_KEY, "Authorization": f"Bearer {SUPABASE_KEY}"}


def get_offset() -> int:
    try:
        with open(OFFSET_FILE, "r") as f:
            return int(f.read().strip() or "0")
    except Exception:
        return 0


def set_offset(offset: int) -> None:
    try:
        with open(OFFSET_FILE, "w") as f:
            f.write(str(offset))
    except Exception:
        pass


def api_telegram(method: str, payload: dict) -> dict:
    r = requests.post(f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/{method}",
                      json=payload, timeout=30)
    r.raise_for_status()
    return r.json()


def db_select(tabla: str, filtros: str = "") -> list[dict]:
    url = f"{SUPABASE_URL}/rest/v1/{tabla}?{filtros}" if filtros else f"{SUPABASE_URL}/rest/v1/{tabla}"
    r = requests.get(url, headers=headers(), timeout=30)
    r.raise_for_status()
    return r.json()


def db_upsert(tabla: str, datos: dict, on_conflict: str = "") -> dict:
    url = f"{SUPABASE_URL}/rest/v1/{tabla}"
    h = headers()
    h["Prefer"] = "return=representation, resolution=merge-duplicates"
    if on_conflict:
        url += f"?on_conflict={on_conflict}"
    r = requests.post(url, headers=h, json=datos, timeout=30)
    r.raise_for_status()
    return r.json()[0] if r.json() else {}


def db_patch(tabla: str, filtros: str, datos: dict) -> bool:
    url = f"{SUPABASE_URL}/rest/v1/{tabla}?{filtros}"
    h = headers()
    h["Prefer"] = "return=minimal"
    r = requests.patch(url, headers=h, json=datos, timeout=30)
    return r.ok


def suscribir(chat_id: int, username: str | None, first_name: str | None) -> str:
    existente = db_select("suscriptores", f"chat_id=eq.{chat_id}&select=id,activo")
    if existente:
        if not existente[0]["activo"]:
            db_patch("suscriptores", f"chat_id=eq.{chat_id}", {"activo": True, "actualizado_en": datetime.now(timezone.utc).isoformat()})
            return "¡Bienvenido de nuevo! 🎉 Ya estás suscrito a los saludos diarios."
        return "Ya estabas suscrito. ✅"
    db_upsert("suscriptores", {"chat_id": chat_id, "username": username or "", "first_name": first_name or ""}, "chat_id")
    return ("¡Suscrito correctamente! 🙏\n\n"
            "Recibirás el saludo del día cada mañana.\n"
            "Comandos útiles:\n"
            "• /cumpleaños — registrar cumpleaños/onomásticos\n"
            "• /mis_cumpleaños — ver los tuyos\n"
            "• /baja — darte de baja\n"
            "• /ayuda — ver esta ayuda")


def baja(chat_id: int) -> str:
    existente = db_select("suscriptores", f"chat_id=eq.{chat_id}&select=id,activo")
    if not existente:
        return "No estabas suscrito."
    if not existente[0]["activo"]:
        return "Ya estabas dado de baja."
    db_patch("suscriptores", f"chat_id=eq.{chat_id}", {"activo": False, "actualizado_en": datetime.now(timezone.utc).isoformat()})
    return "Te has dado de baja. 👋 Si cambias de idea, usa /suscribir."


def ayuda() -> str:
    return (
        "📖 <b>Comandos disponibles</b>\n\n"
        "Para los saludos diarios:\n"
        "• /start (o /suscribir) — suscribirte a los saludos diarios\n"
        "• /baja — darte de baja de los saludos diarios\n\n"
        "Para los desafíos del tiempo litúrgico:\n"
        "• /adviento — desafío diario de Adviento\n"
        "• /cuaresma — desafío diario de Cuaresma\n"
        "• /semanasanta — desafío diario de Semana Santa\n"
        "• /ordinario — desafío diario de Tiempo Ordinario\n"
        "  (escribe el mismo comando otra vez para darte de baja)\n\n"
        "Para cumpleaños y onomásticos:\n"
        "• /cumpleaños — registrar uno (cumpleaños, onomástico o aniversario)\n"
        "• /mis_cumpleaños — ver los tuyos\n"
        "• /borrar_cumple &lt;id&gt; — eliminar uno\n\n"
        "• /ayuda — esta ayuda\n\n"
        "Los saludos y los desafíos llegan cada día a tu chat privado y al canal. "
        "Los cumpleaños/onomásticos se envían automáticamente el día correspondiente."
    )


def desafio_toggle(chat_id: int, tipo: str, forzar: bool = False) -> str:
    """Alta/baja de suscripción al desafío diario ('adviento' o 'cuaresma').

    forzar=True (deep-link desde la web): siempre da de alta, nunca baja.
    """
    clave = f"desafio_{chat_id}"
    pref = db_select("preferencias", f"clave=eq.{clave}&select=valor")
    estado = {}
    if pref:
        try:
            estado = json.loads(pref[0]["valor"] or "{}")
        except Exception:
            estado = {}
    nuevo = True if forzar else not estado.get(tipo)
    estado[tipo] = nuevo
    requests.post(
        f"{SUPABASE_URL}/rest/v1/preferencias",
        headers={**headers(), "Prefer": "resolution=merge-duplicates"},
        json={"clave": clave, "valor": json.dumps(estado)},
        params={"on_conflict": "clave"},
        timeout=30,
    )
    emoji, nombre = {
        "adviento": ("🕯️", "Adviento"),
        "cuaresma": ("🌿", "Cuaresma"),
        "semanasanta": ("✝️", "Semana Santa"),
        "ordinario": ("📅", "Tiempo Ordinario"),
    }.get(tipo, ("🔔", tipo))
    if nuevo:
        return (f"{emoji} <b>¡Suscrito al desafío de {nombre}!</b>\n\n"
                f"Cada día recibirás el desafío en tu chat privado y en el canal.\n"
                f"Para darte de baja escribe de nuevo /{tipo}.\n"
                f"(También puedes escribir /start para suscribirte a los saludos "
                f"diarios y /baja para darte de baja de ellos.)")
    return f"Dado de baja del desafío de {nombre}. 👋 Escribe /{tipo} si lo quieres de nuevo."


def mis_cumpleanos(chat_id: int) -> str:
    sus = db_select("suscriptores", f"chat_id=eq.{chat_id}&select=id")
    if not sus:
        return "Primero debes suscribirte con /suscribir."
    sid = sus[0]["id"]
    items = db_select("cumpleanos", f"suscriptor_id=eq.{sid}&activo=eq.true&select=id,nombre,fecha,tipo,descripcion&order=fecha")
    if not items:
        return "No tienes cumpleaños/onomásticos registrados. Usa /cumpleaños para añadir uno."
    lineas = ["📅 <b>Tus fechas especiales:</b>\n"]
    for c in items:
        f = c["fecha"]
        # Mostrar solo día/mes
        try:
            d = datetime.fromisoformat(f).strftime("%d/%m")
        except Exception:
            d = f[5:]
        lineas.append(f"  {c['id']} · {c['nombre']} — {d} ({c['tipo']})" + (f" · {c['descripcion']}" if c['descripcion'] else ""))
    return "\n".join(lineas)


def borrar_cumple(chat_id: int, cid: str) -> str:
    sus = db_select("suscriptores", f"chat_id=eq.{chat_id}&select=id")
    if not sus:
        return "No estás suscrito."
    sid = sus[0]["id"]
    # Verificar que pertenece al usuario
    propio = db_select("cumpleanos", f"id=eq.{cid}&suscriptor_id=eq.{sid}&select=id")
    if not propio:
        return "Ese ID no existe o no es tuyo."
    r = requests.delete(f"{SUPABASE_URL}/rest/v1/cumpleanos?id=eq.{cid}", headers=headers(), timeout=30)
    if r.ok:
        return "Eliminado. ✅"
    return "No se pudo borrar."


def cumpleanos_inicio(chat_id: int, first_name: str | None) -> str:
    sus = db_select("suscriptores", f"chat_id=eq.{chat_id}&select=id,activo")
    if not sus or not sus[0]["activo"]:
        return "Primero suscríbete con /suscribir."
    sid = sus[0]["id"]
    # Guardar estado en preferencias (tabla genérica)
    estado = {"paso": "esperando_nombre", "suscriptor_id": sid, "datos": {}}
    requests.post(
        f"{SUPABASE_URL}/rest/v1/preferencias",
        headers={**headers(), "Prefer": "resolution=merge-duplicates"},
        json={"clave": f"cumple_estado_{chat_id}", "valor": json.dumps(estado)},
        params={"on_conflict": "clave"},
        timeout=30
    )
    return ("🎂 <b>Registrar fecha especial</b>\n\n"
            "Paso 1/4: ¿<b>nombre</b> de la persona?\n"
            "(Ej: María, papá, Juan…)")


def procesar_estado_cumple(chat_id: int, texto: str) -> str | None:
    pref = db_select("preferencias", f"clave=eq.cumple_estado_{chat_id}&select=valor")
    if not pref:
        return None
    estado = json.loads(pref[0]["valor"])
    paso = estado["paso"]
    datos = estado["datos"]

    if paso == "esperando_nombre":
        datos["nombre"] = texto.strip()
        estado["paso"] = "esperando_fecha"
        requests.post(
            f"{SUPABASE_URL}/rest/v1/preferencias",
            headers={**headers(), "Prefer": "resolution=merge-duplicates"},
            json={"clave": f"cumple_estado_{chat_id}", "valor": json.dumps(estado)},
            params={"on_conflict": "clave"},
            timeout=30
        )
        return ("Paso 2/4: ¿<b>fecha</b>? (día y mes, formato DD/MM)\n"
                "Ej: 15/05")

    if paso == "esperando_fecha":
        m = re.match(r"^(\d{1,2})[/-](\d{1,2})$", texto.strip())
        if not m:
            return "Formato inválido. Usa DD/MM (ej: 15/05)."
        d, m_ = int(m.group(1)), int(m.group(2))
        if not (1 <= d <= 31 and 1 <= m_ <= 12):
            return "Fecha inválida."
        datos["fecha_dia"] = d
        datos["fecha_mes"] = m_
        estado["paso"] = "esperando_tipo"
        requests.post(
            f"{SUPABASE_URL}/rest/v1/preferencias",
            headers={**headers(), "Prefer": "resolution=merge-duplicates"},
            json={"clave": f"cumple_estado_{chat_id}", "valor": json.dumps(estado)},
            params={"on_conflict": "clave"},
            timeout=30
        )
        return ("Paso 3/4: ¿<b>tipo</b>?\n"
                "• cumpleaños\n"
                "• onomástico\n"
                "• aniversario\n"
                "• otro")

    if paso == "esperando_tipo":
        t = texto.strip().lower()
        if t not in ("cumpleaños", "onomástico", "onomastico", "aniversario", "otro"):
            return "Tipo no válido. Elige: cumpleaños, onomástico, aniversario, otro."
        datos["tipo"] = "cumpleaños" if t == "cumpleaños" else ("onomastico" if "onom" in t else ("aniversario" if "aniv" in t else "otro"))
        estado["paso"] = "esperando_descripcion"
        requests.post(
            f"{SUPABASE_URL}/rest/v1/preferencias",
            headers={**headers(), "Prefer": "resolution=merge-duplicates"},
            json={"clave": f"cumple_estado_{chat_id}", "valor": json.dumps(estado)},
            params={"on_conflict": "clave"},
            timeout=30
        )
        return ("Paso 4/4: ¿<b>descripción</b> opcional?\n"
                "(Ej: 50 años, santo patrón, boda de plata…)\n"
                "Escribe «-» si no quieres añadir nada.")

    if paso == "esperando_descripcion":
        desc = "" if texto.strip() == "-" else texto.strip()
        datos["descripcion"] = desc
        # Guardar en cumpleanos
        año_ref = date.today().year
        try:
            fecha_obj = date(año_ref, datos["fecha_mes"], datos["fecha_dia"])
        except ValueError:
            return "Fecha inválida (ej: 30/02 no existe). Intenta otra vez con /cumpleaños."
        db_upsert("cumpleanos", {
            "suscriptor_id": estado["suscriptor_id"],
            "nombre": datos["nombre"],
            "fecha": fecha_obj.isoformat(),
            "tipo": datos["tipo"],
            "descripcion": datos["descripcion"],
        })
        # Limpiar estado
        requests.delete(
            f"{SUPABASE_URL}/rest/v1/preferencias?clave=eq.cumple_estado_{chat_id}",
            headers=headers(), timeout=30
        )
        return (f"✅ <b>Guardado:</b> {datos['nombre']} — "
                f"{datos['fecha_dia']:02d}/{datos['fecha_mes']:02d} "
                f"({datos['tipo']})" + (f" · {desc}" if desc else ""))

    return None


def main() -> int:
    if not all([TELEGRAM_TOKEN, SUPABASE_URL, SUPABASE_KEY]):
        log("[comandos] faltan variables de entorno")
        return 0

    offset = get_offset()
    try:
        r = requests.get(
            f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/getUpdates",
            params={"offset": offset + 1, "timeout": 10, "allowed_updates": ["message"]},
            timeout=20)
        r.raise_for_status()
        updates = r.json().get("result", [])
    except Exception as e:
        log(f"[comandos] getUpdates falló: {e}")
        return 1

    if not updates:
        return 0

    max_id = offset
    for up in updates:
        upd_id = up["update_id"]
        max_id = max(max_id, upd_id)
        msg = up.get("message")
        if not msg:
            continue
        chat_id = msg["chat"]["id"]
        chat_type = msg["chat"].get("type", "private")
        texto = (msg.get("text") or "").strip()
        user = msg.get("from", {})
        username = user.get("username")
        first_name = user.get("first_name")

        # Solo chats privados para comandos
        if chat_type != "private":
            continue

        # Estado de flujo de cumpleaños
        if texto and not texto.startswith("/"):
            resp = procesar_estado_cumple(chat_id, texto)
            if resp:
                api_telegram("sendMessage", {"chat_id": chat_id, "text": resp, "parse_mode": "HTML"})
                continue

        # Comandos
        if not texto.startswith("/"):
            continue
        partes = texto[1:].split()
        cmd = partes[0].lower()
        args = partes[1:]

        if cmd in ("ayuda", "help"):
            api_telegram("sendMessage", {"chat_id": chat_id, "text": ayuda(), "parse_mode": "HTML"})

        elif cmd in ("suscribir", "start"):
            # Deep-link desde la web: /start adviento | cuaresma | semanasanta | ordinario
            # suscribe al desafío directamente (un toque desde la página).
            if args and args[0].lower() in ("adviento", "cuaresma", "semanasanta", "ordinario"):
                api_telegram("sendMessage", {"chat_id": chat_id, "text": desafio_toggle(chat_id, args[0].lower(), forzar=True), "parse_mode": "HTML"})
            else:
                api_telegram("sendMessage", {"chat_id": chat_id, "text": suscribir(chat_id, username, first_name), "parse_mode": "HTML"})

        elif cmd == "baja":
            api_telegram("sendMessage", {"chat_id": chat_id, "text": baja(chat_id), "parse_mode": "HTML"})

        elif cmd in ("cumpleaños", "cumple"):
            api_telegram("sendMessage", {"chat_id": chat_id, "text": cumpleanos_inicio(chat_id, first_name), "parse_mode": "HTML"})

        elif cmd in ("mis_cumpleaños", "mis_cumpleanos"):
            api_telegram("sendMessage", {"chat_id": chat_id, "text": mis_cumpleanos(chat_id), "parse_mode": "HTML"})

        elif cmd in ("borrar_cumple", "borrar_cumpleaños"):
            if not args:
                api_telegram("sendMessage", {"chat_id": chat_id, "text": "Uso: /borrar_cumple &lt;id&gt;", "parse_mode": "HTML"})
            else:
                api_telegram("sendMessage", {"chat_id": chat_id, "text": borrar_cumple(chat_id, args[0]), "parse_mode": "HTML"})

        elif cmd in ("adviento", "cuaresma", "semanasanta", "semana_santa", "ordinario"):
            tipo = "semanasanta" if cmd in ("semanasanta", "semana_santa") else cmd
            api_telegram("sendMessage", {"chat_id": chat_id, "text": desafio_toggle(chat_id, tipo), "parse_mode": "HTML"})

        else:
            api_telegram("sendMessage", {"chat_id": chat_id, "text": "Comando no reconocido. Usa /ayuda.", "parse_mode": "HTML"})

    set_offset(max_id)
    return 0


if __name__ == "__main__":
    sys.exit(main())
