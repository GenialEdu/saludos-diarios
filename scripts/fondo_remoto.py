#!/usr/bin/env python3
"""Obtiene fondos verticales remotos (Pixabay / Gemini) para Shorts.

Uso como módulo desde short_youtube.py. Si falla (sin clave, sin red,
sin resultados), devuelve None y el llamador usa el fondo local.
"""
from __future__ import annotations

import os
import random
from io import BytesIO
from pathlib import Path

import requests
from PIL import Image

BASE = Path(__file__).resolve().parent.parent
FONDOS = BASE / "assets" / "fondos"
SECRETS = Path.home() / ".config" / "opencode" / "secrets"

CONSULTAS_DEFECTO: dict[str, str] = {
    "lectura": "bible reading church light",
    "salmo": "hands praying sunlight church",
    "evangelio": "gospel jesus light church interior",
    "santo": "saint stained glass church",
}

ESTILOS_DEFECTO: dict[str, str] = {
    "lectura": "sacred book on altar, soft divine light, cinematic, no text",
    "salmo": "hands in prayer, golden sunlight through church window, serene, no text",
    "evangelio": "warm gospel light in cathedral, rays through window, cinematic, no text",
    "santo": "saint figure in stained-glass style light, cathedral, no text",
}

SIZE_VERTICAL = (1080, 1920)


def _secret_key(env_name: str, file_name: str) -> str:
    val = os.environ.get(env_name, "").strip()
    if val:
        return val
    p = SECRETS / file_name
    if p.exists():
        return p.read_text(encoding="utf-8").strip()
    return ""


def _fit_cover(img: Image.Image, size: tuple[int, int]) -> Image.Image:
    w, h = img.size
    tw, th = size
    scale = max(tw / w, th / h)
    nw, nh = int(w * scale), int(h * scale)
    img = img.resize((nw, nh), Image.LANCZOS)
    left = (nw - tw) // 2
    top = (nh - th) // 2
    return img.crop((left, top, left + tw, top + th)).convert("RGB")


def _guardar(img: Image.Image, out_path: Path) -> Path:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path, quality=90)
    return out_path


def fondo_pixabay(tipo: str, fecha: str, consulta: str = "",
                  out_path: Path | None = None) -> Path | None:
    """Descarga una foto vertical de Pixabay. Cachea en assets/fondos/."""
    out = out_path or (FONDOS / f"desc-pixabay-{tipo}-{fecha}.jpg")
    if out.exists() and out.stat().st_size > 10_000:
        return out
    key = _secret_key("PIXABAY_API_KEY", "pixabay.key")
    if not key:
        print("[fondo] sin PIXABAY_API_KEY; se usa fondo local")
        return None
    q = (consulta or "").strip() or CONSULTAS_DEFECTO.get(tipo, "church bible")
    try:
        r = requests.get("https://pixabay.com/api/", params={
            "key": key, "q": q, "image_type": "photo",
            "orientation": "vertical", "safesearch": "true", "per_page": 10,
        }, timeout=30)
        r.raise_for_status()
        hits = r.json().get("hits", [])
        if not hits:
            r = requests.get("https://pixabay.com/api/", params={
                "key": key, "q": q.split()[0], "image_type": "photo",
                "safesearch": "true", "per_page": 10,
            }, timeout=30)
            r.raise_for_status()
            hits = r.json().get("hits", [])
        if not hits:
            print(f"[fondo] pixabay sin resultados para '{q}'")
            return None
        url = random.choice(hits[:5]).get("largeImageURL")
        if not url:
            return None
        data = requests.get(url, timeout=60)
        data.raise_for_status()
        img = _fit_cover(Image.open(BytesIO(data.content)), SIZE_VERTICAL)
        print(f"[fondo] pixabay '{q}' -> {out}")
        return _guardar(img, out)
    except Exception as e:
        print(f"[fondo] pixabay falló ({e}); se usa fondo local")
        return None


def fondo_gemini(tipo: str, fecha: str, prompt: str = "", estilo: str = "",
                 out_path: Path | None = None) -> Path | None:
    """Genera una imagen vertical con Gemini. Cachea en assets/fondos/."""
    out = out_path or (FONDOS / f"desc-gemini-{tipo}-{fecha}.jpg")
    if out.exists() and out.stat().st_size > 10_000:
        return out
    key = _secret_key("GEMINI_API_KEY", "gemini.key")
    if not key:
        print("[fondo] sin GEMINI_API_KEY; se usa fondo local")
        return None
    try:
        from google import genai
        from google.genai import types
    except Exception as e:
        print(f"[fondo] google-genai no disponible ({e}); se usa fondo local")
        return None

    texto = (prompt or "").strip() or ESTILOS_DEFECTO.get(tipo, "cathedral light, no text")
    estilo_txt = (estilo or "").strip() or ESTILOS_DEFECTO.get(tipo, "")
    full = texto if texto == estilo_txt else f"{texto}. Style: {estilo_txt}"
    if "no text" not in full.lower():
        full += ". No text, no letters, no watermark, vertical composition."

    client = genai.Client(api_key=key)
    modelos = ["gemini-2.5-flash-image"]
    for model in modelos:
        try:
            resp = client.models.generate_content(
                model=model,
                contents=full,
                config=types.GenerateContentConfig(
                    response_modalities=["IMAGE", "TEXT"]),
            )
            parts = []
            try:
                parts = resp.candidates[0].content.parts or []
            except Exception:
                parts = resp.candidates[0].content.parts or []
            for part in parts:
                if getattr(part, "inline_data", None) and part.inline_data.data:
                    img = _fit_cover(
                        Image.open(BytesIO(part.inline_data.data)), SIZE_VERTICAL)
                    print(f"[fondo] gemini ({model}) -> {out}")
                    return _guardar(img, out)
            print(f"[fondo] gemini ({model}) sin imagen en respuesta")
        except Exception as e:
            print(f"[fondo] gemini ({model}) falló: {e}")
            continue
    print("[fondo] gemini sin imagen; se usa fondo local")
    return None


def obtener_fondo(proveedor: str, tipo: str, fecha: str, consulta: str = "",
                  estilo: str = "", prompt: str = "") -> Path | None:
    if proveedor == "pixabay":
        return fondo_pixabay(tipo, fecha, consulta)
    if proveedor == "gemini":
        return fondo_gemini(tipo, fecha, prompt or consulta, estilo)
    return None
