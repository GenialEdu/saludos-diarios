#!/usr/bin/env python3
"""Demo OAuth para el video de upgrade a Standard access de Pinterest.

Uso (grabando la pantalla):
    python3 scripts/demo_standard_access.py

Muestra el flujo completo SIN imprimir token, secreto ni código:
  [1/5] Apertura de la URL de autorización OAuth en el navegador
  [2/5] Intercambio del code por access_token (solo scope y expiración)
  [3/5] Llamadas en vivo a la API de producción (user_account, boards)
  [4/5] Creación de un pin en el Sandbox oficial de Pinterest
  [5/5] Archivos de secretos con permisos 600 (sin mostrar contenido)

Los secretos se leen de ~/.config/opencode/secrets/ y nunca se muestran.
"""
from __future__ import annotations

import getpass
import os
import secrets as pysecrets
import subprocess
import sys
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import requests

SEC = Path.home() / ".config/opencode/secrets"
PROD = "https://api.pinterest.com/v5"
SBX = "https://api-sandbox.pinterest.com/v5"
REDIRECT = "https://genialedu.github.io/saludos-diarios/"
SCOPES = "boards:read,boards:write,pins:read,pins:write,user_accounts:read"
ARCHIVOS = ["pinterest_app.id", "pinterest_app.secret",
            "pinterest.key", "pinterest_sandbox.key", "pinterest_refresh.key"]


def paso(n: int, texto: str) -> None:
    print(f"\n[{n}/5] {texto}", flush=True)


def ok(texto: str) -> None:
    print(f"      ✓ {texto}", flush=True)


def leer(nombre: str) -> str:
    p = SEC / nombre
    if not p.exists():
        sys.exit(f"      ✗ falta {p}")
    return p.read_text().strip()


def estado_actual(n: int) -> None:
    p = SEC / "demo_paso"
    p.write_text(str(n))
    os.chmod(p, 0o600)


