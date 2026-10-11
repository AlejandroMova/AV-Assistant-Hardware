"use client";

import { useState } from "react";
import { X } from "lucide-react";
import { Input } from "@/components/ui/input";
import type { CouponProduct } from "./actions";

const MAX_OPTIONS = 8;

const money = (n: number | null) =>
  n == null ? "sin precio" : "$" + Number(n).toLocaleString("es-MX", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

// Buscador de SKUs del cupón: al escribir salen los productos cuyo SKU EMPIEZA con
// el texto. Lo elegido viaja en el hidden `skus`, separado por coma. Para limpiarlo
// (otra tienda, cupón creado) el formulario lo vuelve a montar con otra `key`.
// `inputClassName`: Campañas (rediseño 2026-10) le pone su estilo al campo; Cupones no lo pasa.
export function SkuPicker({ products, inputClassName }: { products: CouponProduct[]; inputClassName?: string }) {
  const [text, setText] = useState("");
  const [selected, setSelected] = useState<string[]>([]);

  const q = text.trim().toUpperCase();
  const options = q
    ? products.filter((p) => p.sku.toUpperCase().startsWith(q) && !selected.includes(p.sku)).slice(0, MAX_OPTIONS)
    : [];
  const bySku = new Map(products.map((p) => [p.sku, p]));

  function add(sku: string) {
    setSelected((s) => [...s, sku]);
    setText("");
  }

  return (
    <div className="grid gap-2">
      <input type="hidden" name="skus" value={selected.join(",")} />
      <div className="relative">
        <Input
          value={text}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if (e.key !== "Enter") return;
            e.preventDefault(); // Enter elige, no manda el formulario
            if (options[0]) add(options[0].sku);
          }}
          placeholder="Escribe el SKU…"
          autoComplete="off"
          aria-label="Buscar producto por SKU"
          className={inputClassName}
        />
        {options.length > 0 && (
          <ul className="absolute z-10 mt-1 w-full overflow-hidden rounded-md border bg-popover shadow-md">
            {options.map((p) => (
              <li key={p.sku}>
                <button
                  type="button"
                  onClick={() => add(p.sku)}
                  className="flex w-full items-center gap-3 px-3 py-2 text-left text-sm hover:bg-accent"
                >
                  <span className="font-mono font-semibold">{p.sku}</span>
                  <span className="flex-1 truncate text-muted-foreground">{p.name}</span>
                  <span>{money(p.price)}</span>
                </button>
              </li>
            ))}
          </ul>
        )}
        {q && options.length === 0 && (
          <p className="mt-1 text-xs text-muted-foreground">Ningún SKU empieza con «{text.trim()}».</p>
        )}
      </div>

      {selected.length > 0 && (
        <div className="grid gap-1.5">
          <p className="text-xs text-muted-foreground">
            {selected.length} producto{selected.length === 1 ? "" : "s"} seleccionado{selected.length === 1 ? "" : "s"}
          </p>
          <div className="flex flex-wrap gap-2">
            {selected.map((sku) => (
              <span key={sku} className="inline-flex items-center gap-1.5 rounded-md border bg-secondary px-2 py-1 text-xs">
                <span className="font-mono font-semibold">{sku}</span>
                <span className="max-w-[16rem] truncate text-muted-foreground">{bySku.get(sku)?.name}</span>
                <button
                  type="button"
                  onClick={() => setSelected((s) => s.filter((x) => x !== sku))}
                  aria-label={`Quitar ${sku}`}
                  className="text-muted-foreground hover:text-foreground"
                >
                  <X className="h-3.5 w-3.5" />
                </button>
              </span>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
