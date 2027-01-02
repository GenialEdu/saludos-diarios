#!/usr/bin/env python3
"""Sube un Short a YouTube con OAuth 2.0 (cuenta de marca).

Variables de entorno (o ficheros en ~/.config/opencode/secrets/ en local):
  YOUTUBE_CLIENT_ID, YOUTUBE_CLIENT_SECRET, YOUTUBE_REFRESH_TOKEN
"""
import argparse
import json
import os
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

BASE = Path(__file__).resolve().parent.parent
SECRETS = Path.home() / ".config" / "opencode" / "secrets"
CANAL_ESPERADO = "UCNcp3QezUbh3ILEbmPfT5ug"
TOKEN_URL = "https://oauth2.googleapis.com/token"
UPLOAD_URL = "https://youtube.googleapis.com/upload/youtube/v3/videos"

TITULOS_REFLEXION: dict[str, str] = {
    "lectura": "Reflexión sobre la primera lectura del día",
    "salmo": "Reflexión sobre el salmo del día",
    "evangelio": "Reflexión sobre el evangelio de hoy",
    "santo": "Reflexión sobre el santo del día",
    "desafio": "Desafío del día",
}


def secreto(nombre: str, env: str) -> str:
    val = os.environ.get(env, "").strip()
    if val:
        return val
    p = SECRETS / nombre
    if p.exists():
        return p.read_text(encoding="utf-8").strip()
    raise RuntimeError(f"Falta el secreto {env} (o {p})")


def access_token() -> str:
    r = requests.post(TOKEN_URL, data={
        "client_id": secreto("youtube_client.id", "YOUTUBE_CLIENT_ID"),
        "client_secret": secreto("youtube_client.secret", "YOUTUBE_CLIENT_SECRET"),
        "refresh_token": secreto("youtube_refresh.key", "YOUTUBE_REFRESH_TOKEN"),
        "grant_type": "refresh_token",
    }, timeout=30)
    r.raise_for_status()
    tok = r.json().get("access_token")
    if not tok:
        raise RuntimeError("Google no devolvió access_token")
    return tok


def metadatos(fecha: str, tipo: str, titulo: str, descripcion: str) -> tuple:
    meta_path = BASE / "docs" / "historial" / fecha / "meta.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {}
    msg = next((m for m in meta.get("mensajes", []) if m.get("tipo") == tipo), {})
    fecha_larga = meta.get("fecha_larga", fecha)
    reflexion = TITULOS_REFLEXION.get(tipo, f"Reflexión sobre {tipo}")
    if tipo == "desafio" and not msg:
        try:
            from datetime import date as _date
            from desafios_diario import desafios_hoy
            from desafios_imagen import fecha_larga as _fecha_larga
            pendientes = desafios_hoy(_date.fromisoformat(fecha))
            if pendientes:
                ch = pendientes[0][1]
                msg = {
                    "referencia": ch.get("referencia", ""),
                    "frase": ch.get("original", ""),
                    "desafio_titulo": ch.get("title", ""),
                }
                fecha_larga = _fecha_larga(fecha)
        except Exception:
            pass
    if not titulo:
        ref = (msg.get("referencia") or "").strip()
        extra = (msg.get("desafio_titulo") or ref).strip()
        titulo = (f"{reflexion}" + (f" · {extra}" if extra else "") +
                  f" · {fecha} | Un paso diario con Jesús")
    if not descripcion:
        cita = (msg.get("frase") or "").strip()
        ref = (msg.get("referencia") or "").strip()
        descripcion = (
            f"{reflexion} del {fecha_larga}. "
            + (f"«{cita}» {ref}. " if cita else "")
            + "Saludo católico · Un paso diario con Jesús · WhatsApp y Telegram.\n\n"
            "Música: Pixabay (ver créditos en docs/musica-licencias.md)."
        )
    return titulo[:100], descripcion[:4900]


