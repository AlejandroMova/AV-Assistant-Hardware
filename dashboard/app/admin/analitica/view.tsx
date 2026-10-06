"use client";

import { useEffect, useState } from "react";
import { Download } from "lucide-react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { fetchAnalytics, exportCsv, type AnalyticsData } from "./actions";
import {
  TopSearches,
  ZeroResults,
  PeakHoursHeatmap,
  VolumeChart,
  TopCartAdds,
  ShownNotAdded,
  StatTiles,
  HandoffTopics,
} from "./charts";

type Store = { id: string; name: string; tenant: string; kind?: "tienda" | "online" };

function isoDaysAgo(n: number): string {
  const d = new Date();
  d.setDate(d.getDate() - n);
  return d.toISOString().slice(0, 10);
}

// M11 — mismo bloque de upsell que ya se repetía 2 veces (sin resultado, CSV);
// con 3 secciones más de carrito/ventas, extraerlo es lo que evita la 5a copia.
function ProOnly({ message }: { message: string }) {
  return (
    <p className="text-sm italic text-muted-foreground">
      {message}{" "}
      <a className="text-primary underline-offset-4 hover:underline" href="mailto:ventas@altavision.ai?subject=Subir de plan">
        Contactar ventas
      </a>
      .
    </p>
  );
}

function money(n: number): string {
  return `$${n.toFixed(2)}`;
}

function percent(part: number, total: number): string {
  return total ? `${Math.round((part / total) * 100)}%` : "—";
}

function duration(seconds: number): string {
  const m = Math.floor(seconds / 60);
  const s = Math.round(seconds % 60);
  return `${m}m ${s}s`;
}

// M10 — mismo look de control que Input de shadcn, pero sobre <select>/<input
// type=date> nativos: son los que ya cablean onChange/name en este componente,
// y un <Select> de Radix no expone esa forma sin reescribir el estado.
const fieldClass =
  "h-9 rounded-md border border-input bg-transparent px-3 py-1 text-sm shadow-sm focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring";

