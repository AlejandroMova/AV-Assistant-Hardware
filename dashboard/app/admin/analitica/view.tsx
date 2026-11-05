"use client";

import { useEffect, useState, type ReactNode } from "react";
import Link from "next/link";
import { Download } from "lucide-react";
import { cn } from "@/lib/utils";
import { RdError, RdHeader, rdBtnSecondary, rdCard, rdInput } from "@/components/rd";
import { fetchAnalytics, exportCsv, type AnalyticsData } from "./actions";
import { BLUE, GREEN, NAVY, ORANGE, BarList, PeakHoursHeatmap, VolumeChart, VolumeLegend, diaCorto } from "./charts";

type Store = { id: string; name: string; tenant: string; kind?: "tienda" | "online" };

function isoDaysAgo(n: number): string {
  const d = new Date();
  d.setDate(d.getDate() - n);
  return d.toISOString().slice(0, 10);
}

const VENTAS = "mailto:ventas@altavision.ai?subject=Subir de plan";

// M11 — upsell de lo que es solo de Pro/Escala (sin resultado, carrito, ventas, CSV).
function ProOnly({ message = "Disponible en el plan Pro o Escala." }: { message?: string }) {
  return (
    <p className="m-0 text-sm text-rd-sub">
      {message}{" "}
      <a className="font-semibold text-rd-navy hover:text-rd-green" href={VENTAS}>
        Contactar ventas
      </a>
      .
    </p>
  );
}

