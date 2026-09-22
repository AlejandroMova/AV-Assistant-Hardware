import Link from "next/link";
import { ArrowLeft, FileText } from "lucide-react";
import { apiGet } from "@/lib/api";
import { Alert, AlertDescription } from "@/components/ui/alert";
import type { Quote } from "../actions";
import { QuoteEditor } from "./quote-editor";

export const dynamic = "force-dynamic";

export default async function QuoteDetailPage({ params }: { params: { qid: string } }) {
  const { qid } = params;
  let quote: Quote | null = null;
  let error = "";
  try {
    quote = await apiGet<Quote>(`/api/quotes/${qid}`);
  } catch (e) {
    error = String(e);
  }

  return (
    <div className="mx-auto max-w-4xl px-6 py-8 sm:px-8">
      <Link href="/quotes" className="mb-4 inline-flex items-center gap-1.5 text-sm text-muted-foreground hover:text-foreground">
        <ArrowLeft className="h-3.5 w-3.5" /> Quotes
      </Link>
      <div className="mb-6 flex items-center gap-3">
        <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-primary/10 text-primary">
          <FileText className="h-5 w-5" />
        </div>
        <h1 className="font-display text-2xl font-semibold tracking-tight text-foreground">
          {quote ? quote.number : "Quote"}
        </h1>
      </div>

      {error && (
        <Alert variant="destructive" className="mb-6">
          <AlertDescription className="font-mono text-xs">{error}</AlertDescription>
        </Alert>
      )}
      {quote && <QuoteEditor quote={quote} />}
    </div>
  );
}
