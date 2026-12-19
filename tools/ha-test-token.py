#!/usr/bin/env python3
"""Erzeugt ein Long-Lived-Token für den lokalen HA-Test-Server (Docker, Port 8124).

Ablauf (HA 2026.x "probatio"-Auth, die alte POST /api/auth-Methode ist tot):
  1. POST /auth/login_flow  (PKCE, client_id = redirect_uri = http://127.0.0.1:8124/)
  2. POST /auth/login_flow/{flow_id}  -> username/password -> Authorization-Code
  3. POST /auth/token  (form-urlencoded, grant_type=authorization_code + code_verifier)
  4. WebSocket /api/websocket -> auth_ok -> auth/long_lived_access_token (365 Tage)

Voraussetzungen:
  - Container läuft:  ./tools/ha-test-server-docker.sh start
  - Onboarding einmalig gemacht (User: test)
  - Python mit aiohttp (z. B. der RadiaCodePlus-venv), da stdlib kein WebSocket-Client hat

Aufruf:
  "/Users/saschabenker1/Documents/KI-Projekte/HA - RadiaCodePlus/.venv/bin/python" \
      tools/ha-test-token.py
  => gibt "OK_TOKEN <jwt>" aus; <jwt> nach ~/.config/pixcharge-deploy/env
     (HA_TEST_TOKEN) und ~/.zshrc kopieren.

Das Passwort der Test-Instanz kommt aus der Umgebungsvariable
HA_TEST_PASSWORD (lokal in ~/.config/pixcharge-deploy/env bzw. ~/.zshrc
gespeichert — bewusst nicht im Repo, weil dieses öffentlich ist).
"""
import base64
import hashlib
import json
import os
import sys
import urllib.parse
import urllib.request

BASE = os.environ.get("HA_TEST_BASE", "http://127.0.0.1:8124")
USER = os.environ.get("HA_TEST_USER", "test")
PASSWORD = os.environ.get("HA_TEST_PASSWORD", "")
CLIENT_ID = BASE + "/"  # IndieAuth: client_id und redirect_uri brauchen identisches scheme+netloc


def http_json(method: str, path: str, body: dict | None = None) -> dict:
    req = urllib.request.Request(
        BASE + path,
        data=json.dumps(body).encode() if body else None,
        headers={"Content-Type": "application/json"},
        method=method,
    )
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.load(r)


def login() -> tuple[str, str]:
    """Führt den IndieAuth-Login durch, gibt (access_token, refresh_token) zurück."""
    verifier = base64.urlsafe_b64encode(os.urandom(48)).rstrip(b"=").decode()[:64]
    challenge = base64.urlsafe_b64encode(
        hashlib.sha256(verifier.encode()).digest()
    ).rstrip(b"=").decode()

    step = http_json(
        "POST",
        "/auth/login_flow",
        {
            "client_id": CLIENT_ID,
            "handler": ["homeassistant", None],
            "redirect_uri": CLIENT_ID,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        },
    )
    if step.get("type") != "form":
        raise SystemExit(f"Unerwartetes Flow-Result: {json.dumps(step)[:300]}")

    step2 = http_json(
        "POST",
        f"/auth/login_flow/{step['flow_id']}",
        {"client_id": CLIENT_ID, "username": USER, "password": PASSWORD},
    )
    if step2.get("type") != "create_entry":
        raise SystemExit(f"Login fehlgeschlagen: {json.dumps(step2)[:300]}")

    form = urllib.parse.urlencode(
        {
            "grant_type": "authorization_code",
            "code": step2["result"],
            "client_id": CLIENT_ID,
            "code_verifier": verifier,
        }
    )
    req = urllib.request.Request(
        BASE + "/auth/token",
        data=form.encode(),
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=15) as r:
        tok = json.load(r)
    if "access_token" not in tok:
        raise SystemExit(f"Token-Endpoint-Antwort ohne access_token: {json.dumps(tok)[:300]}")
    return tok["access_token"], tok.get("refresh_token", "")


def main() -> None:
    if not PASSWORD:
        raise SystemExit(
            "HA_TEST_PASSWORD ist nicht gesetzt. Das Passwort der Docker-Test-Instanz "
            "steht lokal in ~/.config/pixcharge-deploy/env bzw. ~/.zshrc "
            "(oder: HA_TEST_PASSWORD=... tools/ha-test-token.py)."
        )
    access_token, _refresh = login()

    import asyncio

    import aiohttp

    async def get_long_lived() -> str:
        async with aiohttp.ClientSession() as session:
            async with session.ws_connect(BASE + "/api/websocket") as ws:
                greeting = json.loads(await ws.receive_str())
                if greeting.get("type") != "auth_required":
                    raise SystemExit(f"Unerwartetes Greeting: {greeting}")
                await ws.send_str(json.dumps({"type": "auth", "access_token": access_token}))
                msg = json.loads(await ws.receive_str())
                if msg.get("type") != "auth_ok":
                    raise SystemExit(f"WS-Auth fehlgeschlagen: {msg}")
                await ws.send_str(
                    json.dumps(
                        {
                            "id": 1,
                            "type": "auth/long_lived_access_token",
                            "client_name": "PixCharge OpenCode MCP",
                            "lifespan": 365,
                        }
                    )
                )
                msg = json.loads(await ws.receive_str())
                if not (msg.get("id") == 1 and msg.get("success")):
                    raise SystemExit(f"Long-Lived-Token fehlgeschlagen: {msg}")
                return str(msg["result"])

    token = asyncio.run(get_long_lived())
    print("OK_TOKEN " + token)


if __name__ == "__main__":
    main()
