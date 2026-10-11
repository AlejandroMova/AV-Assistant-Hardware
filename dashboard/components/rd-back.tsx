import Link from "next/link";

// «← Algo» arriba del título (superadmin → su tenant, nueva campaña → Campañas).
export function RdBack({ href, children }: { href: string; children: React.ReactNode }) {
  return (
    <Link href={href} className="inline-flex min-h-[32px] items-center gap-1 text-sm font-semibold text-rd-navy hover:text-rd-green">
      ← {children}
    </Link>
  );
}
