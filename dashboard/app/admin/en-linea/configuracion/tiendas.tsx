"use client";

import { useState, useTransition } from "react";
import { cn } from "@/lib/utils";
import { RdField, RdMsg, RdSection, RdStickyBar, RdSwitch, RdSwitchRow, rdBtn, rdInput, rdTextarea } from "@/components/rd";
import { ZONAS } from "@/components/store-profile-form";
import { updateAssistantSettings, updateStoreProfile, type StoreProfile } from "@/components/store-profile-actions";
import { saveStoreOrders } from "@/app/admin/marca/actions";
import type { OnlineData } from "@/components/tenant-settings";
import { OnlineSettingsForm } from "./form";

type Sucursal = StoreProfile & { orders_enabled: boolean };

// Rediseño 2026-10: pestañas «Chat en línea» | una por sucursal. Cada pestaña guarda con el
// endpoint de siempre: el en línea con PUT /api/online/settings, la sucursal con
// PUT /api/stores/{id}/profile (+ las instrucciones del superadmin con su propio PUT).
export function TiendasTabs({
  online,
  sucursales,
  tenantId,
  paths,
  pagosHref,
}: {
  online: OnlineData | null;
  sucursales: Sucursal[];
  tenantId?: string;
  paths: string[]; // pantallas que muestran el perfil de la tienda (Marca y esta)
  pagosHref: string;
}) {
  const tabs = [...(online ? [{ id: "online", label: "Chat en línea" }] : []), ...sucursales.map((s) => ({ id: s.id, label: s.name }))];
  const [tab, setTab] = useState(tabs[0]?.id ?? "");
  const sucursal = sucursales.find((s) => s.id === tab);

  if (tabs.length === 0) return <p className="text-sm text-rd-sub">Esta cuenta todavía no tiene sucursales.</p>;

  return (
    <div className="flex flex-col gap-5">
      <div role="tablist" className="flex gap-1 overflow-x-auto overflow-y-hidden border-b border-rd-line [scrollbar-width:none]">
        {tabs.map((t) => (
          <button
            key={t.id}
            type="button"
            role="tab"
            aria-selected={t.id === tab}
            onClick={() => setTab(t.id)}
            className={cn(
              "-mb-px min-h-[44px] shrink-0 whitespace-nowrap border-b-[3px] px-3 text-[15px]",
              t.id === tab ? "border-rd-navy font-semibold text-rd-ink" : "border-transparent font-medium text-rd-sub hover:text-rd-ink",
            )}
          >
            {t.label}
          </button>
        ))}
      </div>

      {tab === "online" && online && (
        <>
          <p className="m-0 flex flex-wrap items-center gap-2 text-sm text-rd-sub">
            Tus clientes lo abren en{" "}
            <a href={`https://${online.slug}.altavision.ai`} target="_blank" rel="noopener" className="font-rdmono font-medium text-rd-navy hover:underline">
              {online.slug}.altavision.ai
            </a>
            <span className="rounded-full bg-rd-note px-2.5 py-0.5 text-xs font-semibold text-rd-ink2">
              {online.conversaciones}
              {online.conv_limit ? ` de ${online.conv_limit}` : ""} conversaciones este mes
            </span>
          </p>
          <OnlineSettingsForm key="online" s={online} tenantId={tenantId} pagosHref={pagosHref} />
        </>
      )}
      {sucursal && <SucursalForm key={sucursal.id} store={sucursal} tenantId={tenantId} paths={paths} />}
    </div>
  );
}