def subir(video: Path, titulo: str, descripcion: str, privacidad: str,
          canal: str, token: str) -> dict:
    metadata = {
        "snippet": {
            "title": titulo,
            "description": descripcion,
            "categoryId": "22",  # People & Blogs
            "tags": ["saludo católico", "evangelio de hoy", "palabra de hoy",
                 "reflexión", "fe", "Un paso diario con Jesús"],
        },
        "status": {
            "privacyStatus": privacidad,
            "selfDeclaredMadeForKids": False,
            "embeddable": True,
        },
    }
    html = video.read_bytes()
    boundary = "----yt-upload-boundary-9a7b3c1d"
    body = (
        f"--{boundary}\r\n"
        "Content-Type: application/json; charset=UTF-8\r\n\r\n"
        + json.dumps(metadata, ensure_ascii=False) + "\r\n"
        + f"--{boundary}\r\n"
        "Content-Type: video/mp4\r\n\r\n"
    ).encode("utf-8") + html + f"\r\n--{boundary}--\r\n".encode("utf-8")

    r = requests.post(
        UPLOAD_URL,
        params={"uploadType": "multipart", "part": "snippet,status",
                "notifySubscribers": "true"},
        data=body,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": f"multipart/related; boundary={boundary}",
        },
        timeout=600,
    )
    if r.status_code >= 400:
        raise RuntimeError(f"YouTube {r.status_code}: {r.text[:600]}")
    info = r.json()
    cid = info.get("snippet", {}).get("channelId", "")
    if canal and cid != canal:
        raise RuntimeError(
            f"El vídeo se subió al canal {cid}, no al esperado {canal} "
            f"(https://www.youtube.com/watch?v={info.get('id')})")
    return info


def main() -> int:
    p = argparse.ArgumentParser(description="Sube un Short a YouTube")
    p.add_argument("--video", required=True, help="Ruta al MP4")
    p.add_argument("--fecha", default=datetime.now(
        ZoneInfo("America/Mexico_City")).date().isoformat())
    p.add_argument("--tipo", default="evangelio",
                   choices=["lectura", "salmo", "evangelio", "santo", "desafio"])
    p.add_argument("--titulo", default="")
    p.add_argument("--descripcion", default="")
    p.add_argument("--privacidad", default="public",
                   choices=["public", "unlisted", "private"])
    p.add_argument("--canal", default=CANAL_ESPERADO,
                   help="ID del canal esperado (vacío para no comprobar)")
    p.add_argument("--registro", default="",
                   help="JSON donde guardar el id subido (por defecto docs/historial/<fecha>/youtube-<tipo>.json)")
    p.add_argument("--forzar", action="store_true",
                   help="Subir aunque ya exista un registro")
    a = p.parse_args()

    video = Path(a.video)
    if not video.exists():
        print(f"[yt] no existe {video}", file=sys.stderr)
        return 1

    registro = (Path(a.registro) if a.registro else
                BASE / "docs" / "historial" / a.fecha / f"youtube-{a.tipo}.json")
    if registro.exists() and not a.forzar:
        prev = json.loads(registro.read_text(encoding="utf-8"))
        if prev.get("id"):
            print(f"[yt] ya subido: {prev['id']} → "
                  f"https://www.youtube.com/shorts/{prev['id']}")
            return 0

    titulo, descripcion = metadatos(a.fecha, a.tipo, a.titulo, a.descripcion)
    tok = access_token()
    info = subir(video, titulo, descripcion, a.privacidad, a.canal, tok)
    vid = info.get("id", "?")
    cid = info.get("snippet", {}).get("channelId", "")
    registro.parent.mkdir(parents=True, exist_ok=True)
    registro.write_text(json.dumps({
        "id": vid, "channelId": cid, "privacidad": a.privacidad,
        "fecha": a.fecha, "tipo": a.tipo,
        "url": f"https://www.youtube.com/shorts/{vid}",
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"[yt] publicado {vid} en {cid} "
          f"({a.privacidad}) → https://www.youtube.com/shorts/{vid}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
