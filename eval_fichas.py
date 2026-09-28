"""Eval de búsqueda de fichas técnicas (M13): ¿alguna página del top 3 contesta la pregunta?

Califica por CONTENIDO, no por ficha: Retex repite párrafos casi idénticos en varias guías, así
que "la página correcta" es cualquiera que traiga la respuesta. Cada caso pide:
- {"texto": [...]}: la página tiene que contener todas esas frases ("30 a 45 segundos"), o
- {"guia": [...]}: para síntomas ("tengo salitre") la guía sí importa -- es la que se le cita y
  enlaza al cliente --, así que la página tiene que ser de una de esas guías.

Haiku, con el prompt real de la tienda, escribe la búsqueda (query + guia) una vez por pregunta
y se guarda en eval_fichas_cache.json: volver a calificar (otro modo, otro empujón) cuesta $0.
Se miden 4 modos de db.buscar_fichas con las mismas queries: híbrida y solo vectores, con y
sin el empujón por guía. Solo palabras ya se midió (37% con 49 fichas) y se descartó.

Necesita Postgres local con las fichas cargadas y asignadas a la tienda, ANTHROPIC_API_KEY (~41
llamadas cortas a Haiku la primera vez) y VOYAGE_API_KEY (vectores; tier gratis):
    ../venv/bin/python eval_fichas.py "Sucursal Centro"            # usa el caché de queries
    ../venv/bin/python eval_fichas.py "Sucursal Centro" --nuevo    # vuelve a preguntarle a Haiku
"""
import asyncio
import json
import statistics
import sys
import time
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()  # las llaves, antes de que agent arme su cliente (igual que server.py)

import agent  # noqa: E402
import db  # noqa: E402

CACHE = Path(__file__).parent / "eval_fichas_cache.json"
C, H = "Cisternas y Tanques", "Humedades y Salitre"
AZOTEA = ["Losas y Terrazas", "Losas de Concreto Armado, Azoteas y Enladrillados", "Techos y Azoteas Sujetas a Movimiento",
          "Impermeabilización de losas Selloflex Thermo", "Impermeabilización Techumbres de Lámina Selloflex Thermo"]
NIVELAR = ["Nivelación de Pisos Interiores", "Nivelación de Pisos Interiores Niveltex Y",
           "Nivelación de Pisos, Alta Resistencia - Niveltex Ultra"]

