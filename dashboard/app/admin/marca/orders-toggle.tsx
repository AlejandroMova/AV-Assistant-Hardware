"use client";

import { useState, useTransition } from "react";
import { saveStoreOrders } from "./actions";
import type { PaymentStore } from "./netpay-form";

// Carrito y pedidos de una sucursal (029_store_orders.sql): apagado, el chat solo responde
// preguntas. Guarda al cambiar y regresa la casilla si falla, como InvoiceToggle.
export function StoreOrdersRow({ store, tenantId }: { store: PaymentStore; tenantId?: string }) {
  const [enabled, setEnabled] = useState(store.orders_enabled);
  const [error, setError] = useState("");
  const [pending, startTransition] = useTransition();

  function save(next: boolean) {
    setEnabled(next);
    setError("");
    startTransition(async () => {
      const r = await saveStoreOrders(store.id, next, tenantId);
      if (!r.ok) {
        setEnabled(!next);
        setError(r.message);
      }
    });
  }

  return (
    <div className="flex flex-wrap items-center gap-x-6 gap-y-2 border-b border-border py-3 text-sm last:border-b-0">
      <span className="min-w-40 font-medium text-foreground">{store.name}</span>
      <label className="flex items-center gap-2">
        <input type="checkbox" checked={enabled} disabled={pending} onChange={(e) => save(e.target.checked)} />
        Carrito y pedidos
      </label>
      {error && <span className="text-destructive">{error}</span>}
    </div>
  );
}
