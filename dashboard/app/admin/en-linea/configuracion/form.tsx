"use client";

import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { ZONAS } from "@/components/store-profile-form";
import { saveOnlineSettings } from "./actions";

export type OnlineSettings = {
  name: string;
  description: string | null;
  timezone: string;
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

function Dias({ prefijo, min, max }: { prefijo: string; min: number; max: number }) {
  return (
    <div className="flex items-center gap-2 text-sm">
      de <Input type="number" name={`${prefijo}_days_min`} min={0} max={90} defaultValue={min} className="w-20" required />
      a <Input type="number" name={`${prefijo}_days_max`} min={0} max={90} defaultValue={max} className="w-20" required />
      días
    </div>
  );
}

// M14 — todo lo configurable del asistente en línea. Un solo formulario, un solo PUT.
export function OnlineSettingsForm({ s, tenantId }: { s: OnlineSettings; tenantId?: string }) {
  const [catalogMode, setCatalogMode] = useState(s.catalog_mode);
  const [pickupMode, setPickupMode] = useState(s.pickup_mode);
  const [envio, setEnvio] = useState(s.shipping_enabled);
  const [saving, setSaving] = useState(false);
  const [msg, setMsg] = useState<{ ok: boolean; message: string } | null>(null);

  async function onSubmit(formData: FormData) {
    setSaving(true);
    setMsg(await saveOnlineSettings(tenantId, formData));
    setSaving(false);
  }

  const sinSucursales = s.sucursales.length === 0;

  return (
    <form action={onSubmit} className="grid gap-6">
      <Card>
        <CardHeader className="pb-3">
          <CardTitle className="text-base">General</CardTitle>
        </CardHeader>
        <CardContent className="grid gap-4">
          <Campo label="Nombre que ve el cliente">
            <Input name="name" required maxLength={200} defaultValue={s.name} />
          </Campo>
          <Campo label="A qué se dedica el negocio y a quién le vende" hint="El asistente lo usa para entender qué preguntas atender.">
            <Textarea name="description" rows={3} maxLength={2000} defaultValue={s.description ?? ""} />
          </Campo>
          <Campo label="Texto de bienvenida del chat" hint="Sale junto a Polito al abrir el chat en línea. Vacío = «Te ayudo a resolver tu proyecto y encontrar qué comprar.»">
            <Input name="welcome_subtitle" maxLength={200} defaultValue={s.welcome_subtitle ?? ""} />
          </Campo>
          <Campo label="Zona horaria" hint="Fechas de los pedidos, tiempos de entrega, analítica y vencimiento de cupones.">
            <select name="timezone" defaultValue={s.timezone} className={selectClass}>
              {ZONAS.map(([v, l]) => (
                <option key={v} value={v}>{l}</option>
              ))}
            </select>
          </Campo>
          <div className="grid gap-4 sm:grid-cols-2">
            <Campo label="Teléfono o WhatsApp de contacto" hint="A dónde manda el asistente lo que no puede resolver.">
              <Input name="contact_phone" maxLength={40} defaultValue={s.contact_phone ?? ""} placeholder="614 123 4567" />
            </Campo>
            <Campo label="Horario de atención" hint="También es el horario para recoger.">
              <Input name="hours" maxLength={300} defaultValue={s.hours ?? ""} placeholder="Lunes a sábado, 8:00 a 19:00" />
            </Campo>
          </div>
          <Campo label="Aviso de privacidad (link)" hint="Vacío = el aviso genérico de altavision. Se muestra al pedir los datos del cliente.">
            <Input name="privacy_url" type="url" maxLength={500} defaultValue={s.privacy_url ?? ""} placeholder="https://…" />
          </Campo>
        </CardContent>
      </Card>

      <Card>
        <CardHeader className="pb-3">
          <CardTitle className="text-base">Catálogo</CardTitle>
        </CardHeader>
        <CardContent className="grid gap-4">
          <Campo label="De dónde salen los productos">
            <select name="catalog_mode" value={catalogMode} onChange={(e) => setCatalogMode(e.target.value as OnlineSettings["catalog_mode"])} className={selectClass}>
              <option value="propio">Catálogo propio (se sube en Catálogo, como una sucursal)</option>
              <option value="sucursal" disabled={sinSucursales}>El de una sucursal</option>
              <option value="todas" disabled={sinSucursales}>Todas las sucursales juntas</option>
            </select>
          </Campo>
          {catalogMode === "sucursal" && (
            <Campo label="Sucursal">
              <select name="catalog_store_id" defaultValue={s.catalog_store_id ?? ""} required className={selectClass}>
                <option value="" disabled>Elige una</option>
                {s.sucursales.map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}
              </select>
            </Campo>
          )}
          {catalogMode === "todas" && (
            <p className="text-sm text-muted-foreground">
              Si un producto está en varias sucursales, el precio y la existencia salen de la que subió su catálogo más recientemente. El pedido se recoge
              en una sola sucursal: si lleva productos que esa sucursal no tiene, la tienda lo resuelve con el cliente.
            </p>
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader className="pb-3">
          <CardTitle className="text-base">Recoger en tienda</CardTitle>
        </CardHeader>
        <CardContent className="grid gap-4">
          {sinSucursales && (
            <p className="text-sm text-destructive">Todavía no hay sucursales: pídele a altavision que dé de alta dónde se recoge.</p>
          )}
          <Campo label="Dónde recoge el cliente">
            <select name="pickup_mode" value={pickupMode} onChange={(e) => setPickupMode(e.target.value as OnlineSettings["pickup_mode"])} className={selectClass}>
              <option value="elige">El cliente elige la sucursal</option>
              <option value="fija" disabled={sinSucursales}>Siempre en la misma sucursal</option>
            </select>
          </Campo>
          {pickupMode === "fija" && (
            <Campo label="Sucursal de recogida">
              <select name="pickup_store_id" defaultValue={s.pickup_store_id ?? ""} required className={selectClass}>
                <option value="" disabled>Elige una</option>
                {s.sucursales.map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}
              </select>
            </Campo>
          )}
          <Campo label="Tiempo para tenerlo listo" hint="0 = el mismo día.">
            <Dias prefijo="pickup" min={s.pickup_days_min} max={s.pickup_days_max} />
          </Campo>
        </CardContent>
      </Card>

      <Card>
        <CardHeader className="pb-3">
          <CardTitle className="text-base">Envío a domicilio</CardTitle>
        </CardHeader>
        <CardContent className="grid gap-4">
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" name="shipping_enabled" checked={envio} onChange={(e) => setEnvio(e.target.checked)} />
            Hacemos envíos
          </label>
          {envio && !s.pay_link && (
            <p className="rounded-md bg-warning-100 px-3 py-2 text-sm text-warning-800">
              Los envíos solo se pagan con tarjeta: el cliente no verá la opción de envío hasta que en Marca → «Pagos con
              tarjeta» prendas el pago del en línea y guardes la llave de tu proveedor.
            </p>
          )}
          {envio && (
            <>
              <div className="grid gap-4 sm:grid-cols-2">
                <Campo label="Costo del envío ($)">
                  <Input type="number" name="shipping_cost" min={0} step="0.01" defaultValue={s.shipping_cost} required />
                </Campo>
                <Campo label="Envío gratis desde ($)" hint="Vacío = nunca gratis. Se compara contra los productos, ya con el cupón.">
                  <Input type="number" name="free_shipping_from" min={1} step="0.01" defaultValue={s.free_shipping_from ?? ""} />
                </Campo>
              </div>
              <Campo label="Tiempo de entrega">
                <Dias prefijo="shipping" min={s.shipping_days_min} max={s.shipping_days_max} />
              </Campo>
              <Campo label="A dónde envían" hint="Solo informativo: se lo decimos al cliente, no bloquea pedidos.">
                <Input name="shipping_coverage" maxLength={300} defaultValue={s.shipping_coverage ?? ""} placeholder="Solo Chihuahua capital" />
              </Campo>
            </>
          )}
          {/* Con el envío apagado los campos no se muestran, pero el PUT los manda igual. */}
          {!envio && (
            <>
              <input type="hidden" name="shipping_cost" value={s.shipping_cost} />
              <input type="hidden" name="free_shipping_from" value={s.free_shipping_from ?? ""} />
              <input type="hidden" name="shipping_days_min" value={s.shipping_days_min} />
              <input type="hidden" name="shipping_days_max" value={s.shipping_days_max} />
              <input type="hidden" name="shipping_coverage" value={s.shipping_coverage ?? ""} />
            </>
          )}
        </CardContent>
      </Card>

      <div className="flex items-center gap-3">
        <Button type="submit" disabled={saving}>{saving ? "Guardando…" : "Guardar"}</Button>
        {msg && <p className={`text-sm ${msg.ok ? "text-success-700" : "text-destructive"}`}>{msg.message}</p>}
      </div>
    </form>
  );
}
