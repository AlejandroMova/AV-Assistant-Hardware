"use client";

import { Fragment, useCallback, useEffect, useState, useTransition } from "react";
import { Download, FileText, Store, Truck } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import {
  exportOnlineOrders,
  listOnlineOrders,
  shipOrder,
  takeOrder,
  completeOrder,
  type OnlineOrder,
} from "./orders-actions";
import { FacturaInfo } from "./factura-info";
import { Confirmacion } from "./confirmacion";

// M14 — Pedidos del asistente en línea. Lo usan /admin/en-linea y /ordenes/en-linea
// (empleados). Lo que tiene que quedar clarísimo de un vistazo: si se ENVÍA o se RECOGE,
// y si ya está PAGADO o se cobra al recoger. Los de link sin pagar no llegan aquí
// (GET /api/orders/online los filtra): no se prepara nada que no esté pagado.

function money(n: number) {
  return `$${Number(n).toLocaleString("es-MX", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

function isoDay(d: Date) {
  return d.toISOString().slice(0, 10);
}

function fechaCorta(iso: string) {
  return new Date(iso + "T12:00:00").toLocaleDateString("es-MX", { weekday: "short", day: "numeric", month: "short" });
}

const ESTADO: Record<OnlineOrder["fulfillment"], Record<OnlineOrder["status"], string>> = {
  recoger: { pending: "Nuevo", taken: "Preparando", completed: "Entregado", cancelled: "Cancelado" },
  envio: { pending: "Nuevo", taken: "Preparando", completed: "Enviado", cancelled: "Cancelado" },
};
const ESTADO_VARIANT = { pending: "warning", taken: "secondary", completed: "success", cancelled: "destructive" } as const;

// Prototipo Américas: el pedido que confirma un vendedor por teléfono.
function etiquetaEstado(o: OnlineOrder) {
  if (o.payment === "acordar" && o.status === "pending") return "Sin confirmar";
  if (o.payment === "acordar" && o.status === "taken") return "Confirmada";
  return ESTADO[o.fulfillment][o.status];
}

function Entrega({ o }: { o: OnlineOrder }) {
  return o.fulfillment === "envio" ? (
    <Badge className="gap-1.5 bg-primary px-2.5 py-1 text-xs font-bold uppercase text-primary-foreground">
      <Truck className="h-3.5 w-3.5" /> Envío
    </Badge>
  ) : (
    <div className="flex flex-col items-start gap-0.5">
      <Badge variant="secondary" className="gap-1.5 px-2.5 py-1 text-xs font-bold uppercase">
        <Store className="h-3.5 w-3.5" /> Recoger
      </Badge>
      <span className="text-xs text-muted-foreground">{o.store_name}</span>
    </div>
  );
}

function Pago({ o }: { o: OnlineOrder }) {
  if (o.payment === "acordar") return <Badge variant="secondary" className="px-2.5 py-1 text-xs font-bold uppercase">Por acordar</Badge>;
  return o.paid_at ? (
    <Badge variant="success" className="px-2.5 py-1 text-xs font-bold uppercase">Pagado</Badge>
  ) : (
    <Badge variant="warning" className="px-2.5 py-1 text-xs font-bold uppercase">Por pagar · en tienda</Badge>
  );
}

function Detalle({ o, me, isAdmin, sinOperador, onChanged }: {
  o: OnlineOrder; me: string; isAdmin: boolean; sinOperador: boolean; onChanged: () => void;
}) {
  const [pending, startTransition] = useTransition();
  const [error, setError] = useState("");
  const [carrier, setCarrier] = useState("");
  const [tracking, setTracking] = useState("");
  const envio = o.fulfillment === "envio";
  const canComplete = o.status === "taken" && (isAdmin || o.taken_by === me);

  function run(action: () => Promise<{ ok: boolean; message?: string }>) {
    setError("");
    startTransition(async () => {
      const r = await action();
      if (r.ok) onChanged();
      else setError(r.message ?? "No se pudo actualizar el pedido");
    });
  }

  const e = o.shipping;
  return (
    <div className="grid gap-6 p-4 text-sm md:grid-cols-3">
      <div className="space-y-1.5">
        <h4 className="font-mono text-xs font-semibold uppercase tracking-wide text-muted-foreground">Productos</h4>
        <ul className="space-y-1">
          {o.lines.map((l) => (
            <li key={l.sku} className="flex justify-between gap-3">
              <span>
                {l.qty} × {l.name} <span className="font-mono text-xs text-muted-foreground">({l.sku})</span>
              </span>
              <span className="shrink-0 text-muted-foreground">{money(l.price * l.qty)}</span>
            </li>
          ))}
        </ul>
        {Number(o.discount) > 0 && (
          <p className="flex justify-between text-muted-foreground">
            <span>Cupón {o.coupon_code}</span>
            <span>−{money(o.discount)}</span>
          </p>
        )}
        {envio && (
          <p className="flex justify-between text-muted-foreground">
            <span>Envío</span>
            <span>{Number(o.shipping_cost) > 0 ? money(o.shipping_cost) : "Gratis"}</span>
          </p>
        )}
        <p className="flex justify-between font-semibold">
          <span>Total</span>
          <span>{money(o.total)}</span>
        </p>
      </div>

      <div className="space-y-1.5">
        <h4 className="font-mono text-xs font-semibold uppercase tracking-wide text-muted-foreground">Cliente</h4>
        {o.customer && (
          <>
            <p className="font-semibold">{o.customer.nombre}</p>
            <p>
              <a className="text-primary hover:underline" href={`tel:${o.customer.telefono}`}>{o.customer.telefono}</a>
            </p>
            <p>
              <a className="text-primary hover:underline" href={`mailto:${o.customer.correo}`}>{o.customer.correo}</a>
            </p>
          </>
        )}
        {o.needs_invoice && (
          <div className="space-y-1.5 pt-1">
            <p className="flex items-center gap-1.5 font-semibold text-warning-800">
              <FileText className="h-4 w-4" /> Requiere factura
            </p>
            <FacturaInfo order={o} contacto={false} />
          </div>
        )}
      </div>

      <div className="space-y-1.5">
        <h4 className="font-mono text-xs font-semibold uppercase tracking-wide text-muted-foreground">
          {envio ? "Enviar a" : "Recoge en"}
        </h4>
        {envio && e ? (
          <>
            <p className="font-semibold">Recibe: {e.recibe}</p>
            <p>
              {e.calle} {e.num_ext}
              {e.num_int ? ` int. ${e.num_int}` : ""}, {e.colonia}
            </p>
            <p>
              CP {e.cp}, {e.municipio}, {e.estado}
            </p>
            {e.referencias && <p className="text-muted-foreground">Referencias: {e.referencias}</p>}
          </>
        ) : (
          <p className="font-semibold">{o.store_name}</p>
        )}
        {o.eta_from && o.eta_to && (
          <p className="text-muted-foreground">
            {envio ? "Llega" : "Listo"} {o.eta_from === o.eta_to ? `el ${fechaCorta(o.eta_from)}` : `del ${fechaCorta(o.eta_from)} al ${fechaCorta(o.eta_to)}`}
          </p>
        )}
        {(o.carrier || o.tracking) && (
          <p>
            {o.carrier} {o.tracking && <span className="font-mono">· guía {o.tracking}</span>}
          </p>
        )}
        {o.taken_by && <p className="text-xs text-muted-foreground">Lo atiende {o.taken_by_name ?? o.taken_by}</p>}
        {o.status === "cancelled" && <p className="font-semibold text-destructive">Cancelado: {o.cancel_reason}</p>}

        <div className="space-y-2 pt-2">
          {error && <p className="text-xs text-destructive">{error}</p>}
          {o.payment === "acordar" && (o.status === "pending" || o.status === "taken") && (
            <Confirmacion order={o} sinOperador={sinOperador} onChanged={onChanged} />
          )}
          {o.status === "pending" && o.payment !== "acordar" && (
            // Correo con nombres guardados: escoger quién lo usa es obligatorio (operador-picker.tsx).
            <Button size="sm" disabled={pending || sinOperador} onClick={() => run(() => takeOrder(o.id))}>
              {sinOperador ? "Elige tu nombre para tomar" : "Tomar pedido"}
            </Button>
          )}
          {canComplete && envio && (
            <div className="space-y-2">
              <div className="flex gap-2">
                <Input placeholder="Paquetería (opcional)" value={carrier} onChange={(ev) => setCarrier(ev.target.value)} maxLength={60} />
                <Input placeholder="Guía (opcional)" value={tracking} onChange={(ev) => setTracking(ev.target.value)} maxLength={80} />
              </div>
              <Button size="sm" disabled={pending} onClick={() => run(() => shipOrder(o.id, carrier.trim(), tracking.trim()))}>
                Marcar enviado
              </Button>
            </div>
          )}
          {canComplete && !envio && (
            <Button size="sm" disabled={pending} onClick={() => run(() => completeOrder(o.id))}>
              Marcar entregado
            </Button>
          )}
        </div>
      </div>
    </div>
  );
}

const selectClass =
  "h-9 rounded-md border border-input bg-transparent px-3 py-1 text-sm shadow-sm focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring";

export function OnlineOrders({ me, isAdmin, sinOperador }: { me: string; isAdmin: boolean; sinOperador: boolean }) {
  const hoy = new Date();
  const [from, setFrom] = useState(isoDay(new Date(hoy.getTime() - 30 * 86400000)));
  const [to, setTo] = useState(isoDay(hoy));
  const [entrega, setEntrega] = useState("todas");
  const [pago, setPago] = useState("todos");
  const [estado, setEstado] = useState("abiertos");
  const [soloFactura, setSoloFactura] = useState(false);
  const [data, setData] = useState<{ timezone: string; orders: OnlineOrder[] }>({ timezone: "America/Mexico_City", orders: [] });
  const [abierto, setAbierto] = useState<string | null>(null);
  const [error, setError] = useState("");
  const [exportando, startExport] = useTransition();

  const refresh = useCallback(() => {
    listOnlineOrders(from, to)
      .then((d) => {
        setData(d);
        setError("");
      })
      .catch((e) => setError(String(e)));
  }, [from, to]);

  useEffect(() => {
    refresh();
    // ponytail: polling como el tablero de mostrador; un pedido en línea no es de segundos.
    const id = setInterval(refresh, 15000);
    return () => clearInterval(id);
  }, [refresh]);

  const pedidos = data.orders.filter(
    (o) =>
      (entrega === "todas" || o.fulfillment === entrega) &&
      (pago === "todos" || (pago === "acordar" ? o.payment === "acordar" : o.payment !== "acordar" && (pago === "pagado") === Boolean(o.paid_at))) &&
      (estado === "todos" || (estado === "abiertos" ? o.status !== "completed" && o.status !== "cancelled" : o.status === estado)) &&
      (!soloFactura || o.needs_invoice),
  );

  function exportar() {
    startExport(async () => {
      try {
        const { base64, filename } = await exportOnlineOrders(from, to);
        const bytes = Uint8Array.from(atob(base64), (c) => c.charCodeAt(0));
        const url = URL.createObjectURL(
          new Blob([bytes], { type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" }),
        );
        const a = document.createElement("a");
        a.href = url;
        a.download = filename ?? "pedidos-en-linea.xlsx";
        a.click();
        URL.revokeObjectURL(url);
      } catch (e) {
        setError(String(e));
      }
    });
  }

  const hora = (iso: string) =>
    new Date(iso).toLocaleString("es-MX", {
      timeZone: data.timezone, day: "numeric", month: "short", hour: "2-digit", minute: "2-digit",
    });

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end gap-3">
        <label className="flex flex-col gap-1 text-xs text-muted-foreground">
          Desde
          <input type="date" value={from} max={to} onChange={(e) => setFrom(e.target.value)} className={selectClass} />
        </label>
        <label className="flex flex-col gap-1 text-xs text-muted-foreground">
          Hasta
          <input type="date" value={to} min={from} onChange={(e) => setTo(e.target.value)} className={selectClass} />
        </label>
        <label className="flex flex-col gap-1 text-xs text-muted-foreground">
          Entrega
          <select value={entrega} onChange={(e) => setEntrega(e.target.value)} className={selectClass}>
            <option value="todas">Todas</option>
            <option value="envio">Envío</option>
            <option value="recoger">Recoger en tienda</option>
          </select>
        </label>
        <label className="flex flex-col gap-1 text-xs text-muted-foreground">
          Pago
          <select value={pago} onChange={(e) => setPago(e.target.value)} className={selectClass}>
            <option value="todos">Todos</option>
            <option value="pagado">Pagados</option>
            <option value="porpagar">Por pagar en tienda</option>
            <option value="acordar">Por acordar</option>
          </select>
        </label>
        <label className="flex flex-col gap-1 text-xs text-muted-foreground">
          Estado
          <select value={estado} onChange={(e) => setEstado(e.target.value)} className={selectClass}>
            <option value="abiertos">Abiertos</option>
            <option value="pending">Nuevos</option>
            <option value="taken">Preparando</option>
            <option value="completed">Enviados / entregados</option>
            <option value="cancelled">Cancelados</option>
            <option value="todos">Todos</option>
          </select>
        </label>
        <label className="flex h-9 items-center gap-2 text-sm">
          <input type="checkbox" checked={soloFactura} onChange={(e) => setSoloFactura(e.target.checked)} />
          Solo con factura
        </label>
        <Button variant="outline" size="sm" className="ml-auto gap-1.5" onClick={exportar} disabled={exportando}>
          <Download className="h-4 w-4" /> {exportando ? "Generando…" : "Exportar Excel"}
        </Button>
      </div>

      {error && <p className="text-sm text-destructive">{error}</p>}

      <div className="overflow-x-auto rounded-lg border">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Folio</TableHead>
              <TableHead>Fecha</TableHead>
              <TableHead>Entrega</TableHead>
              <TableHead>Pago</TableHead>
              <TableHead>Cliente</TableHead>
              <TableHead className="text-right">Total</TableHead>
              <TableHead>Estado</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {pedidos.map((o) => (
              <Fragment key={o.id}>
                <TableRow className="cursor-pointer" onClick={() => setAbierto(abierto === o.id ? null : o.id)}>
                  <TableCell className="font-semibold">#{o.number}</TableCell>
                  <TableCell className="whitespace-nowrap text-muted-foreground">{hora(o.created_at)}</TableCell>
                  <TableCell><Entrega o={o} /></TableCell>
                  <TableCell><Pago o={o} /></TableCell>
                  <TableCell>
                    <span className="block">{o.customer?.nombre}</span>
                    {o.needs_invoice && <Badge variant="warning" className="mt-1 text-[10px] font-bold uppercase">Requiere factura</Badge>}
                  </TableCell>
                  <TableCell className="text-right font-semibold">{money(o.total)}</TableCell>
                  <TableCell>
                    <Badge variant={ESTADO_VARIANT[o.status]}>{etiquetaEstado(o)}</Badge>
                  </TableCell>
                </TableRow>
                {abierto === o.id && (
                  <TableRow className="bg-muted/30 hover:bg-muted/30">
                    <TableCell colSpan={7} className="p-0">
                      <Detalle o={o} me={me} isAdmin={isAdmin} sinOperador={sinOperador} onChanged={refresh} />
                    </TableCell>
                  </TableRow>
                )}
              </Fragment>
            ))}
            {pedidos.length === 0 && (
              <TableRow>
                <TableCell colSpan={7} className="py-8 text-center text-muted-foreground">
                  Sin pedidos con estos filtros.
                </TableCell>
              </TableRow>
            )}
          </TableBody>
        </Table>
      </div>
      <p className="text-xs text-muted-foreground">
        Los pedidos con pago por link aparecen hasta que el pago se confirma. Toca un pedido para ver la dirección,
        los datos del cliente y tomarlo.
      </p>
    </div>
  );
}
