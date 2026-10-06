import { LayoutDashboard, Mail } from "lucide-react";
import { apiGet } from "@/lib/api";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";

// M0 termina aquí: login (o stub) -> esta página muestra el JSON de /api/me.
// Las pantallas de producto son M1+.

// M6: consumo de conversaciones del mes de cada tienda del tenant, contra el
// límite de su plan. El admin solo VE esto — el que sube de plan es el superadmin
// (/superadmin/[tid]).
type Me = { email: string; role: string; tenant: string | null; plan: string | null; features: string[] };
type Usage = { store_name: string; mes: string; conversaciones: number; limite: number | null; pct: number };

export default async function AdminPage() {
  let me: Me | null = null;
  let usage: Usage[] = [];
  let body = "";
  try {
    me = await apiGet<Me>("/api/me");
    if (me.tenant) usage = await apiGet<Usage[]>("/api/usage");
  } catch (e) {
    body = String(e);
  }

  return (
    <div className="mx-auto max-w-4xl px-6 py-8 sm:px-8">
      <div className="mb-6 flex items-center gap-3">
        <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-primary/10 text-primary">
          <LayoutDashboard className="h-5 w-5" />
        </div>
        <h1 className="font-display text-2xl font-semibold tracking-tight text-foreground">Panel</h1>
      </div>

      {body && (
        <Alert variant="destructive" className="mb-6">
          <AlertDescription className="font-mono text-xs">{body}</AlertDescription>
        </Alert>
      )}

      {me?.tenant && (
        <Card className="mb-6">
          <CardHeader>
            <div className="flex flex-wrap items-center gap-2">
              <CardTitle className="text-lg">{me.tenant}</CardTitle>
              <Badge className="uppercase tracking-wide">{me.plan}</Badge>
            </div>
            <p className="text-sm text-muted-foreground">
              Features activas: {me.features.join(", ") || "ninguna"}
            </p>
          </CardHeader>
          <CardContent>
            <Button asChild>
              <a
                href={`mailto:ventas@altavision.ai?subject=${encodeURIComponent(
                  `Subir de plan — ${me.tenant}`,
                )}`}
              >
                <Mail className="h-4 w-4" /> Contactar ventas
              </a>
            </Button>

            {usage.length > 0 && (
              <div className="mt-6">
                <h3 className="mb-2 font-display text-sm font-semibold text-foreground">Consumo de {usage[0].mes}</h3>
                <div className="overflow-x-auto rounded-lg border">
                  <Table>
                    <TableHeader>
                      <TableRow className="hover:bg-transparent">
                        <TableHead>Tienda</TableHead>
                        <TableHead>Conversaciones</TableHead>
                        <TableHead>Límite</TableHead>
                        <TableHead>%</TableHead>
                      </TableRow>
                    </TableHeader>
                    <TableBody>
                      {usage.map((u) => (
                        <TableRow key={u.store_name}>
                          <TableCell className="font-medium">{u.store_name}</TableCell>
                          <TableCell>{u.conversaciones}</TableCell>
                          <TableCell>{u.limite ?? "Sin límite"}</TableCell>
                          <TableCell>
                            {u.pct}%
                            {u.pct >= 80 && (
                              <Badge variant="warning" className="ml-2">
                                Cerca del límite
                              </Badge>
                            )}
                          </TableCell>
                        </TableRow>
                      ))}
                    </TableBody>
                  </Table>
                </div>
              </div>
            )}
          </CardContent>
        </Card>
      )}

      <details className="mb-6 text-sm">
        <summary className="cursor-pointer text-muted-foreground">/api/me (crudo)</summary>
        <pre className="mt-2 overflow-x-auto rounded-md bg-secondary p-3 font-mono text-xs">
          {JSON.stringify(me, null, 2)}
        </pre>
      </details>

      {process.env.AUTH0_ISSUER_BASE_URL ? (
        <a className="text-sm text-muted-foreground underline-offset-4 hover:underline" href="/api/auth/logout">
          Cerrar sesión
        </a>
      ) : (
        <p className="text-sm text-muted-foreground">Auth0 en stub — identidad vía DEV_AUTH_EMAIL.</p>
      )}
    </div>
  );
}
