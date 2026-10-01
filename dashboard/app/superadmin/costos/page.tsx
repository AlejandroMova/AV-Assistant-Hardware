import { DollarSign } from "lucide-react";
import { apiGet } from "@/lib/api";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";

// Costo por conversación del chat (Claude + SerpAPI + Voyage), de GET /api/admin/costos
// (hardware/costos.py). Solo superadmin: el backend lo cuelga de require_superadmin.
// `sonnet` es la parte de `claude` que se fue en Sonnet (las llamadas que leen fichas técnicas).
export const dynamic = "force-dynamic";

type Montos = { claude: number; sonnet: number; serpapi: number; voyage: number };
type Conversacion = Montos & { session_id: string; store: string; tenant: string; inicio: string; total: number };
type Costos = {
  from: string;
  to: string;
  resumen: Montos & { conversaciones: number; total: number; promedio: number };
  conversaciones: Conversacion[];
};

const usd = (n: number) => `$${n.toFixed(4)}`;

export default async function CostosPage({ searchParams }: { searchParams: { from?: string; to?: string } }) {
  const qs = new URLSearchParams();
  if (searchParams.from) qs.set("from", searchParams.from);
  if (searchParams.to) qs.set("to", searchParams.to);
  let data: Costos | null = null;
  let error = "";
  try {
    data = await apiGet<Costos>(`/api/admin/costos?${qs}`);
  } catch (e) {
    error = String(e);
  }
  const r = data?.resumen;

  return (
    <div className="mx-auto max-w-5xl px-6 py-8 sm:px-8">
      <div className="mb-6 flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3">
          <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-primary/10 text-primary">
            <DollarSign className="h-5 w-5" />
          </div>
          <div>
            <h1 className="font-display text-2xl font-semibold tracking-tight text-foreground">Costos</h1>
            <p className="text-sm text-muted-foreground">Por conversación del chat, en USD</p>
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

      {r && (
        <>
          <div className="mb-6 grid grid-cols-2 gap-4 lg:grid-cols-4">
            <Stat label="Total" value={usd(r.total)} />
            <Stat label="Promedio por conversación" value={usd(r.promedio)} />
            <Stat label="Conversaciones" value={String(r.conversaciones)} />
            <Card>
              <CardHeader className="pb-2">
                <CardTitle className="text-sm font-medium text-muted-foreground">Por proveedor</CardTitle>
              </CardHeader>
              <CardContent className="space-y-0.5 text-sm tabular-nums">
                <div>
                  Claude {usd(r.claude)} <span className="text-muted-foreground">(Sonnet {usd(r.sonnet)})</span>
                </div>
                <div>SerpAPI {usd(r.serpapi)}</div>
                <div>Voyage {usd(r.voyage)}</div>
              </CardContent>
            </Card>
          </div>

          <Card>
            <CardHeader>
              <CardTitle className="text-lg">Conversaciones más caras</CardTitle>
            </CardHeader>
            <CardContent>
              {data!.conversaciones.length === 0 ? (
                <p className="text-sm text-muted-foreground">Sin conversaciones en este periodo.</p>
              ) : (
                <Table>
                  <TableHeader>
                    <TableRow>
                      <TableHead>Inicio</TableHead>
                      <TableHead>Tienda</TableHead>
                      <TableHead className="text-right">Claude</TableHead>
                      <TableHead className="text-right">Sonnet</TableHead>
                      <TableHead className="text-right">SerpAPI</TableHead>
                      <TableHead className="text-right">Voyage</TableHead>
                      <TableHead className="text-right">Total</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {data!.conversaciones.map((c) => (
                      <TableRow key={c.session_id}>
                        <TableCell className="whitespace-nowrap">
                          {new Date(c.inicio).toLocaleString("es-MX", { dateStyle: "short", timeStyle: "short" })}
                        </TableCell>
                        <TableCell>
                          {c.store} <span className="text-muted-foreground">· {c.tenant}</span>
                        </TableCell>
                        <TableCell className="text-right tabular-nums">{usd(c.claude)}</TableCell>
                        <TableCell className="text-right tabular-nums text-muted-foreground">{usd(c.sonnet)}</TableCell>
                        <TableCell className="text-right tabular-nums">{usd(c.serpapi)}</TableCell>
                        <TableCell className="text-right tabular-nums">{usd(c.voyage)}</TableCell>
                        <TableCell className="text-right font-medium tabular-nums">{usd(c.total)}</TableCell>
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

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <Card>
      <CardHeader className="pb-2">
        <CardTitle className="text-sm font-medium text-muted-foreground">{label}</CardTitle>
      </CardHeader>
      <CardContent className="text-2xl font-semibold tabular-nums">{value}</CardContent>
    </Card>
  );
}
