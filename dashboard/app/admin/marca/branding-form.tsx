"use client";

import { useRef, useState } from "react";
import { updateBranding, uploadLogo, type Branding } from "./actions";

const HEX_RE = /^#[0-9a-fA-F]{6}$/;

const row: React.CSSProperties = { display: "flex", alignItems: "center", gap: 10, marginBottom: 12 };
const label: React.CSSProperties = { width: 140, color: "#444" };

function ColorField({
  value,
  onChange,
}: {
  value: string;
  onChange: (v: string) => void;
}) {
  const [text, setText] = useState(value);

  function commit(v: string) {
    setText(v);
    if (HEX_RE.test(v)) onChange(v);
  }

  return (
    <span style={{ display: "flex", alignItems: "center", gap: 8 }}>
      {/* input type=color es nativo: sin librería de color picker (ver "No construir": nada más que los 4 valores). */}
      <input
        type="color"
        value={HEX_RE.test(text) ? text : value}
        onChange={(e) => commit(e.target.value)}
        style={{ width: 40, height: 32, padding: 0, border: "1px solid #ccc", cursor: "pointer" }}
      />
      <input
        value={text}
        onChange={(e) => commit(e.target.value)}
        placeholder="#rrggbb"
        style={{
          width: 100,
          fontFamily: "ui-monospace, monospace",
          border: text && !HEX_RE.test(text) ? "1px solid #c00" : "1px solid #ccc",
          borderRadius: 4,
          padding: "4px 6px",
        }}
      />
    </span>
  );
}

export function BrandingForm({
  initial,
  qrToken,
}: {
  initial: Branding;
  qrToken: string | null;
}) {
  const [colors, setColors] = useState<Omit<Branding, "brand_logo_url">>({
    brand_accent: initial.brand_accent,
    brand_navbar_bg: initial.brand_navbar_bg,
    brand_navbar_text: initial.brand_navbar_text,
  });
  const [logoUrl, setLogoUrl] = useState(initial.brand_logo_url);
  const [saving, setSaving] = useState(false);
  const [savedMsg, setSavedMsg] = useState("");
  const [logoBusy, setLogoBusy] = useState(false);
  const [logoErr, setLogoErr] = useState("");
  const [previewKey, setPreviewKey] = useState(0);
  const fileRef = useRef<HTMLInputElement>(null);

  async function save() {
    setSaving(true);
    setSavedMsg("");
    try {
      const r = await updateBranding(colors);
      setColors({
        brand_accent: r.brand_accent,
        brand_navbar_bg: r.brand_navbar_bg,
        brand_navbar_text: r.brand_navbar_text,
      });
      setSavedMsg("Guardado. El chat lo refleja en <=60s (caché de tienda).");
    } catch (e) {
      setSavedMsg(`Error: ${String(e)}`);
    }
    setSaving(false);
  }

  async function pickLogo(f: File | null | undefined) {
    if (!f) return;
    setLogoBusy(true);
    setLogoErr("");
    const fd = new FormData();
    fd.set("file", f);
    const r = await uploadLogo(fd);
    if (r.status >= 400) {
      setLogoErr(r.error ?? `error ${r.status}`);
    } else if (r.brand_logo_url) {
      setLogoUrl(r.brand_logo_url);
    }
    setLogoBusy(false);
    if (fileRef.current) fileRef.current.value = "";
  }

  return (
    <div style={{ display: "flex", gap: 40, flexWrap: "wrap" }}>
      <div style={{ minWidth: 320 }}>
        <h2 style={{ marginTop: 0 }}>Colores</h2>
        <div style={row}>
          <span style={label}>Acento</span>
          <ColorField
            value={colors.brand_accent}
            onChange={(v) => setColors((c) => ({ ...c, brand_accent: v }))}
          />
        </div>
        <div style={row}>
          <span style={label}>Fondo de la barra</span>
          <ColorField
            value={colors.brand_navbar_bg}
            onChange={(v) => setColors((c) => ({ ...c, brand_navbar_bg: v }))}
          />
        </div>
        <div style={row}>
          <span style={label}>Texto de la barra</span>
          <ColorField
            value={colors.brand_navbar_text}
            onChange={(v) => setColors((c) => ({ ...c, brand_navbar_text: v }))}
          />
        </div>
        <button onClick={() => void save()} disabled={saving}>
          {saving ? "Guardando…" : "Guardar colores"}
        </button>
        {savedMsg && <p style={{ color: savedMsg.startsWith("Error") ? "#c00" : "#0a7d28" }}>{savedMsg}</p>}

        <h2>Logo</h2>
        {logoUrl ? (
          <img
            src={logoUrl}
            alt="logo"
            style={{ height: 48, display: "block", marginBottom: 8, background: "#eee", padding: 4 }}
          />
        ) : (
          <p style={{ color: "#888" }}>Sin logo todavía.</p>
        )}
        <input
          ref={fileRef}
          type="file"
          accept="image/png,image/jpeg,image/webp,image/svg+xml"
          onChange={(e) => void pickLogo(e.target.files?.[0])}
          disabled={logoBusy}
        />
        <p style={{ color: "#888", fontSize: 13 }}>PNG, JPG, WebP o SVG · máximo 512KB.</p>
        {logoErr && <p style={{ color: "#c00" }}>{logoErr}</p>}
      </div>

      <div style={{ flex: "1 1 320px", minWidth: 280 }}>
        <h2 style={{ marginTop: 0 }}>Preview en vivo</h2>
        {qrToken ? (
          <>
            <button onClick={() => setPreviewKey((k) => k + 1)} style={{ marginBottom: 8 }}>
              Recargar preview
            </button>
            <iframe
              key={previewKey}
              src={`/${qrToken}`}
              title="preview del chat"
              style={{ width: "100%", height: 560, border: "1px solid #ddd", borderRadius: 8 }}
            />
          </>
        ) : (
          <p style={{ color: "#888" }}>Este tenant no tiene sucursales todavía — sin token no hay chat que previsualizar.</p>
        )}
      </div>
    </div>
  );
}
