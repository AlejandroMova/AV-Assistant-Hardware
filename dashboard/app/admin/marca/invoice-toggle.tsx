"use client";

import { useState, useTransition } from "react";
import { RdSwitch, RdSwitchRow } from "@/components/rd";
import { saveInvoice } from "./actions";

// Factura en el carrito del chat (027_factura.sql): prendida, el carrito de todas las sucursales
// y del en línea pregunta «¿Necesitas factura?». Guarda al cambiar, como StorePaymentRow.
// Rediseño 2026-10: vive en Pagos y facturas (antes en Marca).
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
    <div className="flex flex-col gap-2">
      <RdSwitchRow
        title="Pedir factura en el chat"
        desc="El cliente sube su constancia de situación fiscal y elige el uso de CFDI desde el carrito. Lo ves en la orden, en «Requiere factura»."
      >
        <RdSwitch checked={enabled} onChange={save} disabled={pending} label="Pedir factura en el chat" />
      </RdSwitchRow>
      {error && <p className="m-0 text-[13px] text-destructive">{error}</p>}
    </div>
  );
}
