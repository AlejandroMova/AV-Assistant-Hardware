"use client";

import { useMemo, useState } from "react";
import { AlertCircle, Download, MessageSquare, Plus, Trash2 } from "lucide-react";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import {
  downloadDocument,
  generateDocuments,
  refineQuote,
  updateQuote,
  type EditableLine,
  type Quote,
} from "../actions";

const fieldClass =
  "h-9 rounded-md border border-input bg-transparent px-3 py-1 text-sm shadow-sm focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring";

function money(n: number) {
  return `$${(n || 0).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

// Réplica en TS de quotes.compute_totals — SOLO para feedback en vivo mientras se
// edita. El número que de verdad se guarda e imprime lo recalcula el servidor en
// cada PUT (quotes.py, con Decimal, no float) — este es un preview, no la fuente.
function lineTotal(l: EditableLine): number {
  const bruto = l.qty * l.unit_price;
  return bruto - (bruto * (l.discount_pct || 0)) / 100;
}
function computeTotals(lines: EditableLine[], discountPct: number, taxRate: number) {
  const subtotal = lines.reduce((s, l) => s + lineTotal(l), 0);
  const discount = (subtotal * (discountPct || 0)) / 100;
  const taxable = subtotal - discount;
  const tax = (taxable * (taxRate || 0)) / 100;
  return { subtotal, discount, taxable, tax, total: taxable + tax };
}

const emptyLine: EditableLine = {
  kind: "manual", sku: null, description: "", qty: 1, unit_price: 0,
  list_price: null, image: null, discount_pct: 0, note: null,
};

async function triggerDownload(quoteId: string, fmt: "pdf" | "xlsx") {
  const { base64, filename, contentType } = await downloadDocument(quoteId, fmt);
  const bytes = Uint8Array.from(atob(base64), (c) => c.charCodeAt(0));
  const blob = new Blob([bytes], { type: contentType ?? undefined });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename ?? `quote.${fmt}`;
  a.click();
  URL.revokeObjectURL(url);
}

export function QuoteEditor({ quote: initial }: { quote: Quote }) {
  const [quote, setQuote] = useState(initial);
  const [lines, setLines] = useState<EditableLine[]>(initial.lines);
  const [clientName, setClientName] = useState(initial.client_name ?? "");
  const [clientCompany, setClientCompany] = useState(initial.client_company ?? "");
  const [clientEmail, setClientEmail] = useState(initial.client_email ?? "");
  const [clientPhone, setClientPhone] = useState(initial.client_phone ?? "");
  const [discountPct, setDiscountPct] = useState(initial.discount_pct);
  const [taxRate, setTaxRate] = useState(initial.tax_rate);
  const [validUntil, setValidUntil] = useState(initial.valid_until ?? "");
  const [terms, setTerms] = useState(initial.terms ?? "");
  const [summary, setSummary] = useState(initial.summary ?? "");

  const [saving, setSaving] = useState(false);
  const [saveMsg, setSaveMsg] = useState("");
  const [refineText, setRefineText] = useState("");
  const [refining, setRefining] = useState(false);
  const [refineErr, setRefineErr] = useState("");
  const [generating, setGenerating] = useState(false);
  const [genErr, setGenErr] = useState("");
  const [hasDocs, setHasDocs] = useState(initial.has_documents);

  const totals = useMemo(() => computeTotals(lines, discountPct, taxRate), [lines, discountPct, taxRate]);

  function setLine(i: number, patch: Partial<EditableLine>) {
    setLines((ls) => ls.map((l, idx) => (idx === i ? { ...l, ...patch } : l)));
  }
  function removeLine(i: number) {
    setLines((ls) => ls.filter((_, idx) => idx !== i));
  }
  function addLine() {
    setLines((ls) => [...ls, { ...emptyLine }]);
  }

  async function save() {
    setSaving(true);
    setSaveMsg("");
    try {
      const r = await updateQuote(quote.id, {
        lines,
        client_name: clientName || null,
        client_company: clientCompany || null,
        client_email: clientEmail || null,
        client_phone: clientPhone || null,
        discount_pct: discountPct,
        tax_rate: taxRate,
        valid_until: validUntil || null,
        terms: terms || null,
        summary: summary || null,
      });
      setQuote((q) => ({ ...q, total: r.total, number: r.number }));
      setSaveMsg("Saved.");
    } catch (e) {
      setSaveMsg(`Error: ${String(e)}`);
    }
    setSaving(false);
  }

  async function refine() {
    if (!refineText.trim()) return;
    setRefining(true);
    setRefineErr("");
    try {
      const r = await refineQuote(quote.id, refineText.trim());
      setLines(r.lines);
      setSummary(r.summary ?? "");
      setQuote((q) => ({ ...q, total: r.total }));
      setRefineText("");
    } catch (e) {
      setRefineErr(String(e));
    }
    setRefining(false);
  }

  async function generate() {
    setGenerating(true);
    setGenErr("");
    try {
      await generateDocuments(quote.id);
      setHasDocs(true);
    } catch (e) {
      setGenErr(String(e));
    }
    setGenerating(false);
  }

  return (
    <div className="flex flex-col gap-6">
      {summary && (
        <Card>
          <CardHeader className="pb-3">
            <CardTitle className="text-sm text-muted-foreground">Agent notes</CardTitle>
          </CardHeader>
          <CardContent>
            <p className="text-sm text-foreground">{summary}</p>
          </CardContent>
        </Card>
      )}

      {/* Refine chat — corre al agente sobre esta cotización. Gratis: ya cobró su
          crédito al crearse. */}
      <Card>
        <CardHeader className="pb-3">
          <CardTitle className="flex items-center gap-2 text-sm text-muted-foreground">
            <MessageSquare className="h-3.5 w-3.5" /> Ask for changes
          </CardTitle>
        </CardHeader>
        <CardContent>
          <div className="flex gap-2">
            <Input
              value={refineText}
              onChange={(e) => setRefineText(e.target.value)}
              placeholder="e.g. swap the drill for a cheaper one"
              disabled={refining}
              onKeyDown={(e) => e.key === "Enter" && void refine()}
            />
            <Button onClick={() => void refine()} disabled={refining || !refineText.trim()}>
              {refining ? "Working…" : "Apply"}
            </Button>
          </div>
          {refineErr && <p className="mt-2 text-sm text-destructive">{refineErr}</p>}
        </CardContent>
      </Card>

      {/* Tabla de líneas */}
      <Card>
        <CardHeader className="pb-3">
          <CardTitle className="text-base">Line items</CardTitle>
        </CardHeader>
        <CardContent>
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b text-left text-xs text-muted-foreground">
                  <th className="py-2 pr-2">Description</th>
                  <th className="w-20 py-2 pr-2">Qty</th>
                  <th className="w-28 py-2 pr-2">Unit price</th>
                  <th className="w-20 py-2 pr-2">Disc %</th>
                  <th className="w-28 py-2 pr-2 text-right">Total</th>
                  <th className="w-8 py-2"></th>
                </tr>
              </thead>
              <tbody>
                {lines.map((l, i) => (
                  <tr key={i} className="border-b last:border-0">
                    <td className="py-2 pr-2 align-top">
                      <Input
                        value={l.description}
                        onChange={(e) => setLine(i, { description: e.target.value })}
                        className="h-8"
                      />
                      <div className="mt-1 flex flex-wrap items-center gap-1.5">
                        {l.sku && <span className="text-xs text-muted-foreground">{l.sku}</span>}
                        {l.kind === "manual" && <Badge variant="warning">estimate</Badge>}
                        {l.list_price != null && l.list_price !== l.unit_price && (
                          <span className="text-xs text-muted-foreground line-through">
                            {money(l.list_price)}
                          </span>
                        )}
                      </div>
                      {l.note && <p className="mt-1 text-xs text-muted-foreground">{l.note}</p>}
                    </td>
                    <td className="py-2 pr-2 align-top">
                      <Input
                        type="number"
                        min={0}
                        step="1"
                        value={l.qty}
                        onChange={(e) => setLine(i, { qty: Number(e.target.value) })}
                        className="h-8"
                      />
                    </td>
                    <td className="py-2 pr-2 align-top">
                      <Input
                        type="number"
                        min={0}
                        step="0.01"
                        value={l.unit_price}
                        onChange={(e) => setLine(i, { unit_price: Number(e.target.value) })}
                        className="h-8"
                      />
                    </td>
                    <td className="py-2 pr-2 align-top">
                      <Input
                        type="number"
                        min={0}
                        max={100}
                        step="1"
                        value={l.discount_pct}
                        onChange={(e) => setLine(i, { discount_pct: Number(e.target.value) })}
                        className="h-8"
                      />
                    </td>
                    <td className="py-2 pr-2 text-right align-top font-mono">{money(lineTotal(l))}</td>
                    <td className="py-2 align-top">
                      <button
                        type="button"
                        onClick={() => removeLine(i)}
                        className="text-muted-foreground hover:text-destructive"
                        aria-label="Remove line"
                      >
                        <Trash2 className="h-4 w-4" />
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <Button variant="outline" size="sm" onClick={addLine} className="mt-3">
            <Plus className="h-3.5 w-3.5" /> Add manual line
          </Button>
        </CardContent>
      </Card>

      {/* Cliente + aviso de privacidad */}
      <Card>
        <CardHeader className="pb-3">
          <CardTitle className="text-base">Client</CardTitle>
        </CardHeader>
        <CardContent className="grid gap-3 sm:grid-cols-2">
          <div className="grid gap-1.5">
            <Label htmlFor="client_name">Name</Label>
            <Input id="client_name" value={clientName} onChange={(e) => setClientName(e.target.value)} maxLength={200} />
          </div>
          <div className="grid gap-1.5">
            <Label htmlFor="client_company">Company</Label>
            <Input id="client_company" value={clientCompany} onChange={(e) => setClientCompany(e.target.value)} maxLength={200} />
          </div>
          <div className="grid gap-1.5">
            <Label htmlFor="client_email">Email</Label>
            <Input id="client_email" type="email" value={clientEmail} onChange={(e) => setClientEmail(e.target.value)} maxLength={200} />
          </div>
          <div className="grid gap-1.5">
            <Label htmlFor="client_phone">Phone</Label>
            <Input id="client_phone" value={clientPhone} onChange={(e) => setClientPhone(e.target.value)} maxLength={50} />
          </div>
          <p className="text-xs text-muted-foreground sm:col-span-2">
            This information identifies your client and is stored to produce this quote. It is not
            shared outside your organization. Remove a client&apos;s details from a quote at any time
            by clearing these fields and saving.
          </p>
        </CardContent>
      </Card>

      {/* Descuento, impuesto, vigencia, términos */}
      <Card>
        <CardHeader className="pb-3">
          <CardTitle className="text-base">Terms</CardTitle>
        </CardHeader>
        <CardContent className="grid gap-3 sm:grid-cols-2">
          <div className="grid gap-1.5">
            <Label htmlFor="discount_pct">Discount %</Label>
            <Input
              id="discount_pct" type="number" min={0} max={100} step="1"
              value={discountPct} onChange={(e) => setDiscountPct(Number(e.target.value))}
            />
          </div>
          <div className="grid gap-1.5">
            <Label htmlFor="tax_rate">Sales tax %</Label>
            <Input
              id="tax_rate" type="number" min={0} max={99.999} step="0.001"
              value={taxRate} onChange={(e) => setTaxRate(Number(e.target.value))}
            />
          </div>
          <div className="grid gap-1.5">
            <Label htmlFor="valid_until">Valid until</Label>
            <input
              id="valid_until" type="date" value={validUntil}
              onChange={(e) => setValidUntil(e.target.value)} className={fieldClass}
            />
          </div>
          <div className="grid gap-1.5 sm:col-span-2">
            <Label htmlFor="terms">Terms</Label>
            <Textarea id="terms" rows={2} value={terms} onChange={(e) => setTerms(e.target.value)} maxLength={4000} />
          </div>
        </CardContent>
      </Card>

      {/* Totales — preview en vivo; el servidor recalcula al guardar. */}
      <Card>
        <CardContent className="grid gap-1.5 py-4 text-sm">
          <div className="flex justify-between"><span className="text-muted-foreground">Subtotal</span><span className="font-mono">{money(totals.subtotal)}</span></div>
          <div className="flex justify-between"><span className="text-muted-foreground">Discount</span><span className="font-mono">−{money(totals.discount)}</span></div>
          <div className="flex justify-between"><span className="text-muted-foreground">Sales tax</span><span className="font-mono">{money(totals.tax)}</span></div>
          <div className="flex justify-between border-t pt-1.5 text-base font-semibold"><span>Total</span><span className="font-mono">{money(totals.total)}</span></div>
        </CardContent>
      </Card>

      <div className="flex flex-wrap items-center gap-3">
        <Button onClick={() => void save()} disabled={saving}>
          {saving ? "Saving…" : "Save"}
        </Button>
        {saveMsg && (
          <span className={`text-sm ${saveMsg.startsWith("Error") ? "text-destructive" : "text-success-700"}`}>
            {saveMsg}
          </span>
        )}
      </div>

      {/* Documentos */}
      <Card>
        <CardHeader className="pb-3">
          <CardTitle className="text-base">Documents</CardTitle>
        </CardHeader>
        <CardContent className="flex flex-wrap items-center gap-3">
          {!clientName && (
            <Alert>
              <AlertCircle className="h-4 w-4" />
              <AlertDescription>Add the client&apos;s name above before generating documents.</AlertDescription>
            </Alert>
          )}
          <Button onClick={() => void generate()} disabled={generating || !clientName}>
            {generating ? "Generating…" : hasDocs ? "Regenerate documents" : "Generate documents"}
          </Button>
          {hasDocs && (
            <>
              <Button variant="outline" onClick={() => void triggerDownload(quote.id, "pdf")}>
                <Download className="h-3.5 w-3.5" /> PDF
              </Button>
              <Button variant="outline" onClick={() => void triggerDownload(quote.id, "xlsx")}>
                <Download className="h-3.5 w-3.5" /> XLSX
              </Button>
            </>
          )}
          {genErr && <p className="w-full text-sm text-destructive">{genErr}</p>}
        </CardContent>
      </Card>
    </div>
  );
}
