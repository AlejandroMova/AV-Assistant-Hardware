"use client";

import { useState } from "react";
import { FileText } from "lucide-react";
import { descargarConstancia, type Order } from "./orders-actions";

// Datos de factura de una orden (027_factura.sql): contacto, uso de CFDI y la constancia para
// descargar. Lo usan el tablero de mostrador (orders-board) y Pedidos en línea (online-orders,
// que ya muestra el contacto arriba: `contacto={false}`).
export function FacturaInfo({ order, contacto = true }: { order: Order; contacto?: boolean }) {
  const [error, setError] = useState("");
  const [bajando, setBajando] = useState<string | null>(null);
  const c = order.customer;
  const archivos = order.invoice_files ?? [];

  async function bajar(f: Order["invoice_files"][number]) {
    setError("");
    setBajando(f.id);
    try {
      const { base64, filename } = await descargarConstancia(order.id, f.id);
      const bytes = Uint8Array.from(atob(base64), (ch) => ch.charCodeAt(0));
      const url = URL.createObjectURL(new Blob([bytes], { type: f.content_type }));
      const a = document.createElement("a");
      a.href = url;
      a.download = filename ?? f.name;
      a.click();
      URL.revokeObjectURL(url);
    } catch {
      setError("No se pudo descargar la constancia");
    } finally {
      setBajando(null);
    }
  }

  // Pedido en línea de antes de que se pudiera subir la constancia: solo la casilla.
  if (!order.cfdi_use && archivos.length === 0) {
    return <p className="text-sm text-muted-foreground">Sin datos fiscales: contáctalo para pedírselos.</p>;
  }

  return (
    <div className="space-y-1 rounded-md border border-border bg-muted/40 p-3 text-sm">
      {contacto && c && (
        <>
          <p className="font-semibold">{c.nombre}</p>
          <p>
            <a className="text-primary hover:underline" href={`tel:${c.telefono}`}>{c.telefono}</a>
          </p>
          <p>
            <a className="break-all text-primary hover:underline" href={`mailto:${c.correo}`}>{c.correo}</a>
          </p>
        </>
      )}
      <p>
        <span className="text-muted-foreground">Uso de CFDI: </span>
        {order.cfdi_use ?? "—"}
      </p>
      <p className="pt-1 text-muted-foreground">Constancia de situación fiscal:</p>
      <ul className="space-y-1">
        {archivos.map((f) => (
          <li key={f.id}>
            <button
              type="button"
              className="flex items-center gap-1.5 text-left text-primary hover:underline disabled:opacity-50"
              disabled={bajando !== null}
              onClick={() => void bajar(f)}
            >
              <FileText className="h-4 w-4 shrink-0" />
              <span className="break-all">{bajando === f.id ? "Descargando…" : f.name}</span>
            </button>
          </li>
        ))}
      </ul>
      {error && <p className="text-xs text-destructive">{error}</p>}
    </div>
  );
}
