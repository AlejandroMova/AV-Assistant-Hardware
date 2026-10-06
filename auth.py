"""Auth de /api/* — verifica el JWT de Auth0 (RS256 contra el JWKS, cacheado) y
expone las dependencias FastAPI current_user() y require_superadmin().
M0 de PLAN-DASHBOARD.md.

Regla de frontera: el tenant NUNCA viene del request. Sale de la fila `users` del
email/sub del token. Un admin no puede leer otro tenant ni mandando el id a mano.

DEV_AUTH_BYPASS: en local todavía no hay tenant Auth0. Si la env var está seteada,
se salta la verificación del JWT y el email sale de la env var o del header
X-Dev-Email — pero el lookup en `users` y el 403 de email no pre-autorizado corren
igual, así que la aceptación de M0 se puede probar sin Auth0.
"""
import base64
import hashlib
import hmac
import logging
import os
import secrets
import time

import httpx
import jwt
from fastapi import Depends, HTTPException, Request

import db

log = logging.getLogger("altavision.auth")

AUTH0_DOMAIN = os.getenv("AUTH0_DOMAIN", "").strip()
AUTH0_AUDIENCE = os.getenv("AUTH0_AUDIENCE", "https://api.altavision.ai").strip()
DEV_AUTH_BYPASS = os.getenv("DEV_AUTH_BYPASS", "").strip()

# Invite: create_user (M1) llama a esto para que el admin recién pre-autorizado
# reciba un correo real. AUTH0_CLIENT_ID es el mismo client de la app web (el que
# ya usa el dashboard para login); el M2M es una app aparte en Auth0 con el scope
# create:users, solo para este paso.
AUTH0_CLIENT_ID = os.getenv("AUTH0_CLIENT_ID", "").strip()
AUTH0_M2M_CLIENT_ID = os.getenv("AUTH0_M2M_CLIENT_ID", "").strip()
AUTH0_M2M_CLIENT_SECRET = os.getenv("AUTH0_M2M_CLIENT_SECRET", "").strip()
AUTH0_DB_CONNECTION = os.getenv("AUTH0_DB_CONNECTION", "Username-Password-Authentication").strip()

# PyJWKClient cachea las llaves solo; se construye perezoso y no toca la red hasta
# el primer token. En modo bypass no se crea.
_jwks_client = (
    jwt.PyJWKClient(f"https://{AUTH0_DOMAIN}/.well-known/jwks.json", cache_keys=True)
    if AUTH0_DOMAIN and not DEV_AUTH_BYPASS
    else None
)
_userinfo_cache: dict[str, str] = {}


async def _email_from_userinfo(token: str, sub: str) -> str:
    """El access token de una API custom de Auth0 no trae `email` por default.
    /userinfo sí, y es OIDC estándar — no hace falta una Action ni custom claims.
    """
    if sub in _userinfo_cache:
        return _userinfo_cache[sub]
    async with httpx.AsyncClient(timeout=5.0) as c:
        r = await c.get(
            f"https://{AUTH0_DOMAIN}/userinfo",
            headers={"Authorization": f"Bearer {token}"},
        )
    r.raise_for_status()
    email = r.json().get("email")
    if not email:
        raise HTTPException(403, "el token no trae email y /userinfo tampoco")
    _userinfo_cache[sub] = email
    return email


async def _email_and_sub(request: Request) -> tuple[str, str | None]:
    if DEV_AUTH_BYPASS:
        email = request.headers.get("x-dev-email") or DEV_AUTH_BYPASS
        return email.strip().lower(), None

    auth = request.headers.get("authorization", "")
    if not auth.startswith("Bearer "):
        raise HTTPException(401, "falta el bearer token")
    token = auth[7:]
    if _jwks_client is None:
        raise HTTPException(500, "AUTH0_DOMAIN no configurado en el backend")
    try:
        key = _jwks_client.get_signing_key_from_jwt(token).key
        claims = jwt.decode(
            token, key, algorithms=["RS256"],
            audience=AUTH0_AUDIENCE, issuer=f"https://{AUTH0_DOMAIN}/",
        )
    except jwt.PyJWTError as e:
        raise HTTPException(401, f"token inválido: {e}")

    sub = claims.get("sub")
    email = claims.get("email") or await _email_from_userinfo(token, sub)
    return email.strip().lower(), sub


