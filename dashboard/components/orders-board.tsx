"use client";

import { useCallback, useEffect, useState, useTransition, type ReactNode } from "react";
import { cn } from "@/lib/utils";
import { RdHeader, rdCard, rdInput } from "./rd";
import { FacturaInfo } from "./factura-info";
import { Confirmacion } from "./confirmacion";
import { completeOrder, listOrders, takeOrder, type Order } from "./orders-actions";

function money(n: number) {
  return `$${Number(n).toLocaleString("es-MX", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

// Etiqueta de estado (handoff: Nueva naranja, En proceso azul, Completada verde).
const STATUS: Record<Exclude<Order["status"], "cancelled">, { label: string; cls: string; dot: string }> = {
  pending: { label: "Nueva", cls: "bg-[#fdf0de] text-rd-warntx", dot: "bg-rd-orange" },
  taken: { label: "En proceso", cls: "bg-[#e4f1fa] text-[#1b5e8c]", dot: "bg-rd-blue" },
  completed: { label: "Completada", cls: "bg-rd-green/15 text-[#0f6e52]", dot: "bg-rd-green" },
};

function OrderCard({
  order,
  me,
  isAdmin,
  sinOperador,
  onChanged,
}: {
  order: Order;
  me: string;
  isAdmin: boolean;
  sinOperador: boolean;
  onChanged: () => void;
}) {
  const [pending, startTransition] = useTransition();
  const [error, setError] = useState("");
  const [verFactura, setVerFactura] = useState(false);

  function run(action: (id: string) => Promise<{ ok: boolean; message?: string }>) {
    setError("");
    startTransition(async () => {
      const r = await action(order.id);
      if (r.ok) onChanged();
      else setError(r.message ?? "No se pudo actualizar la orden");
    });
  }

  const canComplete = order.status === "taken" && (isAdmin || order.taken_by === me);
  // Prototipo Américas: pedido en línea que el vendedor confirma por teléfono.
  const acordar = order.payment === "acordar";
  const st = STATUS[order.status as Exclude<Order["status"], "cancelled">];
  const etiqueta = acordar && order.status === "pending" ? "Sin confirmar" : acordar && order.status === "taken" ? "Confirmada" : st.label;
  const pagada = order.payment === "link";
  const e = order.shipping;
  const factura = order.needs_invoice && (
    // Al picarle se abren los datos de factura y la constancia (misma acción de siempre).
    <button
      type="button"
      aria-expanded={verFactura}
      onClick={() => setVerFactura((v) => !v)}
      className="min-h-[36px] shrink-0 rounded-lg border border-rd-orangebd bg-rd-warnbg px-3 text-[13px] font-semibold text-rd-warntx hover:bg-[#fbeedb]"
    >
      Requiere factura · {verFactura ? "Ocultar" : "Ver datos"}
    </button>
  );

  return (
    <div className={cn("flex flex-col gap-4 rounded-[14px] bg-white p-5 shadow-[0_1px_2px_rgba(20,26,107,.06)]", order.recordar && "ring-2 ring-rd-orange")}>
      <div className="flex items-start justify-between gap-3">
        <div className="flex min-w-0 flex-col gap-0.5">
          <span className="flex flex-wrap items-center gap-2 text-xl font-bold">
            Orden #{order.number}
            {/* M14: el folio del en línea es aparte del de la sucursal — la etiqueta los distingue. */}
            {order.en_linea && <span className="rounded-full bg-rd-navy px-2 py-0.5 text-[11px] font-semibold text-white">En línea</span>}
            {acordar && (
              <span className="rounded-full bg-rd-seg px-2 py-0.5 text-[11px] font-bold uppercase text-rd-ink">
                {order.fulfillment === "envio" ? "Envío" : "Recoger"}
              </span>
            )}
          </span>
          <span className="text-[13px] text-rd-sub">
            {order.store_name} · {new Date(order.created_at).toLocaleTimeString("es-MX", { hour: "2-digit", minute: "2-digit" })}
          </span>
        </div>
        <span className={cn("shrink-0 rounded-full px-2.5 py-1 text-xs font-semibold", st.cls)}>{etiqueta}</span>
      </div>

      {order.customer ? (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-[12px] bg-rd-bg p-3">
          <div className="flex min-w-0 flex-col">
            <span className="truncate text-[15px] font-semibold">{order.customer.nombre}</span>
            {acordar ? (
              <a href={`tel:${order.customer.telefono}`} className="font-rdmono text-[15px] font-semibold text-rd-navy underline">
                Llamar {order.customer.telefono}
              </a>
            ) : (
              <span className="font-rdmono text-[13px] text-rd-ink2">{order.customer.telefono}</span>
            )}
          </div>
          {factura}
        </div>
      ) : (
        factura && <div className="flex">{factura}</div>
      )}
      {order.needs_invoice && verFactura && <FacturaInfo order={order} />}
      {acordar && order.fulfillment === "envio" && e && (
        <div className="flex flex-col gap-0.5 text-[13px]">
          <span className="font-semibold">Enviar a: {e.recibe}</span>
          <span>{e.calle} {e.num_ext}{e.num_int ? ` int. ${e.num_int}` : ""}, {e.colonia}</span>
          <span>CP {e.cp}, {e.municipio}, {e.estado}</span>
          {e.referencias && <span className="text-rd-sub">Referencias: {e.referencias}</span>}
        </div>
      )}

      <ul className="m-0 flex list-none flex-col gap-3 border-t border-rd-div p-0 pt-4">
        {order.lines.map((l) => (
          <li key={l.sku} className="flex justify-between gap-3">
            <span className="flex min-w-0 flex-col">
              <span className="text-[15px] font-medium">
                <b>{l.qty}×</b> {l.name}
              </span>
              <span className="font-rdmono text-xs text-rd-dis">SKU {l.sku}</span>
            </span>
            <span className="shrink-0 text-[15px]">{money(l.price * l.qty)}</span>
          </li>
        ))}
        {Number(order.discount) > 0 && (
          <li className="flex justify-between gap-3 text-sm text-rd-sub">
            <span>Cupón {order.coupon_code}</span>
            <span>−{money(order.discount)}</span>
          </li>
        )}
      </ul>

      {/* Lo primero que tiene que saber el mostrador: si ya se cobró o no. Es informativo, no un botón.
          En un pedido por acordar no se ha cobrado nada: el total solo le sirve al vendedor de referencia. */}
      {acordar ? (
        <p className="m-0 flex items-center justify-between gap-3 text-sm text-rd-sub">
          <span>Referencia del catálogo</span>
          <span className="font-semibold text-rd-ink">{money(order.total)}</span>
        </p>
      ) : (
      <div
        className={cn(
          "flex items-center justify-between gap-3 rounded-[12px] border px-4 py-3",
          pagada ? "border-rd-green/30 bg-rd-green/10" : "border-rd-orangebd bg-rd-warnbg",
        )}
      >
        <span className="flex flex-col">
          <span className={cn("text-[13px] font-bold uppercase tracking-wide", pagada ? "text-[#0f6e52]" : "text-rd-warntx")}>
            {pagada ? "Pagado con tarjeta" : "Cobrar en mostrador"}
          </span>
          <span className={cn("text-xs", pagada ? "text-[#0f6e52]" : "text-rd-warntx")}>
            {pagada ? "Ya se cobró en línea" : "El cliente paga al recoger"}
          </span>
        </span>
        <span className="text-[22px] font-bold">{money(order.total)}</span>
      </div>
      )}

      {order.taken_by && (
        <p className="m-0 text-[13px] text-rd-sub">{acordar ? "Confirmada por" : "Tomada por"} {order.taken_by_name ?? order.taken_by}</p>
      )}
      {error && <p className="m-0 text-[13px] text-destructive">{error}</p>}
      {order.status === "pending" && !acordar && (
        // Correo con nombres guardados: escoger quién lo usa es obligatorio (operador-picker.tsx).
        <button
          type="button"
          disabled={pending || sinOperador}
          onClick={() => run(takeOrder)}
          className="h-[46px] w-full rounded-[10px] bg-rd-navy text-[15px] font-semibold text-white hover:bg-rd-navyh disabled:opacity-60"
        >
          {sinOperador ? "Elige tu nombre para tomar" : "Tomar orden"}
        </button>
      )}
      {canComplete && (
        <button
          type="button"
          disabled={pending}
          onClick={() => run(completeOrder)}
          className="h-[46px] w-full rounded-[10px] bg-rd-green text-[15px] font-semibold text-white hover:bg-rd-green/90 disabled:opacity-60"
        >
          Completar orden
        </button>
      )}
      {acordar && order.status !== "completed" && <Confirmacion order={order} sinOperador={sinOperador} onChanged={onChanged} />}
    </div>
  );
}

function Columna({
  status,
  title,
  desc,
  empty,
  children,
  count,
}: {
  status: Exclude<Order["status"], "cancelled">;
  title: string;
  desc: string;
  empty: string;
  count: number;
  children: ReactNode;
}) {
  return (
    <section className="flex min-w-0 flex-col gap-3 rounded-[16px] bg-rd-col p-4">
      <div className="flex flex-col gap-1 px-1">
        <div className="flex items-center gap-2">
          <span className={cn("h-2.5 w-2.5 rounded-full", STATUS[status].dot)} />
          <h2 className="m-0 text-[17px] font-bold">{title}</h2>
          <span className="rounded-full bg-white px-2 py-0.5 text-xs font-bold">{count}</span>
        </div>
        <p className="m-0 text-[13px] text-rd-sub">{desc}</p>
      </div>
      {count === 0 ? (
        <div className="rounded-[14px] border border-dashed border-rd-input px-4 py-8 text-center text-sm text-rd-sub">{empty}</div>
      ) : (
        children
      )}
    </section>
  );
}

function Paso({ dot, children }: { dot?: string; children: ReactNode }) {
  return (
    <span className="inline-flex items-center gap-1.5 whitespace-nowrap">
      {dot && <span className={cn("h-2 w-2 rounded-full", dot)} />}
      {children}
    </span>
  );
}

// Rediseño 2026-10: tablero en columnas (Nuevas | En proceso) con la franja «Cómo funciona»
// arriba y el filtro de tienda en el encabezado (filtra lo que ya trae la lista, sin otra
// llamada). Lo comparten /admin/ordenes y el empleado en /ordenes.
export function OrdersBoard({ me, isAdmin, sinOperador }: { me: string; isAdmin: boolean; sinOperador: boolean }) {
  const [orders, setOrders] = useState<Order[]>([]);
  const [error, setError] = useState("");
  const [tienda, setTienda] = useState("");

  const refresh = useCallback(() => {
    listOrders()
      .then((data) => {
        setOrders(data);
        setError("");
      })
      .catch((e) => setError(String(e)));
  }, []);

  useEffect(() => {
    refresh();
    // ponytail: polling 5s en vez de SSE/WebSocket — para el tablero de un solo
    // mostrador alcanza. Subir a SSE si un tenant pasa de ~20 empleados a la vez.
    const id = setInterval(refresh, 5000);
    return () => clearInterval(id);
  }, [refresh]);

  const tiendas = Array.from(new Set(orders.map((o) => o.store_name))).sort();
  const visibles = tienda ? orders.filter((o) => o.store_name === tienda) : orders;
  const pending = visibles.filter((o) => o.status === "pending");
  const taken = visibles.filter((o) => o.status === "taken");
  const completed = visibles.filter((o) => o.status === "completed");
  const card = (o: Order) => <OrderCard key={o.id} order={o} me={me} isAdmin={isAdmin} sinOperador={sinOperador} onChanged={refresh} />;

  return (
    <>
      <RdHeader
        title="Órdenes"
        desc="Pedidos que tus clientes armaron en el chat. Tómalos, prepáralos y márcalos como completados cuando se entreguen."
        action={
          tiendas.length > 1 && (
            <select aria-label="Tienda" value={tienda} onChange={(e) => setTienda(e.target.value)} className={cn(rdInput, "!h-11 !w-auto cursor-pointer text-sm")}>
              <option value="">Todas las tiendas</option>
              {tiendas.map((t) => (
                <option key={t} value={t}>{t}</option>
              ))}
            </select>
          )
        }
      />

      <div className={cn(rdCard, "flex flex-wrap items-center gap-x-2 gap-y-1 rounded-[12px] px-4 py-3 text-[13px] text-rd-ink2")}>
        <b className="text-rd-ink">Cómo funciona:</b>
        <Paso dot="bg-rd-orange">Nueva</Paso>
        <span className="text-rd-dis">→ Tomar →</span>
        <Paso dot="bg-rd-blue">En proceso</Paso>
        <span className="text-rd-dis">→ Completar →</span>
        <Paso dot="bg-rd-green">Completada</Paso>
        <span className="text-rd-sub">Completa las órdenes al entregarlas para que cuenten en Analítica.</span>
        {orders.some((o) => o.payment === "acordar") && (
          <span className="w-full text-rd-sub">
            Pedidos en línea: márcale al cliente y confirma la orden. Si no se confirma en 30 minutos, te lo recordamos.
          </span>
        )}
      </div>

      {error && <p className="m-0 text-sm text-destructive">{error}</p>}

      <div className="grid items-start gap-5 [grid-template-columns:repeat(auto-fit,minmax(min(100%,360px),1fr))]">
        <Columna
          status="pending"
          title="Nuevas"
          count={pending.length}
          desc="Nadie las ha tomado. Da clic en «Tomar orden» para empezar a prepararla."
          empty="No hay órdenes nuevas."
        >
          {pending.map(card)}
        </Columna>
        <Columna
          status="taken"
          title="En proceso"
          count={taken.length}
          desc="Alguien la está preparando. Complétala cuando el cliente la recoja y pague."
          empty="Nada en proceso."
        >
          {taken.map(card)}
        </Columna>
      </div>

      {completed.length > 0 && (
        <details className="group">
          <summary className="flex min-h-[44px] cursor-pointer list-none items-center gap-2 text-[15px] font-bold">
            <span className={cn("h-2.5 w-2.5 rounded-full", STATUS.completed.dot)} />
            Completadas hoy
            <span className="rounded-full bg-white px-2 py-0.5 text-xs font-bold">{completed.length}</span>
            <span className="text-sm font-normal text-rd-sub group-open:hidden">· ver</span>
          </summary>
          <div className="mt-3 grid items-start gap-5 [grid-template-columns:repeat(auto-fit,minmax(min(100%,360px),1fr))]">
            {completed.map(card)}
          </div>
        </details>
      )}
    </>
  );
}
