import { Coins } from "lucide-react";

// Server component, sin JS de cliente: el layout se re-renderiza en cada
// navegación (dynamic = "force-dynamic" en todo el árbol), así que no hace
// falta polling para que el número se vea al día.
export function CreditsBadge({ credits }: { credits: number }) {
  const out = credits <= 0;
  return (
    <div
      className={`mx-2 mb-1 flex items-center gap-2 rounded-lg px-3 py-2 text-xs font-medium ${
        out ? "bg-destructive/10 text-destructive" : "bg-accent text-foreground"
      }`}
    >
      <Coins className="h-3.5 w-3.5 shrink-0" />
      {out ? "0 credits — new quotes paused" : `${credits} credit${credits === 1 ? "" : "s"} left`}
    </div>
  );
}
