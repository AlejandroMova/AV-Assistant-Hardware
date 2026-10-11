import { notFound } from "next/navigation";
import { apiGet } from "@/lib/api";
import { RdError, RdHeader, RdPage } from "@/components/rd";
import { RdBack } from "@/components/rd-back";
import type { Campaign } from "../actions";
import { CampaignForm, CampaignImage } from "../campaign-form";

export const dynamic = "force-dynamic";

// M15 — editar una campaña y subir su imagen. El cupón no se edita (como cualquier cupón).
export default async function CampanaPage({ params }: { params: { id: string } }) {
  let data: { slug: string; campaigns: Campaign[] } | null = null;
  let accent = "#141a6b";
  let error = "";
  try {
    const [d, branding] = await Promise.all([
      apiGet<{ slug: string; campaigns: Campaign[] }>("/api/campaigns"),
      apiGet<{ brand_accent: string }>("/api/branding"),
    ]);
    data = d;
    accent = branding.brand_accent;
  } catch (e) {
    error = /"detail":"([^"]*)"/.exec(String(e))?.[1] ?? String(e);
  }
  const c = data?.campaigns.find((x) => x.id === params.id);
  if (data && !c) notFound();

  return (
    <RdPage>
      <RdHeader back={<RdBack href="/admin/en-linea/campanas">Campañas</RdBack>} title={c?.name ?? "Campaña"} />
      {error && <RdError>{error}</RdError>}
      {data && c && (
        <CampaignForm
          host={`${data.slug}.altavision.ai`}
          products={[]}
          campaign={c}
          brandAccent={accent}
          image={<CampaignImage id={c.id} url={c.image_url} />}
        />
      )}
    </RdPage>
  );
}
