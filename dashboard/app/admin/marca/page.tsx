import { Palette } from "lucide-react";
import { apiGet } from "@/lib/api";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { BrandingForm } from "./branding-form";
import type { Branding } from "./actions";

export const dynamic = "force-dynamic";

// M5 — nivel admin (por tenant). Los 4 campos brand_* de `tenants` + un preview en
// vivo del chat (iframe de /{qr_token}, reusa applyBrand() de chat.html sin tocarlo).
type BrandingResponse = Branding & { stores: { id: string; name: string; qr_token: string }[] };

export default async function MarcaPage() {
  let data: BrandingResponse | null = null;
  let error = "";
  try {
    data = await apiGet<BrandingResponse>("/api/branding");
  } catch (e) {
    error = String(e);
  }

  return (
    <div className="mx-auto max-w-5xl px-6 py-8 sm:px-8">
      <div className="mb-6 flex items-center gap-3">
        <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-accent-50 text-accent-600">
          <Palette className="h-5 w-5" />
        </div>
        <h1 className="text-2xl font-semibold tracking-tight text-brand-ink">Marca</h1>
      </div>
      {error && (
        <Alert variant="destructive" className="mb-6">
          <AlertDescription className="font-mono text-xs">{error}</AlertDescription>
        </Alert>
      )}
      {data && <BrandingForm initial={data} qrToken={data.stores[0]?.qr_token ?? null} />}
    </div>
  );
}
