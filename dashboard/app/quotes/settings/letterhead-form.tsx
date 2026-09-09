"use client";

import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Label } from "@/components/ui/label";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { updateQuoteSettings, type QuoteSettings } from "../actions";

// ponytail: un textarea para el membrete, no cinco columnas separadas — si algún
// día piden campos estructurados (p.ej. para exportar a un ERP), ahí se parten.
export function LetterheadForm({ initial }: { initial: QuoteSettings }) {
  const [saving, setSaving] = useState(false);
  const [msg, setMsg] = useState("");

  async function onSubmit(formData: FormData) {
    setSaving(true);
    setMsg("");
    try {
      await updateQuoteSettings(formData);
      setMsg("Saved.");
    } catch (e) {
      setMsg(`Error: ${String(e)}`);
    }
    setSaving(false);
  }

  return (
    <Card>
      <CardHeader className="pb-3">
        <CardTitle className="text-base">Letterhead & defaults</CardTitle>
      </CardHeader>
      <CardContent>
        <form action={onSubmit} className="grid gap-3">
          <div className="grid gap-1.5">
            <Label htmlFor="quote_from">Company letterhead</Label>
            <Textarea
              id="quote_from"
              name="quote_from"
              rows={4}
              maxLength={2000}
              defaultValue={initial.quote_from ?? ""}
              placeholder={"Gulf Coast Supply\n1200 Industrial Blvd, Houston, TX 77001\n(713) 555-0142  |  sales@gulfcoastsupply.com"}
            />
            <p className="text-xs text-muted-foreground">Printed at the top of every PDF quote.</p>
          </div>
          <div className="grid gap-1.5">
            <Label htmlFor="quote_tax_rate">Default sales tax %</Label>
            <Input
              id="quote_tax_rate" name="quote_tax_rate" type="number"
              min={0} max={99.999} step="0.001"
              defaultValue={initial.quote_tax_rate}
              className="max-w-[10rem]"
            />
            <p className="text-xs text-muted-foreground">Pre-fills every new quote; editable per quote.</p>
          </div>
          <div className="grid gap-1.5">
            <Label htmlFor="quote_terms">Default terms</Label>
            <Textarea
              id="quote_terms" name="quote_terms" rows={2} maxLength={4000}
              defaultValue={initial.quote_terms ?? ""} placeholder="Net 30. Prices valid for 30 days."
            />
          </div>
          <Button type="submit" disabled={saving} className="justify-self-start">
            {saving ? "Saving…" : "Save"}
          </Button>
          {msg && (
            <p className={`text-sm ${msg.startsWith("Error") ? "text-destructive" : "text-success-700"}`}>{msg}</p>
          )}
        </form>
      </CardContent>
    </Card>
  );
}
