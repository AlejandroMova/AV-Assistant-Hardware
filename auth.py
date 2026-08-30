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
import logging
import os

import httpx
import jwt
from fastapi import Depends, HTTPException, Request

import db

log = logging.getLogger("altavision.auth")

AUTH0_DOMAIN = os.getenv("AUTH0_DOMAIN", "").strip()
AUTH0_AUDIENCE = os.getenv("AUTH0_AUDIENCE", "https://api.altavision.ai").strip()
DEV_AUTH_BYPASS = os.getenv("DEV_AUTH_BYPASS", "").strip()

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
    print("auth offline OK")
