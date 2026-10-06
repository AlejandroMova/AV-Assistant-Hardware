import { BarChart3 } from "lucide-react";
import { apiGet } from "@/lib/api";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";

// Embudo del chat de todos los tenants, de GET /api/admin/estadisticas (admin_routes.estadisticas).
// Solo superadmin. Compró = la tienda completó la orden. Los escaneos cuentan desde que chat.html
// manda su session_id a /public/config.
export const dynamic = "force-dynamic";

type Resumen = {
  escanearon: number;
  se_quedaron: number;
  no_se_quedaron: number;
  vendedor: number;
  carrito: number;
  compraron: number;
  no_compraron: number;
  ticket_compraron: number | null;
  ticket_no_compraron: number | null;
};
type Estadisticas = { from: string; to: string; total: Resumen; tenants: (Resumen & { tenant: string })[] };

const mxn = (n: number | null) =>
  n === null ? "—" : n.toLocaleString("es-MX", { style: "currency", currency: "MXN" });

const COLUMNAS: [keyof Resumen, string][] = [
  ["escanearon", "Escanearon"],
  ["se_quedaron", "Se quedaron"],
  ["no_se_quedaron", "No se quedaron"],
  ["vendedor", "Con el vendedor"],
  ["carrito", "Agregaron al carrito"],
  ["compraron", "Compraron"],
  ["no_compraron", "Carrito sin comprar"],
  ["ticket_compraron", "Ticket compraron"],
  ["ticket_no_compraron", "Ticket sin comprar"],
];

const celda = (r: Resumen, k: keyof Resumen) =>
  k.startsWith("ticket_") ? mxn(r[k]) : String(r[k]);

export default async function EstadisticasPage({ searchParams }: { searchParams: { from?: string; to?: string } }) {
  const qs = new URLSearchParams();
  if (searchParams.from) qs.set("from", searchParams.from);
  if (searchParams.to) qs.set("to", searchParams.to);
  let data: Estadisticas | null = null;
  let error = "";
  try {
    data = await apiGet<Estadisticas>(`/api/admin/estadisticas?${qs}`);
  } catch (e) {
    error = String(e);
  }
  const t = data?.total;

  return (
    <div className="mx-auto max-w-6xl px-6 py-8 sm:px-8">
      <div className="mb-6 flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3">
          <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-primary/10 text-primary">
            <BarChart3 className="h-5 w-5" />
          </div>
          <div>
            <h1 className="font-display text-2xl font-semibold tracking-tight text-foreground">Estadísticas</h1>
            <p className="text-sm text-muted-foreground">Todos los tenants</p>
          </div>
        </div>
        <form className="flex items-center gap-2">
          <Input type="date" name="from" defaultValue={data?.from} className="w-auto" aria-label="Desde" />
          <Input type="date" name="to" defaultValue={data?.to} className="w-auto" aria-label="Hasta" />
          <Button type="submit" variant="outline">Ver</Button>
        </form>
      </div>

      {error && (
        <Alert variant="destructive" className="mb-6">
          <AlertDescription className="font-mono text-xs">{error}</AlertDescription>
        </Alert>
      )}

      {t && (
        <>
          <div className="mb-6 grid grid-cols-2 gap-4 lg:grid-cols-3">
            <Stat label="Escanearon" value={String(t.escanearon)}
                  sub={`${t.se_quedaron} se quedaron · ${t.no_se_quedaron} no`} />
            <Stat label="Mandados con el vendedor" value={String(t.vendedor)} />
            <Stat label="Agregaron algo al carrito" value={String(t.carrito)}
                  sub={`${t.compraron} compraron · ${t.no_compraron} no compraron`} />
            <Stat label="Compraron" value={String(t.compraron)} />
            <Stat label="Ticket promedio, compraron" value={mxn(t.ticket_compraron)} />
            <Stat label="Ticket promedio, carrito sin comprar" value={mxn(t.ticket_no_compraron)} />
          </div>

          <Card>
            <CardHeader>
              <CardTitle className="text-lg">Por tenant</CardTitle>
            </CardHeader>
            <CardContent>
              {data!.tenants.length === 0 ? (
                <p className="text-sm text-muted-foreground">Sin actividad en este periodo.</p>
              ) : (
                <Table>
                  <TableHeader>
                    <TableRow>
                      <TableHead>Tenant</TableHead>
                      {COLUMNAS.map(([k, label]) => (
                        <TableHead key={k} className="text-right">{label}</TableHead>
                      ))}
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {data!.tenants.map((r) => (
                      <TableRow key={r.tenant}>
                        <TableCell className="font-medium">{r.tenant}</TableCell>
                        {COLUMNAS.map(([k]) => (
                          <TableCell key={k} className="whitespace-nowrap text-right tabular-nums">{celda(r, k)}</TableCell>
                        ))}
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              )}
            </CardContent>
          </Card>
        </>
      )}
    </div>
  );
}

function Stat({ label, value, sub }: { label: string; value: string; sub?: string }) {
  return (
    <Card>
      <CardHeader className="pb-2">
        <CardTitle className="text-sm font-medium text-muted-foreground">{label}</CardTitle>
      </CardHeader>
      <CardContent>
        <div className="text-2xl font-semibold tabular-nums">{value}</div>
        {sub && <p className="mt-1 text-xs text-muted-foreground">{sub}</p>}
      </CardContent>
    </Card>
  );
}
