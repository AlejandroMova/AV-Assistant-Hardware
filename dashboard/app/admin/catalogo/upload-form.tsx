"use client";

import { useRef, useState } from "react";
import { UploadCloud } from "lucide-react";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { commitCatalog, previewCatalog, type UploadResult } from "./actions";

const SAMPLE_COLS = ["sku", "name", "category", "brand", "price", "stock", "unit"] as const;

// Los textos de esta capa (botón, dropzone, preview) tienen prop de idioma —
// los WARNINGS/ERRORS que vienen del backend (agent.parse_catalog,
// catalog_routes._normalize) siguen en español pase lo que pase: son texto de
// dominio generado por el servidor, no de esta pantalla, y traducirlos es un
// cambio al cerebro (CLAUDE.md) fuera del alcance de este componente.
const LABELS = {
  es: { drop: "Arrastra un CSV aquí o haz clic para elegirlo", processing: "Procesando…",
        untouched: "El catálogo anterior no se tocó.", preview: (n?: number) => `Vista previa (${n} productos en total):`,
        confirm: "Confirmar y reemplazar catálogo", loaded: (n?: number) => `${n} productos cargados.` },
  en: { drop: "Drag a CSV here or click to choose one", processing: "Processing…",
        untouched: "The previous catalog was not touched.", preview: (n?: number) => `Preview (${n} products total):`,
        confirm: "Confirm and replace catalog", loaded: (n?: number) => `${n} products loaded.` },
};

export function UploadForm({ storeId, lang = "es" }: { storeId: string; lang?: "es" | "en" }) {
  const t = LABELS[lang];
  const [file, setFile] = useState<File | null>(null);
  const [result, setResult] = useState<UploadResult | null>(null);
  const [done, setDone] = useState("");
  const [busy, setBusy] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);

  function fd(f: File) {
    const d = new FormData();
    d.set("file", f);
    return d;
  }

  async function pick(f: File | null | undefined) {
    setFile(f ?? null);
    setResult(null);
    setDone("");
    if (!f) return;
    setBusy(true);
    setResult(await previewCatalog(storeId, fd(f)));
    setBusy(false);
  }

  async function confirm() {
    if (!file) return;
    setBusy(true);
    const r = await commitCatalog(storeId, fd(file));
    setResult(r);
    if (r.status < 400) {
      setDone(t.loaded(r.item_count));
      setFile(null);
      if (inputRef.current) inputRef.current.value = "";
    }
    setBusy(false);
  }

  const errors = result?.errors ?? [];
  const warnings = result?.warnings ?? [];
  const sample = result?.sample ?? [];

  return (
    <div className="mt-3">
      <div
        className="flex cursor-pointer flex-col items-center gap-2 rounded-lg border-2 border-dashed border-border bg-muted/50 px-5 py-6 text-center transition-colors hover:border-accent-500/50 hover:bg-primary/10"
        onClick={() => inputRef.current?.click()}
        onDragOver={(e) => e.preventDefault()}
        onDrop={(e) => {
          e.preventDefault();
          void pick(e.dataTransfer.files?.[0]);
        }}
      >
        <input
          ref={inputRef}
          type="file"
          accept=".csv,text/csv"
          className="hidden"
          onChange={(e) => void pick(e.target.files?.[0])}
        />
        <UploadCloud className="h-5 w-5 text-primary" />
        <span className="text-sm">
          {file ? <b>{file.name}</b> : t.drop}
        </span>
      </div>

      {busy && <p className="mt-2 text-sm text-muted-foreground">{t.processing}</p>}
      {done && <p className="mt-2 text-sm font-medium text-success-500">{done}</p>}

      {errors.length > 0 && (
        <ul className="mt-2 list-disc space-y-1 pl-5 text-sm text-destructive">
          {errors.map((e) => (
            <li key={e}>{e}</li>
          ))}
          <li className="list-none text-muted-foreground">{t.untouched}</li>
        </ul>
      )}

      {warnings.length > 0 && (
        <ul className="mt-2 list-disc space-y-1 rounded-md border border-warning-200 bg-warning-50 py-2 pl-8 pr-3 text-sm text-warning-800">
          {warnings.map((w) => (
            <li key={w}>{w}</li>
          ))}
        </ul>
      )}

      {sample.length > 0 && (
        <>
          <p className="mt-3 text-sm text-muted-foreground">{t.preview(result?.item_count)}</p>
          <div className="mt-1 overflow-x-auto rounded-lg border">
            <Table>
              <TableHeader>
                <TableRow>
                  {SAMPLE_COLS.map((c) => (
                    <TableHead key={c}>{c}</TableHead>
                  ))}
                </TableRow>
              </TableHeader>
              <TableBody>
                {sample.map((r, i) => (
                  <TableRow key={i}>
                    {SAMPLE_COLS.map((c) => (
                      <TableCell key={c} className={cn(c === "sku" && "font-mono text-xs")}>
                        {r[c] === null || r[c] === undefined ? "—" : String(r[c])}
                      </TableCell>
                    ))}
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </div>
        </>
      )}

      {file && result?.dry_run && errors.length === 0 && (
        <Button onClick={() => void confirm()} disabled={busy} className="mt-3">
          {t.confirm}
        </Button>
      )}
    </div>
  );
}
