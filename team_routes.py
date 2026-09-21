"""Alta/baja de empleados (rol "user") por el admin del tenant.

Separado de admin_routes.py a propósito: ese router cuelga entero de
require_superadmin (solo altavision lo toca); esto lo usa el ADMIN del tenant
para dar de alta a su propio equipo. El superadmin sigue pudiendo crear
empleados desde /superadmin/[tid] vía POST /api/admin/users (admin_routes.py),
que ya acepta role="user".
"""
import logging

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

import auth
import db

log = logging.getLogger("altavision.team")

router = APIRouter(prefix="/api/team", dependencies=[Depends(auth.require_admin)])


class EmployeeIn(BaseModel):
    email: str = Field(min_length=3)


async def _tenant_id(user: dict, tenant_id: str | None) -> str:
    # Mismo patrón que orders_routes._tenant_id / quoting_routes._tenant.
    if user["role"] == "superadmin":
        if not tenant_id:
            raise HTTPException(400, "falta ?tenant_id=")
        return tenant_id
    if tenant_id and tenant_id != user["tenant_id"]:
        raise HTTPException(403, "ese tenant no es el tuyo")
    if not user["tenant_id"]:
        raise HTTPException(403, "usuario sin tenant")
    return user["tenant_id"]


@router.get("")
async def list_team(user: dict = Depends(auth.current_user), tenant_id: str | None = Query(None)):
    tid = await _tenant_id(user, tenant_id)
    return await db.query(
        "SELECT email, role, created_at FROM users"
        " WHERE tenant_id = %s AND role IN ('admin', 'user') ORDER BY created_at",
        (tid,),
    )


@router.post("", status_code=201)
async def add_employee(
    body: EmployeeIn, user: dict = Depends(auth.current_user), tenant_id: str | None = Query(None)
):
    tid = await _tenant_id(user, tenant_id)
    email = body.email.strip().lower()
    row = await db.query_one(
        "INSERT INTO users (email, role, tenant_id) VALUES (%s, 'user', %s)"
        " ON CONFLICT (email) DO NOTHING RETURNING email, role, tenant_id, created_at",
        (email, tid),
    )
    if row is None:
        raise HTTPException(409, f"el email '{email}' ya está registrado")
    row["auth0_invite"] = await auth.invite_user(email)
    return row


@router.delete("/{email}", status_code=204)
async def remove_employee(
    email: str, user: dict = Depends(auth.current_user), tenant_id: str | None = Query(None)
):
    tid = await _tenant_id(user, tenant_id)
    # Solo empleados ('user'), no admins — un admin no se quita a otro admin
    # desde esta pantalla (eso, si hace falta, es cosa de superadmin).
    n = await db.execute(
        "DELETE FROM users WHERE email = %s AND tenant_id = %s AND role = 'user'",
        (email.strip().lower(), tid),
    )
    if not n:
        raise HTTPException(404, "empleado no encontrado")


if __name__ == "__main__":
    import pydantic

    EmployeeIn(email="x@y.com")
    try:
        EmployeeIn(email="ab")
        raise SystemExit("EmployeeIn aceptó un email demasiado corto")
    except pydantic.ValidationError:
        pass

    print("team_routes offline OK")
