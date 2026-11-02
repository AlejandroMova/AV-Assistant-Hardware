"use client";

import { useState } from "react";
import Link from "next/link";
import { RdField, RdMsg, RdPair, RdSection, RdStickyBar, RdSwitch, RdSwitchRow, rdBtn, rdInput, rdTextarea } from "@/components/rd";
import { ZONAS } from "@/components/store-profile-form";
import { saveOnlineSettings } from "./actions";

// Valor guardado (lo lee el prompt) → lo que ve el admin.
const IDIOMAS = [["Spanish (México)", "Español (México)"], ["English (United States)", "Inglés (Estados Unidos)"]];

export type OnlineSettings = {
  name: string;
  description: string | null;
  timezone: string;
  language: string;
  catalog_mode: "propio" | "sucursal" | "todas";
  catalog_store_id: string | null;
  pickup_mode: "elige" | "fija";
  pickup_store_id: string | null;
  pickup_days_min: number;
  pickup_days_max: number;
  shipping_enabled: boolean;
  shipping_cost: string;
  free_shipping_from: string | null;
  shipping_days_min: number;
  shipping_days_max: number;
  shipping_coverage: string | null;
  contact_phone: string | null;
  hours: string | null;
  privacy_url: string | null;
  welcome_subtitle: string | null;
  slug: string;
  pay_link: boolean;
  sucursales: { id: string; name: string }[];
};

// PUT /api/online/settings guarda todo junto. Marca edita solo el nombre y la bienvenida, así que
// manda los demás campos tal como están guardados (sin esto se borrarían).
export function onlineFormData(s: OnlineSettings, cambios: Partial<Record<string, string>>): FormData {
  const fd = new FormData();
  const base: Record<string, string> = {
    name: s.name,
    description: s.description ?? "",
    timezone: s.timezone,
    language: s.language,
    catalog_mode: s.catalog_mode,
    catalog_store_id: s.catalog_store_id ?? "",
    pickup_mode: s.pickup_mode,
    pickup_store_id: s.pickup_store_id ?? "",
    pickup_days_min: String(s.pickup_days_min),
    pickup_days_max: String(s.pickup_days_max),
    shipping_cost: String(s.shipping_cost),
    free_shipping_from: s.free_shipping_from ?? "",
    shipping_days_min: String(s.shipping_days_min),
    shipping_days_max: String(s.shipping_days_max),
    shipping_coverage: s.shipping_coverage ?? "",
    contact_phone: s.contact_phone ?? "",
    hours: s.hours ?? "",
    privacy_url: s.privacy_url ?? "",
    welcome_subtitle: s.welcome_subtitle ?? "",
  };
  for (const [k, v] of Object.entries({ ...base, ...cambios })) fd.set(k, v ?? "");
  if (s.shipping_enabled) fd.set("shipping_enabled", "on");
  return fd;
}

const selectClass = `${rdInput} cursor-pointer`;

function Dias({ prefijo, min, max }: { prefijo: string; min: number; max: number }) {
  const cls = `${rdInput} !w-20 text-center`;
  return (
    <div className="flex items-center gap-2.5 text-[15px] text-rd-ink2">
      de <input type="number" name={`${prefijo}_days_min`} min={0} max={90} defaultValue={min} className={cls} required aria-label="Desde (días)" />
      a <input type="number" name={`${prefijo}_days_max`} min={0} max={90} defaultValue={max} className={cls} required aria-label="Hasta (días)" />
      días
    </div>
  );
}

