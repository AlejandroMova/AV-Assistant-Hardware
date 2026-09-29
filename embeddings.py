"""Vectores (embeddings) de las fichas técnicas, con Voyage AI. M13.

Una página = un vector, calculado una vez al subir la ficha (título + texto) y guardado en
documento_paginas.embedding. La pregunta del cliente se vectoriza en cada búsqueda (~15 tokens).
db.buscar_fichas mezcla este ranking con el de palabras (búsqueda híbrida).

Sin VOYAGE_API_KEY, o si Voyage falla, vectorizar() regresa None y la búsqueda sigue solo por
palabras: una dependencia externa nunca tumba el chat.

    ../venv/bin/python embeddings.py   # completa las fichas: vectores y nombres de producto que falten
"""
import logging
import os
from array import array

import httpx

import costos

log = logging.getLogger("altavision.embeddings")

VOYAGE_URL = "https://api.voyageai.com/v1/embeddings"
MODELO = "voyage-4"  # $0.06/M tokens, 1024 dimensiones por default
POR_LLAMADA = 100    # páginas por llamada: ~100k tokens, abajo del tope de 320k de voyage-4


async def vectorizar(textos, tipo):
    """Un vector por texto (array de float32), o None sin key o si Voyage falla. `tipo`:
    "document" para las páginas, "query" para la búsqueda -- Voyage los codifica distinto."""
    key = os.getenv("VOYAGE_API_KEY", "").strip()
    if not key or not textos:
        return None
    vectores = []
    try:
        async with httpx.AsyncClient(timeout=30.0 if tipo == "document" else 5.0) as c:
            for i in range(0, len(textos), POR_LLAMADA):
                r = await c.post(VOYAGE_URL, headers={"Authorization": f"Bearer {key}"},
                                 json={"model": MODELO, "input": textos[i:i + POR_LLAMADA], "input_type": tipo})
                r.raise_for_status()
                tokens = r.json().get("usage", {}).get("total_tokens", 0)
                costos.anotar("voyage", tokens * costos.VOYAGE, tokens=tokens, tipo=tipo)
                datos = sorted(r.json()["data"], key=lambda d: d["index"])
                vectores += [array("f", d["embedding"]) for d in datos]
    except (httpx.HTTPError, KeyError, ValueError):
        log.exception("Voyage falló (%s); se busca solo por palabras", tipo)
        return None
    return vectores


def texto_de_pagina(titulo, texto):
    # El título va en el vector de cada página: "Humedades y Salitre" dice de qué trata aunque el
    # texto de esa página no lo repita.
    return f"{titulo}\n\n{texto}"


def a_bytes(vector):
    return vector.tobytes()


def de_bytes(datos):
    v = array("f")
    v.frombytes(bytes(datos))
    return v


def similitud(a, b):
    # Los vectores de Voyage vienen normalizados: el producto punto es la similitud coseno.
    return sum(x * y for x, y in zip(a, b))


if __name__ == "__main__":
    import asyncio

    from dotenv import load_dotenv

    load_dotenv()
    import db
    from documentos_routes import minusculas_de_ficha, palabras_de_ficha, productos_de_ficha

    async def main():
        await db.pool.open()
        try:
            print(await db.vectorizar_paginas_pendientes(), "páginas vectorizadas")
            pendientes = await db.documentos_sin_productos()
            for d in pendientes:
                await db.guardar_productos(d["id"], productos_de_ficha(d["paginas"]), minusculas_de_ficha(d["paginas"]),
                                           palabras_de_ficha(d["paginas"]))
            print(len(pendientes), "fichas con sus nombres de producto y palabras comunes calculados")
        finally:
            await db.pool.close()

    asyncio.run(main())