async def current_user(request: Request) -> dict:
    """{email, role, tenant_id}. Enlaza el auth0_sub en el primer login; 403 si el
    email no fue pre-autorizado por un superadmin (no hay auto-registro).
    """
    email, sub = await _email_and_sub(request)
    row = await db.query_one(
        "SELECT email, role, tenant_id, auth0_sub FROM users WHERE email = %s", (email,)
    )
    if row is None:
        log.info("403 email no pre-autorizado: %s", email)
        raise HTTPException(403, "usuario no autorizado")
    if sub and row["auth0_sub"] is None:
        await db.execute("UPDATE users SET auth0_sub = %s WHERE email = %s", (sub, email))
    elif sub and row["auth0_sub"] != sub:
        raise HTTPException(403, "el email ya está enlazado a otra cuenta de Auth0")
    return {
        "email": row["email"],
        "role": row["role"],
        "tenant_id": str(row["tenant_id"]) if row["tenant_id"] else None,
    }


async def require_superadmin(user: dict = Depends(current_user)) -> dict:
    if user["role"] != "superadmin":
        raise HTTPException(403, "requiere superadmin")
    return user


# Tickets de subida (M13): el navegador del superadmin sube los PDFs directo a Railway -- pasar por
# el servidor de Next en Vercel limita el cuerpo a ~4.5 MB -- y ahí no tiene el token de Auth0, que
# vive del lado del servidor. El servidor de Next pide un ticket (con el token) y el navegador lo
# manda en X-Upload-Ticket. Firmado con HMAC, vence en TICKET_TTL, solo sirve para subir fichas.
# Sin UPLOAD_TICKET_SECRET se usa uno al azar por proceso: funciona con una sola instancia; con
# varias (o para que un reinicio no invalide tickets vivos), definirlo en Railway.
TICKET_SECRET = (os.getenv("UPLOAD_TICKET_SECRET", "").strip() or secrets.token_hex(32)).encode()
TICKET_TTL = 15 * 60


def crear_ticket(email: str) -> str:
    datos = f"{email}|{int(time.time()) + TICKET_TTL}"
    firma = hmac.new(TICKET_SECRET, datos.encode(), hashlib.sha256).hexdigest()
    return base64.urlsafe_b64encode(f"{datos}|{firma}".encode()).decode()


def verificar_ticket(ticket: str) -> str | None:
    """El email del ticket, o None si está alterado o vencido."""
    try:
        email, vence, firma = base64.urlsafe_b64decode(ticket.encode()).decode().rsplit("|", 2)
        esperada = hmac.new(TICKET_SECRET, f"{email}|{vence}".encode(), hashlib.sha256).hexdigest()
        if hmac.compare_digest(firma, esperada) and int(vence) >= time.time():
            return email
    except (ValueError, UnicodeDecodeError):
        pass
    return None


async def require_superadmin_o_ticket(request: Request) -> dict:
    """Superadmin con su token de siempre, o un navegador con un ticket de subida vigente."""
    ticket = request.headers.get("x-upload-ticket")
    if not ticket:
        return await require_superadmin(await current_user(request))
    email = verificar_ticket(ticket)
    if email is None:
        raise HTTPException(401, "ticket de subida inválido o vencido")
    return {"email": email, "role": "superadmin"}


async def require_admin(user: dict = Depends(current_user)) -> dict:
    """admin o superadmin — NO user. Todas las rutas de tenant que hoy solo
    validan `tenant_id` (catalog_routes, assets_routes, branding_routes,
    usage_routes, analytics_routes, quoting_routes) cuelgan de esta dependency:
    sin ella, un empleado con tenant_id pasaría esos checks igual que un admin."""
    if user["role"] not in ("admin", "superadmin"):
        raise HTTPException(403, "requiere admin")
    return user


