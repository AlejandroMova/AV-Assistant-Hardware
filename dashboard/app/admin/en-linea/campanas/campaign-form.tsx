"use client";

import { useRef, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { cn } from "@/lib/utils";
import {
  RdField,
  RdMsg,
  RdPair,
  RdSection,
  RdSegmented,
  RdStickyBar,
  RdSwitch,
  RdSwitchRow,
  rdBtn,
  rdBtnSecondary,
  rdInput,
  rdTextarea,
} from "@/components/rd";
import type { CouponProduct } from "../../cupones/actions";
import { SkuPicker } from "../../cupones/sku-picker";
import { createCampaign, updateCampaign, uploadCampaignImage, type Campaign } from "./actions";

const LISTA = "/admin/en-linea/campanas";
type Kind = "percent" | "fixed" | "per_unit";

// M15 — crear (con su cupón) o editar una campaña. Rediseño 2026-10: crear es una vista propia
// (/campanas/nueva) en 4 secciones; al crearla manda a su página de edición, donde se sube la
// imagen (necesita el id).
export function CampaignForm({
  host,
  products,
  campaign,
  brandAccent,
  image,
}: {
  host: string; // <slug>.altavision.ai
  products: CouponProduct[];
  campaign?: Campaign;
  brandAccent: string;
  image?: React.ReactNode; // al editar: la imagen de la oferta, en «Cómo se ve el chat»
}) {
  const router = useRouter();
  const [error, setError] = useState("");
  const [saved, setSaved] = useState(false);
  const [pending, setPending] = useState(false);
  const [slug, setSlug] = useState(campaign?.slug ?? "");
  const [active, setActive] = useState(campaign?.active ?? true);
  const [useAccent, setUseAccent] = useState(!!campaign?.accent);
  const [accent, setAccent] = useState(campaign?.accent ?? "#2294D0");
  const [withCoupon, setWithCoupon] = useState(true);
  const [kind, setKind] = useState<Kind>("percent");
  const [scope, setScope] = useState<"all" | "some">("some");

  async function action(formData: FormData) {
    if (!campaign && withCoupon && scope === "some" && !formData.get("skus")) {
      setError("Elige al menos un producto para el cupón");
      return;
    }
    setPending(true);
    setSaved(false);
    const res = campaign ? await updateCampaign(campaign.id, formData) : await createCampaign(formData);
    setPending(false);
    setError(res.error);
    if (res.error) return;
    if (campaign) setSaved(true);
    else if ("id" in res && res.id) router.push(`${LISTA}/${res.id}`);
  }

  return (
    <form action={action} className="flex flex-col gap-5">
      <RdSection n={1} title="El link" desc="La dirección que vas a compartir y un nombre para encontrarla.">
        {campaign ? (
          <RdField label="Dirección del link">
            <a href={`https://${host}/${campaign.slug}`} target="_blank" rel="noopener" className="font-rdmono text-sm text-rd-navy hover:underline">
              {host}/{campaign.slug}
            </a>
          </RdField>
        ) : (
          <RdField
            label="Dirección del link"
            htmlFor="cmp-slug"
            hint={
              <>
                Minúsculas, números y guiones. <b className="text-rd-ink">No se puede cambiar después.</b>
              </>
            }
          >
            <div className="flex h-[46px] overflow-hidden rounded-[10px] border border-rd-input bg-white focus-within:border-rd-green focus-within:ring-[3px] focus-within:ring-rd-green/20">
              <span className="flex max-w-[55%] items-center truncate border-r border-rd-input bg-[#f3f4f8] px-3 font-rdmono text-sm text-rd-sub">
                {host}/
              </span>
              <input
                id="cmp-slug"
                name="slug"
                required
                maxLength={60}
                pattern="[a-z0-9]+(-[a-z0-9]+)*"
                placeholder="oferta-taladros"
                value={slug}
                onChange={(e) => setSlug(e.target.value.toLowerCase().replace(/[^a-z0-9-]/g, ""))}
                className="min-w-0 flex-1 bg-transparent px-3 font-rdmono text-sm focus:outline-none"
              />
            </div>
          </RdField>
        )}
        <RdField label="Nombre interno" optional="solo lo ves tú" htmlFor="cmp-name">
          <input id="cmp-name" name="name" required maxLength={120} defaultValue={campaign?.name} placeholder="Taladros de octubre" className={rdInput} />
        </RdField>
        <RdPair>
          <div className="flex flex-col justify-end">
            <div className="flex h-[46px] items-center justify-between gap-3 rounded-[10px] border border-rd-input bg-white px-3.5">
              <span className="text-[15px] font-semibold">Activa</span>
              <RdSwitch checked={active} onChange={setActive} name="active" label="Activa" />
            </div>
          </div>
          <RdField label="Vence el" optional htmlFor="cmp-expires">
            <input id="cmp-expires" type="date" name="expires_at" defaultValue={campaign?.expires_at ?? ""} className={rdInput} />
          </RdField>
        </RdPair>
      </RdSection>

      <RdSection n={2} title="La oferta" desc="Qué dice el cliente al abrir el link y qué debe saber tu asistente.">
        <RdField
          label="Primer mensaje del cliente"
          htmlFor="cmp-message"
          hintTop
          hint="Aparece como si el cliente lo escribiera, y el asistente le contesta. Cada apertura del link cuenta como conversación."
        >
          <textarea
            id="cmp-message"
            name="message"
            required
            rows={2}
            maxLength={500}
            defaultValue={campaign?.message}
            placeholder="Hola, quiero ver los taladros que están en oferta"
            className={rdTextarea}
          />
        </RdField>
        <RdField
          label="Instrucciones para el asistente"
          htmlFor="cmp-offer"
          hintTop
          hint="El cliente no lo ve. El cupón, sus productos y el vencimiento se los pasamos automáticamente."
        >
          <textarea
            id="cmp-offer"
            name="offer"
            required
            rows={3}
            maxLength={2000}
            defaultValue={campaign?.offer}
            placeholder="15% de descuento en taladros inalámbricos y de banco durante octubre."
            className={rdTextarea}
          />
        </RdField>
      </RdSection>

      <RdSection n={3} title="Cómo se ve el chat" desc="El encabezado arriba del chat.">
        <RdPair>
          <RdField label="Título" optional htmlFor="cmp-title" hint="Vacío: «¡Hola! Soy el asistente de…»">
            <input id="cmp-title" name="title" maxLength={120} defaultValue={campaign?.title ?? ""} placeholder="Taladros con 15%" className={rdInput} />
          </RdField>
          <RdField label="Subtítulo" optional htmlFor="cmp-subtitle">
            <input id="cmp-subtitle" name="subtitle" maxLength={300} defaultValue={campaign?.subtitle ?? ""} placeholder="Solo en octubre" className={rdInput} />
          </RdField>
        </RdPair>
        <RdField label="Color del encabezado">
          <div role="radiogroup" aria-label="Color del encabezado" className="grid gap-3 [grid-template-columns:repeat(auto-fit,minmax(200px,1fr))]">
            {(
              [
                [false, "Color de tu marca", "El de Marca", brandAccent],
                [true, "Color propio", "Solo esta campaña", accent],
              ] as const
            ).map(([own, title, sub, color]) => (
              <button
                key={title}
                type="button"
                role="radio"
                aria-checked={useAccent === own}
                onClick={() => setUseAccent(own)}
                className={cn(
                  "flex min-h-[56px] items-center gap-3 rounded-[10px] border bg-white px-3.5 text-left",
                  useAccent === own ? "border-rd-green ring-1 ring-rd-green" : "border-rd-input hover:border-rd-navy",
                )}
              >
                <span className="h-5 w-5 shrink-0 rounded-[5px] border border-black/10" style={{ background: color }} />
                <span className="flex flex-col">
                  <span className="text-sm font-semibold">{title}</span>
                  <span className="text-xs text-rd-sub">{sub}</span>
                </span>
              </button>
            ))}
          </div>
        </RdField>
        {useAccent && (
          <RdField label="Color propio" htmlFor="cmp-accent">
            <input type="hidden" name="use_accent" value="on" />
            <input
              id="cmp-accent"
              type="color"
              name="accent"
              value={accent}
              onChange={(e) => setAccent(e.target.value)}
              className="h-[46px] w-24 cursor-pointer rounded-[10px] border border-rd-input bg-white p-1"
            />
          </RdField>
        )}
        {image}
      </RdSection>

      {campaign ? (
        campaign.coupon && (
          <RdSection n={4} title="Cupón" desc="Se aplica solo en el carrito al llegar por este link.">
            <p className="m-0 text-sm text-rd-sub">
              Cupón <span className="font-rdmono font-semibold text-rd-ink">{campaign.coupon.code}</span>
              {campaign.coupon.skus && <> · solo {campaign.coupon.skus.join(", ")}</>}. Sus términos no se cambian; para otro descuento,
              crea otra campaña.
            </p>
          </RdSection>
        )
      ) : (
        <RdSection n={4} title="Cupón" desc="Descuento que se aplica solo en el carrito al llegar por este link.">
          <RdSwitchRow
            title="Incluir cupón"
            desc={
              <>
                Se pone solo en el carrito. Código: <span className="font-rdmono font-semibold text-rd-ink">{(slug || "el-link").toUpperCase()}</span>
              </>
            }
          >
            <RdSwitch checked={withCoupon} onChange={setWithCoupon} name="with_coupon" label="Incluir cupón" />
          </RdSwitchRow>
          {withCoupon && (
            <>
              <RdField label="Tipo de descuento">
                <input type="hidden" name="kind" value={kind} />
                <RdSegmented
                  label="Tipo de descuento"
                  value={kind}
                  onChange={setKind}
                  options={[
                    { value: "percent", label: "Porcentaje %" },
                    { value: "fixed", label: "Monto fijo $" },
                    { value: "per_unit", label: "Por pieza $" },
                  ]}
                />
              </RdField>
              <RdField label={kind === "percent" ? "Porcentaje" : kind === "per_unit" ? "Pesos por pieza" : "Cantidad ($)"} htmlFor="cmp-value">
                <input id="cmp-value" name="value" type="number" required min="0.01" step="0.01" placeholder="15" className={`${rdInput} max-w-[220px]`} />
              </RdField>
              <RdField label="¿A qué productos aplica?" htmlFor="cmp-scope">
                <select
                  id="cmp-scope"
                  name="scope"
                  value={scope}
                  onChange={(e) => setScope(e.target.value as "all" | "some")}
                  className={`${rdInput} cursor-pointer`}
                >
                  <option value="some">Solo algunos productos</option>
                  <option value="all">Todos los productos</option>
                </select>
              </RdField>
              {scope === "some" && <SkuPicker products={products} inputClassName="h-[46px] rounded-[10px] border-rd-input text-[15px]" />}
              <div className="flex flex-col gap-[22px] border-t border-rd-div pt-[22px]">
                <span className="text-xs font-bold uppercase tracking-[.08em] text-rd-sub">Límites · opcionales</span>
                <RdPair>
                  <RdField label="Máximo de usos" htmlFor="cmp-max">
                    <input id="cmp-max" name="max_uses" type="number" min="1" step="1" placeholder="Sin límite" className={rdInput} />
                  </RdField>
                  <RdField label="Compra mínima $" htmlFor="cmp-min">
                    <input id="cmp-min" name="min_total" type="number" min="0.01" step="0.01" placeholder="Sin mínimo" className={rdInput} />
                  </RdField>
                </RdPair>
              </div>
            </>
          )}
        </RdSection>
      )}

      <RdStickyBar>
        {error && <p className="m-0 text-sm text-destructive">{error}</p>}
        <RdMsg msg={saved ? { ok: true, text: "Guardado. El chat lo toma en menos de un minuto." } : null} />
        <Link href={LISTA} className={rdBtnSecondary}>
          Cancelar
        </Link>
        <button type="submit" disabled={pending} className={rdBtn}>
          {pending ? "Guardando…" : campaign ? "Guardar cambios" : "Crear campaña"}
        </button>
      </RdStickyBar>
    </form>
  );
}

// La imagen de la oferta, arriba del chat. Se sube aparte (al elegirla) porque es un archivo.
export function CampaignImage({ id, url }: { id: string; url: string | null }) {
  const [current, setCurrent] = useState(url);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const fileRef = useRef<HTMLInputElement>(null);

  async function pick(f: File | null | undefined) {
    if (!f) return;
    setBusy(true);
    setError("");
    const fd = new FormData();
    fd.set("file", f);
    const r = await uploadCampaignImage(id, fd);
    setBusy(false);
    if (r.error) setError(r.error);
    else if (r.url) setCurrent(r.url);
    if (fileRef.current) fileRef.current.value = "";
  }

  return (
    <RdField label="Imagen de la oferta" optional error={error}>
      <label className="flex cursor-pointer items-center gap-4 rounded-[12px] border border-dashed border-rd-input bg-rd-bg p-4 hover:border-rd-navy">
        <span className="flex h-16 w-24 shrink-0 items-center justify-center overflow-hidden rounded-[10px] border border-rd-line bg-white text-[11px] text-rd-dis">
          {current ? (
            // eslint-disable-next-line @next/next/no-img-element
            <img src={current} alt="" className="h-full w-full object-cover" />
          ) : (
            "Sin imagen"
          )}
        </span>
        <span className="flex min-w-0 flex-col gap-0.5">
          <span className="text-sm font-semibold text-rd-navy">{busy ? "Subiendo…" : current ? "Cambiar imagen" : "Subir imagen"}</span>
          <span className="text-[13px] text-rd-sub">Sin imagen, el chat muestra tu logo. PNG, JPG, WebP o SVG · máx. 900 KB. Se sube al elegirla.</span>
        </span>
        <input
          ref={fileRef}
          type="file"
          accept="image/png,image/jpeg,image/webp,image/svg+xml"
          onChange={(e) => void pick(e.target.files?.[0])}
          disabled={busy}
          className="sr-only"
        />
      </label>
    </RdField>
  );
}