// M14: además de cada sucursal, "En línea" (el asistente en línea) y "Todo" (todas juntas).
// tenantId: solo el superadmin, que no tiene tenant propio para "todo"/"online".
export function AnalyticsView({ stores, tenantId }: { stores: Store[]; tenantId?: string }) {
  const sucursales = stores.filter((s) => s.kind !== "online");
  const conEnLinea = stores.some((s) => s.kind === "online");
  const opciones = [
    ...(stores.length > 1 ? [{ id: "todo", name: "Todo" }] : []),
    ...(conEnLinea ? [{ id: "online", name: "En línea" }] : []),
    ...sucursales,
  ];
  const [storeId, setStoreId] = useState(opciones[0]?.id ?? "");
  const [from, setFrom] = useState(isoDaysAgo(29));
  const [to, setTo] = useState(isoDaysAgo(0));
  const [data, setData] = useState<AnalyticsData | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const [exporting, setExporting] = useState(false);

  useEffect(() => {
    if (!storeId) return;
    let cancelled = false;
    setLoading(true);
    setError("");
    fetchAnalytics(storeId, from, to, tenantId).then((r) => {
      if (cancelled) return;
      if (r.error) setError(r.error);
      else setData(r.data ?? null);
      setLoading(false);
    });
    return () => {
      cancelled = true;
    };
  }, [storeId, from, to, tenantId]);

  async function download() {
    setExporting(true);
    const r = await exportCsv(storeId, from, to, tenantId);
    setExporting(false);
    if (r.error) {
      setError(r.error);
      return;
    }
    // Descarga en el navegador vía Blob — no es un artifact sandboxeado, es la app
    // real, así que un <a download> sintético funciona normal.
    const blob = new Blob([r.csv ?? ""], { type: "text/csv" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = r.filename ?? "analitica.csv";
    a.click();
    URL.revokeObjectURL(url);
  }

  if (stores.length === 0) return <p className="text-sm text-muted-foreground">No hay tiendas asignadas a tu cuenta.</p>;

  return (
    <div>
      <div className="mb-6 flex flex-wrap items-end gap-4 rounded-xl border bg-card p-4 shadow-soft">
        <div className="flex flex-col gap-1">
          <Label htmlFor="analitica-tienda" className="text-xs font-normal text-muted-foreground">
            Tienda
          </Label>
          <select id="analitica-tienda" className={fieldClass} value={storeId} onChange={(e) => setStoreId(e.target.value)}>
            {opciones.map((s) => (
              <option key={s.id} value={s.id}>
                {s.name}
              </option>
            ))}
          </select>
        </div>
        <div className="flex flex-col gap-1">
          <Label htmlFor="analitica-desde" className="text-xs font-normal text-muted-foreground">
            Desde
          </Label>
          <input
            id="analitica-desde"
            className={fieldClass}
            type="date"
            value={from}
            max={to}
            onChange={(e) => setFrom(e.target.value)}
          />
        </div>
        <div className="flex flex-col gap-1">
          <Label htmlFor="analitica-hasta" className="text-xs font-normal text-muted-foreground">
            Hasta
          </Label>
          <input
            id="analitica-hasta"
            className={fieldClass}
            type="date"
            value={to}
            min={from}
            max={isoDaysAgo(0)}
            onChange={(e) => setTo(e.target.value)}
          />
        </div>
        {loading && <span className="text-sm text-muted-foreground">Cargando…</span>}
      </div>

      {error && (
        <Alert variant="destructive" className="mb-6">
          <AlertDescription className="font-mono text-xs">{error}</AlertDescription>
        </Alert>
      )}

      {data && (
        <div className="flex flex-col gap-5">
          <Card>
            <CardHeader>
              <CardTitle className="text-lg">Top búsquedas</CardTitle>
              <p className="text-sm text-muted-foreground">Qué están buscando los clientes.</p>
            </CardHeader>
            <CardContent>
              <TopSearches items={data.top_searches} />
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle className="text-lg">Resueltas vs. al vendedor</CardTitle>
              <p className="text-sm text-muted-foreground">
                Cuántas conversaciones resolvió el asistente solo y cuántas mandó con un vendedor por ser un problema complejo.
              </p>
            </CardHeader>
            <CardContent className="flex flex-col gap-5">
              <StatTiles
                tiles={[
                  { label: "Conversaciones", value: String(data.handoffs.conversations) },
                  { label: "Mandadas al vendedor", value: String(data.handoffs.handed_off) },
                  {
                    label: "Resueltas por el asistente",
                    value: percent(data.handoffs.conversations - data.handoffs.handed_off, data.handoffs.conversations),
                  },
                ]}
              />
              <div>
                <p className="mb-2 text-sm font-medium">Qué se manda al vendedor</p>
                <HandoffTopics items={data.handoff_topics} />
              </div>
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle className="text-lg">Sin resultado</CardTitle>
              <p className="text-sm text-muted-foreground">Qué te piden y no tienes — el dato que más vale.</p>
            </CardHeader>
            <CardContent>
              {data.analytics_advanced ? (
                <ZeroResults items={data.zero_results ?? []} />
              ) : (
                <ProOnly message="Disponible en el plan Pro o Escala." />
              )}
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle className="text-lg">Horas pico</CardTitle>
              <p className="text-sm text-muted-foreground">A qué horas preguntan los clientes.</p>
            </CardHeader>
            <CardContent>
              <PeakHoursHeatmap items={data.peak_hours} />
            </CardContent>
          </Card>

          {/* ponytail: "Categorías" escondida a pedido — cuenta SKUs devueltos por
              categoría, no intención real del cliente, poco útil. Datos y query
              siguen vivos en analytics_routes.py por si se retoma con otra forma. */}

          <Card>
            <CardHeader>
              <CardTitle className="text-lg">Volumen</CardTitle>
              <p className="text-sm text-muted-foreground">Conversaciones y mensajes por día.</p>
            </CardHeader>
            <CardContent>
              <VolumeChart items={data.volume} />
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle className="text-lg">Más agregados al carrito</CardTitle>
              <p className="text-sm text-muted-foreground">Qué producto termina en el carrito más seguido.</p>
            </CardHeader>
            <CardContent>
              {data.analytics_advanced ? (
                <TopCartAdds items={data.top_cart_adds ?? []} />
              ) : (
                <ProOnly message="Disponible en el plan Pro o Escala." />
              )}
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle className="text-lg">Se muestran pero no se agregan</CardTitle>
              <p className="text-sm text-muted-foreground">Se lo enseñaste al cliente y no lo quiso — candidato a revisar precio o presentación.</p>
            </CardHeader>
            <CardContent>
              {data.analytics_advanced ? (
                <ShownNotAdded items={data.shown_not_added ?? []} />
              ) : (
                <ProOnly message="Disponible en el plan Pro o Escala." />
              )}
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle className="text-lg">Ventas y atención</CardTitle>
              <p className="text-sm text-muted-foreground">
                Ordenado vs. completado lado a lado — la brecha delata si el mostrador no está cerrando órdenes en el tablero.
              </p>
            </CardHeader>
            <CardContent>
              {data.analytics_advanced && data.orders_summary && data.attention_time ? (
                <StatTiles
                  tiles={[
                    { label: "Órdenes (creadas / completadas)",
                      value: `${data.orders_summary.orders_created} / ${data.orders_summary.orders_completed}` },
                    { label: "Ventas (creadas / completadas)",
                      value: `${money(data.orders_summary.sales_created)} / ${money(data.orders_summary.sales_completed)}` },
                    { label: "Ticket promedio (creado / completado)",
                      value: `${money(data.orders_summary.ticket_created)} / ${money(data.orders_summary.ticket_completed)}` },
                    { label: "Tiempo de atención (promedio)", value: duration(data.attention_time.avg_seconds) },
                    { label: "Tiempo de atención (mediana)", value: duration(data.attention_time.median_seconds) },
                  ]}
                />
              ) : (
                <ProOnly message="Disponible en el plan Pro o Escala." />
              )}
            </CardContent>
          </Card>

          <div>
            {data.analytics_advanced ? (
              <Button onClick={() => void download()} disabled={exporting}>
                <Download className="h-4 w-4" /> {exporting ? "Exportando…" : "Exportar CSV"}
              </Button>
            ) : (
              <ProOnly message="Exportar a CSV requiere el plan Pro o Escala." />
            )}
          </div>
        </div>
      )}
    </div>
  );
}
