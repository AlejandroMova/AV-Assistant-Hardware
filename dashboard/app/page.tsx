import { redirect } from "next/navigation";
import { getSession } from "@auth0/nextjs-auth0";

// Sin Auth0 configurado (dev stub, DEV_AUTH_BYPASS): comportamiento de
// siempre, directo a /admin. Con Auth0 real y sin sesión: manda a la
// pantalla de bienvenida (/login) en vez de dejar que middleware.ts la
// mande en silencio a /api/auth/login — así el usuario ve la marca primero.
export default async function Home() {
  if (process.env.AUTH0_ISSUER_BASE_URL) {
    const session = await getSession();
    if (!session) redirect("/login");
  }
  redirect("/admin");
}