// M14 — todo lo configurable del asistente en línea. Un solo formulario, un solo PUT.
// Rediseño 2026-10: es la pestaña «Chat en línea» de Tiendas y en línea; el nombre y la
// bienvenida se editan en Marca → «Cómo te presentas» y aquí van ocultos.
export function OnlineSettingsForm({ s, tenantId, pagosHref }: { s: OnlineSettings; tenantId?: string; pagosHref: string }) {
  const [catalogMode, setCatalogMode] = useState(s.catalog_mode);
  const [pickupMode, setPickupMode] = useState(s.pickup_mode);
  const [envio, setEnvio] = useState(s.shipping_enabled);
  const [saving, setSaving] = useState(false);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);

  async function onSubmit(formData: FormData) {
    setSaving(true);
    const r = await saveOnlineSettings(tenantId, formData);
    setMsg({ ok: r.ok, text: r.message });
    setSaving(false);
  }

  const sinSucursales = s.sucursales.length === 0;

  return (
    <form action={onSubmit} className="flex flex-col gap-5">
      <input type="hidden" name="name" value={s.name} />
      <input type="hidden" name="welcome_subtitle" value={s.welcome_subtitle ?? ""} />

      <RdSection n={1} title="Tu negocio" desc="Lo que el asistente necesita saber para atender bien.">
        <RdField label="A qué se dedica y a quién le vende" htmlFor="on-desc" hint="El cliente no lo ve. El asistente lo usa para entender qué preguntas atender.">
          <textarea id="on-desc" name="description" rows={3} maxLength={2000} defaultValue={s.description ?? ""} className={rdTextarea} placeholder="Ej. Distribuidor de tornillería industrial para contratistas en Houston, TX." />
        </RdField>
        <RdField label="Idioma del asistente" htmlFor="on-lang" hint="En el que responde el chat. Lo que tú escribes (bienvenida, slogan) se queda como lo pusiste.">
          <select id="on-lang" name="language" defaultValue={s.language} className={selectClass}>
            {IDIOMAS.map(([v, l]) => (
              <option key={v} value={v}>{l}</option>
            ))}
          </select>
        </RdField>
        <RdField label="Zona horaria" htmlFor="on-tz" hint="Para fechas de pedidos, tiempos de entrega, analítica y vencimiento de cupones.">
          <select id="on-tz" name="timezone" defaultValue={s.timezone} className={selectClass}>
            {!ZONAS.some(([z]) => z === s.timezone) && <option value={s.timezone}>{s.timezone}</option>}
            {ZONAS.map(([v, l]) => (
              <option key={v} value={v}>{l}</option>
            ))}
          </select>
        </RdField>
      </RdSection>

      <RdSection n={2} title="Contacto y horario" desc="A dónde manda el asistente lo que no puede resolver.">
        <RdPair>
          <RdField label="Teléfono o WhatsApp" htmlFor="on-tel">
            <input id="on-tel" name="contact_phone" maxLength={40} defaultValue={s.contact_phone ?? ""} placeholder="614 123 4567" className={rdInput} />
          </RdField>
          <RdField label="Horario de atención" htmlFor="on-hours" hint="También es el horario para recoger.">
            <input id="on-hours" name="hours" maxLength={300} defaultValue={s.hours ?? ""} placeholder="Lunes a sábado, 8:00 a 19:00" className={rdInput} />
          </RdField>
        </RdPair>
        <RdField label="Aviso de privacidad" optional="link, opcional" htmlFor="on-priv" hint="Se muestra al pedir los datos del cliente. Vacío = aviso genérico de altavision.">
          <input id="on-priv" name="privacy_url" type="url" maxLength={500} defaultValue={s.privacy_url ?? ""} placeholder="https://…" className={rdInput} />
        </RdField>
      </RdSection>

      <RdSection n={3} title="Catálogo" desc="De dónde salen los productos que ofrece el chat en línea.">
        <RdField label="Origen de los productos" htmlFor="on-cat">
          <select id="on-cat" name="catalog_mode" value={catalogMode} onChange={(e) => setCatalogMode(e.target.value as OnlineSettings["catalog_mode"])} className={selectClass}>
            <option value="propio">Catálogo propio (se sube en Catálogo, como una sucursal)</option>
            <option value="sucursal" disabled={sinSucursales}>El de una sucursal</option>
            <option value="todas" disabled={sinSucursales}>Todas las sucursales juntas</option>
          </select>
        </RdField>
        {catalogMode === "sucursal" && (
          <RdField label="Sucursal" htmlFor="on-cat-store">
            <select id="on-cat-store" name="catalog_store_id" defaultValue={s.catalog_store_id ?? ""} required className={selectClass}>
              <option value="" disabled>Elige una</option>
              {s.sucursales.map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}
            </select>
          </RdField>
        )}
        {catalogMode === "todas" && (
          <p className="m-0 text-[13px] leading-[1.45] text-rd-sub">
            Si un producto está en varias sucursales, el precio y la existencia salen de la que subió su catálogo más recientemente. El pedido se recoge
            en una sola sucursal: si lleva productos que esa sucursal no tiene, la tienda lo resuelve con el cliente.
          </p>
        )}
      </RdSection>

      <RdSection n={4} title="Entregas" desc="Cómo recibe el cliente lo que compra.">
        <div className="flex flex-col gap-[22px]">
          <span className="text-[15px] font-bold">Recoger en tienda</span>
          {sinSucursales && (
            <p className="m-0 text-sm text-destructive">Todavía no hay sucursales: pídele a altavision que dé de alta dónde se recoge.</p>
          )}
          <RdField label="Dónde recoge el cliente" htmlFor="on-pick">
            <select id="on-pick" name="pickup_mode" value={pickupMode} onChange={(e) => setPickupMode(e.target.value as OnlineSettings["pickup_mode"])} className={selectClass}>
              <option value="elige">El cliente elige la sucursal</option>
              <option value="fija" disabled={sinSucursales}>Siempre en la misma sucursal</option>
            </select>
          </RdField>
          {pickupMode === "fija" && (
            <RdField label="Sucursal de recogida" htmlFor="on-pick-store">
              <select id="on-pick-store" name="pickup_store_id" defaultValue={s.pickup_store_id ?? ""} required className={selectClass}>
                <option value="" disabled>Elige una</option>
                {s.sucursales.map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}
              </select>
            </RdField>
          )}
          <RdField label="Tiempo para tenerlo listo" hint="0 = el mismo día.">
            <Dias prefijo="pickup" min={s.pickup_days_min} max={s.pickup_days_max} />
          </RdField>
        </div>

        <div className="flex flex-col gap-[22px] border-t border-rd-div pt-[22px]">
          <RdSwitchRow title="Envío a domicilio" desc="Actívalo si haces envíos.">
            <RdSwitch checked={envio} onChange={setEnvio} name="shipping_enabled" label="Envío a domicilio" />
          </RdSwitchRow>
          {envio && !s.pay_link && (
            <p className="m-0 rounded-[10px] border border-rd-orangebd bg-rd-warnbg px-4 py-3 text-sm text-rd-warntx">
              Los envíos solo se pagan con tarjeta: el cliente no verá la opción de envío hasta que en{" "}
              <Link href={pagosHref} className="font-semibold underline">Pagos y facturas</Link> prendas el pago del chat en línea y
              conectes tu cuenta NetPay.
            </p>
          )}
          {envio ? (
            <>
              <RdPair>
                <RdField label="Costo del envío ($)" htmlFor="on-ship-cost">
                  <input id="on-ship-cost" type="number" name="shipping_cost" min={0} step="0.01" defaultValue={s.shipping_cost} required className={rdInput} />
                </RdField>
                <RdField label="Envío gratis desde ($)" optional htmlFor="on-ship-free" hint="Vacío = nunca gratis. Se compara contra los productos, ya con el cupón.">
                  <input id="on-ship-free" type="number" name="free_shipping_from" min={1} step="0.01" defaultValue={s.free_shipping_from ?? ""} className={rdInput} />
                </RdField>
              </RdPair>
              <RdField label="Tiempo de entrega">
                <Dias prefijo="shipping" min={s.shipping_days_min} max={s.shipping_days_max} />
              </RdField>
              <RdField label="A dónde envían" optional htmlFor="on-ship-cov" hint="Solo informativo: se lo decimos al cliente, no bloquea pedidos.">
                <input id="on-ship-cov" name="shipping_coverage" maxLength={300} defaultValue={s.shipping_coverage ?? ""} placeholder="Solo Chihuahua capital" className={rdInput} />
              </RdField>
            </>
          ) : (
            // Con el envío apagado los campos no se muestran, pero el PUT los manda igual.
            <>
              <input type="hidden" name="shipping_cost" value={s.shipping_cost} />
              <input type="hidden" name="free_shipping_from" value={s.free_shipping_from ?? ""} />
              <input type="hidden" name="shipping_days_min" value={s.shipping_days_min} />
              <input type="hidden" name="shipping_days_max" value={s.shipping_days_max} />
              <input type="hidden" name="shipping_coverage" value={s.shipping_coverage ?? ""} />
            </>
          )}
        </div>
      </RdSection>

      <RdStickyBar>
        <RdMsg msg={msg} />
        <button type="submit" disabled={saving} className={rdBtn}>
          {saving ? "Guardando…" : "Guardar cambios"}
        </button>
      </RdStickyBar>
    </form>
  );
}
