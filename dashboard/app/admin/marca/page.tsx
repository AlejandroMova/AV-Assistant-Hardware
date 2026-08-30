import Link from "next/link";
import { apiGet } from "@/lib/api";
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
    <main style={{ padding: 24, fontFamily: "system-ui, sans-serif", maxWidth: 980 }}>
      <Link href="/admin">← Panel</Link>
      <h1>Marca</h1>
      {error && <pre style={{ color: "#c00" }}>{error}</pre>}
      {data && <BrandingForm initial={data} qrToken={data.stores[0]?.qr_token ?? null} />}
    </main>
  );
}
