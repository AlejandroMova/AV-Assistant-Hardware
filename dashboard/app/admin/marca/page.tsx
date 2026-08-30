import Link from "next/link";
import { ArrowLeft } from "lucide-react";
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
    <main className="mx-auto max-w-5xl p-8">
      <Link href="/admin" className="mb-4 inline-flex items-center gap-1.5 text-sm text-muted-foreground hover:text-foreground">
        <ArrowLeft className="h-3.5 w-3.5" /> Panel
      </Link>
      <h1 className="mb-6 text-2xl font-semibold tracking-tight text-brand-ink">Marca</h1>
      {error && (
        <Alert variant="destructive" className="mb-6">
          <AlertDescription className="font-mono text-xs">{error}</AlertDescription>
        </Alert>
      )}
      {data && <BrandingForm initial={data} qrToken={data.stores[0]?.qr_token ?? null} />}
    </main>
  );
}
