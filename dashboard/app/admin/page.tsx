import { apiGet } from "@/lib/api";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Alert, AlertDescription } from "@/components/ui/alert";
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
type Usage = { store_name: string; mes: string; conversaciones: number; limite: number; pct: number };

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
    <main className="mx-auto max-w-3xl p-8">
      <h1 className="mb-6 text-2xl font-semibold tracking-tight text-brand-ink">Panel</h1>
      {body && (
        <Alert variant="destructive" className="mb-6">
          <AlertDescription className="font-mono text-xs">{body}</AlertDescription>
        </Alert>
      )}

      {me?.tenant && (
        <Card className="mb-6">
          <CardHeader>
            <CardTitle className="text-lg">
              Plan: {me.plan} — {me.tenant}
            </CardTitle>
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
                Contactar ventas
              </a>
            </Button>

            {usage.length > 0 && (
              <div className="mt-6">
                <h3 className="mb-2 text-sm font-semibold text-brand-ink">Consumo de {usage[0].mes}</h3>
                <Table>
                  <TableHeader>
                    <TableRow>
                      <TableHead>Tienda</TableHead>
                      <TableHead>Conversaciones</TableHead>
                      <TableHead>Límite</TableHead>
                      <TableHead>%</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {usage.map((u) => (
                      <TableRow key={u.store_name}>
                        <TableCell>{u.store_name}</TableCell>
                        <TableCell>{u.conversaciones}</TableCell>
                        <TableCell>{u.limite}</TableCell>
                        <TableCell>{u.pct}%</TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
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

      <nav className="mb-6 flex gap-4 text-sm">
        <a className="text-primary underline-offset-4 hover:underline" href="/admin/catalogo">
          Catálogo →
        </a>
        <a className="text-primary underline-offset-4 hover:underline" href="/admin/marca">
          Marca →
        </a>
        <a className="text-primary underline-offset-4 hover:underline" href="/admin/analitica">
          Analítica →
        </a>
      </nav>

      {process.env.AUTH0_ISSUER_BASE_URL ? (
        <a className="text-sm text-muted-foreground underline-offset-4 hover:underline" href="/api/auth/logout">
          Cerrar sesión
        </a>
      ) : (
        <p className="text-sm text-muted-foreground">Auth0 en stub — identidad vía DEV_AUTH_EMAIL.</p>
      )}
    </main>
  );
}