function money(n: number): string {
  return `$${n.toLocaleString("es-MX", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

function percent(part: number, total: number): string {
  return total ? `${Math.round((part / total) * 100)}%` : "—";
}

function duration(seconds: number): string {
  const s = Math.round(seconds);
  if (s < 60) return `${s} s`;
  const m = Math.floor(s / 60);
  return s % 60 ? `${m} min ${s % 60} s` : `${m} min`;
}

const veces = (n: number) => (n === 1 ? "1 vez" : `${n} veces`);

function Kpi({ label, value, desc }: { label: string; value: string; desc: ReactNode }) {
  return (
    <div className={cn(rdCard, "flex flex-col gap-1 p-5")}>
      <span className="text-[13px] font-semibold text-rd-ink2">{label}</span>
      <span className="text-[30px] font-bold leading-tight">{value}</span>
      <span className="text-[13px] leading-[1.45] text-rd-sub">{desc}</span>
    </div>
  );
}

function Panel({ title, desc, warn, children }: { title: string; desc: string; warn?: boolean; children: ReactNode }) {
  return (
    <div className={cn(rdCard, "flex min-w-0 flex-col gap-4 p-5 min-[900px]:p-6", warn && "border-rd-orangebd")}>
      <div className="flex flex-col gap-0.5">
        <h3 className="m-0 text-base font-bold">{title}</h3>
        <p className="m-0 text-[13px] text-rd-sub">{desc}</p>
      </div>
      {children}
    </div>
  );
}

function Grupo({ title, desc, children }: { title: string; desc: string; children: ReactNode }) {
  return (
    <section className="flex flex-col gap-4">
      <div className="flex flex-col gap-0.5">
        <h2 className="m-0 text-xl font-bold">{title}</h2>
        <p className="m-0 text-sm text-rd-sub">{desc}</p>
      </div>
      <div className="grid gap-4 [grid-template-columns:repeat(auto-fit,minmax(min(100%,340px),1fr))]">{children}</div>
    </section>
  );
}

// «Para atender esta semana»: hasta 3 avisos con reglas simples sobre los mismos datos.
function avisos(d: AnalyticsData, catalogoHref: string | null, ordenesHref: string | null) {
  const out: { title: string; desc: string; href: string | null; cta: string }[] = [];
  const zero = d.zero_results?.[0];
  if (zero) {
    out.push({
      title: `«${zero.query}» se buscó ${veces(zero.count)} y no lo tienes`,
      desc: "Es lo más pedido sin resultado. Agrégalo al catálogo o agrega un sinónimo a un producto parecido.",
      href: catalogoHref,
      cta: "Ir a Catálogo",
    });
  }
  const pendientes = d.orders_summary ? d.orders_summary.orders_created - d.orders_summary.orders_completed : 0;
  if (pendientes > 0) {
    out.push({
      title: pendientes === 1 ? "1 orden sin completar" : `${pendientes} órdenes sin completar`,
      desc: "Se crearon pero el mostrador no las cerró. Las ventas reales pueden ser más.",
      href: ordenesHref,
      cta: "Ver órdenes",
    });
  }
  const shown = d.shown_not_added?.[0];
  if (shown) {
    out.push({
      title: `${shown.name} no convence`,
      desc: `Se mostró ${veces(shown.count)} sin agregarse al carrito. Revisa precio o foto.`,
      href: catalogoHref,
      cta: "Ir a Catálogo",
    });
  }
  return out;
}

// M14: además de cada sucursal, "En línea" (el asistente en línea) y "Todo" (todas juntas).
// tenantId: solo el superadmin, que no tiene tenant propio para "todo"/"online".
// Rediseño 2026-10: resumen arriba, avisos y gráficas agrupadas por pregunta; mismos datos.
export function AnalyticsView({
  stores,
  tenantId,
  title = "Analítica",
  back,
}: {
  stores: Store[];
  tenantId?: string;
  title?: string;
  back?: ReactNode;
}) {
  const sucursales = stores.filter((s) => s.kind !== "online");
  const conEnLinea = stores.some((s) => s.kind === "online");
  const opciones = [
    ...(stores.length > 1 ? [{ id: "todo", name: "Todas las tiendas" }] : []),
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
    // Descarga en el navegador vía Blob: un <a download> sintético.
    const blob = new Blob([r.csv ?? ""], { type: "text/csv" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = r.filename ?? "analitica.csv";
    a.click();
    URL.revokeObjectURL(url);
  }

  const catalogoHref = tenantId ? `/superadmin/${tenantId}/catalogo` : "/admin/catalogo";
  const ordenesHref = tenantId ? null : "/admin/ordenes";

  const filtros = (
    <div className="flex flex-wrap items-center gap-2">
      <select
        aria-label="Tienda"
        className={cn(rdInput, "!h-11 !w-auto cursor-pointer text-sm")}
        value={storeId}
        onChange={(e) => setStoreId(e.target.value)}
      >
        {opciones.map((s) => (
          <option key={s.id} value={s.id}>
            {s.name}
          </option>
        ))}
      </select>
      <div className="flex h-11 items-center gap-1.5 rounded-[10px] border border-rd-input bg-white px-2.5 text-sm focus-within:border-rd-green">
        <input aria-label="Desde" type="date" value={from} max={to} onChange={(e) => setFrom(e.target.value)} className="bg-transparent focus:outline-none" />
        <span className="text-rd-sub">→</span>
        <input aria-label="Hasta" type="date" value={to} min={from} max={isoDaysAgo(0)} onChange={(e) => setTo(e.target.value)} className="bg-transparent focus:outline-none" />
      </div>
      {data?.analytics_advanced ? (
        <button type="button" onClick={() => void download()} disabled={exporting} className={cn(rdBtnSecondary, "!h-11 text-sm")}>
          <Download className="h-4 w-4" /> {exporting ? "Exportando…" : "Exportar CSV"}
        </button>
      ) : (
        data && (
          <a href={VENTAS} title="Exportar a CSV requiere el plan Pro o Escala." className={cn(rdBtnSecondary, "!h-11 text-sm text-rd-sub")}>
            Exportar CSV · plan Pro
          </a>
        )
      )}
    </div>
  );

  const desc = (
    <>
      Qué pasó en tus conversaciones del {diaCorto(from)} al {diaCorto(to)}.
      {loading && <span className="text-rd-dis"> Cargando…</span>}
    </>
  );

  if (stores.length === 0) {
    return (
      <>
        <RdHeader back={back} title={title} />
        <p className="text-sm text-rd-sub">No hay tiendas asignadas a tu cuenta.</p>
      </>
    );
  }

  const adv = data?.analytics_advanced;
  const os = data?.orders_summary;
  const at = data?.attention_time;
  const lista = data ? avisos(data, catalogoHref, ordenesHref) : [];

  return (
    <>
      <RdHeader back={back} title={title} desc={desc} action={filtros} />

      {error && <RdError>{error}</RdError>}

      {data && (
        <>
          <div className="grid gap-3 [grid-template-columns:repeat(auto-fit,minmax(200px,1fr))]">
            <Kpi label="Conversaciones" value={String(data.handoffs.conversations)} desc="Personas que le escribieron al asistente." />
            <Kpi
              label="Resueltas sin ayuda"
              value={percent(data.handoffs.conversations - data.handoffs.handed_off, data.handoffs.conversations)}
              desc={
                data.handoffs.handed_off === 0
                  ? "Ninguna se mandó con un vendedor."
                  : `${data.handoffs.handed_off} se mandaron con un vendedor por ser un problema complejo.`
              }
            />
            {adv && os && at ? (
              <>
                <Kpi
                  label="Órdenes"
                  value={`${os.orders_created} → ${os.orders_completed}`}
                  desc={`${os.orders_created} creadas, ${os.orders_completed} completadas en el tablero.`}
                />
                <Kpi label="Ventas completadas" value={money(os.sales_completed)} desc={`${money(os.sales_created)} si se cierran todas las órdenes.`} />
                <Kpi label="Respuesta típica" value={duration(at.median_seconds)} desc={`Lo normal que tarda en atender. Promedio: ${duration(at.avg_seconds)}.`} />
              </>
            ) : (
              <Kpi label="Órdenes y ventas" value="—" desc={<ProOnly />} />
            )}
          </div>

          {lista.length > 0 && (
            <section className="flex flex-col gap-4 rounded-[14px] bg-rd-navy p-5 text-white min-[900px]:p-6">
              <h2 className="m-0 text-lg font-bold">Para atender esta semana</h2>
              <div className="grid gap-3 [grid-template-columns:repeat(auto-fit,minmax(min(100%,240px),1fr))]">
                {lista.map((a) => (
                  <div key={a.title} className="flex flex-col items-start gap-2 rounded-[12px] bg-white/[.08] p-4">
                    <span className="text-[15px] font-bold leading-snug">{a.title}</span>
                    <span className="text-[13px] leading-[1.45] text-rd-lav3">{a.desc}</span>
                    {a.href && (
                      <Link href={a.href} className="mt-auto inline-flex min-h-[40px] items-center rounded-lg bg-rd-green px-3.5 text-[13px] font-semibold text-white hover:bg-rd-green/90">
                        {a.cta}
                      </Link>
                    )}
                  </div>
                ))}
              </div>
            </section>
          )}

          {data.confirmacion && (
            <Grupo title="Pedidos por confirmar" desc="Los pedidos en línea que tus vendedores confirman por teléfono.">
              <Panel title="Qué pasó con ellos" desc={`${data.confirmacion.recibidos} recibidos en este rango.`}>
                <BarList
                  items={[
                    { label: "Confirmados", count: data.confirmacion.confirmados },
                    { label: "Cancelados", count: data.confirmacion.cancelados },
                    { label: "Sin confirmar", count: data.confirmacion.sin_confirmar },
                  ]}
                  label={(i) => i.label}
                  color={BLUE}
                  empty="Sin pedidos en este rango."
                />
              </Panel>
              <Panel title="Productos más cancelados" desc="Veces que un pedido cancelado los traía.">
                <BarList items={data.confirmacion.productos.map((p) => ({ ...p, count: p.veces }))} label={(i) => `${i.piezas} ${i.piezas === 1 ? "pieza" : "piezas"} · ${i.name}`} color={ORANGE} limit={10} empty="Sin cancelaciones en este rango." />
              </Panel>
              <Panel title="Por qué cancelan" desc="El motivo que anotó el vendedor.">
                <BarList items={data.confirmacion.motivos.map((m) => ({ ...m, count: m.veces }))} label={(i) => i.motivo} color={ORANGE} empty="Sin cancelaciones en este rango." />
              </Panel>
            </Grupo>
          )}

          <Grupo title="¿Qué buscan tus clientes?" desc="Las palabras que escribieron en el chat.">
            <Panel title="Lo más buscado" desc="Veces que se buscó.">
              <BarList items={data.top_searches} label={(i) => i.query} color={BLUE} limit={5} empty="Sin búsquedas en este rango." />
            </Panel>
            <Panel title="Lo que pidieron y no tienes" desc="El dato que más vale: oportunidades para agregar al catálogo." warn>
              {adv ? (
                <BarList
                  items={data.zero_results ?? []}
                  label={(i) => i.query}
                  color={ORANGE}
                  track="#f6efe3"
                  limit={5}
                  empty="Ninguna búsqueda se quedó sin resultado en este rango: buena señal."
                />
              ) : (
                <ProOnly />
              )}
            </Panel>
            <Panel title="Lo que se mandó al vendedor" desc="Lo que el asistente pasó a un vendedor por ser un problema complejo.">
              <BarList
                items={data.handoff_topics}
                label={(i) => i.query}
                color={NAVY}
                limit={5}
                empty="El asistente no mandó a nadie con un vendedor en este rango."
              />
            </Panel>
          </Grupo>

          <Grupo title="¿Qué terminan comprando?" desc="Productos que el asistente mostró en el chat.">
            <Panel title="Más agregados al carrito" desc="Veces que se agregó.">
              {adv ? (
                <BarList items={data.top_cart_adds ?? []} label={(i) => i.name} color={GREEN} limit={5} empty="Nadie agregó nada al carrito en este rango." />
              ) : (
                <ProOnly />
              )}
            </Panel>
            <Panel title="Se mostraron pero no se agregaron" desc="Al cliente no le convenció. Revisa precio o presentación.">
              {adv ? (
                <BarList
                  items={data.shown_not_added ?? []}
                  label={(i) => i.name}
                  color={ORANGE}
                  track="#f6efe3"
                  limit={5}
                  empty="Todo lo que se mostró también se agregó al carrito: buena señal."
                />
              ) : (
                <ProOnly />
              )}
            </Panel>
          </Grupo>

          <Grupo title="¿Cuándo te escriben?" desc="Úsalo para saber cuándo tener a alguien atento al mostrador.">
            <Panel title="Horas con más mensajes" desc="Mensajes de clientes por día y hora.">
              <PeakHoursHeatmap items={data.peak_hours} />
            </Panel>
            <Panel title="Conversaciones por día" desc="Cada conversación puede tener varios mensajes.">
              <VolumeLegend />
              <VolumeChart items={data.volume} />
            </Panel>
          </Grupo>

          <section className="flex flex-col gap-4">
            <div className="flex flex-col gap-0.5">
              <h2 className="m-0 text-xl font-bold">Detalle de ventas y atención</h2>
              <p className="m-0 text-sm text-rd-sub">
                «Creadas» = lo que el cliente pidió. «Completadas» = lo que el mostrador cerró en el tablero. Si hay mucha diferencia, revisa
                que se estén cerrando las órdenes.
              </p>
            </div>
            {adv && os && at ? (
              <div className={cn(rdCard, "overflow-x-auto")}>
                <table className="w-full min-w-[420px] border-collapse text-[15px]">
                  <thead>
                    <tr className="border-b border-rd-div text-left text-[13px] font-semibold text-rd-sub">
                      <th className="px-6 py-3 font-semibold" />
                      <th className="px-6 py-3 text-right font-semibold">Creadas</th>
                      <th className="px-6 py-3 text-right font-semibold">Completadas</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(
                      [
                        ["Órdenes", String(os.orders_created), String(os.orders_completed)],
                        ["Ventas", money(os.sales_created), money(os.sales_completed)],
                        ["Ticket promedio", money(os.ticket_created), money(os.ticket_completed)],
                      ] as const
                    ).map(([k, a, b]) => (
                      <tr key={k} className="border-b border-rd-div">
                        <td className="px-6 py-4">{k}</td>
                        <td className="px-6 py-4 text-right font-bold">{a}</td>
                        <td className="px-6 py-4 text-right font-bold">{b}</td>
                      </tr>
                    ))}
                    <tr>
                      <td className="px-6 py-4">Tiempo de atención</td>
                      <td colSpan={2} className="px-6 py-4 text-right text-rd-sub">
                        <b className="text-rd-ink">{duration(at.median_seconds)}</b> normalmente (mediana) · {duration(at.avg_seconds)} en promedio
                      </td>
                    </tr>
                  </tbody>
                </table>
              </div>
            ) : (
              <div className={cn(rdCard, "p-5")}>
                <ProOnly />
              </div>
            )}
          </section>
        </>
      )}
    </>
  );
}
