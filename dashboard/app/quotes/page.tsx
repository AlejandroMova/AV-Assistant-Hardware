import Link from "next/link";
import { FileText, PlusCircle } from "lucide-react";
import { apiGet } from "@/lib/api";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import type { QuoteListItem } from "./actions";

export const dynamic = "force-dynamic";

function money(n: number) {
  return `$${n.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

export default async function QuotesPage() {
  let quotes: QuoteListItem[] = [];
  let error = "";
  try {
    quotes = await apiGet<QuoteListItem[]>("/api/quotes");
  } catch (e) {
    error = String(e);
  }

  return (
    <div className="mx-auto max-w-5xl px-6 py-8 sm:px-8">
      <div className="mb-6 flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3">
          <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-primary/10 text-primary">
            <FileText className="h-5 w-5" />
          </div>
          <div>
            <h1 className="font-display text-2xl font-semibold tracking-tight text-foreground">Quotes</h1>
            <p className="text-sm text-muted-foreground">
              {quotes.length} {quotes.length === 1 ? "quote" : "quotes"}
            </p>
          </div>
        </div>
        <Button asChild>
          <Link href="/quotes/new">
            <PlusCircle className="h-4 w-4" /> New quote
          </Link>
        </Button>
      </div>

      {error && (
        <Alert variant="destructive" className="mb-6">
          <AlertDescription className="font-mono text-xs">{error}</AlertDescription>
        </Alert>
      )}

      {!error && quotes.length === 0 && (
        <div className="flex flex-col items-center gap-3 rounded-lg border border-dashed py-16 text-center">
          <FileText className="h-8 w-8 text-muted-foreground" />
          <p className="text-sm font-medium text-foreground">No quotes yet</p>
          <p className="max-w-xs text-sm text-muted-foreground">
            Answer three questions about what your client needs and get a first draft in under a minute.
          </p>
          <Button asChild size="sm" className="mt-2">
            <Link href="/quotes/new">
              <PlusCircle className="h-4 w-4" /> New quote
            </Link>
          </Button>
        </div>
      )}

      {!error && quotes.length > 0 && (
        <div className="overflow-x-auto rounded-lg border">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Number</TableHead>
                <TableHead>Client</TableHead>
                <TableHead className="text-right">Total</TableHead>
                <TableHead>Status</TableHead>
                <TableHead>Date</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {quotes.map((q) => (
                <TableRow key={q.id}>
                  <TableCell>
                    <Link href={`/quotes/${q.id}`} className="font-medium text-primary hover:underline">
                      {q.number}
                    </Link>
                  </TableCell>
                  <TableCell>
                    {q.client_name ? (
                      <>
                        {q.client_name}
                        {q.client_company && (
                          <span className="text-muted-foreground"> · {q.client_company}</span>
                        )}
                      </>
                    ) : (
                      <span className="text-muted-foreground">—</span>
                    )}
                  </TableCell>
                  <TableCell className="text-right font-mono">{money(q.total)}</TableCell>
                  <TableCell>
                    <Badge variant={q.status === "sent" ? "success" : "secondary"} className="capitalize">
                      {q.status}
                    </Badge>
                  </TableCell>
                  <TableCell className="text-muted-foreground">
                    {new Date(q.created_at).toLocaleDateString("en-US")}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </div>
      )}
    </div>
  );
}
