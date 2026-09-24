"use client";

import { useEffect, useState, useTransition } from "react";
import { Trash2 } from "lucide-react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Button } from "@/components/ui/button";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { deleteFicha, listFichas, type Ficha } from "./fichas-actions";

// M-facts: revisa y corrige lo que agent.guardar_ficha investigó en internet
// por sku+clave -- selector de tienda (un tenant puede tener varias) + buscador
// + tabla con link a la fuente y borrar. Mismo <select> de control que
// admin/analitica/view.tsx (Radix Select no expone onChange/value así).
const fieldClass =
  "h-9 rounded-md border border-input bg-transparent px-3 py-1 text-sm shadow-sm focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring";

export function FichasView({ stores }: { stores: { id: string; name: string }[] }) {
  const [storeId, setStoreId] = useState(stores[0]?.id ?? "");
  const [q, setQ] = useState("");
  const [fichas, setFichas] = useState<Ficha[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [pending, startTransition] = useTransition();

  useEffect(() => {
    if (!storeId) return;
    let vigente = true;
    setLoading(true);
    setError("");
    listFichas(storeId, q)
      .then((r) => vigente && setFichas(r))
      .catch((e) => vigente && setError(String(e)))
      .finally(() => vigente && setLoading(false));
    return () => {
      vigente = false; // evita pisar el resultado con uno de un storeId/q ya viejo
    };
  }, [storeId, q]);

  function borrar(sku: string, clave: string) {
    startTransition(async () => {
      await deleteFicha(storeId, sku, clave);
      setFichas((prev) => prev.filter((f) => !(f.sku === sku && f.clave === clave)));
    });
  }

  if (!stores.length) return null;

  return (
    <Card className="mt-6">
      <CardHeader>
        <CardTitle className="text-base">Fichas del asistente</CardTitle>
      </CardHeader>
      <CardContent>
        <div className="mb-4 flex flex-wrap gap-2">
          <select
            className={fieldClass}
            value={storeId}
            onChange={(e) => setStoreId(e.target.value)}
            aria-label="Tienda"
          >
            {stores.map((s) => (
              <option key={s.id} value={s.id}>
                {s.name}
              </option>
            ))}
          </select>
          <Input
            className="h-9 max-w-xs"
            placeholder="Buscar por sku, dato o valor…"
            value={q}
            onChange={(e) => setQ(e.target.value)}
          />
        </div>

        {error && <p className="text-sm text-destructive">{error}</p>}
        {!error && loading && <p className="text-sm text-muted-foreground">Cargando…</p>}
        {!error && !loading && fichas.length === 0 && (
          <p className="text-sm text-muted-foreground">Sin fichas investigadas todavía para esta tienda.</p>
        )}
        {!error && !loading && fichas.length > 0 && (
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Producto</TableHead>
                <TableHead>Dato</TableHead>
                <TableHead>Valor</TableHead>
                <TableHead>Fuente</TableHead>
                <TableHead>Actualizado</TableHead>
                <TableHead />
              </TableRow>
            </TableHeader>
            <TableBody>
              {fichas.map((f) => (
                <TableRow key={`${f.sku}-${f.clave}`}>
                  <TableCell className="text-xs">
                    <div>{f.nombre ?? f.sku}</div>
                    <div className="font-mono text-muted-foreground">{f.sku}</div>
                  </TableCell>
                  <TableCell className="font-mono text-xs">{f.clave}</TableCell>
                  <TableCell className="max-w-xs truncate text-sm" title={f.valor}>
                    {f.valor}
                  </TableCell>
                  <TableCell>
                    <a
                      href={f.fuente}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="text-primary underline-offset-4 hover:underline"
                    >
                      ver fuente
                    </a>
                  </TableCell>
                  <TableCell className="text-xs text-muted-foreground">
                    {new Date(f.updated_at).toLocaleDateString("es-MX")}
                  </TableCell>
                  <TableCell>
                    <Button
                      variant="ghost"
                      size="icon"
                      disabled={pending}
                      onClick={() => borrar(f.sku, f.clave)}
                      aria-label="Borrar ficha"
                    >
                      <Trash2 className="h-4 w-4" />
                    </Button>
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        )}
      </CardContent>
    </Card>
  );
}
