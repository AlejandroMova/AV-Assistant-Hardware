"use client";

import { useEffect, useRef, useState } from "react";
import QRCode from "qrcode";
import { Check, Copy, Download, RotateCw } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { rotateToken, uploadAsset } from "../actions";

// El footgun de M4 es imprimir carteles apuntando a localhost o a una preview.
// El QR solo se puede descargar si el dominio base es el de producción; en
// cualquier otro caso la pantalla muestra el preview y la URL, y bloquea la baja.
// En Vercel prod: NEXT_PUBLIC_QR_BASE_DOMAIN=altavision.ai
const PROD_DOMAIN = "altavision.ai";
const BASE_DOMAIN = process.env.NEXT_PUBLIC_QR_BASE_DOMAIN ?? "";
const canDownload = BASE_DOMAIN === PROD_DOMAIN;

export type QrStore = {
  id: string;
  name: string;
  qr_token: string;
  tenant_name: string;
  tenant_slug: string;
  brand_logo_url: string | null;
  brand_accent: string | null;
  brand_navbar_bg: string | null;
  qr_asset_url: string | null;
  poster_asset_url: string | null;
};

// H: el cartel se ensucia y se raya en una ferretería. margin 2: sin quiet zone no escanea.
// Negro sobre blanco: el SVG sale en vector puro y Claude Design lo recolorea.
const OPTS = {
  errorCorrectionLevel: "H" as const,
  margin: 2,
  color: { dark: "#000000", light: "#ffffff" },
};

function download(name: string, href: string) {
  const a = document.createElement("a");
  a.href = href;
  a.download = name;
  a.click();
}

// El cierre manual de M4: el cartel (y el QR ya compuesto) que Claude Design
// entrega después de bajar el SVG/logo/colores de esta pantalla. Sube aquí,
// /admin/impresos solo lo lee.
function AssetUpload({
  storeId,
  kind,
  label,
  url,
  onUploaded,
}: {
  storeId: string;
  kind: "qr" | "poster";
  label: string;
  url: string | null;
  onUploaded: (url: string) => void;
}) {
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const fileRef = useRef<HTMLInputElement>(null);

  async function pick(f: File | null | undefined) {
    if (!f) return;
    setBusy(true);
    setErr("");
    const fd = new FormData();
    fd.set("file", f);
    const r = await uploadAsset(storeId, kind, fd);
    if (r.status >= 400) setErr(r.error ?? `error ${r.status}`);
    else if (r.url) onUploaded(r.url);
    setBusy(false);
    if (fileRef.current) fileRef.current.value = "";
  }

  return (
    <div className="flex flex-wrap items-center gap-2 text-sm">
      <span className="w-20 shrink-0 text-muted-foreground">{label}:</span>
      {url ? (
        <a href={url} target="_blank" rel="noreferrer" className="text-primary hover:underline">
          descargar
        </a>
      ) : (
        <span className="text-muted-foreground">sin subir</span>
      )}
      <label className="cursor-pointer text-xs text-muted-foreground hover:text-foreground">
        {busy ? "subiendo…" : url ? "reemplazar" : "subir"}
        <input
          ref={fileRef}
          type="file"
          accept="image/png,image/jpeg,image/webp,image/svg+xml,application/pdf"
          className="hidden"
          onChange={(e) => void pick(e.target.files?.[0])}
          disabled={busy}
        />
      </label>
      {err && <span className="text-destructive">{err}</span>}
    </div>
  );
}

