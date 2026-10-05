import { TicketPercent } from "lucide-react";
import { apiGet } from "@/lib/api";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { deleteCoupon, setCouponActive, type Coupon, type CouponProduct } from "./actions";
import { NewCouponForm } from "./new-coupon-form";

export const dynamic = "force-dynamic";

const money = (n: number) =>
  "$" + Number(n).toLocaleString("es-MX", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

// "2026-10-31" -> "31/10/2026", sin pasar por Date (que lo leería en UTC y movería el día).
const day = (iso: string) => iso.split("-").reverse().join("/");

export default async function CuponesPage() {
  let coupons: Coupon[] = [];
  let stores: { id: string; name: string }[] = [];
  let products: CouponProduct[] = [];
  let error = "";
  try {
    [coupons, stores, products] = await Promise.all([
      apiGet<Coupon[]>("/api/coupons"),
      apiGet<{ id: string; name: string }[]>("/api/stores"),
      apiGet<CouponProduct[]>("/api/coupons/products"),
    ]);
  } catch (e) {
    error = String(e);
  }
  const multiStore = stores.length > 1;

  return (
    <div className="mx-auto max-w-5xl px-6 py-8 sm:px-8">
      <div className="mb-6 flex items-center gap-3">
        <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-primary/10 text-primary">
          <TicketPercent className="h-5 w-5" />
        </div>
        <h1 className="font-display text-2xl font-semibold tracking-tight text-foreground">Cupones</h1>
      </div>

      {error && (
        <Alert variant="destructive" className="mb-6">
          <AlertDescription className="font-mono text-xs">{error}</AlertDescription>
        </Alert>
      )}

      {!error && (
        <div className="mb-6 overflow-x-auto rounded-lg border">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Cupón</TableHead>
                {multiStore && <TableHead>Tienda</TableHead>}
                <TableHead>Descuento</TableHead>
                <TableHead>Usos</TableHead>
                <TableHead>Vence</TableHead>
                <TableHead>Compra mín.</TableHead>
                <TableHead>Estado</TableHead>
                <TableHead />
              </TableRow>
            </TableHeader>
            <TableBody>
              {coupons.map((c) => (
                <TableRow key={c.id}>
                  <TableCell>
                    <span className="block font-mono font-semibold">{c.code}</span>
                    {c.description && <span className="block text-xs text-muted-foreground">{c.description}</span>}
                  </TableCell>
                  {multiStore && <TableCell>{c.store_name}</TableCell>}
                  <TableCell>
                    {c.kind === "percent" ? `${Number(c.value)}%` : money(c.value)}
                    {c.kind === "per_unit" && " / pieza"}
                    {c.skus && (
                      <span className="block text-xs text-muted-foreground" title={c.skus.join(", ")}>
                        Solo: {c.skus.slice(0, 3).join(", ")}
                        {c.skus.length > 3 && ` +${c.skus.length - 3}`}
                      </span>
                    )}
                  </TableCell>
                  <TableCell>
                    {c.uses}
                    {c.max_uses != null && ` / ${c.max_uses}`}
                  </TableCell>
                  <TableCell>{c.expires_at ? day(c.expires_at) : "—"}</TableCell>
                  <TableCell>{c.min_total != null ? money(c.min_total) : "—"}</TableCell>
                  <TableCell>
                    <Badge variant={c.active ? "success" : "secondary"}>{c.active ? "Activo" : "Inactivo"}</Badge>
                  </TableCell>
                  <TableCell>
                    <div className="flex justify-end gap-2">
                      <form action={setCouponActive.bind(null, c.id, !c.active)}>
                        <Button type="submit" variant="outline" size="sm">
                          {c.active ? "Desactivar" : "Activar"}
                        </Button>
                      </form>
                      <form action={deleteCoupon.bind(null, c.id)}>
                        <Button type="submit" variant="outline" size="sm">
                          Borrar
                        </Button>
                      </form>
                    </div>
                  </TableCell>
                </TableRow>
              ))}
              {coupons.length === 0 && (
                <TableRow>
                  <TableCell colSpan={multiStore ? 8 : 7} className="text-center text-muted-foreground">
                    Sin cupones todavía.
                  </TableCell>
                </TableRow>
              )}
            </TableBody>
          </Table>
        </div>
      )}

      {!error && (
        <Card>
          <CardHeader className="pb-3">
            <CardTitle className="text-base">Nuevo cupón</CardTitle>
          </CardHeader>
          <CardContent>
            <NewCouponForm stores={stores} products={products} />
          </CardContent>
        </Card>
      )}
    </div>
  );
}
