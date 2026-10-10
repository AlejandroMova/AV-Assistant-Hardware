"use client";

import { useState, useTransition } from "react";
import { Card, CardContent } from "@/components/ui/card";
import { saveInvoice } from "./actions";

// Factura en el carrito del chat (027_factura.sql): prendida, el carrito de todas las sucursales
// y del en línea pregunta «¿Necesitas factura?». Guarda al cambiar, como StorePaymentRow.
export function InvoiceToggle({ initial, tenantId }: { initial: boolean; tenantId?: string }) {
  const [enabled, setEnabled] = useState(initial);
  const [error, setError] = useState("");
  const [pending, startTransition] = useTransition();

  function save(next: boolean) {
    setEnabled(next);
    setError("");
    startTransition(async () => {
      const r = await saveInvoice(next, tenantId);
      if (!r.ok) {
        setEnabled(!next);
        setError(r.message);
      }
    });
  }

  return (
    <Card>
      <CardContent className="space-y-2 py-4 text-sm">
        <label className="flex items-center gap-2 font-medium text-foreground">
          <input type="checkbox" checked={enabled} disabled={pending} onChange={(e) => save(e.target.checked)} />
          Pedir factura en el chat (tiendas y en línea)
        </label>
        <p className="text-xs text-muted-foreground">
          El cliente sube su constancia de situación fiscal y elige el uso de CFDI desde el carrito. Lo ves en la
          orden, en «Requiere factura».
        </p>
        {error && <p className="text-destructive">{error}</p>}
      </CardContent>
    </Card>
  );
}
