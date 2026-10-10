import { Users2 } from "lucide-react";
import { apiGet } from "@/lib/api";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { addEmployee, borrarOperador, removeEmployee, renombrarOperador, type Employee } from "./actions";

export const dynamic = "force-dynamic";

export default async function EquipoPage() {
  let team: Employee[] = [];
  let error = "";
  try {
    team = await apiGet<Employee[]>("/api/team");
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
          <form action={addEmployee} className="grid max-w-md gap-2.5">
            <Input name="email" type="email" placeholder="empleado@tienda.com" required />
            <Button type="submit" className="justify-self-start">
              Pre-autorizar
            </Button>
          </form>
        </CardContent>
      </Card>
    </div>
  );
}