export function QrCard({ store }: { store: QrStore }) {
  const url = `https://${store.tenant_slug}.${BASE_DOMAIN || PROD_DOMAIN}/${store.qr_token}`;
  const [svg, setSvg] = useState("");
  const [copied, setCopied] = useState("");
  const [busy, setBusy] = useState(false);
  const [qrAsset, setQrAsset] = useState(store.qr_asset_url);
  const [poster, setPoster] = useState(store.poster_asset_url);

  useEffect(() => {
    let ok = true;
    QRCode.toString(url, { ...OPTS, type: "svg" }).then((s) => ok && setSvg(s));
    return () => {
      ok = false;
    };
  }, [url]);

  async function dlSvg() {
    const s = await QRCode.toString(url, { ...OPTS, type: "svg" });
    download(
      `${store.tenant_slug}-${store.qr_token}.svg`,
      URL.createObjectURL(new Blob([s], { type: "image/svg+xml" })),
    );
  }

  async function dlPng() {
    // width 2048: el default (~200px) se ve pixeleado impreso.
    const d = await QRCode.toDataURL(url, { ...OPTS, width: 2048 });
    download(`${store.tenant_slug}-${store.qr_token}.png`, d);
  }

  function copy(v: string) {
    void navigator.clipboard.writeText(v);
    setCopied(v);
    setTimeout(() => setCopied(""), 1200);
  }

  async function rotate() {
    if (!confirm(`¿Rotar el token de "${store.name}"? El cartel actual dejará de servir para siempre.`))
      return;
    setBusy(true);
    await rotateToken(store.id);
    setBusy(false);
  }

  return (
    <Card>
      <CardContent className="flex gap-4 p-4">
        <div
          // ponytail: bg-white fijo aunque el tema sea oscuro — el QR es negro
          // sobre blanco y tiene que escanear; recolorearlo lo rompe.
          className="h-40 w-40 shrink-0 rounded-lg border bg-white p-2 [&>svg]:h-full [&>svg]:w-full"
          dangerouslySetInnerHTML={{ __html: svg }}
        />
        <div className="min-w-0 flex-1">
          <b className="text-foreground">
            {store.tenant_name} — {store.name}
          </b>
          <p className="break-all font-mono text-xs text-muted-foreground">{url}</p>

          {canDownload ? (
            <div className="mt-2 flex gap-2">
              <Button variant="outline" size="sm" onClick={() => void dlSvg()}>
                <Download className="h-3.5 w-3.5" /> Descargar SVG
              </Button>
              <Button variant="outline" size="sm" onClick={() => void dlPng()}>
                <Download className="h-3.5 w-3.5" /> Descargar PNG
              </Button>
            </div>
          ) : (
            <p className="mt-2 text-sm text-destructive">
              Descarga bloqueada: <code className="font-mono">NEXT_PUBLIC_QR_BASE_DOMAIN</code> no es{" "}
              {PROD_DOMAIN}. Un cartel impreso desde aquí apuntaría a un dominio que no es producción.
            </p>
          )}

          <ul className="mt-3 flex flex-col gap-1 text-sm">
            <li>
              Logo del tenant:{" "}
              {store.brand_logo_url ? (
                <a href={store.brand_logo_url} target="_blank" rel="noreferrer" className="text-primary hover:underline">
                  descargar
                </a>
              ) : (
                <span className="text-muted-foreground">sin logo (M5)</span>
              )}
            </li>
            {(["brand_accent", "brand_navbar_bg"] as const).map((k) => {
              const v = store[k];
              return (
                <li key={k}>
                  {k.replace("brand_", "")}:{" "}
                  {v ? (
                    <button
                      onClick={() => copy(v)}
                      className="inline-flex items-center gap-1 font-mono text-xs text-muted-foreground hover:text-foreground"
                    >
                      {v} {copied === v ? <Check className="h-3 w-3" /> : <Copy className="h-3 w-3" />}
                    </button>
                  ) : (
                    <span className="text-muted-foreground">—</span>
                  )}
                </li>
              );
            })}
          </ul>

          <Button
            variant="link"
            size="sm"
            onClick={() => void rotate()}
            disabled={busy}
            className="mt-1 h-auto p-0 text-destructive"
          >
            <RotateCw className="h-3.5 w-3.5" /> {busy ? "Rotando…" : "Rotar token"}
          </Button>

          <div className="mt-3 flex flex-col gap-1.5 border-t pt-3">
            <AssetUpload storeId={store.id} kind="qr" label="QR final" url={qrAsset} onUploaded={setQrAsset} />
            <AssetUpload storeId={store.id} kind="poster" label="Cartel" url={poster} onUploaded={setPoster} />
          </div>
        </div>
      </CardContent>
    </Card>
  );
}
