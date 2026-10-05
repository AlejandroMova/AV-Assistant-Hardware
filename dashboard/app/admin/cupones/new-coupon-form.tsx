"use client";

import { useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { createCoupon, type CouponProduct } from "./actions";
import { SkuPicker } from "./sku-picker";

const selectClass =
  "h-9 rounded-md border border-input bg-transparent px-3 py-1 text-sm shadow-sm focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring";

export function NewCouponForm({
  stores,
  products,
}: {
  stores: { id: string; name: string }[];
  products: CouponProduct[];
}) {
  // Form con estado (y no una acción suelta como en /admin/equipo): un código
  // repetido es un error normal del admin, no merece el error boundary.
  const [error, setError] = useState("");
  const [pending, setPending] = useState(false);
  const [storeId, setStoreId] = useState(stores[0]?.id ?? "");
  const [scope, setScope] = useState<"all" | "some">("all");
  const [created, setCreated] = useState(0); // cambia la key del buscador para vaciarlo
  const formRef = useRef<HTMLFormElement>(null);

  async function action(formData: FormData) {
    if (scope === "some" && !formData.get("skus")) {
      setError("Elige al menos un producto");
      return;
    }
    setPending(true);
    const res = await createCoupon(formData);
    setPending(false);
    setError(res.error);
    if (!res.error) {
      formRef.current?.reset();
      setStoreId(stores[0]?.id ?? "");
      setScope("all");
      setCreated((n) => n + 1);
    }
  }

  return (
    <form ref={formRef} action={action} className="grid gap-4">
      <div className="grid gap-4 sm:grid-cols-2">
        <div className="grid gap-1.5">
          <Label htmlFor="store_id">Tienda</Label>
          <select
            id="store_id"
            name="store_id"
            required
            value={storeId}
            onChange={(e) => setStoreId(e.target.value)}
            className={selectClass}
          >
            {stores.map((s) => (
              <option key={s.id} value={s.id}>
                {s.name}
              </option>
            ))}
          </select>
        </div>
        <div className="grid gap-1.5">
          <Label htmlFor="code">Nombre del cupón</Label>
          <Input id="code" name="code" required maxLength={40} placeholder="VERANO10" className="uppercase" />
        </div>
      </div>

      <div className="grid gap-1.5">
        <Label htmlFor="description">Descripción (para quién es)</Label>
        <Input id="description" name="description" maxLength={300} placeholder="Clientes frecuentes de la colonia" />
      </div>

      <div className="grid gap-4 sm:grid-cols-2">
        <div className="grid gap-1.5">
          <Label htmlFor="kind">Tipo de descuento</Label>
          <select id="kind" name="kind" required className={selectClass}>
            <option value="percent">Porcentaje (%)</option>
            <option value="fixed">Cantidad fija ($)</option>
            <option value="per_unit">Por pieza ($ por unidad)</option>
          </select>
        </div>
        <div className="grid gap-1.5">
          <Label htmlFor="value">Cantidad o porcentaje</Label>
          <Input id="value" name="value" type="number" required min="0.01" step="0.01" placeholder="10" />
        </div>
      </div>

      <div className="grid gap-1.5">
        <Label htmlFor="scope">Productos</Label>
        <select
          id="scope"
          name="scope"
          value={scope}
          onChange={(e) => setScope(e.target.value as "all" | "some")}
          className={selectClass}
        >
          <option value="all">Todos los productos</option>
          <option value="some">Solo algunos productos</option>
        </select>
        {scope === "some" && (
          <SkuPicker key={`${storeId}-${created}`} products={products.filter((p) => p.store_id === storeId)} />
        )}
      </div>

      <div>
        <p className="mb-2 text-xs font-semibold uppercase tracking-wider text-muted-foreground">
          Límites (opcionales)
        </p>
        <div className="grid gap-4 sm:grid-cols-3">
          <div className="grid gap-1.5">
            <Label htmlFor="expires_at">Vence el</Label>
            <Input id="expires_at" name="expires_at" type="date" />
          </div>
          <div className="grid gap-1.5">
            <Label htmlFor="max_uses">Máximo de usos</Label>
            <Input id="max_uses" name="max_uses" type="number" min="1" step="1" placeholder="Sin límite" />
          </div>
          <div className="grid gap-1.5">
            <Label htmlFor="min_total">Compra mínima ($)</Label>
            <Input id="min_total" name="min_total" type="number" min="0.01" step="0.01" placeholder="Sin mínimo" />
          </div>
        </div>
      </div>

      {error && <p className="text-sm text-destructive">{error}</p>}
      <Button type="submit" disabled={pending} className="justify-self-start">
        {pending ? "Creando…" : "Crear cupón"}
      </Button>
    </form>
  );
}