def main() -> int:
    app_id = leer("pinterest_app.id")
    app_secret = leer("pinterest_app.secret")

    # --- [1/5] Autorización OAuth en el navegador ------------------------
    paso(1, "Autorización OAuth en el navegador (flujo completo del usuario)")
    state = pysecrets.token_urlsafe(16)
    (SEC / "demo_state").write_text(state)
    os.chmod(SEC / "demo_state", 0o600)
    url = (
        "https://pinterest.com/oauth/"
        f"?client_id={app_id}"
        "&redirect_uri=https%3A%2F%2Fgenialedu.github.io%2Fsaludos-diarios%2F"
        "&response_type=code"
        f"&scope={SCOPES.replace(',', ',')}"
        f"&state={state}"
    )
    print(f"      client_id: {'*' * len(app_id)} (oculto)")
    print("      Abriendo pinterest.com/oauth/ en el navegador…")
    # xdg-open desacoplado y sin stderr: evita el ruido de Chromium
    # («Tubería rota») en medio del video de la demo.
    subprocess.Popen(["xdg-open", url],
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=True)
    print("      → Aprueba los permisos (boards/pins: read+write).")
    print("      → Pinterest te devuelve a la URL registrada con ?code=…")
    print("      Copia esa URL de la barra de direcciones (Ctrl+L, Ctrl+C).")
    estado_actual(1)

    # --- [2/5] Intercambio code → token ----------------------------------
    paso(2, "Intercambio del código por un access_token (OAuth Authorization Code)")
    ret = getpass.getpass(
        "      Pega la URL de retorno (el código NO se mostrará): ").strip()
    if not ret:
        print("      ✗ sin URL; abortando")
        return 1
    if ret.startswith("http"):
        q = parse_qs(urlparse(ret).query)
        code = (q.get("code") or [""])[0]
        got_state = (q.get("state") or [""])[0]
        esperado = (SEC / "demo_state").read_text().strip()
        if got_state and got_state == esperado:
            ok("state verificado (protección CSRF)")
        else:
            print("      ✗ state no coincide; abortando")
            return 1
    else:
        code = ret  # pegó solo el código
    if not code:
        print("      ✗ no se encontró ?code= en la URL; abortando")
        return 1
    estado_actual(2)

    r = requests.post(
        f"{PROD}/oauth/token",
        auth=(app_id, app_secret),
        data={"grant_type": "authorization_code", "code": code,
              "redirect_uri": REDIRECT},
        timeout=60)
    d = r.json() if r.text else {}
    if "access_token" not in d:
        print(f"      ✗ error de Pinterest: {str(d)[:200]}")
        return 1
    token = d["access_token"]
    scopes = " ".join(sorted(str(d.get("scope", "")).split()))
    ok(f"access_token obtenido: [OCULTO — no se muestra ni se imprime]")
    ok(f"scope: {scopes}")
    ok(f"expira en {int(d.get('expires_in', 0)) // 86400} días "
       "(hay refresh_token para renovarlo)")
    h = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}

    # --- [3/5] Llamadas en vivo a la API de producción --------------------
    paso(3, "Llamadas en vivo a la API de producción (GET)")
    u = requests.get(f"{PROD}/user_account", headers=h, timeout=60).json()
    ok(f"user_account → @{u.get('username')} · tipo {u.get('account_type')}")
    b = requests.get(f"{PROD}/boards", headers=h,
                     params={"permission": "write", "page_size": 25},
                     timeout=60).json()
    for board in b.get("items") or []:
        ok(f"boards → «{board.get('name')}» (id {board.get('id')})")
    estado_actual(3)

    # --- [4/5] Pin en el Sandbox oficial ----------------------------------
    # Trial no permite POST /pins en producción (403); el Sandbox oficial
    # de Pinterest sí, y demuestra la escritura completa del flujo.
    paso(4, "Creación de un Pin (Sandbox oficial: la app está en nivel Trial)")
    tok_sbx = leer("pinterest_sandbox.key")
    hs = {"Authorization": f"Bearer {tok_sbx}",
          "Content-Type": "application/json"}
    sb = requests.get(f"{SBX}/boards", headers=hs,
                      params={"permission": "write", "page_size": 25},
                      timeout=60).json()
    board = next((x for x in (sb.get("items") or [])
                  if x.get("name") == "Un paso diario con Jesús"), None)
    if not board:
        nb = requests.post(f"{SBX}/boards", headers=hs, json={
            "name": "Un paso diario con Jesús",
            "description": "Evangelio del día, mensaje y oración cada mañana"},
            timeout=60).json()
        board = nb
    pin = requests.post(f"{SBX}/pins", headers=hs, json={
        "board_id": board.get("id"),
        "title": "Demo OAuth · Evangelio de hoy",
        "description": "Prueba del flujo OAuth para Standard access. "
                       "Un paso diario con Jesús. #Adviento #FeCatolica",
        "link": "https://genialedu.github.io/saludos-diarios/historial.html",
        "media_source": {
            "source_type": "image_url",
            "url": "https://genialedu.github.io/saludos-diarios/"
                   "historial/2026-12-20/evangelio-pinterest.png"},
    }, timeout=90)
    if pin.ok and pin.json().get("id"):
        ok(f"pin creado → id {pin.json()['id']}")
        ok(f"título: {pin.json().get('title')}")
    else:
        print(f"      ✗ {pin.status_code}: {pin.text[:200]}")
        return 1
    estado_actual(4)

    # --- [5/5] Almacenamiento seguro --------------------------------------
    paso(5, "Almacenamiento seguro de credenciales (sin exponer contenido)")
    for nombre in ARCHIVOS:
        p = SEC / nombre
        if p.exists():
            perm = f"{p.stat().st_mode & 0o777:o}"
            marca = "600" if perm == "600" else perm + " ⚠"
            ok(f"permiso {marca}  ~/.config/opencode/secrets/{nombre}")
    print("      · Credenciales solo en disco local con permisos 600,")
    print("        nunca en el código ni en texto plano en el repositorio.")
    print("      · El access_token solo vive en memoria durante la ejecución.")
    estado_actual(5)

    print("\n=== DEMO COMPLETA: OAuth + API en vivo + Sandbox ===")
    print("Listo para el video de upgrade a Standard access.")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\n      ✗ interrumpido")
        sys.exit(130)
