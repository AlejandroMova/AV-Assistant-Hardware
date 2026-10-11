"use client";

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { RotateCw } from "lucide-react";
import { cn } from "@/lib/utils";
import { RdField, RdMsg, RdSection, RdSegmented, rdBtn, rdBtnSecondary, rdInput } from "@/components/rd";
import { updateStoreProfile } from "@/components/store-profile-actions";
import type { TenantSettings } from "@/components/tenant-settings";
import { onlineFormData } from "@/app/admin/en-linea/configuracion/form";
import { saveOnlineSettings } from "@/app/admin/en-linea/configuracion/actions";
import { updateBranding, uploadLogo, type ColorFields } from "./actions";

const HEX_RE = /^#[0-9a-fA-F]{6}$/;
const BIENVENIDA = "Te ayudo a resolver tu proyecto y encontrar qué comprar.";
type Msg = { ok: boolean; text: string } | null;

// input type=color es nativo: sin librería de color picker.
function ColorField({ id, value, onChange }: { id: string; value: string; onChange: (v: string) => void }) {
  const [text, setText] = useState(value);
  function commit(v: string) {
    setText(v);
    if (HEX_RE.test(v)) onChange(v);
  }
  const bad = text && !HEX_RE.test(text);
  return (
    <span
      className={cn(
        "flex h-[46px] w-[170px] shrink-0 items-center gap-2 rounded-[10px] border bg-white px-2.5 focus-within:border-rd-green focus-within:ring-[3px] focus-within:ring-rd-green/20",
        bad ? "border-destructive" : "border-rd-input",
      )}
    >
      <input
        type="color"
        value={HEX_RE.test(text) ? text : value}
        onChange={(e) => commit(e.target.value)}
        aria-label="Elegir color"
        className="h-7 w-7 shrink-0 cursor-pointer rounded-md border border-rd-line bg-transparent p-0"
      />
      <input
        id={id}
        value={text}
        onChange={(e) => commit(e.target.value)}
        placeholder="#rrggbb"
        className="w-full min-w-0 bg-transparent font-rdmono text-sm text-rd-ink focus:outline-none"
      />
    </span>
  );
}

// Un canal de «Cómo te presentas»: cada sucursal y el chat en línea, con su nombre y bienvenida.
type Canal = { id: string; label: string; token: string; online: boolean; name: string; welcome: string };

