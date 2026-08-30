"use client";

import { useEffect, useState } from "react";
import { fetchAnalytics, exportCsv, type AnalyticsData } from "./actions";
import { TopSearches, ZeroResults, PeakHoursHeatmap, CategoriesChart, VolumeChart } from "./charts";

type Store = { id: string; name: string; tenant: string };

function isoDaysAgo(n: number): string {
  const d = new Date();
  d.setDate(d.getDate() - n);
  return d.toISOString().slice(0, 10);
}

const card: React.CSSProperties = {
  border: "1px solid #e3e6ef",
  borderRadius: 8,
  padding: 16,
  marginBottom: 20,
};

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

  if (stores.length === 0) return <p>No hay tiendas asignadas a tu cuenta.</p>;

  return (
    <div>
      <div style={{ display: "flex", gap: 12, alignItems: "center", flexWrap: "wrap", marginBottom: 20 }}>
        <label>
          Tienda{" "}
          <select value={storeId} onChange={(e) => setStoreId(e.target.value)}>
            {stores.map((s) => (
              <option key={s.id} value={s.id}>
                {s.name}
              </option>
            ))}
          </select>
        </label>
        <label>
          Desde <input type="date" value={from} max={to} onChange={(e) => setFrom(e.target.value)} />
        </label>
        <label>
          Hasta <input type="date" value={to} min={from} max={isoDaysAgo(0)} onChange={(e) => setTo(e.target.value)} />
        </label>
        {loading && <span style={{ color: "#666" }}>Cargando…</span>}
      </div>

      {error && <pre style={{ color: "#c00" }}>{error}</pre>}

      {data && (
        <>
          <section style={card}>
            <h2 style={{ marginTop: 0 }}>Top búsquedas</h2>
            <p style={{ color: "#666", marginTop: -8 }}>Qué están buscando los clientes.</p>
            <TopSearches items={data.top_searches} />
          </section>

          <section style={card}>
            <h2 style={{ marginTop: 0 }}>Sin resultado</h2>
            <p style={{ color: "#666", marginTop: -8 }}>Qué te piden y no tienes — el dato que más vale.</p>
            {data.analytics_advanced ? (
              <ZeroResults items={data.zero_results ?? []} />
            ) : (
              <p style={{ color: "#888", fontStyle: "italic" }}>
                Disponible en el plan Pro o Escala.{" "}
                <a href="mailto:ventas@altavision.ai?subject=Subir de plan">Contactar ventas</a>.
              </p>
            )}
          </section>

          <section style={card}>
            <h2 style={{ marginTop: 0 }}>Horas pico</h2>
            <p style={{ color: "#666", marginTop: -8 }}>A qué horas preguntan los clientes.</p>
            <PeakHoursHeatmap items={data.peak_hours} />
          </section>

          <section style={card}>
            <h2 style={{ marginTop: 0 }}>Categorías</h2>
            <p style={{ color: "#666", marginTop: -8 }}>De qué departamento son los productos que buscan.</p>
            <CategoriesChart items={data.categories} />
          </section>

          <section style={card}>
            <h2 style={{ marginTop: 0 }}>Volumen</h2>
            <p style={{ color: "#666", marginTop: -8 }}>Conversaciones y mensajes por día.</p>
            <VolumeChart items={data.volume} />
          </section>

          <div>
            {data.analytics_advanced ? (
              <button onClick={() => void download()} disabled={exporting}>
                {exporting ? "Exportando…" : "Exportar CSV"}
              </button>
            ) : (
              <p style={{ color: "#888", fontStyle: "italic" }}>
                Exportar a CSV requiere el plan Pro o Escala.
              </p>
            )}
          </div>
        </>
      )}
    </div>
  );
}
