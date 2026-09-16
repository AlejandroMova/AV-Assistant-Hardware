"use client";

import { useState } from "react";
import { Building2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { updateStoreProfile, type StoreProfile } from "./store-profile-actions";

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
