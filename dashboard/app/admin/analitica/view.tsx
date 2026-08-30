"use client";

import { useEffect, useState } from "react";
import { Download } from "lucide-react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { fetchAnalytics, exportCsv, type AnalyticsData } from "./actions";
import { TopSearches, ZeroResults, PeakHoursHeatmap, CategoriesChart, VolumeChart } from "./charts";

type Store = { id: string; name: string; tenant: string };

function isoDaysAgo(n: number): string {
  const d = new Date();
  d.setDate(d.getDate() - n);
  return d.toISOString().slice(0, 10);
}

// M10 — mismo look de control que Input de shadcn, pero sobre <select>/<input
// type=date> nativos: son los que ya cablean onChange/name en este componente,
// y un <Select> de Radix no expone esa forma sin reescribir el estado.
const fieldClass =
  "h-9 rounded-md border border-input bg-transparent px-3 py-1 text-sm shadow-sm focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring";

export function AnalyticsView({ stores }: { stores: Store[] }) {
  const [storeId, setStoreId] = useState(stores[0]?.id ?? "");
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
    fetchAnalytics(storeId, from, to).then((r) => {
      if (cancelled) return;
      if (r.error) setError(r.error);
      else setData(r.data ?? null);
      setLoading(false);
    });
    return () => {
      cancelled = true;
    };
  }, [storeId, from, to]);

  async function download() {
    setExporting(true);
    const r = await exportCsv(storeId, from, to);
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
            {stores.map((s) => (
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
              <CardTitle className="text-lg">Sin resultado</CardTitle>
              <p className="text-sm text-muted-foreground">Qué te piden y no tienes — el dato que más vale.</p>
            </CardHeader>
            <CardContent>
              {data.analytics_advanced ? (
                <ZeroResults items={data.zero_results ?? []} />
              ) : (
                <p className="text-sm italic text-muted-foreground">
                  Disponible en el plan Pro o Escala.{" "}
                  <a className="text-primary underline-offset-4 hover:underline" href="mailto:ventas@altavision.ai?subject=Subir de plan">
                    Contactar ventas
                  </a>
                  .
                </p>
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

          <Card>
            <CardHeader>
              <CardTitle className="text-lg">Categorías</CardTitle>
              <p className="text-sm text-muted-foreground">De qué departamento son los productos que buscan.</p>
            </CardHeader>
            <CardContent>
              <CategoriesChart items={data.categories} />
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle className="text-lg">Volumen</CardTitle>
              <p className="text-sm text-muted-foreground">Conversaciones y mensajes por día.</p>
            </CardHeader>
            <CardContent>
              <VolumeChart items={data.volume} />
            </CardContent>
          </Card>

          <div>
            {data.analytics_advanced ? (
              <Button onClick={() => void download()} disabled={exporting}>
                <Download className="h-4 w-4" /> {exporting ? "Exportando…" : "Exportar CSV"}
              </Button>
            ) : (
              <p className="text-sm italic text-muted-foreground">Exportar a CSV requiere el plan Pro o Escala.</p>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
