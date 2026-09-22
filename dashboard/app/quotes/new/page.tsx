import { AlertTriangle, PlusCircle } from "lucide-react";
import { apiGet } from "@/lib/api";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Wizard } from "./wizard";

export const dynamic = "force-dynamic";

type Me = { credits?: number };

// Q2 — el wizard es UNA pantalla con las 3 preguntas, no un stepper: tres campos
// caben en pantalla y el "wizard" es el etiquetado. Con 0 créditos no se monta el
// formulario — el 402 del backend es el enforcement real, esto es la mitad que
// esconde (plans.py: "el backend enforcea; el frontend solo esconde").
export default async function NewQuotePage() {
  let credits = 0;
  try {
    credits = (await apiGet<Me>("/api/me")).credits ?? 0;
  } catch {
    // Sin /api/me se deja pasar — el backend igual corta con 402 si no hay saldo.
    credits = 1;
  }

  return (
    <div className="mx-auto max-w-2xl px-6 py-8 sm:px-8">
      <div className="mb-6 flex items-center gap-3">
        <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-primary/10 text-primary">
          <PlusCircle className="h-5 w-5" />
        </div>
        <h1 className="font-display text-2xl font-semibold tracking-tight text-foreground">New quote</h1>
      </div>

      {credits <= 0 ? (
        <Alert variant="destructive">
          <AlertTriangle className="h-4 w-4" />
          <AlertTitle>Out of credits</AlertTitle>
          <AlertDescription>
            New quotes can&apos;t be created right now. Existing quotes can still be edited and
            downloaded. Contact altavision to add more credits.
          </AlertDescription>
        </Alert>
      ) : (
        <Wizard />
      )}
    </div>
  );
}
