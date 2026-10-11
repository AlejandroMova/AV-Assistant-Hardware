import Link from "next/link";
import { ArrowLeft, Image as ImageIcon } from "lucide-react";
import { apiGet } from "@/lib/api";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { listFotos, type Fotos } from "@/app/admin/catalogo/fotos/actions";
import { FotosView } from "@/app/admin/catalogo/fotos/view";

export const dynamic = "force-dynamic";

// «Fotos» del tenant elegido: misma vista que /admin/catalogo/fotos, con ?tenant_id=.
export default async function TenantFotos({
  params, searchParams,
}: { params: { tid: string }; searchParams: { q?: string; todos?: string; offset?: string } }) {
  const { tid } = params;
  const q = searchParams.q ?? "";
  const todos = !!searchParams.todos;
  const offset = Math.max(0, Number(searchParams.offset) || 0);
  let tenant: { name: string } | null = null;
  let data: Fotos = { items: [], more: false };
  let error = "";
  try {
    [tenant, data] = await Promise.all([
      apiGet<{ name: string }>(`/api/admin/tenants/${tid}`),
      listFotos(q, todos, offset, tid),
    ]);
  } catch (e) {
    error = String(e);
  }

  return (
    <div className="mx-auto max-w-3xl px-6 py-8 sm:px-8">
      <Link href={`/superadmin/${tid}/catalogo`} className="mb-4 inline-flex items-center gap-1.5 text-sm text-muted-foreground hover:text-foreground">
        <ArrowLeft className="h-3.5 w-3.5" /> Catálogo
      </Link>
      <div className="mb-6 flex items-center gap-3">
        <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-primary/10 text-primary">
          <ImageIcon className="h-5 w-5" />
        </div>
        <h1 className="font-display text-2xl font-semibold tracking-tight text-foreground">
          Fotos de productos{tenant ? ` — ${tenant.name}` : ""}
        </h1>
      </div>
      {error ? (
        <Alert variant="destructive">
          <AlertDescription className="font-mono text-xs">{error}</AlertDescription>
        </Alert>
      ) : (
        <FotosView data={data} q={q} todos={todos} offset={offset} tenantId={tid} />
      )}
    </div>
  );
}
