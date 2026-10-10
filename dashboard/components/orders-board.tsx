"use client";

import { useCallback, useEffect, useState, useTransition } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { FacturaInfo } from "./factura-info";
import { completeOrder, listOrders, takeOrder, type Order } from "./orders-actions";

function money(n: number) {
  return `$${n.toFixed(2)}`;
}

const STATUS_LABEL: Record<Order["status"], string> = {
  pending: "Nueva",
  taken: "En proceso",
  completed: "Completada",
};

const STATUS_VARIANT: Record<Order["status"], "warning" | "secondary" | "success"> = {
  pending: "warning",
  taken: "secondary",
  completed: "success",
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

  return (
    <Card>
      <CardHeader className="flex-row items-center justify-between space-y-0 pb-2">
        <CardTitle className="flex items-center gap-2 text-lg">
          #{order.number}
          {/* M14: el folio del en línea es aparte del de la sucursal — el badge los distingue. */}
          {order.en_linea && <Badge className="bg-primary text-primary-foreground">En línea</Badge>}
        </CardTitle>
        <Badge variant={STATUS_VARIANT[order.status]}>{STATUS_LABEL[order.status]}</Badge>
      </CardHeader>
      <CardContent className="space-y-2">
        <p className="text-xs text-muted-foreground">
          {order.store_name} ·{" "}
          {new Date(order.created_at).toLocaleTimeString("es-MX", { hour: "2-digit", minute: "2-digit" })}
        </p>
        {order.customer && (
          <p className="text-sm">
            <span className="font-semibold">{order.customer.nombre}</span>
            <span className="text-muted-foreground"> · {order.customer.telefono}</span>
          </p>
        )}
        {order.needs_invoice && (
          // Al picarle se abren los datos de factura y la constancia.
          <button type="button" className="w-full" aria-expanded={verFactura} onClick={() => setVerFactura((v) => !v)}>
            <Badge variant="warning" className="w-full cursor-pointer justify-center py-1 font-bold uppercase">
              Requiere factura · {verFactura ? "ocultar" : "ver datos"}
            </Badge>
          </button>
        )}
        {order.needs_invoice && verFactura && <FacturaInfo order={order} />}
        <ul className="space-y-1.5 text-sm">
          {order.lines.map((l) => (
            <li key={l.sku} className="flex justify-between gap-3">
              <span className="min-w-0">
                <span className="block">
                  {l.qty} × {l.name}
                </span>
                <span className="font-mono text-xs text-muted-foreground">SKU {l.sku}</span>
              </span>
              <span className="shrink-0 text-muted-foreground">{money(l.price * l.qty)}</span>
            </li>
          ))}
        </ul>
        {Number(order.discount) > 0 && (
          <p className="flex justify-between gap-3 text-sm text-muted-foreground">
            <span>Cupón {order.coupon_code}</span>
            <span>−{money(order.discount)}</span>
          </p>
        )}
        <p className="text-right text-sm font-semibold text-foreground">{money(order.total)}</p>
        {/* Lo primero que tiene que saber el mostrador: si ya se cobró o no. */}
        <Badge
          variant={order.payment === "link" ? "success" : "warning"}
          className="w-full justify-center py-1.5 text-sm font-bold uppercase tracking-wide"
        >
          {order.payment === "link" ? "Pagado con tarjeta" : `Cobrar en mostrador · ${money(order.total)}`}
        </Badge>
        {order.taken_by && (
          <p className="text-xs text-muted-foreground">Tomada por {order.taken_by_name ?? order.taken_by}</p>
        )}
        {error && <p className="text-xs text-destructive">{error}</p>}
        {order.status === "pending" && (
          // Correo con nombres guardados: escoger quién lo usa es obligatorio (operador-picker.tsx).
          <Button size="sm" className="w-full" disabled={pending || sinOperador} onClick={() => run(takeOrder)}>
            {sinOperador ? "Elige tu nombre para tomar" : "Tomar"}
          </Button>
        )}
        {canComplete && (
          <Button size="sm" className="w-full" disabled={pending} onClick={() => run(completeOrder)}>
            Completar orden
          </Button>
        )}
      </CardContent>
    </Card>
  );
}

function Section({
  title,
  orders,
  empty,
  me,
  isAdmin,
  sinOperador,
  onChanged,
}: {
  title: string;
  orders: Order[];
  empty: string;
  me: string;
  isAdmin: boolean;
  sinOperador: boolean;
  onChanged: () => void;
}) {
  return (
    <section>
      <h2 className="mb-3 font-mono text-sm font-semibold uppercase tracking-wide text-muted-foreground">
        {title} ({orders.length})
      </h2>
      {orders.length === 0 ? (
        <p className="text-sm text-muted-foreground">{empty}</p>
      ) : (
        <div className="grid gap-4 sm:grid-cols-2">
          {orders.map((o) => (
            <OrderCard key={o.id} order={o} me={me} isAdmin={isAdmin} sinOperador={sinOperador} onChanged={onChanged} />
          ))}
        </div>
      )}
    </section>
  );
}

export function OrdersBoard({ me, isAdmin, sinOperador }: { me: string; isAdmin: boolean; sinOperador: boolean }) {
  const [orders, setOrders] = useState<Order[]>([]);
  const [error, setError] = useState("");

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

  const pending = orders.filter((o) => o.status === "pending");
  const taken = orders.filter((o) => o.status === "taken");
  const completed = orders.filter((o) => o.status === "completed");

  return (
    <div className="space-y-8">
      {error && <p className="text-sm text-destructive">{error}</p>}
      <Section
        title="Nuevas"
        orders={pending}
        empty="Sin órdenes nuevas."
        me={me}
        isAdmin={isAdmin}
        sinOperador={sinOperador}
        onChanged={refresh}
      />
      <Section
        title="En proceso"
        orders={taken}
        empty="Nadie está atendiendo una orden ahora."
        me={me}
        isAdmin={isAdmin}
        sinOperador={sinOperador}
        onChanged={refresh}
      />
      {completed.length > 0 && (
        <details>
          <summary className="cursor-pointer text-sm font-semibold uppercase tracking-wide text-muted-foreground">
            Completadas hoy ({completed.length})
          </summary>
          <div className="mt-3 grid gap-4 sm:grid-cols-2">
            {completed.map((o) => (
              <OrderCard key={o.id} order={o} me={me} isAdmin={isAdmin} sinOperador={sinOperador} onChanged={refresh} />
            ))}
          </div>
        </details>
      )}
    </div>
  );
}
