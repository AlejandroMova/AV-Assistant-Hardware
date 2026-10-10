import { ClipboardList } from "lucide-react";
import { apiGet } from "@/lib/api";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { OrdersBoard } from "@/components/orders-board";
import { faltaOperador, orderStats, type OrderStat } from "@/components/orders-actions";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";

export const dynamic = "force-dynamic";

type Me = { email: string; operadores?: string[] };

export default async function AdminOrdenesPage() {
  let email = "";
  let sinOperador = false;
  let stats: OrderStat[] = [];
  let error = "";
  try {
    const me = await apiGet<Me>("/api/me");
    email = me.email;
    sinOperador = await faltaOperador(me.operadores);
    stats = await orderStats();
  } catch (e) {
    error = String(e);
  }

  return (
    <div className="mx-auto max-w-7xl px-6 py-8 sm:px-8">
      <div className="mb-6 flex items-center gap-3">
        <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-primary/10 text-primary">
          <ClipboardList className="h-5 w-5" />
        </div>
        <h1 className="font-display text-2xl font-semibold tracking-tight text-foreground">Órdenes</h1>
      </div>

      <OrdersBoard me={email} isAdmin sinOperador={sinOperador} />

      <div className="mt-10">
        <h2 className="mb-3 font-mono text-sm font-semibold uppercase tracking-wide text-muted-foreground">
          Por empleado
        </h2>
        {error && (
          <Alert variant="destructive">
            <AlertDescription className="font-mono text-xs">{error}</AlertDescription>
          </Alert>
        )}
        {!error && stats.length === 0 && (
          <p className="text-sm text-muted-foreground">Nadie ha tomado una orden todavía.</p>
        )}
        {!error && stats.length > 0 && (
          <div className="overflow-x-auto rounded-lg border">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Empleado</TableHead>
                  <TableHead className="text-right">Tomadas</TableHead>
                  <TableHead className="text-right">Completadas</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {stats.map((s) => (
                  <TableRow key={s.taken_by}>
                    <TableCell>{s.taken_by}</TableCell>
                    <TableCell className="text-right">{s.taken}</TableCell>
                    <TableCell className="text-right">{s.completed}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </div>
        )}
      </div>
    </div>
  );
}
