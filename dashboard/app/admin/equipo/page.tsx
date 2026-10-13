import { Users2 } from "lucide-react";
import { apiGet } from "@/lib/api";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { ClearErrorParam } from "@/app/superadmin/[tid]/clear-error-param";
import { addEmployee, borrarOperador, removeEmployee, renombrarOperador, type Employee } from "./actions";

export const dynamic = "force-dynamic";

type Store = { id: string; name: string; kind: "tienda" | "online" };

const selectClass =
  "h-9 rounded-md border border-input bg-transparent px-3 py-1 text-sm shadow-sm focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring";

export default async function EquipoPage({ searchParams }: { searchParams: { error?: string } }) {
  let team: Employee[] = [];
  let stores: Store[] = [];
  let error = "";
  try {
    [team, stores] = await Promise.all([apiGet<Employee[]>("/api/team"), apiGet<Store[]>("/api/stores")]);
  } catch (e) {
    error = String(e);
  }

  return (
    <div className="mx-auto max-w-3xl px-6 py-8 sm:px-8">
      <div className="mb-6 flex items-center gap-3">
        <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-primary/10 text-primary">
          <Users2 className="h-5 w-5" />
        </div>
        <h1 className="font-display text-2xl font-semibold tracking-tight text-foreground">Equipo</h1>
      </div>

      {error && (
        <Alert variant="destructive" className="mb-6">
          <AlertDescription className="font-mono text-xs">{error}</AlertDescription>
        </Alert>
      )}

      {!error && (
        <div className="mb-6 overflow-x-auto rounded-lg border">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Email</TableHead>
                <TableHead>Rol</TableHead>
                <TableHead />
              </TableRow>
            </TableHeader>
            <TableBody>
              {team.map((u) => (
                <TableRow key={u.email}>
                  <TableCell>
                    {u.email}
                    {/* Quiénes usan este correo (se agregan desde el sidebar). Aquí solo se corrigen. */}
                    {u.operadores.length > 0 && (
                      <div className="mt-2 space-y-1.5">
                        {u.operadores.map((n) => (
                          <form key={n} action={renombrarOperador.bind(null, u.email, n)} className="flex items-center gap-1.5">
                            <Input name="nuevo" defaultValue={n} required maxLength={60} aria-label={`Nombre ${n}`} className="h-8 w-44" />
                            <Button type="submit" variant="outline" size="sm">
                              Guardar
                            </Button>
                            <Button formAction={borrarOperador.bind(null, u.email, n)} variant="ghost" size="sm">
                              Borrar
                            </Button>
                          </form>
                        ))}
                      </div>
                    )}
                  </TableCell>
                  <TableCell className="capitalize">{u.role}</TableCell>
                  <TableCell className="text-right">
                    {u.role === "user" && (
                      <form action={removeEmployee.bind(null, u.email)}>
                        <Button type="submit" variant="outline" size="sm">
                          Quitar
                        </Button>
                      </form>
                    )}
                  </TableCell>
                </TableRow>
              ))}
              {team.length === 0 && (
                <TableRow>
                  <TableCell colSpan={3} className="text-center text-muted-foreground">
                    Sin empleados todavía.
                  </TableCell>
                </TableRow>
              )}
            </TableBody>
          </Table>
        </div>
      )}

      <Card>
        <CardHeader className="pb-3">
          <CardTitle className="text-base">Nuevo empleado</CardTitle>
        </CardHeader>
        <CardContent>
          {searchParams.error && (
            <Alert variant="destructive" className="mb-3 max-w-md">
              <AlertDescription>{searchParams.error}</AlertDescription>
              <ClearErrorParam />
            </Alert>
          )}
          <form action={addEmployee} className="grid max-w-md gap-2.5">
            <Input name="email" type="email" placeholder="empleado@tienda.com" required />
            <select name="role" defaultValue="user" aria-label="Tipo de usuario" className={selectClass}>
              <option value="admin">Admin</option>
              <option value="user">Empleado (solo órdenes)</option>
            </select>
            {/* Mismas casillas que en superadmin; de aquí sale también el idioma del correo de invitación. */}
            <fieldset className="grid gap-1.5 rounded-md border border-input px-3 py-2 text-sm">
              <legend className="px-1 text-xs text-muted-foreground">Tiendas a las que ve</legend>
              <label className="flex items-center gap-2 font-medium">
                <input type="checkbox" name="all_stores" />
                Todas las tiendas (incluye las nuevas)
              </label>
              {stores.map((s) => (
                <label key={s.id} className="flex items-center gap-2">
                  <input type="checkbox" name="store_ids" value={s.id} />
                  {s.name}
                  {s.kind === "online" && <span className="text-muted-foreground">(en línea)</span>}
                </label>
              ))}
            </fieldset>
            <Button type="submit" className="justify-self-start">
              Pre-autorizar
            </Button>
          </form>
        </CardContent>
      </Card>
    </div>
  );
}
