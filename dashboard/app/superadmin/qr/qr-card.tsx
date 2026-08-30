"use client";

import { useEffect, useState } from "react";
import QRCode from "qrcode";
import { rotateToken } from "../actions";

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

const btn: React.CSSProperties = { fontFamily: "ui-monospace, monospace", cursor: "pointer" };

export function QrCard({ store }: { store: QrStore }) {
  const url = `https://${store.tenant_slug}.${BASE_DOMAIN || PROD_DOMAIN}/${store.qr_token}`;
  const [svg, setSvg] = useState("");
  const [copied, setCopied] = useState("");
  const [busy, setBusy] = useState(false);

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
    <section
      style={{
        border: "1px solid #e3e3e3",
        borderRadius: 8,
        padding: 16,
        margin: "16px 0",
        display: "flex",
        gap: 16,
      }}
    >
      <div
        style={{ width: 160, height: 160, flexShrink: 0 }}
        dangerouslySetInnerHTML={{ __html: svg }}
      />
      <div style={{ flex: 1, minWidth: 0 }}>
        <b>
          {store.tenant_name} — {store.name}
        </b>
        <p style={{ fontFamily: "ui-monospace, monospace", color: "#555", wordBreak: "break-all" }}>
          {url}
        </p>

        {canDownload ? (
          <div style={{ display: "flex", gap: 8 }}>
            <button onClick={() => void dlSvg()}>Descargar SVG</button>
            <button onClick={() => void dlPng()}>Descargar PNG</button>
          </div>
        ) : (
          <p style={{ color: "#c0201c" }}>
            Descarga bloqueada: <code>NEXT_PUBLIC_QR_BASE_DOMAIN</code> no es {PROD_DOMAIN}. Un
            cartel impreso desde aquí apuntaría a un dominio que no es producción.
          </p>
        )}

        <ul style={{ listStyle: "none", padding: 0, marginTop: 12, fontSize: 14, lineHeight: 1.9 }}>
          <li>
            Logo del tenant:{" "}
            {store.brand_logo_url ? (
              <a href={store.brand_logo_url} target="_blank" rel="noreferrer">
                descargar
              </a>
            ) : (
              <span style={{ color: "#999" }}>sin logo (M5)</span>
            )}
          </li>
          {(["brand_accent", "brand_navbar_bg"] as const).map((k) => {
            const v = store[k];
            return (
              <li key={k}>
                {k.replace("brand_", "")}:{" "}
                {v ? (
                  <button onClick={() => copy(v)} style={btn}>
                    {v} {copied === v ? "✓ copiado" : "⧉"}
                  </button>
                ) : (
                  <span style={{ color: "#999" }}>—</span>
                )}
              </li>
            );
          })}
        </ul>

        <button onClick={() => void rotate()} disabled={busy} style={{ marginTop: 8, color: "#c0201c" }}>
          {busy ? "Rotando…" : "Rotar token"}
        </button>
      </div>
    </section>
  );
}
