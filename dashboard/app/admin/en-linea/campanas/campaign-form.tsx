"use client";

import { useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import type { CouponProduct } from "../../cupones/actions";
import { SkuPicker } from "../../cupones/sku-picker";
import { createCampaign, updateCampaign, uploadCampaignImage, type Campaign } from "./actions";

const selectClass =
  "h-9 w-full rounded-md border border-input bg-transparent px-3 py-1 text-sm shadow-sm focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring";

function Campo({ label, hint, children }: { label: string; hint?: string; children: React.ReactNode }) {
  return (
    <div className="grid gap-1.5">
      <Label className="font-normal text-muted-foreground">{label}</Label>
      {children}
      {hint && <p className="text-xs text-muted-foreground">{hint}</p>}
    </div>
  );
}

function Seccion({ titulo, children }: { titulo: string; children: React.ReactNode }) {
  return (
    <div className="grid gap-4">
      <p className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">{titulo}</p>
      {children}
    </div>
  );
}

// M15 — crear (con su cupón) o editar una campaña. Al crearla manda a su página de edición,
// donde se sube la imagen (necesita el id).
export function CampaignForm({
  host,
  products,
  campaign,
}: {
  host: string; // <slug>.altavision.ai
  products: CouponProduct[];
  campaign?: Campaign;
}) {
  const router = useRouter();
  const [error, setError] = useState("");
  const [saved, setSaved] = useState(false);
  const [pending, setPending] = useState(false);
  const [slug, setSlug] = useState(campaign?.slug ?? "");
  const [useAccent, setUseAccent] = useState(!!campaign?.accent);
  const [withCoupon, setWithCoupon] = useState(true);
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
    else if ("id" in res && res.id) router.push(`/admin/en-linea/campanas/${res.id}`);
  }

  return (
    <form action={action} className="grid gap-8">
      <Seccion titulo="Link">
        {campaign ? (
          <p className="font-mono text-sm">
            {host}/{campaign.slug}
          </p>
        ) : (
          <Campo label="Dirección" hint="Minúsculas, números y guiones. No se puede cambiar después.">
            <div className="flex items-center gap-1 text-sm">
              <span className="font-mono text-muted-foreground">{host}/</span>
              <Input
                name="slug"
                required
                maxLength={60}
                pattern="[a-z0-9]+(-[a-z0-9]+)*"
                placeholder="oferta-taladros"
                value={slug}
                onChange={(e) => setSlug(e.target.value.toLowerCase().replace(/[^a-z0-9-]/g, ""))}
                className="font-mono"
              />
            </div>
          </Campo>
        )}
        <Campo label="Nombre (solo lo ves tú)">
          <Input name="name" required maxLength={120} defaultValue={campaign?.name} placeholder="Taladros de octubre" />
        </Campo>
        <div className="flex items-center gap-4 text-sm">
          <label className="flex items-center gap-2">
            <input type="checkbox" name="active" defaultChecked={campaign?.active ?? true} /> Activa
          </label>
          <label className="flex items-center gap-2">
            Vence el
            <Input type="date" name="expires_at" defaultValue={campaign?.expires_at ?? ""} className="w-44" />
          </label>
        </div>
      </Seccion>

      <Seccion titulo="La oferta">
        <Campo
          label="Mensaje que se manda solo al abrir el link"
          hint="Sale en el chat como si lo escribiera el cliente, y el asistente le contesta. Cada vez que alguien abre el link cuenta como conversación."
        >
          <Textarea
            name="message"
            required
            rows={2}
            maxLength={500}
            defaultValue={campaign?.message}
            placeholder="Hola, quiero ver los taladros que están en oferta"
          />
        </Campo>
        <Campo
          label="Qué es la oferta (para el asistente)"
          hint="El asistente lo lee para saber de la oferta. El cupón, sus productos y el vencimiento ya se los decimos nosotros."
        >
          <Textarea
            name="offer"
            required
            rows={3}
            maxLength={2000}
            defaultValue={campaign?.offer}
            placeholder="15% de descuento en taladros inalámbricos y de banco durante octubre."
          />
        </Campo>
      </Seccion>

      <Seccion titulo="Cómo se ve el chat">
        <div className="grid gap-4 sm:grid-cols-2">
          <Campo label="Título" hint="Vacío: «¡Hola! Soy el asistente de…»">
            <Input name="title" maxLength={120} defaultValue={campaign?.title ?? ""} placeholder="Taladros con 15%" />
          </Campo>
          <Campo label="Subtítulo (opcional)">
            <Input name="subtitle" maxLength={300} defaultValue={campaign?.subtitle ?? ""} placeholder="Solo en octubre" />
          </Campo>
        </div>
        <div className="flex items-center gap-3 text-sm">
          <label className="flex items-center gap-2">
            <input type="checkbox" name="use_accent" checked={useAccent} onChange={(e) => setUseAccent(e.target.checked)} />
            Color propio
          </label>
          <input
            type="color"
            name="accent"
            defaultValue={campaign?.accent ?? "#2294D0"}
            disabled={!useAccent}
            className="h-9 w-14 cursor-pointer rounded border border-input bg-transparent disabled:opacity-40"
          />
          {!useAccent && <span className="text-xs text-muted-foreground">Usa el color de tu marca.</span>}
        </div>
      </Seccion>

      {!campaign && (
        <Seccion titulo="Cupón">
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" name="with_coupon" checked={withCoupon} onChange={(e) => setWithCoupon(e.target.checked)} />
            Con cupón (se pone solo en el carrito; su código es{" "}
            <span className="font-mono">{(slug || "el-link").toUpperCase()}</span>)
          </label>
          {withCoupon && (
            <>
              <div className="grid gap-4 sm:grid-cols-2">
                <Campo label="Tipo de descuento">
                  <select name="kind" required className={selectClass}>
                    <option value="percent">Porcentaje (%)</option>
                    <option value="fixed">Cantidad fija ($)</option>
                    <option value="per_unit">Por pieza ($ por unidad)</option>
                  </select>
                </Campo>
                <Campo label="Cantidad o porcentaje">
                  <Input name="value" type="number" required min="0.01" step="0.01" placeholder="15" />
                </Campo>
              </div>
              <Campo label="Productos">
                <select
                  name="scope"
                  value={scope}
                  onChange={(e) => setScope(e.target.value as "all" | "some")}
                  className={selectClass}
                >
                  <option value="some">Solo algunos productos</option>
                  <option value="all">Todos los productos</option>
                </select>
                {scope === "some" && <SkuPicker products={products} />}
              </Campo>
              <div className="grid gap-4 sm:grid-cols-2">
                <Campo label="Máximo de usos (opcional)">
                  <Input name="max_uses" type="number" min="1" step="1" placeholder="Sin límite" />
                </Campo>
                <Campo label="Compra mínima $ (opcional)">
                  <Input name="min_total" type="number" min="0.01" step="0.01" placeholder="Sin mínimo" />
                </Campo>
              </div>
            </>
          )}
        </Seccion>
      )}

      {error && <p className="text-sm text-destructive">{error}</p>}
      {saved && <p className="text-sm text-emerald-500">Guardado. El chat lo toma en menos de un minuto.</p>}
      <Button type="submit" disabled={pending} className="justify-self-start">
        {pending ? "Guardando…" : campaign ? "Guardar cambios" : "Crear campaña"}
      </Button>
    </form>
  );
}

// La imagen de la oferta, arriba del chat. Se sube aparte porque es un archivo.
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
    <div className="grid gap-2">
      {current ? (
        // eslint-disable-next-line @next/next/no-img-element
        <img src={current} alt="" className="max-h-48 w-full max-w-md rounded-lg object-cover" />
      ) : (
        <p className="text-sm text-muted-foreground">Sin imagen: el chat muestra tu logo.</p>
      )}
      <Input
        ref={fileRef}
        type="file"
        accept="image/png,image/jpeg,image/webp,image/svg+xml"
        onChange={(e) => void pick(e.target.files?.[0])}
        disabled={busy}
        className="max-w-xs"
      />
      <p className="text-xs text-muted-foreground">PNG, JPG, WebP o SVG · máximo 900KB.</p>
      {error && <p className="text-sm text-destructive">{error}</p>}
    </div>
  );
}
