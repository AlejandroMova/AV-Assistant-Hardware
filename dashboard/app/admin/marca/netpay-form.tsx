"use client";

import { useState, useTransition } from "react";
import { CreditCard } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { removeNetPayKey, saveNetPayKey, savePaymentProvider, type NetPayResult } from "./actions";

// M14 — con qué proveedor se cobran los links de pago. Cada proveedor trae su propio
// formulario de llave abajo (hoy solo NetPay); agregar uno = una opción más aquí.
export function PaymentProviderSelect({
  value,
  options,
  tenantId,
}: {
  value: string;
  options: { id: string; name: string }[];
  tenantId?: string;
}) {
  const [provider, setProvider] = useState(value);
  const [error, setError] = useState("");
  const [pending, startTransition] = useTransition();
  return (
    <div className="flex flex-wrap items-center gap-3 text-sm">
      <Label htmlFor="payment-provider" className="font-normal text-muted-foreground">Proveedor de pago</Label>
      <select
        id="payment-provider"
        value={provider}
        disabled={pending}
        onChange={(e) => {
          const nuevo = e.target.value;
          setProvider(nuevo);
          setError("");
          startTransition(async () => {
            const r = await savePaymentProvider(nuevo, tenantId);
            if (!r.ok) setError(r.message);
          });
        }}
        className="h-9 rounded-md border border-input bg-transparent px-3 py-1 text-sm shadow-sm"
      >
        {options.map((o) => (
          <option key={o.id} value={o.id}>{o.name}</option>
        ))}
      </select>
      {error && <span className="text-destructive">{error}</span>}
    </div>
  );
}

// Pagar con link (NetPay): UNA llave por tenant, para el chat de todas sus sucursales
// (una cadena cobra con una sola cuenta NetPay). La pega el admin o el superadmin
// (tenantId presente = /superadmin/[tid]/marca) y no se vuelve a mostrar: solo sus
// últimos 4 caracteres.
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
    <Card>
      <CardHeader className="flex-row items-center justify-between space-y-0 pb-3">
        <CardTitle className="flex items-center gap-2 text-base">
          <CreditCard className="h-4 w-4 text-muted-foreground" /> Cuenta NetPay
        </CardTitle>
        <Badge variant={hint ? "success" : "secondary"}>{hint ? `Conectada …${hint}` : "Sin conectar"}</Badge>
      </CardHeader>
      <CardContent>
        <form
          className="grid gap-3"
          onSubmit={(e) => {
            e.preventDefault();
            run(
              () => saveNetPayKey(key, tenantId),
              "Guardada. El botón «Pagar ahora con tarjeta» aparece en el chat de todas tus sucursales en aproximadamente un minuto.",
            );
          }}
        >
          <div className="grid gap-1.5">
            <Label htmlFor="netpay-key" className="font-normal text-muted-foreground">
              {hint ? "Cambiar la llave privada de NetPay" : "Llave privada de NetPay (sk_netpay_…)"}
            </Label>
            <Input
              id="netpay-key"
              type="password"
              autoComplete="off"
              required
              value={key}
              onChange={(e) => setKey(e.target.value)}
              placeholder="sk_netpay_..."
              className="font-mono text-xs"
            />
            <p className="text-xs text-muted-foreground">
              Vale para todas tus sucursales. Está en Spin Negocios Manager → Developers. El dinero llega directo a tu
              cuenta NetPay.
            </p>
          </div>
          <div className="flex gap-2">
            <Button type="submit" disabled={pending || !key.trim()}>
              {pending ? "Guardando…" : "Guardar"}
            </Button>
            {hint && (
              <Button
                type="button"
                variant="outline"
                disabled={pending}
                onClick={() =>
                  run(() => removeNetPayKey(tenantId), "Quitada. El chat solo ofrecerá pagar en mostrador.")
                }
              >
                Quitar
              </Button>
            )}
          </div>
          {msg && <p className={`text-sm ${msg.ok ? "text-success-700" : "text-destructive"}`}>{msg.text}</p>}
        </form>
      </CardContent>
    </Card>
  );
}
