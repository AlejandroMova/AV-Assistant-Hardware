"use client";

import { useState, useTransition } from "react";
import { useRouter } from "next/navigation";
import { AlertCircle } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Label } from "@/components/ui/label";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { createQuote } from "../actions";

// ponytail: un solo formulario, no un stepper — tres campos caben en pantalla y
// el "wizard" es el etiquetado. Si algún día piden paso a paso, es un
// useState<step>, no una librería.
export function Wizard() {
  const router = useRouter();
  const [pending, start] = useTransition();
  const [error, setError] = useState("");

  function onSubmit(formData: FormData) {
    setError("");
    start(async () => {
      const r = await createQuote(formData);
      if (r.ok) {
        router.push(`/quotes/${r.id}`);
      } else {
        setError(r.message);
      }
    });
  }

  return (
    <form action={onSubmit} className="grid gap-5">
      <div className="grid gap-1.5">
        <Label htmlFor="request">What did your client ask for?</Label>
        <Textarea
          id="request"
          name="request"
          rows={4}
          required
          minLength={3}
          maxLength={4000}
          placeholder="e.g. Exterior paint for a 400 sq ft wall, plus a drill and screws to hang shelving."
          disabled={pending}
        />
      </div>
      <div className="grid gap-1.5">
        <Label htmlFor="budget">Did they set a budget?</Label>
        <Input id="budget" name="budget" maxLength={200} placeholder="e.g. under $150 (optional)" disabled={pending} />
      </div>
      <div className="grid gap-1.5">
        <Label htmlFor="preferences">Any other preferences?</Label>
        <Textarea
          id="preferences"
          name="preferences"
          rows={3}
          maxLength={2000}
          placeholder="Brand, color, timeline… (optional)"
          disabled={pending}
        />
      </div>

      {error && (
        <Alert variant="destructive">
          <AlertCircle className="h-4 w-4" />
          <AlertDescription>{error}</AlertDescription>
        </Alert>
      )}

      <Button type="submit" disabled={pending} className="justify-self-start">
        {pending ? "Generating quote…" : "Generate quote"}
      </Button>
      {pending && (
        <p className="text-xs text-muted-foreground">
          This can take up to a minute — the agent is checking your catalog and, when needed, the web.
        </p>
      )}
    </form>
  );
}
