"use client";

import { useState, useTransition } from "react";
import { CreditCard } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { removeNetPayKey, saveNetPayKey, type StoreProfile } from "./store-profile-actions";

// Pagar con link (NetPay): una Card por tienda, igual que StoreProfileForm. La cuenta
// NetPay es de la ferretería; la llave la pega el admin o el superadmin y no se vuelve
// a mostrar — solo sus últimos 4 caracteres.
export function NetPayForm({ store, paths }: { store: StoreProfile; paths: string[] }) {
  const [hint, setHint] = useState(store.netpay_key_hint ?? null);
  const [key, setKey] = useState("");
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [pending, startTransition] = useTransition();

  function run(action: () => ReturnType<typeof saveNetPayKey>, okText: string) {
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
          <CreditCard className="h-4 w-4 text-muted-foreground" /> {store.name}
        </CardTitle>
        <Badge variant={hint ? "success" : "secondary"}>{hint ? `Conectada …${hint}` : "Sin conectar"}</Badge>
      </CardHeader>
      <CardContent>
        <form
          className="grid gap-3"
          onSubmit={(e) => {
            e.preventDefault();
            run(
              () => saveNetPayKey(store.id, paths, key),
              "Guardada. El botón «Pagar ahora con tarjeta» aparece en el chat en aproximadamente un minuto.",
            );
          }}
        >
          <div className="grid gap-1.5">
            <Label htmlFor={`netpay-${store.id}`} className="font-normal text-muted-foreground">
              {hint ? "Cambiar la llave secreta de NetPay" : "Llave secreta de NetPay (sk_netpay_…)"}
            </Label>
            <Input
              id={`netpay-${store.id}`}
              type="password"
              autoComplete="off"
              required
              value={key}
              onChange={(e) => setKey(e.target.value)}
              placeholder="sk_netpay_..."
              className="font-mono text-xs"
            />
            <p className="text-xs text-muted-foreground">
              En NetPay Manager → Desarrolladores → API Keys → NetPay Checkout. El dinero llega directo a la cuenta
              NetPay de la tienda.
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
                  run(() => removeNetPayKey(store.id, paths), "Quitada. El chat solo ofrecerá pagar en mostrador.")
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