def _auth0_configurado() -> bool:
    return not DEV_AUTH_BYPASS and bool(
        AUTH0_DOMAIN and AUTH0_CLIENT_ID and AUTH0_M2M_CLIENT_ID and AUTH0_M2M_CLIENT_SECRET
    )


async def _mgmt_token(c: httpx.AsyncClient) -> str:
    """Token de la Management API con la app M2M (client_credentials)."""
    r = await c.post(
        f"https://{AUTH0_DOMAIN}/oauth/token",
        json={
            "grant_type": "client_credentials",
            "client_id": AUTH0_M2M_CLIENT_ID,
            "client_secret": AUTH0_M2M_CLIENT_SECRET,
            "audience": f"https://{AUTH0_DOMAIN}/api/v2/",
        },
    )
    r.raise_for_status()
    return r.json()["access_token"]


async def invite_user(email: str, locale: str = "es") -> str:
    """Crea la cuenta en Auth0 y dispara el correo de "set your password" — Auth0
    no tiene invite nativo fuera de Organizations, así que el patrón estándar es
    create user (Management API, password random que nunca se usa) + POST
    /dbconnections/change_password (Authentication API pública, esa sí manda
    el correo sola).

    No rompe la pre-autorización si falla: el email ya quedó habilitado en
    `users` (eso es lo que importa para el 403 de auth.py), esto solo intenta
    avisarle. Por eso atrapa el error y lo regresa como string en vez de tronar
    el POST /api/admin/users completo.
    """
    if not _auth0_configurado():
        return "omitido (Auth0 no configurado)"

    async with httpx.AsyncClient(timeout=5.0) as c:
        try:
            mgmt_token = await _mgmt_token(c)

            create_r = await c.post(
                f"https://{AUTH0_DOMAIN}/api/v2/users",
                headers={"Authorization": f"Bearer {mgmt_token}"},
                json={
                    "email": email,
                    "connection": AUTH0_DB_CONNECTION,
                    # Nadie la usa (el usuario pone la suya con el correo), pero
                    # tiene que pasar la Password Policy de Auth0: en "Excellent"
                    # exige minúsculas, mayúsculas, números y símbolos, y
                    # token_urlsafe solo no los trae todos 1 de cada 3 veces.
                    "password": secrets.token_urlsafe(24) + "Aa1!",
                    # true, no false: Auth0 manda el correo de verificación solo
                    # cuando el usuario queda sin verificar — al admin lo invita
                    # el superadmin, ya sabemos que el email es real, y a nadie
                    # le importa el flujo de verificación aquí.
                    "email_verified": True,
                    # user_metadata.locale es lo que los templates de email leen
                    # en Liquid ({{ user.user_metadata.locale }}) para mandar el
                    # texto en español o inglés — ver Branding > Email Templates.
                    "user_metadata": {"locale": locale},
                },
            )
            if create_r.status_code not in (201, 409):  # 409: ya existe en Auth0, seguimos igual
                create_r.raise_for_status()

            change_r = await c.post(
                f"https://{AUTH0_DOMAIN}/dbconnections/change_password",
                json={"client_id": AUTH0_CLIENT_ID, "email": email, "connection": AUTH0_DB_CONNECTION},
            )
            change_r.raise_for_status()
        except httpx.HTTPError as e:
            # El motivo real ("Password is too weak", etc.) viene en el cuerpo, no en e.
            body = e.response.text if isinstance(e, httpx.HTTPStatusError) else ""
            log.warning("invite_user falló para %s: %s %s", email, e, body)
            return f"error: {e}"
    return "correo enviado"


