import Link from "next/link";
import { ArrowLeft, Image as ImageIcon } from "lucide-react";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { listFotos, type Fotos } from "./actions";
import { FotosView } from "./view";

export const dynamic = "force-dynamic";

// Catálogo → «Fotos»: quitar o subir la foto de un producto (admin). La misma vista la usa
// /superadmin/[tid]/catalogo/fotos.
export default async function FotosPage({ searchParams }: { searchParams: { q?: string; todos?: string; offset?: string } }) {
  const q = searchParams.q ?? "";
  const todos = !!searchParams.todos;
  const offset = Math.max(0, Number(searchParams.offset) || 0);
  let data: Fotos = { items: [], more: false };
  let error = "";
  try {
    data = await listFotos(q, todos, offset);
  } catch (e) {
    error = String(e);
  }

  return (
    <div className="mx-auto max-w-3xl px-6 py-8 sm:px-8">
      <Link href="/admin/catalogo" className="mb-4 inline-flex items-center gap-1.5 text-sm text-muted-foreground hover:text-foreground">
        <ArrowLeft className="h-3.5 w-3.5" /> Catálogo
      </Link>
      <div className="mb-6 flex items-center gap-3">
        <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-primary/10 text-primary">
          <ImageIcon className="h-5 w-5" />
        </div>
        <h1 className="font-display text-2xl font-semibold tracking-tight text-foreground">Fotos de productos</h1>
      </div>
      {error ? (
        <Alert variant="destructive">
          <AlertDescription className="font-mono text-xs">{error}</AlertDescription>
        </Alert>
      ) : (
        <FotosView data={data} q={q} todos={todos} offset={offset} />
      )}
    </div>
  );
}
