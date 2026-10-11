"use client";

import { useRef, useState } from "react";
import { RotateCw } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { updateBranding, uploadLogo, type Branding, type ColorFields } from "./actions";

const HEX_RE = /^#[0-9a-fA-F]{6}$/;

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
    <span className="flex items-center gap-2">
      {/* input type=color es nativo: sin librería de color picker (ver "No construir": nada más que los 4 valores). */}
      <input
        type="color"
        value={HEX_RE.test(text) ? text : value}
        onChange={(e) => commit(e.target.value)}
        className="h-8 w-10 cursor-pointer rounded border border-input p-0"
      />
      <Input
        value={text}
        onChange={(e) => commit(e.target.value)}
        placeholder="#rrggbb"
        className={`h-8 w-28 font-mono text-sm ${text && !HEX_RE.test(text) ? "border-destructive" : ""}`}
      />
    </span>
  );
}

export function BrandingForm({
  initial,
  qrToken,
  tenantId,
}: {
  initial: Branding;
  qrToken: string | null;
  tenantId?: string;
}) {
  const [colors, setColors] = useState<ColorFields>({
    brand_accent: initial.brand_accent,
    brand_navbar_bg: initial.brand_navbar_bg,
    brand_navbar_text: initial.brand_navbar_text,
  });
  const [logoUrl, setLogoUrl] = useState(initial.brand_logo_url);
  const [saving, setSaving] = useState(false);
  const [savedMsg, setSavedMsg] = useState("");
  const [logoBusy, setLogoBusy] = useState(false);
  const [logoErr, setLogoErr] = useState("");
  const [slogan, setSlogan] = useState(initial.brand_slogan ?? "");
  const [sloganBusy, setSloganBusy] = useState(false);
  const [sloganMsg, setSloganMsg] = useState("");
  const [previewKey, setPreviewKey] = useState(0);
  const fileRef = useRef<HTMLInputElement>(null);

  async function save() {
    setSaving(true);
    setSavedMsg("");
    try {
      const r = await updateBranding(colors, tenantId);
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

  async function saveSlogan() {
    setSloganBusy(true);
    setSloganMsg("");
    try {
      const r = await updateBranding({ brand_slogan: slogan }, tenantId);
      setSlogan(r.brand_slogan ?? "");
      setSloganMsg("Guardado. El chat lo refleja en <=60s (caché de tienda).");
    } catch (e) {
      setSloganMsg(`Error: ${String(e)}`);
    }
    setSloganBusy(false);
  }

  async function pickLogo(f: File | null | undefined) {
    if (!f) return;
    setLogoBusy(true);
    setLogoErr("");
    const fd = new FormData();
    fd.set("file", f);
    const r = await uploadLogo(fd, tenantId);
    if (r.status >= 400) {
      setLogoErr(r.error ?? `error ${r.status}`);
    } else if (r.brand_logo_url) {
      setLogoUrl(r.brand_logo_url);
    }
    setLogoBusy(false);
    if (fileRef.current) fileRef.current.value = "";
  }

  return (
    <div className="flex flex-wrap items-start gap-6">
      <div className="flex min-w-[320px] flex-col gap-5">
        <Card>
          <CardHeader>
            <CardTitle className="text-base">Colores</CardTitle>
          </CardHeader>
          <CardContent>
            <div className="mb-3 flex items-center gap-3">
              <Label className="w-36 font-normal text-muted-foreground">Acento</Label>
              <ColorField
                value={colors.brand_accent}
                onChange={(v) => setColors((c) => ({ ...c, brand_accent: v }))}
              />
            </div>
            <div className="mb-3 flex items-center gap-3">
              <Label className="w-36 font-normal text-muted-foreground">Fondo de la barra</Label>
              <ColorField
                value={colors.brand_navbar_bg}
                onChange={(v) => setColors((c) => ({ ...c, brand_navbar_bg: v }))}
              />
            </div>
            <div className="mb-4 flex items-center gap-3">
              <Label className="w-36 font-normal text-muted-foreground">Texto de la barra</Label>
              <ColorField
                value={colors.brand_navbar_text}
                onChange={(v) => setColors((c) => ({ ...c, brand_navbar_text: v }))}
              />
            </div>
            <Button onClick={() => void save()} disabled={saving}>
              {saving ? "Guardando…" : "Guardar colores"}
            </Button>
            {savedMsg && (
              <p className={`mt-2 text-sm ${savedMsg.startsWith("Error") ? "text-destructive" : "text-success-500"}`}>
                {savedMsg}
              </p>
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle className="text-base">Logo y slogan</CardTitle>
          </CardHeader>
          <CardContent>
            {logoUrl ? (
              // eslint-disable-next-line @next/next/no-img-element
              <img src={logoUrl} alt="logo" className="mb-3 h-12 rounded bg-secondary p-1" />
            ) : (
              <p className="mb-3 text-sm text-muted-foreground">Sin logo todavía.</p>
            )}
            <Input
              ref={fileRef}
              type="file"
              accept="image/png,image/jpeg,image/webp,image/svg+xml"
              onChange={(e) => void pickLogo(e.target.files?.[0])}
              disabled={logoBusy}
              className="max-w-xs"
            />
            <p className="mt-1 text-xs text-muted-foreground">PNG, JPG, WebP o SVG · máximo 512KB.</p>
            {logoErr && <p className="text-sm text-destructive">{logoErr}</p>}

            <Label htmlFor="brand-slogan" className="mt-5 block font-normal text-muted-foreground">
              Slogan
            </Label>
            <Input
              id="brand-slogan"
              value={slogan}
              onChange={(e) => setSlogan(e.target.value)}
              maxLength={80}
              placeholder="Todo para construir tu hogar"
              className="mt-1.5"
            />
            <p className="mt-1 text-xs text-muted-foreground">
              Sale debajo del logo al abrir el chat. Recomendado: hasta 60 caracteres ({slogan.length}/80). Vacío = sin slogan.
            </p>
            <Button onClick={() => void saveSlogan()} disabled={sloganBusy} className="mt-3">
              {sloganBusy ? "Guardando…" : "Guardar slogan"}
            </Button>
            {sloganMsg && (
              <p className={`mt-2 text-sm ${sloganMsg.startsWith("Error") ? "text-destructive" : "text-success-500"}`}>
                {sloganMsg}
              </p>
            )}
          </CardContent>
        </Card>
      </div>

      <Card className="min-w-[280px] flex-1">
        <CardHeader>
          <CardTitle className="text-base">Preview en vivo</CardTitle>
        </CardHeader>
        <CardContent>
          {qrToken ? (
            <>
              <Button
                variant="outline"
                size="sm"
                onClick={() => setPreviewKey((k) => k + 1)}
                className="mb-3"
              >
                <RotateCw className="h-3.5 w-3.5" /> Recargar preview
              </Button>
              <iframe
                key={previewKey}
                src={`/${qrToken}`}
                title="preview del chat"
                className="h-[560px] w-full rounded-lg border"
              />
            </>
          ) : (
            <p className="text-sm text-muted-foreground">
              Este tenant no tiene sucursales todavía — sin token no hay chat que previsualizar.
            </p>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
