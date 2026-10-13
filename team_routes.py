"""Alta/baja del equipo por el admin del tenant.

Separado de admin_routes.py a propósito: ese router cuelga entero de
require_superadmin (solo altavision lo toca); esto lo usa el ADMIN del tenant
para dar de alta a su propio equipo. El superadmin sigue pudiendo crear
empleados desde /superadmin/[tid] vía POST /api/admin/users (admin_routes.py),
que ya acepta role="user". El alta de aquí usa esa misma función (admin_routes.create_user)
con el tenant fijo al del admin: mismo límite de admins por plan, tiendas e idioma del invite.
"""
import logging
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, StringConstraints

import admin_routes
import auth
import db

log = logging.getLogger("altavision.team")

router = APIRouter(prefix="/api/team", dependencies=[Depends(auth.require_admin)])


class EmployeeIn(BaseModel):
    email: str = Field(min_length=3)
    # Nunca "superadmin": el admin solo da de alta a su propio equipo.
    role: Literal["admin", "user"] = "user"
    store_ids: list[str] = []
    all_stores: bool = False


# Una persona que usa un correo compartido (schema/026_operadores.sql). Sin espacios de más.
NombreOperador = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]


class OperadorIn(BaseModel):
    nombre: NombreOperador


class RenombrarIn(BaseModel):
    nombre: NombreOperador
    nuevo: NombreOperador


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
        "SELECT email, role, created_at, operadores FROM users"
        " WHERE tenant_id = %s AND role IN ('admin', 'user') ORDER BY created_at",
        (tid,),
    )


@router.post("", status_code=201)
async def add_employee(
    body: EmployeeIn, user: dict = Depends(auth.current_user), tenant_id: str | None = Query(None)
):
    tid = await _tenant_id(user, tenant_id)
    # str(): el tenant_id del usuario viene como UUID y UserIn lo quiere como texto.
    return await admin_routes.create_user(admin_routes.UserIn(tenant_id=str(tid), **body.model_dump()))


@router.delete("/{email}", status_code=204)
async def remove_employee(
    email: str, user: dict = Depends(auth.current_user), tenant_id: str | None = Query(None)
):
    tid = await _tenant_id(user, tenant_id)
    # Solo empleados ('user'), no admins — un admin no se quita a otro admin
    # desde esta pantalla (eso, si hace falta, es cosa de superadmin).
    if not await auth.delete_user(email, tid, solo_empleados=True):
        raise HTTPException(404, "empleado no encontrado")


# Renombrar/borrar nombres de un correo: solo el admin (este router cuelga de require_admin).
# Agregar lo hace cualquiera desde el sidebar (server.agregar_operador). El nombre va en el
# body/query y no en el path: un "/" en el nombre rompería la ruta.

@router.put("/{email}/operadores")
async def renombrar_operador(
    email: str, body: RenombrarIn, user: dict = Depends(auth.current_user), tenant_id: str | None = Query(None)
):
    """También corrige las órdenes que ya tomó con el nombre viejo (las estadísticas quedan
    juntas). Si el nuevo ya existe, los junta. Una sola sentencia: las dos tablas o ninguna."""
    tid = await _tenant_id(user, tenant_id)
    row = await db.query_one(
        "WITH u AS ("
        "  UPDATE users SET operadores = CASE WHEN %(nuevo)s = ANY(operadores)"
        "                                     THEN array_remove(operadores, %(viejo)s)"
        "                                     ELSE array_replace(operadores, %(viejo)s, %(nuevo)s) END"
        "   WHERE email = %(e)s AND tenant_id = %(t)s AND %(viejo)s = ANY(operadores)"
        "  RETURNING email, operadores),"
        " o AS (UPDATE orders SET taken_by_name = %(nuevo)s"
        "        WHERE taken_by IN (SELECT email FROM u) AND taken_by_name = %(viejo)s)"
        " SELECT operadores FROM u",
        {"viejo": body.nombre, "nuevo": body.nuevo, "e": email, "t": tid},
    )
    if row is None:
        raise HTTPException(404, "nombre no encontrado")
    return row


@router.delete("/{email}/operadores")
async def borrar_operador(
    email: str, nombre: str = Query(...), user: dict = Depends(auth.current_user),
    tenant_id: str | None = Query(None),
):
    """Las órdenes que ya tomó conservan el nombre: son historial."""
    tid = await _tenant_id(user, tenant_id)
    row = await db.query_one(
        "UPDATE users SET operadores = array_remove(operadores, %(n)s)"
        " WHERE email = %(e)s AND tenant_id = %(t)s AND %(n)s = ANY(operadores)"
        " RETURNING operadores",
        {"n": nombre, "e": email, "t": tid},
    )
    if row is None:
        raise HTTPException(404, "nombre no encontrado")
    return row


if __name__ == "__main__":
    import pydantic

    assert EmployeeIn(email="x@y.com").role == "user"
    for malo in ({"email": "ab"}, {"email": "x@y.com", "role": "superadmin"}):
        try:
            EmployeeIn(**malo)
            raise SystemExit(f"EmployeeIn aceptó {malo}")
        except pydantic.ValidationError:
            pass

    assert OperadorIn(nombre="  Juan  ").nombre == "Juan"
    for malo in ("   ", "x" * 61):
        try:
            OperadorIn(nombre=malo)
            raise SystemExit(f"OperadorIn aceptó {malo!r}")
        except pydantic.ValidationError:
            pass

    print("team_routes offline OK")
