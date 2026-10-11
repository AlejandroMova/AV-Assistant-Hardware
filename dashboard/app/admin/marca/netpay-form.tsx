"use client";

import { useState, useTransition } from "react";
import { RdField, RdMsg, RdSwitch, rdBtn, rdBtnSecondary, rdInput } from "@/components/rd";
import { removeNetPayKey, saveNetPayKey, saveStorePayment, type NetPayResult } from "./actions";

export type PaymentStore = {
  id: string;
  name: string;
  kind: string;
  payment_link: boolean;
  payment_provider: string;
  orders_enabled: boolean; // carrito y pedidos desde el chat (029), en Tiendas y en línea
};

// Una fila por sucursal (su QR) y otra por el en línea: prender/apagar «Pagar con tarjeta» y
// elegir proveedor. Guarda al cambiar. La llave va aparte (NetPayForm), una por cuenta.
// Rediseño 2026-10: vive en Pagos y facturas (antes en Marca).
export function StorePaymentRow({
  store,
  options,
  tenantId,
}: {
  store: PaymentStore;
  options: { id: string; name: string }[];
  tenantId?: string;
}) {
  const [enabled, setEnabled] = useState(store.payment_link);
  const [provider, setProvider] = useState(store.payment_provider);
  const [error, setError] = useState("");
  const [pending, startTransition] = useTransition();
  const name = store.kind === "online" ? "Chat en línea" : store.name;

  function save(nextEnabled: boolean, nextProvider: string) {
    setEnabled(nextEnabled);
    setProvider(nextProvider);
    setError("");
    startTransition(async () => {
      const r = await saveStorePayment(store.id, nextEnabled, nextProvider, tenantId);
      if (!r.ok) setError(r.message);
    });
  }

  return (
    <div className="flex flex-col gap-1 border-b border-rd-div py-3 last:border-b-0">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <span className="min-w-0 text-[15px] font-semibold">{name}</span>
        <div className="flex items-center gap-3">
          <select
            value={provider}
            disabled={pending}
            onChange={(e) => save(enabled, e.target.value)}
            aria-label={`Proveedor de ${name}`}
            className={`${rdInput} !h-11 !w-auto cursor-pointer`}
          >
            {options.map((o) => (
              <option key={o.id} value={o.id}>{o.name}</option>
            ))}
          </select>
          <RdSwitch checked={enabled} onChange={(v) => save(v, provider)} disabled={pending} label={`Pagar con tarjeta en ${name}`} />
        </div>
      </div>
      {error && <p className="m-0 text-[13px] text-destructive">{error}</p>}
    </div>
  );
}

// Pagar con link (NetPay): UNA llave por tenant, para todas sus sucursales y el en línea (una
// cadena cobra con una sola cuenta NetPay); cada una se prende en StorePaymentRow. La pega el
// admin o el superadmin (tenantId presente = /superadmin/[tid]/pagos) y no se vuelve a
// mostrar: solo sus últimos 4 caracteres.
export function NetPayForm({ initialHint, tenantId }: { initialHint: string | null; tenantId?: string }) {
  const [hint, setHint] = useState(initialHint);
  const [key, setKey] = useState("");
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [pending, startTransition] = useTransition();

  function run(action: () => Promise<NetPayResult>, okText: string) {
    setMsg(null);
    startTransition(async () => {
      const r = await action();
      if (r.ok) {
        setHint(r.hint);
        setKey("");
        setMsg({ ok: true, text: okText });
      } else {
        setMsg({ ok: false, text: r.message });
      }
    });
  }

  return (
    <form
      className="flex flex-col gap-[22px]"
      onSubmit={(e) => {
        e.preventDefault();
        run(
          () => saveNetPayKey(key, tenantId),
          "Guardada. El botón «Pagar ahora con tarjeta» aparece en aproximadamente un minuto donde tengas el pago con tarjeta prendido.",
        );
      }}
    >
      <span className={`inline-flex items-center gap-2 text-sm font-semibold ${hint ? "text-rd-green" : "text-rd-warntx"}`}>
        <span className={`h-2 w-2 rounded-full ${hint ? "bg-rd-green" : "bg-[#c9821a]"}`} />
        {hint ? `Conectada · termina en …${hint}` : "Sin conectar"}
      </span>
      <RdField
        label={hint ? "Cambiar la llave privada" : "Llave privada"}
        htmlFor="netpay-key"
        hint="Está en Spin Negocios Manager → Developers. Vale para todas tus sucursales y el chat en línea. El dinero llega directo a tu cuenta NetPay."
      >
        <input
          id="netpay-key"
          type="password"
          autoComplete="off"
          required
          value={key}
          onChange={(e) => setKey(e.target.value)}
          placeholder="sk_netpay_…"
          className={`${rdInput} font-rdmono text-sm`}
        />
      </RdField>
      <div className="flex flex-wrap items-center justify-end gap-3">
        <RdMsg msg={msg} />
        {hint && (
          <button
            type="button"
            disabled={pending}
            onClick={() => run(() => removeNetPayKey(tenantId), "Quitada. El chat solo ofrecerá pagar en mostrador.")}
            className={rdBtnSecondary}
          >
            Quitar
          </button>
        )}
        <button type="submit" disabled={pending || !key.trim()} className={rdBtn}>
          {pending ? "Guardando…" : hint ? "Guardar" : "Conectar"}
        </button>
      </div>
    </form>
  );
}
