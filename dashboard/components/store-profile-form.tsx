"use client";

import { useState } from "react";
import { Building2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { updateStoreProfile, type StoreProfile } from "./store-profile-actions";

// Zona de la tienda: la analítica (horas pico, días) y el vencimiento de cupones van
// en esta hora. El backend acepta cualquier zona IANA; aquí solo las de MX y US.
export const ZONAS: [string, string][] = [
  ["America/Mexico_City", "México — Centro (CDMX, Guadalajara, Monterrey)"],
  ["America/Chihuahua", "México — Chihuahua"],
  ["America/Ciudad_Juarez", "México — Ciudad Juárez"],
  ["America/Mazatlan", "México — Pacífico (Sinaloa, Sonora, BCS)"],
  ["America/Tijuana", "México — Noroeste (Baja California)"],
  ["America/Cancun", "México — Sureste (Quintana Roo)"],
  ["America/New_York", "EE. UU. — Este"],
  ["America/Chicago", "EE. UU. — Centro"],
  ["America/Denver", "EE. UU. — Montaña"],
  ["America/Phoenix", "EE. UU. — Arizona"],
  ["America/Los_Angeles", "EE. UU. — Pacífico"],
];

const selectClass =
  "h-9 rounded-md border border-input bg-transparent px-3 py-1 text-sm shadow-sm focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring";

// Q0b — una Card por tienda, sin selector (misma decisión que Catálogo: subir
// perfil es una acción por tienda, no un reporte que se arme sobre una sola).
// `showMap`: el mapa de pasillos solo importa para el asistente en tienda —
// /quotes/settings no lo muestra, no significa nada para cotizar.
export function StoreProfileForm({
  store,
  paths,
  showMap = true,
}: {
  store: StoreProfile;
  paths: string[];
  showMap?: boolean;
}) {
  const [saving, setSaving] = useState(false);
  const [msg, setMsg] = useState("");
  const action = updateStoreProfile.bind(null, store.id, paths);

  async function onSubmit(formData: FormData) {
    setSaving(true);
    setMsg("");
    try {
      await action(formData);
      setMsg("Guardado. Los cambios llegan al agente en aproximadamente un minuto (caché).");
    } catch (e) {
      setMsg(`Error: ${String(e)}`);
    }
    setSaving(false);
  }

  return (
    <Card>
      <CardHeader className="pb-3">
        <CardTitle className="flex items-center gap-2 text-base">
          <Building2 className="h-4 w-4 text-muted-foreground" /> {store.name}
        </CardTitle>
      </CardHeader>
      <CardContent>
        <form action={onSubmit} className="grid gap-3">
          <div className="grid gap-1.5">
            <Label htmlFor={`name-${store.id}`} className="font-normal text-muted-foreground">
              Nombre de la tienda
            </Label>
            <Input id={`name-${store.id}`} name="name" required defaultValue={store.name} />
          </div>
          <div className="grid gap-1.5">
            <Label htmlFor={`desc-${store.id}`} className="font-normal text-muted-foreground">
              A qué se dedica el negocio y a quién le vende
            </Label>
            <Textarea
              id={`desc-${store.id}`}
              name="description"
              rows={3}
              maxLength={2000}
              defaultValue={store.description ?? ""}
              placeholder="ej. Distribuidor de tornillería industrial para contratistas en Houston, TX."
            />
          </div>
          {/* Junto a Polito en la bienvenida del chat; Cotizaciones (showMap=false) no tiene chat. */}
          {showMap && (
            <div className="grid gap-1.5">
              <Label htmlFor={`sub-${store.id}`} className="font-normal text-muted-foreground">
                Texto de bienvenida del chat (vacío = «Te ayudo a resolver tu proyecto y encontrar qué comprar.»)
              </Label>
              <Input
                id={`sub-${store.id}`}
                name="welcome_subtitle"
                maxLength={200}
                defaultValue={store.welcome_subtitle ?? ""}
              />
            </div>
          )}
          <div className="grid gap-1.5">
            <Label htmlFor={`tz-${store.id}`} className="font-normal text-muted-foreground">
              Zona horaria
            </Label>
            <select id={`tz-${store.id}`} name="timezone" defaultValue={store.timezone} className={selectClass}>
              {/* Una zona guardada fuera de la lista (puesta por API) se sigue viendo. */}
              {!ZONAS.some(([z]) => z === store.timezone) && <option value={store.timezone}>{store.timezone}</option>}
              {ZONAS.map(([z, label]) => (
                <option key={z} value={z}>
                  {label}
                </option>
              ))}
            </select>
          </div>
          {showMap && (
            <div className="grid gap-1.5">
              <Label htmlFor={`map-${store.id}`} className="font-normal text-muted-foreground">
                Mapa de pasillos (una sección por línea)
              </Label>
              <Textarea
                id={`map-${store.id}`}
                name="store_map"
                rows={6}
                maxLength={5000}
                defaultValue={store.store_map ?? ""}
                placeholder={"Pasillo 1: Pintura y accesorios\nPasillo 2: Plomería\n..."}
                className="font-mono text-xs"
              />
            </div>
          )}
          <Button type="submit" disabled={saving} className="justify-self-start">
            {saving ? "Guardando…" : "Guardar"}
          </Button>
          {msg && (
            <p className={`text-sm ${msg.startsWith("Error") ? "text-destructive" : "text-success-700"}`}>
              {msg}
            </p>
          )}
        </form>
      </CardContent>
    </Card>
  );
}
