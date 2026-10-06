import Link from "next/link";
import { Megaphone } from "lucide-react";
import { apiGet } from "@/lib/api";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import type { CouponProduct } from "../../cupones/actions";
import { deleteCampaign, setCampaignActive, type Campaign } from "./actions";
import { CampaignForm } from "./campaign-form";

export const dynamic = "force-dynamic";

const money = (n: number) =>
  "$" + Number(n).toLocaleString("es-MX", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

// "2026-10-31" -> "31/10/2026", sin pasar por Date (que lo leería en UTC y movería el día).
const day = (iso: string) => iso.split("-").reverse().join("/");

function descuento(c: NonNullable<Campaign["coupon"]>) {
  const cuanto = c.kind === "percent" ? `${Number(c.value)}%` : money(c.value) + (c.kind === "per_unit" ? " / pieza" : "");
  return c.skus ? `${cuanto} en ${c.skus.length} producto${c.skus.length === 1 ? "" : "s"}` : cuanto;
}

// M15 — campañas del asistente en línea: links con su mensaje, oferta, cupón y look propios.
export default async function CampanasPage() {
  let data: { slug: string; campaigns: Campaign[] } | null = null;
  let products: CouponProduct[] = [];
  let error = "";
  try {
    [data, products] = await Promise.all([
      apiGet<{ slug: string; campaigns: Campaign[] }>("/api/campaigns"),
      apiGet<CouponProduct[]>("/api/campaigns/products"),
    ]);
  } catch (e) {
    error = /"detail":"([^"]*)"/.exec(String(e))?.[1] ?? String(e);
  }
  const host = data ? `${data.slug}.altavision.ai` : "";

  return (
    <div className="mx-auto max-w-5xl px-6 py-8 sm:px-8">
      <div className="mb-2 flex items-center gap-3">
        <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-primary/10 text-primary">
          <Megaphone className="h-5 w-5" />
        </div>
        <h1 className="font-display text-2xl font-semibold tracking-tight text-foreground">Campañas</h1>
      </div>
      <p className="mb-6 text-sm text-muted-foreground">
        Un link del asistente en línea para cada oferta: abre el chat con tu mensaje, el cupón ya puesto y el asistente
        sabiendo de la oferta. Los números cuentan desde que se abre el link.
      </p>

      {error && (
        <Alert variant="destructive" className="mb-6">
          <AlertDescription>{error}</AlertDescription>
        </Alert>
      )}

      {data && (
        <div className="mb-6 overflow-x-auto rounded-lg border">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Campaña</TableHead>
                <TableHead>Cupón</TableHead>
                <TableHead>Vence</TableHead>
                <TableHead className="text-right">Conversaciones</TableHead>
                <TableHead className="text-right">Pedidos</TableHead>
                <TableHead className="text-right">Ventas</TableHead>
                <TableHead>Estado</TableHead>
                <TableHead />
              </TableRow>
            </TableHeader>
            <TableBody>
              {data.campaigns.map((c) => (
                <TableRow key={c.id}>
                  <TableCell>
                    <Link href={`/admin/en-linea/campanas/${c.id}`} className="block font-semibold hover:underline">
                      {c.name}
                    </Link>
                    <a
                      href={`https://${host}/${c.slug}`}
                      target="_blank"
                      rel="noopener"
                      className="block font-mono text-xs text-primary hover:underline"
                    >
                      {host}/{c.slug}
                    </a>
                  </TableCell>
                  <TableCell>
                    {c.coupon ? (
                      <>
                        <span className="block font-mono text-xs font-semibold">{c.coupon.code}</span>
                        <span className="block text-xs text-muted-foreground">
                          {descuento(c.coupon)} · {c.coupon.uses}
                          {c.coupon.max_uses != null && ` / ${c.coupon.max_uses}`} usos
                        </span>
                      </>
                    ) : (
                      "—"
                    )}
                  </TableCell>
                  <TableCell>{c.expires_at ? day(c.expires_at) : "—"}</TableCell>
                  <TableCell className="text-right">{c.conversaciones}</TableCell>
                  <TableCell className="text-right">{c.pedidos}</TableCell>
                  <TableCell className="text-right">{money(c.ventas)}</TableCell>
                  <TableCell>
                    <Badge variant={c.active ? "success" : "secondary"}>{c.active ? "Activa" : "Inactiva"}</Badge>
                  </TableCell>
                  <TableCell>
                    <div className="flex justify-end gap-2">
                      <form action={setCampaignActive.bind(null, c, !c.active)}>
                        <Button type="submit" variant="outline" size="sm">
                          {c.active ? "Desactivar" : "Activar"}
                        </Button>
                      </form>
                      <form action={deleteCampaign.bind(null, c.id)}>
                        <Button type="submit" variant="outline" size="sm">
                          Borrar
                        </Button>
                      </form>
                    </div>
                  </TableCell>
                </TableRow>
              ))}
              {data.campaigns.length === 0 && (
                <TableRow>
                  <TableCell colSpan={8} className="text-center text-muted-foreground">
                    Sin campañas todavía.
                  </TableCell>
                </TableRow>
              )}
            </TableBody>
          </Table>
        </div>
      )}

      {data && (
        <Card>
          <CardHeader className="pb-3">
            <CardTitle className="text-base">Nueva campaña</CardTitle>
          </CardHeader>
          <CardContent>
            <CampaignForm host={host} products={products} />
          </CardContent>
        </Card>
      )}
    </div>
  );
}
