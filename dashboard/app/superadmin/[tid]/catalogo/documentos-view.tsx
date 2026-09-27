"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import {
  asignarDocumentos,
  documentosDeTienda,
  type Documento,
} from "@/app/superadmin/documentos/actions";

// M13 — qué fichas técnicas (PDF) usa cada tienda. Mismo <select> de tienda que
// FichasView; checkboxes nativos agrupados por marca, con "todas" por marca
// (Retex sola trae ~20). Tarda hasta 60s en llegar al chat (caché de la tienda).
const fieldClass =
  "h-9 rounded-md border border-input bg-transparent px-3 py-1 text-sm shadow-sm focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring";

export function DocumentosTiendaView({
  stores,
  documentos,
}: {
  stores: { id: string; name: string }[];
  documentos: Documento[];
}) {
  const [storeId, setStoreId] = useState(stores[0]?.id ?? "");
  const [elegidos, setElegidos] = useState<Set<string>>(new Set());
  const [guardado, setGuardado] = useState<Set<string>>(new Set());
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!storeId) return;
    let vigente = true;
    setError("");
    documentosDeTienda(storeId)
      .then((ids) => {
        if (!vigente) return;
        setElegidos(new Set(ids));
        setGuardado(new Set(ids));
      })
      .catch((e) => vigente && setError(String(e)));
    return () => {
      vigente = false;
    };
  }, [storeId]);

  if (!stores.length) return null;
  const marcas = Array.from(new Set(documentos.map((d) => d.marca)));
  const cambios =
    elegidos.size !== guardado.size || Array.from(elegidos).some((id) => !guardado.has(id));

  function cambiar(ids: string[], si: boolean) {
    const nuevo = new Set(elegidos);
    ids.forEach((id) => (si ? nuevo.add(id) : nuevo.delete(id)));
    setElegidos(nuevo);
  }

  async function guardar() {
    setBusy(true);
    setError("");
    try {
      const ids = await asignarDocumentos(storeId, Array.from(elegidos));
      setElegidos(new Set(ids));
      setGuardado(new Set(ids));
    } catch (e) {
      setError(String(e));
    }
    setBusy(false);
  }

  return (
    <Card className="mt-6">
      <CardHeader>
        <CardTitle className="text-base">Fichas técnicas (PDF)</CardTitle>
      </CardHeader>
      <CardContent>
        <div className="mb-4 flex flex-wrap items-center gap-3">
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
          <span className="text-sm text-muted-foreground">
            {elegidos.size} de {documentos.length} fichas
          </span>
        </div>

        {error && <p className="mb-3 text-sm text-destructive">{error}</p>}
        {documentos.length === 0 && (
          <p className="text-sm text-muted-foreground">
            No hay fichas todavía.{" "}
            <Link href="/superadmin/documentos" className="text-primary hover:underline">
              Súbelas aquí
            </Link>
            .
          </p>
        )}

        {marcas.map((m) => {
          const deMarca = documentos.filter((d) => d.marca === m);
          const todas = deMarca.every((d) => elegidos.has(d.id));
          return (
            <fieldset key={m} className="mb-4">
              <legend className="mb-1.5 flex items-center gap-2 text-[10px] font-semibold uppercase tracking-wider text-muted-foreground">
                <input
                  type="checkbox"
                  className="h-4 w-4 accent-primary"
                  checked={todas}
                  onChange={(e) => cambiar(deMarca.map((d) => d.id), e.target.checked)}
                  aria-label={`Todas las de ${m}`}
                />
                {m}
              </legend>
              <div className="grid gap-1.5 pl-6 sm:grid-cols-2">
                {deMarca.map((d) => (
                  <label key={d.id} className="flex items-center gap-2 text-sm text-foreground">
                    <input
                      type="checkbox"
                      className="h-4 w-4 accent-primary"
                      checked={elegidos.has(d.id)}
                      onChange={(e) => cambiar([d.id], e.target.checked)}
                    />
                    {d.titulo}
                  </label>
                ))}
              </div>
            </fieldset>
          );
        })}

        {documentos.length > 0 && (
          <Button onClick={guardar} disabled={busy || !cambios}>
            {busy ? "Guardando…" : "Guardar"}
          </Button>
        )}
      </CardContent>
    </Card>
  );
}
