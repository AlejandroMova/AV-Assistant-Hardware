import Link from "next/link";
import { redirect } from "next/navigation";
import { getSession } from "@auth0/nextjs-auth0";
import { ArrowRight } from "lucide-react";
import { Button } from "@/components/ui/button";
import { landingPath } from "@/lib/api";
import { AvLogo } from "@/components/av-logo";

// Pantalla de bienvenida pre-login: split screen, logo real, copy corto,
// botón primario navy sólido (el gradiente verde-azul de marca es gráfico,
// nunca de botón, ver handoff/CLAUDE.md regla 2). Adaptado a
// @auth0/nextjs-auth0 v3: no hay loginWithRedirect() de cliente, el botón es
// un <Link> a /api/auth/login (la ruta [auth0]/route.ts la resuelve del lado
// del servidor).
//
// No reemplaza el comportamiento de middleware.ts: cuando AUTH0_ISSUER_BASE_URL
// existe, entrar directo a /admin o /superadmin sin sesión redirige a
// /api/auth/login (Auth0 hosted login), sin pasar por aquí. Esta pantalla es
// el punto de entrada al que manda la raíz "/" (ver app/page.tsx) o cualquier
// link externo (invitación, marketing) antes de intentar esas rutas.
export const metadata = { title: "Iniciar sesión — altavision" };

export default async function LoginPage() {
  if (process.env.AUTH0_ISSUER_BASE_URL) {
    const session = await getSession();
    if (session) redirect(await landingPath());
  }

  return (
    <div className="min-h-dvh lg:grid lg:grid-cols-2">
      {/* Panel izquierdo: marca + copy + botón */}
      <div className="flex flex-col px-6 py-10 lg:px-16">
        <div className="mb-10 lg:mb-0">
          <AvLogo light motion="entry" follow style={{ fontSize: 28 }} />
        </div>

        <div className="mx-auto flex w-full max-w-md flex-1 flex-col justify-center lg:mx-0">
          <h1 className="mb-3 font-display text-3xl font-bold tracking-tight text-foreground lg:text-4xl">
            Bienvenido de vuelta
          </h1>
          <p className="mb-8 text-base text-muted-foreground">
            Inicia sesión con tu cuenta de altavision para administrar el
            catálogo, la marca y la analítica de tu asistente de IA.
          </p>

          <Button
            asChild
            size="lg"
            className="group h-auto justify-between bg-navy-900 px-5 py-3.5 text-white hover:bg-navy-700"
          >
            <Link href="/api/auth/login">
              <span>Iniciar sesión</span>
              <ArrowRight className="h-4 w-4 transition-transform group-hover:translate-x-0.5" />
            </Link>
          </Button>

          <p className="mt-4 text-xs text-muted-foreground">
            Acceso restringido a usuarios autorizados. Si no tienes cuenta,
            contacta a altavision.
          </p>
        </div>
      </div>

      {/* Panel derecho: navy sólido + mensaje del producto */}
      <div className="hidden flex-col justify-between bg-navy-900 p-16 lg:flex">
        <div className="max-w-md">
          <AvLogo motion="idle" follow word={false} className="mb-10" style={{ fontSize: 80 }} />
          <h2 className="mb-4 font-display text-4xl font-bold leading-tight tracking-tight text-white xl:text-6xl">
            Tu ferretería, atendida las 24 horas.
          </h2>
          <p className="text-lg leading-relaxed text-white/80">
            El asistente de IA que conoce tu catálogo completo y guía a cada
            cliente al pasillo correcto — en tienda o antes de que lleguen.
          </p>
        </div>
      </div>
    </div>
  );
}
