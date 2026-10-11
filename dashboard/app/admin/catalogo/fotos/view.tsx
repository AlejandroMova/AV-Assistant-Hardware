"use client";

import Link from "next/link";
import { useRef, useState } from "react";
import { ImageOff } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { quitarFoto, subirFoto, type Fotos, type Foto } from "./actions";

// Pura presentación sobre la lista: /admin/catalogo/fotos y /superadmin/[tid]/catalogo/fotos
// la reusan, cada una con su fetch (mismo patrón que CatalogoView). El buscador es un <form>
// GET a la misma página: q, todos y offset viven en la URL.
const POR_PAGINA = 50; // catalog_routes.FOTOS_POR_PAGINA

export function FotosView({
  data, q, todos, offset, tenantId,
}: { data: Fotos; q: string; todos: boolean; offset: number; tenantId?: string }) {
  const pagina = (o: number) => {
    const p = new URLSearchParams();
    if (q) p.set("q", q);
    if (todos) p.set("todos", "1");
    if (o) p.set("offset", String(o));
    const s = p.toString();
    return s ? `?${s}` : "?";
  };

  return (
    <div className="flex flex-col gap-4">
      <p className="text-sm text-muted-foreground">
        Si un producto muestra una foto que no es la suya, quítala o sube la correcta. El cambio vale para todas tus
        sucursales y tarda hasta un minuto en verse en el chat.
      </p>
      <form method="get" className="flex flex-wrap items-center gap-3">
        <Input name="q" defaultValue={q} placeholder="Buscar por nombre o SKU" className="max-w-xs" />
        <label className="flex items-center gap-2 text-sm text-muted-foreground">
          <input type="checkbox" name="todos" value="1" defaultChecked={todos} />
          Incluir productos sin foto
        </label>
        <Button type="submit" variant="outline">Buscar</Button>
      </form>

      {data.items.length === 0 ? (
        <p className="text-sm text-muted-foreground">No hay productos{q ? ` que coincidan con «${q}»` : " con foto"}.</p>
      ) : (
        <div className="flex flex-col gap-3">
          {data.items.map((f) => <FotoRow key={f.sku} foto={f} tenantId={tenantId} />)}
        </div>
      )}

      <div className="flex gap-3">
        {offset > 0 && (
          <Link href={pagina(Math.max(0, offset - POR_PAGINA))} className="text-sm text-primary hover:underline">← Anteriores</Link>
        )}
        {data.more && (
          <Link href={pagina(offset + data.items.length)} className="text-sm text-primary hover:underline">Siguientes →</Link>
        )}
      </div>
    </div>
  );
}

function FotoRow({ foto, tenantId }: { foto: Foto; tenantId?: string }) {
  const [image, setImage] = useState(foto.image);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const fileRef = useRef<HTMLInputElement>(null);

  async function quitar() {
    setBusy(true);
    setError("");
    try {
      await quitarFoto(foto.sku, tenantId);
      setImage(null);
    } catch (e) {
      setError(String(e));
    }
    setBusy(false);
  }

  async function subir(f: File | null | undefined) {
    if (!f) return;
    setBusy(true);
    setError("");
    const fd = new FormData();
    fd.set("file", f);
    const r = await subirFoto(foto.sku, fd, tenantId);
    setBusy(false);
    if (r.error) setError(r.error);
    else if (r.url) setImage(r.url);
    if (fileRef.current) fileRef.current.value = "";
  }

  return (
    <Card>
      <CardContent className="flex items-center gap-4 p-4">
        <div className="flex h-20 w-20 shrink-0 items-center justify-center overflow-hidden rounded-lg bg-accent">
          {image ? (
            // eslint-disable-next-line @next/next/no-img-element
            <img src={image} alt="" className="h-full w-full object-contain" />
          ) : (
            <ImageOff className="h-6 w-6 text-muted-foreground" aria-label="Sin foto" />
          )}
        </div>
        <div className="min-w-0 flex-1">
          <p className="truncate text-sm font-medium text-foreground">{foto.name}</p>
          <p className="text-xs text-muted-foreground">
            SKU {foto.sku}{foto.brand ? ` · ${foto.brand}` : " · sin marca"}{image ? "" : " · sin foto"}
          </p>
          {error && <p className="mt-1 text-xs text-destructive">{error}</p>}
        </div>
        <div className="flex shrink-0 flex-col items-end gap-2 sm:flex-row sm:items-center">
          {image && (
            <Button variant="outline" size="sm" onClick={() => void quitar()} disabled={busy}>Quitar foto</Button>
          )}
          <input ref={fileRef} type="file" accept="image/png,image/jpeg,image/webp" className="hidden"
            onChange={(e) => void subir(e.target.files?.[0])} />
          <Button variant="outline" size="sm" onClick={() => fileRef.current?.click()} disabled={busy}>
            {busy ? "Guardando…" : "Subir foto"}
          </Button>
        </div>
      </CardContent>
    </Card>
  );
}
