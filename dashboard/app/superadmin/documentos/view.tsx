"use client";

import { useRef, useState, useTransition } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { Trash2, UploadCloud } from "lucide-react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { borrarDocumento, ticketDeSubida, type Documento, type Extraccion } from "./actions";

// El PDF va del navegador directo al backend con un ticket (ver actions.ts): así no pasa por el
// límite de ~4.5 MB de Vercel. Regresa el JSON de la respuesta o lanza con el detalle del error.
async function alBackend<T>(ruta: string, body: BodyInit, tipo: string): Promise<T> {
  const { url, ticket } = await ticketDeSubida();
  const res = await fetch(`${url}${ruta}`, {
    method: "POST",
    headers: { "X-Upload-Ticket": ticket, "Content-Type": tipo },
    body,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(typeof data?.detail === "string" ? data.detail : `error ${res.status}`);
  return data as T;
}

async function aBase64(f: File): Promise<string> {
  const bytes = new Uint8Array(await f.arrayBuffer());
  let s = "";
  for (let i = 0; i < bytes.length; i += 0x8000) s += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(s);
}

// "1Cisternas y Tanques.pdf" -> "Cisternas y Tanques": los PDFs de Retex vienen numerados.
function tituloDeArchivo(nombre: string) {
  return nombre.replace(/\.pdf$/i, "").replace(/^[\d\s._-]+/, "").trim();
}

// Una fila por archivo cuando se suben varios a la vez.
type Fila = { nombre: string; estado: string; error?: boolean };

function SubirDocumento({ documentos }: { documentos: Documento[] }) {
  const marcas = Array.from(new Set(documentos.map((d) => d.marca)));
  const [file, setFile] = useState<File | null>(null);
  const [marca, setMarca] = useState("");
  const [titulo, setTitulo] = useState("");
  const [paginas, setPaginas] = useState<string[] | null>(null);
  const [warnings, setWarnings] = useState<string[]>([]);
  const [error, setError] = useState("");
  const [hecho, setHecho] = useState("");
  const [busy, setBusy] = useState(false);
  const [lote, setLote] = useState<Fila[]>([]);
  const inputRef = useRef<HTMLInputElement>(null);
  const router = useRouter();

  const sinMarca = !marca.trim();

  // Un PDF: se revisa el texto antes de guardar. Varios: se guardan tal cual salen (decisión del usuario).
  function elegir(lista: FileList | null | undefined) {
    const files = Array.from(lista ?? []);
    if (sinMarca || busy || !files.length) return;
    if (files.length === 1) pick(files[0]);
    else subirVarios(files);
  }

  // ponytail: uno por uno -- cada guardado llama a Voyage, y en paralelo choca con su límite por minuto.
  async function subirVarios(files: File[]) {
    setFile(null);
    setPaginas(null);
    setWarnings([]);
    setError("");
    setHecho("");
    const m = marca.trim();
    // Re-subir una carpeta no duplica: misma marca + título = ya estaba.
    const existentes = new Set(documentos.map((d) => `${d.marca}|${d.titulo}`.toLowerCase()));
    const filas: Fila[] = files.map((f) => ({ nombre: f.name, estado: "pendiente" }));
    const poner = (i: number, estado: string, error = false) => {
      filas[i] = { ...filas[i], estado, error };
      setLote([...filas]);
    };
    setLote([...filas]);
    setBusy(true);
    for (let i = 0; i < files.length; i++) {
      const f = files[i];
      const titulo = tituloDeArchivo(f.name) || f.name;
      const clave = `${m}|${titulo}`.toLowerCase();
      if (existentes.has(clave)) {
        poner(i, "ya estaba en la biblioteca");
        continue;
      }
      try {
        poner(i, "leyendo…");
        const r = await alBackend<Extraccion>("/api/admin/documentos/extraer", f, "application/pdf");
        const pags = r.paginas ?? [];
        poner(i, "guardando…");
        const body = JSON.stringify({ marca: m, titulo, pdf_base64: await aBase64(f), paginas: pags });
        await alBackend("/api/admin/documentos", body, "application/json");
        existentes.add(clave);
        const vacias = r.warnings?.length ? ` · ${r.warnings.length} casi sin texto` : "";
        poner(i, `guardada · ${pags.length} pág.${vacias}`);
      } catch (e) {
        poner(i, String(e instanceof Error ? e.message : e), true);
      }
    }
    setBusy(false);
    router.refresh();
    if (inputRef.current) inputRef.current.value = "";
  }

  async function pick(f: File | null | undefined) {
    setLote([]);
    setFile(f ?? null);
    setPaginas(null);
    setWarnings([]);
    setError("");
    setHecho("");
    if (!f) return;
    setTitulo(tituloDeArchivo(f.name));
    setBusy(true);
    try {
      const r = await alBackend<Extraccion>("/api/admin/documentos/extraer", f, "application/pdf");
      setPaginas(r.paginas ?? []);
      setWarnings(r.warnings ?? []);
    } catch (e) {
      setError(String(e instanceof Error ? e.message : e));
    }
    setBusy(false);
  }

  async function guardar() {
    if (!file || !paginas) return;
    setBusy(true);
    try {
      const body = JSON.stringify({ marca, titulo, pdf_base64: await aBase64(file), paginas });
      await alBackend("/api/admin/documentos", body, "application/json");
    } catch (e) {
      setBusy(false);
      return setError(String(e instanceof Error ? e.message : e));
    }
    setBusy(false);
    router.refresh(); // la biblioteca se lee en el server component
    setHecho(`«${titulo}» guardada.`);
    setFile(null);
    setPaginas(null);
    setWarnings([]);
    if (inputRef.current) inputRef.current.value = "";
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base">Subir ficha</CardTitle>
      </CardHeader>
      <CardContent className="space-y-4">
        <div className="max-w-xs space-y-1.5">
          <Label htmlFor="marca">Marca</Label>
          <Input
            id="marca"
            list="marcas"
            placeholder="Retex, Comex…"
            value={marca}
            onChange={(e) => setMarca(e.target.value)}
          />
          <datalist id="marcas">
            {marcas.map((m) => (
              <option key={m} value={m} />
            ))}
          </datalist>
        </div>

        <div
          className={`flex flex-col items-center gap-2 rounded-lg border-2 border-dashed border-border bg-muted/50 px-5 py-6 text-center transition-colors ${
            sinMarca || busy ? "cursor-not-allowed opacity-60" : "cursor-pointer hover:border-accent-500/50 hover:bg-primary/10"
          }`}
          onClick={() => !sinMarca && !busy && inputRef.current?.click()}
          onDragOver={(e) => e.preventDefault()}
          onDrop={(e) => {
            e.preventDefault();
            elegir(e.dataTransfer.files);
          }}
        >
          <UploadCloud className="h-6 w-6 text-muted-foreground" />
          <span className="text-sm text-muted-foreground">
            {sinMarca
              ? "Escribe la marca primero"
              : busy && file && !paginas
                ? "Leyendo el PDF…"
                : file
                  ? file.name
                  : "Arrastra uno o varios PDFs aquí o haz clic para elegirlos"}
          </span>
          <input
            ref={inputRef}
            type="file"
            accept="application/pdf"
            multiple
            className="hidden"
            onChange={(e) => elegir(e.target.files)}
          />
        </div>

        {lote.length > 0 && (
          <ul className="divide-y divide-border rounded-lg border border-border text-sm">
            {lote.map((f, i) => (
              <li key={i} className="flex items-center gap-3 px-3 py-2">
                <span className="flex-1 truncate text-foreground">{f.nombre}</span>
                <span className={`text-xs ${f.error ? "text-destructive" : "text-muted-foreground"}`}>{f.estado}</span>
              </li>
            ))}
          </ul>
        )}

        {error && <p className="text-sm text-destructive">{error}</p>}
        {hecho && <p className="text-sm font-medium text-success-500">{hecho}</p>}

        {paginas && (
          <>
            <div className="max-w-md space-y-1.5">
              <Label htmlFor="titulo">Título</Label>
              <Input id="titulo" value={titulo} onChange={(e) => setTitulo(e.target.value)} />
            </div>

            {warnings.length > 0 && (
              <ul className="list-disc space-y-1 rounded-md border border-warning-200 bg-warning-50 py-2 pl-8 pr-3 text-sm text-warning-800">
                {warnings.map((w) => (
                  <li key={w}>{w}</li>
                ))}
              </ul>
            )}

            <p className="text-xs text-muted-foreground">
              Ya se quitaron los encabezados y pies que se repiten. Corrige lo que haya salido mal; una página vacía
              no se guarda.
            </p>
            {paginas.map((texto, i) => (
              <div key={i} className="space-y-1.5">
                <Label htmlFor={`pag-${i}`}>Página {i + 1}</Label>
                <Textarea
                  id={`pag-${i}`}
                  rows={8}
                  className="font-mono text-xs"
                  value={texto}
                  onChange={(e) => setPaginas(paginas.map((p, j) => (j === i ? e.target.value : p)))}
                />
              </div>
            ))}

            <Button onClick={guardar} disabled={busy || !marca.trim() || !titulo.trim()}>
              {busy ? "Guardando…" : "Guardar ficha"}
            </Button>
          </>
        )}
      </CardContent>
    </Card>
  );
}

export function DocumentosView({ documentos }: { documentos: Documento[] }) {
  const [q, setQ] = useState("");
  const [pending, startTransition] = useTransition();
  const marcas = Array.from(new Set(documentos.map((d) => d.marca)));
  const filtro = q.trim().toLowerCase();
  const visibles = documentos.filter((d) => `${d.marca} ${d.titulo}`.toLowerCase().includes(filtro));

  function borrar(d: Documento) {
    const aviso = d.tiendas ? ` La usan ${d.tiendas} tienda(s).` : "";
    if (!confirm(`¿Borrar «${d.titulo}»?${aviso}`)) return;
    startTransition(() => borrarDocumento(d.id));
  }

  return (
    <div className="space-y-6">
      <SubirDocumento documentos={documentos} />

      <Card>
        <CardHeader>
          <CardTitle className="text-base">Biblioteca ({documentos.length})</CardTitle>
          <p className="text-sm text-muted-foreground">
            Es la misma para todos los clientes. Para que una tienda las use:{" "}
            <Link href="/superadmin" className="text-primary hover:underline">
              Tenants
            </Link>{" "}
            → tenant → Catálogo → Fichas técnicas.
          </p>
        </CardHeader>
        <CardContent>
          <Input
            className="mb-4 h-9 max-w-xs"
            placeholder="Buscar por marca o título…"
            value={q}
            onChange={(e) => setQ(e.target.value)}
          />
          {visibles.length === 0 && <p className="text-sm text-muted-foreground">Sin fichas.</p>}
          {marcas
            .filter((m) => visibles.some((d) => d.marca === m))
            .map((m) => (
              <div key={m} className="mb-4">
                <h3 className="mb-1.5 text-[10px] font-semibold uppercase tracking-wider text-muted-foreground">{m}</h3>
                <ul className="divide-y divide-border rounded-lg border border-border">
                  {visibles
                    .filter((d) => d.marca === m)
                    .map((d) => (
                      <li key={d.id} className="flex items-center gap-3 px-3 py-2 text-sm">
                        <span className="flex-1 text-foreground">{d.titulo}</span>
                        <span className="text-xs text-muted-foreground">
                          {d.paginas} pág. · {d.tiendas} tienda(s)
                        </span>
                        <Button
                          variant="ghost"
                          size="icon"
                          disabled={pending}
                          onClick={() => borrar(d)}
                          aria-label={`Borrar ${d.titulo}`}
                        >
                          <Trash2 className="h-4 w-4" />
                        </Button>
                      </li>
                    ))}
                </ul>
              </div>
            ))}
        </CardContent>
      </Card>
    </div>
  );
}