// M5 + rediseño 2026-10: Marca = solo apariencia. Colores, logo y slogan (por tenant) y el
// nombre y la bienvenida de cada canal (antes en Perfil de la tienda y en Configurar en línea).
// La vista previa es el chat real en un iframe (mismo origen): se le cambian los colores y los
// textos en vivo, sin guardar.
export function BrandingForm({ data, tenantId, paths }: { data: TenantSettings; tenantId?: string; paths: string[] }) {
  const { branding: initial, sucursales, online } = data;
  const base = tenantId ? `/superadmin/${tenantId}` : "/admin";
  const [colors, setColors] = useState<ColorFields>({
    brand_accent: initial.brand_accent,
    brand_navbar_bg: initial.brand_navbar_bg,
    brand_navbar_text: initial.brand_navbar_text,
  });
  const [colorsBusy, setColorsBusy] = useState(false);
  const [colorsMsg, setColorsMsg] = useState<Msg>(null);

  const [logoUrl, setLogoUrl] = useState(initial.brand_logo_url);
  const [logoFile, setLogoFile] = useState<File | null>(null);
  const [logoPreview, setLogoPreview] = useState("");
  const [slogan, setSlogan] = useState(initial.brand_slogan ?? "");
  const [logoBusy, setLogoBusy] = useState(false);
  const [logoMsg, setLogoMsg] = useState<Msg>(null);
  const fileRef = useRef<HTMLInputElement>(null);

  const [canales, setCanales] = useState<Canal[]>([
    ...sucursales.map((s) => ({ id: s.id, label: s.name, token: s.qr_token, online: false, name: s.name, welcome: s.welcome_subtitle ?? "" })),
    ...(online ? [{ id: "online", label: "Chat en línea", token: online.qr_token, online: true, name: online.name, welcome: online.welcome_subtitle ?? "" }] : []),
  ]);
  const [canalId, setCanalId] = useState(canales[0]?.id ?? "");
  const canal = canales.find((c) => c.id === canalId);
  const [canalBusy, setCanalBusy] = useState(false);
  const [canalMsg, setCanalMsg] = useState<Msg>(null);

  const [previewKey, setPreviewKey] = useState(0);
  const [loads, setLoads] = useState(0); // cada carga del iframe vuelve a aplicar lo de abajo
  const frameRef = useRef<HTMLIFrameElement>(null);

  function editCanal(field: "name" | "welcome", v: string) {
    setCanales((cs) => cs.map((c) => (c.id === canalId ? { ...c, [field]: v } : c)));
  }

  async function saveColors() {
    setColorsBusy(true);
    setColorsMsg(null);
    try {
      const r = await updateBranding(colors, tenantId);
      setColors({ brand_accent: r.brand_accent, brand_navbar_bg: r.brand_navbar_bg, brand_navbar_text: r.brand_navbar_text });
      setColorsMsg({ ok: true, text: "Guardado. El chat lo refleja en un minuto o menos." });
    } catch (e) {
      setColorsMsg({ ok: false, text: `Error: ${String(e)}` });
    }
    setColorsBusy(false);
  }

  function pickLogo(f: File | null | undefined) {
    if (!f) return;
    setLogoFile(f);
    setLogoPreview(URL.createObjectURL(f));
    setLogoMsg(null);
  }

  // El logo se sube al guardar (antes, al elegirlo); mismo endpoint. Después, el slogan.
  async function saveLogoSlogan() {
    setLogoBusy(true);
    setLogoMsg(null);
    if (logoFile) {
      const fd = new FormData();
      fd.set("file", logoFile);
      const r = await uploadLogo(fd, tenantId);
      if (r.status >= 400) {
        setLogoMsg({ ok: false, text: r.error ?? `error ${r.status}` });
        setLogoBusy(false);
        return;
      }
      if (r.brand_logo_url) setLogoUrl(r.brand_logo_url);
      setLogoFile(null);
      setLogoPreview("");
      if (fileRef.current) fileRef.current.value = "";
    }
    try {
      const r = await updateBranding({ brand_slogan: slogan }, tenantId);
      setSlogan(r.brand_slogan ?? "");
      setLogoMsg({ ok: true, text: "Guardado. El chat lo refleja en un minuto o menos." });
    } catch (e) {
      setLogoMsg({ ok: false, text: `Error: ${String(e)}` });
    }
    setLogoBusy(false);
  }

  async function saveCanal() {
    if (!canal) return;
    if (!canal.name.trim()) return setCanalMsg({ ok: false, text: "Escribe el nombre." });
    setCanalBusy(true);
    setCanalMsg(null);
    if (canal.online && online) {
      const r = await saveOnlineSettings(tenantId, onlineFormData(online, { name: canal.name.trim(), welcome_subtitle: canal.welcome.trim() }));
      setCanalMsg({ ok: r.ok, text: r.message });
    } else {
      const s = sucursales.find((x) => x.id === canal.id)!;
      // PUT /profile reemplaza la descripción y el mapa: se mandan tal como están (los edita
      // Tiendas y en línea). Sin zona horaria, el backend no la toca.
      const fd = new FormData();
      fd.set("name", canal.name.trim());
      fd.set("welcome_subtitle", canal.welcome.trim());
      fd.set("description", s.description ?? "");
      fd.set("store_map", s.store_map ?? "");
      try {
        await updateStoreProfile(s.id, paths, fd);
        setCanalMsg({ ok: true, text: "Guardado. Los cambios llegan al chat en aproximadamente un minuto." });
      } catch (e) {
        setCanalMsg({ ok: false, text: `Error: ${String(e)}` });
      }
    }
    setCanalBusy(false);
  }

  // Vista previa en vivo: el iframe es el chat real (mismo origen), así que se le ponen los
  // colores y los textos sin guardar. Reintenta un rato porque el chat arma la bienvenida
  // después de cargar su configuración.
  useEffect(() => {
    let tries = 0;
    const apply = () => {
      const doc = frameRef.current?.contentDocument;
      if (!doc?.documentElement) return false;
      const st = doc.documentElement.style;
      if (HEX_RE.test(colors.brand_accent)) {
        st.setProperty("--accent", colors.brand_accent);
        st.setProperty("--bg-user", colors.brand_accent);
      }
      if (HEX_RE.test(colors.brand_navbar_bg)) st.setProperty("--navbar-bg", colors.brand_navbar_bg);
      if (HEX_RE.test(colors.brand_navbar_text)) st.setProperty("--navbar-text", colors.brand_navbar_text);
      const card = doc.querySelector(".store-card");
      if (!card || !canal) return false;
      const status = doc.getElementById("brand-status-text");
      if (status) status.textContent = `Asistente de ${canal.name}`;
      const nameEl = doc.querySelector(".store-card-name");
      if (nameEl) nameEl.textContent = canal.name;
      let sloganEl = doc.querySelector(".store-card-slogan");
      if (slogan.trim()) {
        if (!sloganEl) {
          sloganEl = doc.createElement("div");
          sloganEl.className = "store-card-slogan";
          card.insertBefore(sloganEl, doc.querySelector(".store-card-polito"));
        }
        sloganEl.textContent = /^["“«]/.test(slogan) ? slogan : `“${slogan}”`;
      } else sloganEl?.remove();
      const help = doc.querySelector(".store-card-help");
      if (help) help.textContent = canal.welcome.trim() || BIENVENIDA;
      return true;
    };
    if (apply()) return;
    const id = setInterval(() => {
      if (apply() || ++tries > 40) clearInterval(id);
    }, 250);
    return () => clearInterval(id);
  }, [colors, slogan, canal, loads]);

  const shownLogo = logoPreview || logoUrl;

  return (
    <div className="flex flex-wrap items-start gap-7">
      <div className="flex min-w-0 flex-[1_1_520px] flex-col gap-5">
        <RdSection n={1} title="Colores" desc="Los colores del chat que ven tus clientes.">
          {(
            [
              ["brand_accent", "Acento", "Íconos, botones y enlaces"],
              ["brand_navbar_bg", "Fondo de la barra", "Barra superior del chat"],
              ["brand_navbar_text", "Texto de la barra", "Nombre e íconos sobre la barra"],
            ] as const
          ).map(([k, label, desc]) => (
            <div key={k} className="flex items-center justify-between gap-4">
              <label htmlFor={`color-${k}`} className="flex min-w-0 flex-col gap-0.5">
                <span className="text-sm font-semibold">{label}</span>
                <span className="text-[13px] text-rd-sub">{desc}</span>
              </label>
              <ColorField id={`color-${k}`} value={colors[k]} onChange={(v) => setColors((c) => ({ ...c, [k]: v }))} />
            </div>
          ))}
          <div className="flex flex-wrap items-center justify-end gap-3">
            <RdMsg msg={colorsMsg} />
            <button type="button" onClick={() => void saveColors()} disabled={colorsBusy} className={rdBtn}>
              {colorsBusy ? "Guardando…" : "Guardar colores"}
            </button>
          </div>
        </RdSection>

        <RdSection n={2} title="Logo y slogan" desc="Aparecen arriba al abrir el chat.">
          <RdField label="Logo">
            <label className="flex cursor-pointer items-center gap-4 rounded-[12px] border border-dashed border-rd-input bg-rd-bg p-4 hover:border-rd-navy">
              <span className="flex h-14 w-14 shrink-0 items-center justify-center overflow-hidden rounded-[10px] border border-rd-line bg-white text-[11px] text-rd-dis">
                {shownLogo ? (
                  // eslint-disable-next-line @next/next/no-img-element
                  <img src={shownLogo} alt="logo" className="max-h-full max-w-full object-contain" />
                ) : (
                  "Sin logo"
                )}
              </span>
              <span className="flex min-w-0 flex-col gap-0.5">
                <span className="text-sm font-semibold text-rd-navy">
                  {logoFile ? `${logoFile.name} · se sube al guardar` : shownLogo ? "Cambiar imagen" : "Subir imagen"}
                </span>
                <span className="text-[13px] text-rd-sub">PNG, JPG, WebP o SVG · máx. 512 KB</span>
              </span>
              <input
                ref={fileRef}
                type="file"
                accept="image/png,image/jpeg,image/webp,image/svg+xml"
                onChange={(e) => pickLogo(e.target.files?.[0])}
                disabled={logoBusy}
                className="sr-only"
              />
            </label>
          </RdField>
          <RdField
            label="Slogan"
            optional
            htmlFor="brand-slogan"
            right={<span className="text-[13px] text-rd-sub">{slogan.length}/80</span>}
            hint="Sale debajo del logo. Recomendado: hasta 60 caracteres. Vacío = sin slogan."
          >
            <input id="brand-slogan" value={slogan} onChange={(e) => setSlogan(e.target.value)} maxLength={80} className={rdInput} />
          </RdField>
          <div className="flex flex-wrap items-center justify-end gap-3">
            <RdMsg msg={logoMsg} />
            <button type="button" onClick={() => void saveLogoSlogan()} disabled={logoBusy} className={rdBtn}>
              {logoBusy ? "Guardando…" : "Guardar logo y slogan"}
            </button>
          </div>
        </RdSection>

        {canal && (
          <RdSection n={3} title="Cómo te presentas" desc="Nombre y saludo que ve el cliente. Cada tienda y el chat en línea tienen los suyos.">
            {canales.length > 1 && (
              <RdSegmented
                label="Qué canal editar"
                options={canales.map((c) => ({ value: c.id, label: c.label }))}
                value={canalId}
                onChange={(v) => {
                  setCanalId(v);
                  setCanalMsg(null);
                }}
              />
            )}
            <RdField label={canal.online ? "Nombre que ve el cliente" : "Nombre de la tienda"} htmlFor="canal-name">
              <input id="canal-name" value={canal.name} onChange={(e) => editCanal("name", e.target.value)} maxLength={200} required className={rdInput} />
            </RdField>
            <RdField
              label="Texto de bienvenida"
              optional
              htmlFor="canal-welcome"
              hint="Sale junto a Polito al abrir el chat. Vacío = el texto de ejemplo."
            >
              <input
                id="canal-welcome"
                value={canal.welcome}
                onChange={(e) => editCanal("welcome", e.target.value)}
                maxLength={200}
                placeholder={BIENVENIDA}
                className={rdInput}
              />
            </RdField>
            <div className="flex flex-wrap items-center justify-end gap-3">
              <RdMsg msg={canalMsg} />
              <button type="button" onClick={() => void saveCanal()} disabled={canalBusy} className={rdBtn}>
                {canalBusy ? "Guardando…" : "Guardar"}
              </button>
            </div>
          </RdSection>
        )}

        <div className="flex flex-wrap gap-x-4 gap-y-1 rounded-[12px] bg-rd-note px-5 py-4 text-sm leading-normal text-rd-ink2">
          <span className="font-bold text-rd-ink">¿Buscas otra cosa?</span>
          <span className="min-w-0 flex-1">
            Pedidos desde el chat, mapa de pasillos y zona horaria ahora están en{" "}
            <Link href={tenantId ? `${base}/tiendas` : "/admin/en-linea/configuracion"} className="font-semibold text-rd-navy underline hover:text-rd-green">
              Tiendas y en línea
            </Link>
            . Pago con tarjeta, NetPay y facturas, en{" "}
            <Link href={`${base}/pagos`} className="font-semibold text-rd-navy underline hover:text-rd-green">
              Pagos y facturas
            </Link>
            .
          </span>
        </div>
      </div>

      <div className="flex w-full min-w-0 flex-[0_1_340px] flex-col gap-3 min-[900px]:sticky min-[900px]:top-6">
        <div className="flex items-center justify-between gap-3">
          <span className="text-xs font-bold uppercase tracking-[.08em] text-rd-sub">Vista previa</span>
          <span className="truncate text-[13px] text-rd-sub">{canal?.label}</span>
        </div>
        {canal ? (
          <>
            <iframe
              ref={frameRef}
              key={`${canal.token}-${previewKey}`}
              src={`/${canal.token}`}
              onLoad={() => setLoads((n) => n + 1)}
              title="Vista previa del chat"
              className="h-[600px] w-full rounded-[24px] border border-rd-line bg-white shadow-[0_12px_32px_rgba(20,26,107,.10)]"
            />
            <button type="button" onClick={() => setPreviewKey((k) => k + 1)} className={cn(rdBtnSecondary, "h-11 text-sm")}>
              <RotateCw className="h-3.5 w-3.5" /> Recargar preview
            </button>
          </>
        ) : (
          <p className="text-sm text-rd-sub">Esta cuenta no tiene sucursales todavía: sin tienda no hay chat que previsualizar.</p>
        )}
      </div>
    </div>
  );
}
