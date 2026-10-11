import { apiGet } from "@/lib/api";
import { RdError, RdHeader, RdPage } from "@/components/rd";
import { RdBack } from "@/components/rd-back";
import type { CouponProduct } from "../../../cupones/actions";
import { CampaignForm } from "../campaign-form";

export const dynamic = "force-dynamic";

// Rediseño 2026-10 — crear campaña en su propia vista (antes iba debajo de la tabla).
export default async function NuevaCampanaPage() {
  let slug = "";
  let products: CouponProduct[] = [];
  let accent = "#141a6b";
  let error = "";
  try {
    const [data, prods, branding] = await Promise.all([
      apiGet<{ slug: string }>("/api/campaigns"),
      apiGet<CouponProduct[]>("/api/campaigns/products"),
      apiGet<{ brand_accent: string }>("/api/branding"),
    ]);
    slug = data.slug;
    products = prods;
    accent = branding.brand_accent;
  } catch (e) {
    error = /"detail":"([^"]*)"/.exec(String(e))?.[1] ?? String(e);
  }

  return (
    <RdPage>
      <RdHeader
        back={<RdBack href="/admin/en-linea/campanas">Campañas</RdBack>}
        title="Nueva campaña"
        desc="Crea un link que abre el chat con tu asistente ya hablando de una oferta."
      />
      {error ? <RdError>{error}</RdError> : <CampaignForm host={`${slug}.altavision.ai`} products={products} brandAccent={accent} />}
    </RdPage>
  );
}
