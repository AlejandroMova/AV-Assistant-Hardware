import { Settings } from "lucide-react";
import { apiGet } from "@/lib/api";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { StoreProfileForm } from "@/components/store-profile-form";
import type { StoreProfile } from "@/components/store-profile-actions";
import type { QuoteSettings } from "../actions";
import { LetterheadForm } from "./letterhead-form";

export const dynamic = "force-dynamic";

export default async function QuotesSettingsPage() {
  let settings: QuoteSettings | null = null;
  let stores: StoreProfile[] = [];
  let error = "";
  try {
    [settings, stores] = await Promise.all([
      apiGet<QuoteSettings>("/api/quotes/settings"),
      apiGet<StoreProfile[]>("/api/stores"),
    ]);
  } catch (e) {
    error = String(e);
  }

  return (
    <div className="mx-auto max-w-2xl px-6 py-8 sm:px-8">
      <div className="mb-6 flex items-center gap-3">
        <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-primary/10 text-primary">
          <Settings className="h-5 w-5" />
        </div>
        <h1 className="font-display text-2xl font-semibold tracking-tight text-foreground">Settings</h1>
      </div>

      {error && (
        <Alert variant="destructive" className="mb-6">
          <AlertDescription className="font-mono text-xs">{error}</AlertDescription>
        </Alert>
      )}

      {settings && (
        <div className="flex flex-col gap-6">
          <LetterheadForm initial={settings} />

          {stores.length > 0 && (
            <div className="flex flex-col gap-5">
              <h2 className="font-display text-lg font-semibold text-foreground">Store profile</h2>
              <p className="-mt-3 text-sm text-muted-foreground">
                Who this business is and who it sells to — the agent uses this to draft quotes in
                the right tone.
              </p>
              {stores.map((s) => (
                // showMap=false: el mapa de pasillos es del asistente en tienda, no
                // significa nada para cotizar.
                <StoreProfileForm key={s.id} store={s} paths={["/quotes/settings"]} showMap={false} />
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
