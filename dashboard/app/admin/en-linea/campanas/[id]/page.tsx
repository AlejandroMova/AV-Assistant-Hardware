import Link from "next/link";
import { notFound } from "next/navigation";
import { Megaphone } from "lucide-react";
import { apiGet } from "@/lib/api";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import type { Campaign } from "../actions";
import { CampaignForm, CampaignImage } from "../campaign-form";

export const dynamic = "force-dynamic";

// M15 — editar una campaña y subir su imagen. El cupón no se edita (como cualquier cupón).
export default async function CampanaPage({ params }: { params: { id: string } }) {
  let data: { slug: string; campaigns: Campaign[] } | null = null;
  let error = "";
  try {
    data = await apiGet<{ slug: string; campaigns: Campaign[] }>("/api/campaigns");
  } catch (e) {
    error = /"detail":"([^"]*)"/.exec(String(e))?.[1] ?? String(e);
  }
  const c = data?.campaigns.find((x) => x.id === params.id);
  if (data && !c) notFound();

  return (
    <div className="mx-auto max-w-3xl px-6 py-8 sm:px-8">
      <Link href="/admin/en-linea/campanas" className="text-sm text-muted-foreground hover:text-foreground">
        ← Campañas
      </Link>
      <div className="mb-6 mt-2 flex items-center gap-3">
        <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-primary/10 text-primary">
          <Megaphone className="h-5 w-5" />
        </div>
        <h1 className="font-display text-2xl font-semibold tracking-tight text-foreground">{c?.name ?? "Campaña"}</h1>
      </div>

      {error && (
        <Alert variant="destructive" className="mb-6">
          <AlertDescription>{error}</AlertDescription>
        </Alert>
      )}

      {data && c && (
        <div className="grid gap-6">
          <Card>
            <CardHeader className="pb-3">
              <CardTitle className="text-base">Imagen de la oferta</CardTitle>
            </CardHeader>
            <CardContent>
              <CampaignImage id={c.id} url={c.image_url} />
            </CardContent>
          </Card>
          <Card>
            <CardHeader className="pb-3">
              <CardTitle className="text-base">Campaña</CardTitle>
            </CardHeader>
            <CardContent>
              {c.coupon && (
                <p className="mb-6 text-sm text-muted-foreground">
                  Cupón <span className="font-mono font-semibold text-foreground">{c.coupon.code}</span>
                  {c.coupon.skus && <> · solo {c.coupon.skus.join(", ")}</>}. Sus términos no se cambian; para otro
                  descuento, crea otra campaña.
                </p>
              )}
              <CampaignForm host={`${data.slug}.altavision.ai`} products={[]} campaign={c} />
            </CardContent>
          </Card>
        </div>
      )}
    </div>
  );
}