async def _delete_auth0_user(email: str) -> None:
    """Borra de Auth0 todas las cuentas con ese email (contraseña, Google...).
    Busca por email y no por users.auth0_sub: un usuario "pendiente" ya tiene
    cuenta en Auth0 (la creó invite_user) pero todavía no tiene sub en la base.
    Truena con 502 si Auth0 falla — delete_user depende de eso para el rollback."""
    if not _auth0_configurado():
        return
    async with httpx.AsyncClient(timeout=5.0) as c:
        try:
            h = {"Authorization": f"Bearer {await _mgmt_token(c)}"}
            r = await c.get(f"https://{AUTH0_DOMAIN}/api/v2/users-by-email",
                            params={"email": email}, headers=h)
            r.raise_for_status()
            for u in r.json():
                d = await c.delete(f"https://{AUTH0_DOMAIN}/api/v2/users/{u['user_id']}", headers=h)
                if d.status_code != 404:  # 404: ya no estaba, da igual
                    d.raise_for_status()
        except httpx.HTTPError as e:
            body = e.response.text if isinstance(e, httpx.HTTPStatusError) else ""
            log.warning("borrar de Auth0 falló para %s: %s %s", email, e, body)
            raise HTTPException(502, f"no se pudo borrar la cuenta de Auth0, no se borró nada: {e}")


async def delete_user(email: str, tenant_id: str, solo_empleados: bool = False) -> int:
    """Baja de un usuario en la base Y en Auth0, todo o nada: el DELETE corre en
    una transacción que solo se confirma si Auth0 también borró. Si Auth0 falla,
    el 502 sale del `with` y psycopg hace ROLLBACK — el usuario sigue completo.
    user_stores se va por el ON DELETE CASCADE. Regresa cuántas filas borró.
    ponytail: si el COMMIT fallara justo después de borrar en Auth0, queda la fila
    sin cuenta; se repara con volver a invitar (invite_user la crea de nuevo)."""
    email = email.strip().lower()
    async with db.pool.connection() as conn:
        async with conn.transaction():
            cur = await conn.execute(
                "DELETE FROM users WHERE email = %s AND tenant_id = %s"
                + (" AND role = 'user'" if solo_empleados else ""),
                (email, tenant_id),
            )
            if cur.rowcount:
                await _delete_auth0_user(email)
            return cur.rowcount


if __name__ == "__main__":
    # Self-check offline de la ruta de seguridad: un RS256 bien firmado con la
    # audiencia correcta se acepta; con otra audiencia se rechaza. No toca la red.
    from cryptography.hazmat.primitives.asymmetric import rsa

    k = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    iss = f"https://{AUTH0_DOMAIN or 'test'}/"
    good = jwt.encode(
        {"sub": "auth0|1", "email": "a@b.com", "aud": AUTH0_AUDIENCE, "iss": iss},
        k, algorithm="RS256",
    )
    claims = jwt.decode(
        good, k.public_key(), algorithms=["RS256"], audience=AUTH0_AUDIENCE, issuer=iss
    )
    assert claims["email"] == "a@b.com"

    bad = jwt.encode({"sub": "x", "aud": "https://evil", "iss": iss}, k, algorithm="RS256")
    try:
        jwt.decode(bad, k.public_key(), algorithms=["RS256"], audience=AUTH0_AUDIENCE, issuer=iss)
        raise SystemExit("FALLO: aceptó una audiencia equivocada")
    except jwt.InvalidAudienceError:
        pass

    # invite_user: solo el guard se prueba offline. Si ya hay credenciales reales
    # de Auth0 en el entorno, correr esto de verdad mandaría un correo — se salta
    # para no disparar una invitación real desde un self-check.
    import asyncio
    if not (AUTH0_M2M_CLIENT_ID and AUTH0_M2M_CLIENT_SECRET and AUTH0_CLIENT_ID):
        result = asyncio.run(invite_user("nadie@test.com"))
        assert result.startswith("omitido"), result
        asyncio.run(_delete_auth0_user("nadie@test.com"))  # sin Auth0: no-op, no truena

    print("auth offline OK")