CASOS = [
    # Cisternas y tanques
    ("se me filtra agua de la cisterna por las juntas", {"guia": [C]}),
    ("cómo impermeabilizo mi cisterna de concreto", {"guia": [C]}),
    ("estoy construyendo un aljibe, qué pongo entre los colados para que no se filtre", {"texto": ["waterstop"]}),
    ("qué sellador uso en las juntas de mi tanque de concreto", {"texto": ["selloretex m"]}),
    ("cuánto rinde el SELLORETEX", {"texto": ["31 m lineales"]}),
    ("cuánto tarda en secar el sellador de poliuretano", {"texto": ["secado al tacto"]}),
    ("tiene una grieta mi cisterna y sale agua con presión", {"texto": ["presion hidrostatica"]}),
    ("la esquina entre el piso y la pared de la cisterna está agrietada", {"texto": ["chaflanes"]}),
    ("cuánto sellotex gris necesito por metro para la cisterna", {"texto": ["sellotex gris", "1-1.25 kg/m2"]}),
    ("cuánta agua le echo a un saco de sellotex", {"texto": ["8 lts. de agua"]}),
    ("cuándo puedo volver a llenar la cisterna después de impermeabilizarla", {"texto": ["3 a 5 dias"]}),
    ("cuánto tiempo espero entre la primera y la segunda mano en el tanque",
     {"texto": ["horas despues de aplicada la", "segunda capa"]}),
    ("cuánto rinde el sellotex uh del acabado", {"texto": ["sellotex u.h.", "2-4 kg/m2"]}),
    ("es seguro el impermeabilizante para el agua que tomamos", {"texto": ["agua potable", "no son toxicos"]}),
    ("cómo limpio la cisterna antes de impermeabilizar", {"texto": ["cepillo de alambre"]}),
    ("tengo una fisura chiquita en el aplanado del tanque", {"texto": ["fallas superficiales"]}),
    # Humedades y salitre
    ("tengo manchas blancas en la pared", {"guia": [H]}),
    ("se me está cayendo la pintura por la humedad en la parte de abajo del muro", {"guia": [H]}),
    ("la pared suda, como que llora agua", {"texto": ["llora"]}),
    ("cómo tapo una grieta por donde entra agua en el muro", {"texto": ["aquaplug"]}),
    ("en cuánto tiempo endurece el aquaplug", {"texto": ["30 a 45 segundos"]}),
    ("cuándo puedo pintar la pared después de quitarle la humedad", {"texto": ["pintar o recubrir"]}),
    ("cómo sé si la pared ya está seca para pintarla", {"texto": ["membrana plastica"]}),
    ("mi muro tiene muchísima filtración, le sale agua", {"texto": ["perforaciones al pie"]}),
    ("tengo salitre en la barda del patio", {"guia": [H]}),
    ("cómo quito el salitre", {"guia": [H]}),
    ("cuánto sellotex blanco va en la segunda capa para la humedad de mi pared", {"texto": ["sellotex blanco", "1 kg/m2"]}),
    ("la humedad sube del piso por la pared de mi recámara", {"guia": [H]}),
    ("con qué tapo un hoyo del que sale agua", {"texto": ["aquaplug"]}),
    # Otras guías
    ("mi alberca pierde agua", {"guia": ["ALBERCAS Y PISCINAS ELEVADAS"]}),
    ("se me mete el agua por la azotea cuando llueve", {"guia": AZOTEA}),
    ("se filtra agua en el sótano", {"guia": ["Sótanos y Cavas"]}),
    ("el registro de luz del jardín se llena de agua", {"guia": ["Registros Eléctricos"]}),
    ("la regadera filtra agua al cuarto de abajo", {"guia": ["Jardineras y Charolas de Baño", "Áreas Sanitarias"]}),
    ("quiero nivelar el piso antes de poner loseta", {"guia": NIVELAR}),
    ("la barda de piedra absorbe mucha agua", {"guia": ["Repelente de agua para Muros de Mampostería y Piedra Natural"]}),
    ("tengo un estanque de peces y se vacía", {"guia": ["Estanques y Lagunas"]}),
    ("la fuente del jardín pierde agua", {"guia": ["Fuentes y Espejos de Agua"]}),
    ("quiero poner piso epóxico en mi taller", {"guia": ["Colocación de Piso Epóxico"]}),
    ("la jardinera de la terraza filtra al techo de abajo", {"guia": ["Jardineras y Charolas de Baño"]}),
    ("se me está oxidando la varilla de una columna",
     {"guia": ["Protección de Acero de Refuerzo Concrepatch Slurry", "Reparación de Concreto sobre cabeza y verticales"]}),
]

# (nombre, modo de db.buscar_fichas, ¿usa la guía que escogió Haiku?)
MODOS = [("A híbrida", "hibrida", False), ("B híbrida + guía", "hibrida", True),
         ("C vectores", "vectores", False), ("D vectores + guía", "vectores", True)]
EMPUJONES = [0.5, 1, 2]  # múltiplos de db.EMPUJON_GUIA para los modos con guía


def _plano(texto):
    return " ".join(agent._fold(texto).split())


def acierta(criterio, paginas):
    """¿Alguna de las páginas contesta según el criterio del caso?"""
    if "guia" in criterio:
        return any(p["titulo"] in criterio["guia"] for p in paginas)
    return any(all(_plano(f) in _plano(p["texto"]) for f in criterio["texto"]) for p in paginas)


async def queries_de_haiku(store, nuevo):
    """{pregunta: {"query", "guia"}} -- la búsqueda que Haiku le pasaría a consultar_fichas con el
    prompt real (tool forzado). Del caché si ya está, salvo --nuevo."""
    cache = json.loads(CACHE.read_text()) if CACHE.exists() and not nuevo else {}
    for pregunta, _ in CASOS:
        if pregunta in cache:
            continue
        kwargs = agent._stream_kwargs([{"role": "user", "content": pregunta}], store)
        kwargs["tool_choice"] = {"type": "tool", "name": "consultar_fichas"}
        r = await agent.client.messages.create(**kwargs)
        uso = next(b for b in r.content if b.type == "tool_use")
        cache[pregunta] = {"query": uso.input["query"], "guia": uso.input.get("guia")}
    CACHE.write_text(json.dumps(cache, ensure_ascii=False, indent=1))
    return cache


