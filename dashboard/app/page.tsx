import { redirect } from "next/navigation";
import { getSession } from "@auth0/nextjs-auth0";
import { landingPath } from "@/lib/api";

// Con Auth0 real y sin sesión: manda a la pantalla de bienvenida (/login) en
// vez de dejar que middleware.ts la mande en silencio a /api/auth/login — así
// el usuario ve la marca primero. Con sesión (o en dev stub), el destino
// depende del rol: superadmin -> /superadmin, admin -> /admin.
export default async function Home() {
  if (process.env.AUTH0_ISSUER_BASE_URL) {
    const session = await getSession();
    if (!session) redirect("/login");
  }
  redirect(await landingPath());
}