function SucursalForm({ store, tenantId, paths }: { store: Sucursal; tenantId?: string; paths: string[] }) {
  const [saving, setSaving] = useState(false);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  // Instrucciones especiales: solo el superadmin (la lista de /api/admin/... trae el campo).
  const superadmin = !!tenantId;

  async function onSubmit(formData: FormData) {
    setSaving(true);
    setMsg(null);
    try {
      // Sin name ni welcome_subtitle en el formulario: el backend no los toca (los edita Marca).
      await updateStoreProfile(store.id, paths, formData);
      if (superadmin) await updateAssistantSettings(store.id, paths, formData);
      setMsg({ ok: true, text: "Guardado. Los cambios llegan al asistente en aproximadamente un minuto." });
    } catch (e) {
      setMsg({ ok: false, text: `Error: ${String(e)}` });
    }
    setSaving(false);
  }

  return (
    <form action={onSubmit} className="flex flex-col gap-5">
      <RdSection n={1} title="Tu tienda" desc="Lo que el asistente necesita saber para atender bien.">
        <RdField label="A qué se dedica y a quién le vende" htmlFor={`desc-${store.id}`} hint="El cliente no lo ve. El asistente lo usa para entender qué preguntas atender.">
          <textarea
            id={`desc-${store.id}`}
            name="description"
            rows={3}
            maxLength={2000}
            defaultValue={store.description ?? ""}
            placeholder="Ej. Distribuidor de tornillería industrial para contratistas en Houston, TX."
            className={rdTextarea}
          />
        </RdField>
        <RdField label="Zona horaria" htmlFor={`tz-${store.id}`} hint="Para la analítica (horas pico, días) y el vencimiento de cupones.">
          <select id={`tz-${store.id}`} name="timezone" defaultValue={store.timezone} className={`${rdInput} cursor-pointer`}>
            {/* Una zona guardada fuera de la lista (puesta por API) se sigue viendo. */}
            {!ZONAS.some(([z]) => z === store.timezone) && <option value={store.timezone}>{store.timezone}</option>}
            {ZONAS.map(([z, label]) => (
              <option key={z} value={z}>{label}</option>
            ))}
          </select>
        </RdField>
      </RdSection>

      <RdSection n={2} title="Mapa de pasillos" desc="Con esto el asistente le dice al cliente dónde encontrar cada producto.">
        <RdField label="Una sección por línea" htmlFor={`map-${store.id}`} optional>
          <textarea
            id={`map-${store.id}`}
            name="store_map"
            rows={7}
            maxLength={5000}
            defaultValue={store.store_map ?? ""}
            placeholder={"Pasillo 1: Pintura y accesorios\nPasillo 2: Plomería\n..."}
            className={`${rdTextarea} font-rdmono text-sm`}
          />
        </RdField>
      </RdSection>

      <RdSection n={3} title="Pedidos desde el chat" desc="Si el cliente puede armar un carrito y mandar su pedido desde el chat.">
        <OrdersSwitch store={store} tenantId={tenantId} />
      </RdSection>

      {superadmin && (
        <RdSection n={4} title="Instrucciones especiales" desc="Solo superadmin. Van al final del prompt de esta tienda.">
          <RdField label="Instrucciones para el asistente" htmlFor={`req-${store.id}`} optional>
            <textarea
              id={`req-${store.id}`}
              name="special_request"
              rows={4}
              maxLength={2000}
              defaultValue={store.special_request ?? ""}
              placeholder="ej. No mandes al cliente a buscar en los pasillos: todo se pide en el mostrador."
              className={rdTextarea}
            />
          </RdField>
        </RdSection>
      )}

      <RdStickyBar>
        <RdMsg msg={msg} />
        <button type="submit" disabled={saving} className={rdBtn}>
          {saving ? "Guardando…" : "Guardar cambios"}
        </button>
      </RdStickyBar>
    </form>
  );
}

// Carrito y pedidos de una sucursal (029_store_orders.sql): guarda al cambiar, como antes en
// Marca, y regresa el interruptor si falla.
function OrdersSwitch({ store, tenantId }: { store: Sucursal; tenantId?: string }) {
  const [enabled, setEnabled] = useState(store.orders_enabled);
  const [error, setError] = useState("");
  const [pending, startTransition] = useTransition();

  function save(next: boolean) {
    setEnabled(next);
    setError("");
    startTransition(async () => {
      const r = await saveStoreOrders(store.id, next, tenantId);
      if (!r.ok) {
        setEnabled(!next);
        setError(r.message);
      }
    });
  }

  return (
    <div className="flex flex-col gap-2">
      <RdSwitchRow
        title="Carrito y pedidos"
        desc="Apagado, el asistente solo responde preguntas: sin carrito, cupón ni botón «Agregar». Se guarda al cambiarlo."
      >
        <RdSwitch checked={enabled} onChange={save} disabled={pending} label="Carrito y pedidos" />
      </RdSwitchRow>
      {error && <p className="m-0 text-[13px] text-destructive">{error}</p>}
    </div>
  );
}
