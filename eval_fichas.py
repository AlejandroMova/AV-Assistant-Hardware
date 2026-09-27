"""Eval de búsqueda de fichas técnicas (M13): ¿la página correcta sale en el top 3?

Decide si hacen falta embeddings: con >=90% de acierto nos quedamos con la búsqueda de
texto de Postgres (db.buscar_fichas); con menos, se agrega pgvector (ver CLAUDE.md).

Cada pregunta está escrita como la diría un cliente. Se mide dos veces:
- `cliente`: la frase tal cual a buscar_fichas -- el piso, sin ayuda del modelo.
- `haiku`: Haiku con el prompt real de la tienda escribe la query de consultar_fichas
  (tool forzado), igual que en el chat. Esto es lo que importa.

Necesita Postgres local con los PDFs de Retex cargados y asignados a la tienda, y la
llave de Anthropic (~30 llamadas a Haiku, centavos con caché):
    ../venv/bin/python eval_fichas.py "Sucursal Centro"
"""
import asyncio
import sys

from dotenv import load_dotenv

load_dotenv()  # la llave de Anthropic, antes de que agent arme su cliente (igual que server.py)

import agent  # noqa: E402
import db  # noqa: E402

# pregunta -> páginas que la contestan (título, página). Varias = cualquiera cuenta.
C, H = "Cisternas y Tanques", "Humedades y Salitre"
CASOS = [
    ("se me filtra agua de la cisterna por las juntas", {(C, 2), (C, 3)}),
    ("cómo impermeabilizo mi cisterna de concreto", {(C, 2), (C, 3)}),
    ("estoy construyendo un aljibe, qué pongo entre los colados para que no se filtre", {(C, 2)}),
    ("qué sellador uso en las juntas de mi tanque de concreto", {(C, 2)}),
    ("cuánto rinde el SELLORETEX", {(C, 2)}),
    ("cuánto tarda en secar el sellador de poliuretano", {(C, 2)}),
    ("tiene una grieta mi cisterna y sale agua con presión", {(C, 3)}),
    ("la esquina entre el piso y la pared de la cisterna está agrietada", {(C, 3)}),
    ("cuánto sellotex gris necesito por metro para la cisterna", {(C, 3)}),
    ("cuánta agua le echo a un saco de sellotex", {(C, 3), (H, 2)}),
    ("cuándo puedo volver a llenar la cisterna después de impermeabilizarla", {(C, 4)}),
    ("cuánto tiempo espero entre la primera y la segunda mano en el tanque", {(C, 4)}),
    ("cuánto rinde el sellotex uh del acabado", {(C, 4), (H, 3)}),
    ("es seguro el impermeabilizante para el agua que tomamos", {(C, 2), (H, 2)}),
    ("cómo limpio la cisterna antes de impermeabilizar", {(C, 2)}),
    ("tengo una fisura chiquita en el aplanado del tanque", {(C, 3)}),
    ("qué garantía tiene retex", {(C, 6), (H, 5)}),
    ("tengo manchas blancas en la pared", {(H, 2)}),
    ("se me está cayendo la pintura por la humedad en la parte de abajo del muro", {(H, 2), (H, 3)}),
    ("la pared suda, como que llora agua", {(H, 2)}),
    ("cómo tapo una grieta por donde entra agua en el muro", {(H, 2)}),
    ("en cuánto tiempo endurece el aquaplug", {(H, 2)}),
    ("cuándo puedo pintar la pared después de quitarle la humedad", {(H, 3)}),
    ("cómo sé si la pared ya está seca para pintarla", {(H, 3)}),
    ("mi muro tiene muchísima filtración, le sale agua", {(H, 3)}),
    ("tengo salitre en la barda del patio", {(H, 2)}),
    ("cómo quito el salitre", {(H, 2)}),
    ("cuánto sellotex blanco va en la segunda capa para la humedad de mi pared", {(H, 3)}),
    ("la humedad sube del piso por la pared de mi recámara", {(H, 2)}),
    ("con qué tapo un hoyo del que sale agua", {(H, 2), (C, 3)}),
]


async def query_de_haiku(store, pregunta):
    """La query que Haiku le pasaría a consultar_fichas con el prompt real."""
    kwargs = agent._stream_kwargs([{"role": "user", "content": pregunta}], store)
    kwargs["tool_choice"] = {"type": "tool", "name": "consultar_fichas"}
    r = await agent.client.messages.create(**kwargs)
    uso = next(b for b in r.content if b.type == "tool_use")
    return uso.input["query"]


async def main(nombre_tienda):
    await db.pool.open()
    try:
        fila = await db.query_one("SELECT id FROM stores WHERE name = %s", (nombre_tienda,))
        store = await db.load_store(fila["id"])
        assert store.documentos, f"{nombre_tienda} no tiene fichas asignadas"

        aciertos = {"cliente": 0, "haiku": 0}
        filas = []
        for pregunta, esperadas in CASOS:
            q = await query_de_haiku(store, pregunta)
            for modo, texto in (("cliente", pregunta), ("haiku", q)):
                top = [(p["titulo"], p["pagina"]) for p in await db.buscar_fichas(store.id, texto)]
                ok = bool(esperadas & set(top))
                aciertos[modo] += ok
                if modo == "haiku":
                    filas.append((ok, pregunta, q, top))

        n = len(CASOS)
        print(f"\n## Eval de fichas — acierto en top 3 ({n} preguntas)\n")
        print(f"- Frase del cliente tal cual: {aciertos['cliente']}/{n} ({aciertos['cliente'] / n:.0%})")
        print(f"- Query escrita por Haiku: {aciertos['haiku']}/{n} ({aciertos['haiku'] / n:.0%})\n")
        print("| ok | pregunta | query de Haiku | top 3 |\n|---|---|---|---|")
        for ok, pregunta, q, top in filas:
            top_txt = ", ".join(f"{t.split()[0]} p{p}" for t, p in top)
            print(f"| {'✓' if ok else '✗'} | {pregunta} | {q} | {top_txt} |")
    finally:
        await db.pool.close()


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else "Sucursal Centro"))