async def correr_modo(store, queries, modo, con_guia):
    """Busca igual que agent.consultar_fichas: consulta de Haiku + frase del cliente + los productos
    que nombró (sin el aviso: ese lo cuenta avisos())."""
    aciertos, tiempos, fallas = 0, [], []
    vocab = agent._vocabulario_de_productos(store.documentos, store.catalog)
    for pregunta, criterio in CASOS:
        q = queries[pregunta]
        doc = agent._id_de_guia(store.documentos, q["guia"]) if con_guia else None
        productos = agent._productos_del_cliente(pregunta, vocab)
        t = time.perf_counter()
        paginas = await db.buscar_fichas(store.id, q["query"], doc, modo=modo, frase=pregunta, productos=productos)
        tiempos.append(time.perf_counter() - t)
        if acierta(criterio, paginas):
            aciertos += 1
        else:
            fallas.append((pregunta, q, [f"{p['titulo'][:24]} p{p['pagina']}" for p in paginas]))
    return aciertos, statistics.median(tiempos), fallas


def avisos(store, queries):
    """[(pregunta, aviso)] de las preguntas donde el aviso de producto le habría pedido a Haiku
    corregir su búsqueda (agent._aviso_de_producto)."""
    vocab = agent._vocabulario_de_productos(store.documentos, store.catalog)
    out = []
    for pregunta, _ in CASOS:
        q = queries[pregunta]
        doc = agent._id_de_guia(store.documentos, q["guia"])
        titulo = next((d["titulo"] for d in store.documentos if d["id"] == doc), None)
        aviso = agent._aviso_de_producto(agent._productos_del_cliente(pregunta, vocab), q["query"], titulo, vocab)
        if aviso:
            out.append((pregunta, aviso))
    return out


async def main(nombre_tienda, nuevo):
    await db.pool.open()
    try:
        fila = await db.query_one("SELECT id FROM stores WHERE name = %s", (nombre_tienda,))
        store = await db.load_store(fila["id"])
        assert store.documentos, f"{nombre_tienda} no tiene fichas asignadas"
        queries = await queries_de_haiku(store, nuevo)
        base = db.EMPUJON_GUIA
        n = len(CASOS)

        print(f"\n## Eval de fichas — {len(store.documentos)} fichas, {n} preguntas, acierto en top 3\n")
        print("| Modo | Empujón | Acierto | Mediana búsqueda |\n|---|---|---|---|")
        resultados = {}
        for nombre, modo, con_guia in MODOS:
            for factor in EMPUJONES if con_guia else [None]:
                db.EMPUJON_GUIA = base * (factor or 1)
                aciertos, mediana, fallas = await correr_modo(store, queries, modo, con_guia)
                resultados[(nombre, factor)] = fallas
                print(f"| {nombre} | {f'{factor}x' if factor else '—'} | {aciertos}/{n} ({aciertos / n:.0%}) "
                      f"| {mediana * 1000:.0f} ms |")
        db.EMPUJON_GUIA = base

        print("\n**Aviso de producto** (Haiku habría tenido que corregir su búsqueda):")
        for pregunta, aviso in avisos(store, queries) or [("—", "ninguno")]:
            print(f"- {pregunta} → {aviso}")

        for (nombre, factor), fallas in resultados.items():
            if factor in (None, 1) and fallas:
                print(f"\n**Fallas — {nombre}**")
                for pregunta, q, top in fallas:
                    guia = f" · guía: {q['guia']}" if q["guia"] else ""
                    print(f"- {pregunta} → «{q['query']}»{guia} → {', '.join(top)}")
    finally:
        await db.pool.close()


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    asyncio.run(main(args[0] if args else "Sucursal Centro", "--nuevo" in sys.argv))
