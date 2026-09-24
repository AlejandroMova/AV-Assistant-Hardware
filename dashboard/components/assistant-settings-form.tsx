"use client";

import { useState } from "react";
import { Bot } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { updateAssistantSettings, type StoreProfile } from "./store-profile-actions";

// Solo superadmin (/superadmin/[tid]/marca): lo que cambia cómo se comporta el
// asistente de ESTA tienda. Mismo patrón que StoreProfileForm, una Card por tienda.
export function AssistantSettingsForm({ store, paths }: { store: StoreProfile; paths: string[] }) {
  const [saving, setSaving] = useState(false);
  const [msg, setMsg] = useState("");
  const action = updateAssistantSettings.bind(null, store.id, paths);

  async function onSubmit(formData: FormData) {
    setSaving(true);
    setMsg("");
    try {
      await action(formData);
      setMsg("Guardado. Los cambios llegan al chat en aproximadamente un minuto (caché).");
    } catch (e) {
      setMsg(`Error: ${String(e)}`);
    }
    setSaving(false);
  }

  return (
    <Card>
      <CardHeader className="pb-3">
        <CardTitle className="flex items-center gap-2 text-base">
          <Bot className="h-4 w-4 text-muted-foreground" /> {store.name}
        </CardTitle>
      </CardHeader>
      <CardContent>
        <form action={onSubmit} className="grid gap-3">
          <div className="grid gap-1.5">
            <Label htmlFor={`sub-${store.id}`} className="font-normal text-muted-foreground">
              Subtítulo de bienvenida del chat (vacío = el de siempre)
            </Label>
            <Input
              id={`sub-${store.id}`}
              name="welcome_subtitle"
              maxLength={200}
              defaultValue={store.welcome_subtitle ?? ""}
              placeholder="ej. Pregúntame por un producto y te digo si lo tenemos. Lo pides en el mostrador."
            />
          </div>
          <div className="grid gap-1.5">
            <Label htmlFor={`req-${store.id}`} className="font-normal text-muted-foreground">
              Instrucciones especiales para el asistente (van al final del prompt)
            </Label>
            <Textarea
              id={`req-${store.id}`}
              name="special_request"
              rows={4}
              maxLength={2000}
              defaultValue={store.special_request ?? ""}
              placeholder="ej. No mandes al cliente a buscar en los pasillos: todo se pide en el mostrador."
            />
          </div>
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
