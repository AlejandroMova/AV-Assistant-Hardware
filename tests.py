"""Checks del asistente. Correr: python tests.py

Asserts pelones, sin framework. La forma (funciones `test_*` sin argumentos) es
compatible con pytest si algún día hace falta, pero hoy no es una dependencia.

No gasta un token de API. El catálogo se prueba contra el CSV real y el loop contra
un `chat` falso, así que esto corre igual sin llave y sin internet.

El notebook no es importable, así que se ejecutan sus celdas de código en un namespace
y se verifica sobre eso. Efecto secundario útil: si una celda truena, los checks truenan.
"""

import asyncio
import inspect
import io
import json
import os
import time
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import anthropic
import pydantic
import httpx

AQUI = Path(__file__).parent
os.chdir(AQUI)  # load_catalog("catalog.csv") y load_dotenv() son relativos

import agent  # noqa: E402 — el cerebro (M2 lo separó de server.py)
import costos  # noqa: E402
import db  # noqa: E402
import embeddings  # noqa: E402
import server  # noqa: E402


def _fake_store(catalog=None, description=""):
    """Un agent.Store para los tests del loop. Por default usa el catálogo real de
    catalog.csv para que search_catalog devuelva SKUs de verdad (PT-2001, etc.)."""
    catalog = agent.load_catalog("catalog.csv") if catalog is None else catalog
    return agent.Store(
        id="store-test", name="Ferretería Test", location="X",
        language="Spanish (México)", store_map="Pasillo 1: Pintura",
        catalog=catalog, catalog_by_sku={r["sku"]: r for r in catalog}, brand={},
        description=description,
    )


def cargar_notebook(path=AQUI / "main.ipynb"):
    """Corre las celdas de código del notebook y regresa su namespace."""
    nb = json.loads(path.read_text(encoding="utf-8"))
    fuente = "\n".join(
        "".join(celda["source"]) for celda in nb["cells"] if celda["cell_type"] == "code"
    )
    # El notebook termina con una celda `repl()` interactiva; sin tty, input()
    # tira EOFError y tumba la carga. Un input que devuelve "" hace que repl()
    # corte su loop de inmediato, sin pedir nada ni gastar un token.
    ns = {"__name__": "notebook", "input": lambda *a, **k: ""}
    exec(compile(fuente, str(path), "exec"), ns)
    return ns


NB = cargar_notebook()  # al importar, para que pytest también lo agarre


def test_catalogo():
    """load_catalog normaliza los headers del POS y castea precio/existencia."""
    CATALOG = NB["CATALOG"]
    assert len(CATALOG) == 139, len(CATALOG)

    pintura = CATALOG[0]
    assert pintura["sku"] == "PT-2001"
    assert isinstance(pintura["price"], float) and pintura["price"] == 28.50
    assert isinstance(pintura["stock"], float) and pintura["stock"] == 34


def test_search_catalog():
    """El scoring por keywords, que es todo el retrieval que hay."""
    search_catalog = NB["search_catalog"]

    # por nombre / uso
    assert [r["sku"] for r in search_catalog("pintura impermeable")] == ["PT-2001", "PT-2002"]
    # por categoría
    assert len(search_catalog("tornillería")) == 2
    # por marca
    assert [r["sku"] for r in search_catalog("dewalt")] == ["TL-1042"]
    # el score ordena: 2 términos le ganan a 1
    assert search_catalog("tubo pvc")[0]["sku"] == "PL-4410"
    # acentos no importan: exports de POS vienen sin ellos ("ESPATULA")
    assert search_catalog("pintura impermeable") == search_catalog("PINTURA IMPERMEABLE")
    assert search_catalog("dewált") == search_catalog("dewalt") != []
    # plural y error de dedo
    assert search_catalog("martillos") and search_catalog("martillos") == search_catalog("martillo")
    assert search_catalog("martilo") == search_catalog("martillo")
    # sin match no inventa nada
    assert search_catalog("unicornio") == []
    # respeta max_results
    assert len(search_catalog("pintura", max_results=1)) == 1


def test_search_catalog_queries():
    """Varias búsquedas en una llamada: reparto de lugares, repetidos, desglose por
    palabras y desempate. Catálogo chico a mano para que el orden sea exacto."""
    def fila(sku, name, category):
        return {"sku": sku, "name": name, "description": "", "category": category, "brand": "",
                "price": 10.0, "stock": 1, "unit": "PZ", "image": "", "manual_url": None}
    # En orden de catálogo: S1 y las A van ANTES que B1, para probar que el desempate
    # no depende del orden del Excel.
    st = _fake_store([
        fila("S1", "STYROFOAM PLACA", "STYRO"),
        fila("A1", "PLACA APAGADOR BLANCA", "LUZ"),
        fila("A2", "PLACA APAGADOR NEGRA", "LUZ"),
        fila("A3", "PLACA CIEGA", "LUZ"),
        fila("B1", "AISLANTE PARA TUBO", "PLOMERIA"),
        fila("C1", "PLACA AISLANTE", "AISLANTES"),
    ])
    buscar = agent.search_catalog_queries
    skus = lambda grupo: [p["sku"] for p in grupo["productos"]]

    # Desempate: las dos palabras siempre arriba; entre los de una palabra, primero
    # "aislante" (2 productos) que "placa" (5), aunque B1 esté más abajo en el catálogo.
    assert [r["sku"] for r in agent.search_catalog(st, "placa aislante")] == ["C1", "B1", "S1", "A1", "A2", "A3"]

    # Reparto: 4 lugares / 2 búsquedas = 2 cada una; styrofoam usa 1 y el que sobra va a la
    # primera. S1 está en la lista completa de "placa aislante" pero se muestra en su propio
    # grupo, y no se repite en el primero.
    g1, g2 = buscar(st, ["placa aislante", "styrofoam"], max_results=4)
    assert skus(g1) == ["C1", "B1", "A1"] and skus(g2) == ["S1"]
    assert (g1["total"], g1["mostrando"], g2["total"], g2["mostrando"]) == (6, 3, 1, 1)
    assert g1["coincidencias"] == [
        {"palabras": "placa aislante", "total": 1, "mostrando": 1, "diferencias": {}},
        # Entre las de una palabra, la más específica primero: "aislante" (1) antes que
        # "placa" (4). "para" es relleno (_NO_DISTINGUEN); "tubo" sale en un solo producto.
        {"palabras": "aislante", "total": 1, "mostrando": 1, "diferencias": {}},
        # "apagador" está en 2 de las 4 placas: separa. blanca/negra/ciega/styrofoam salen en
        # una sola (no cuentan) y "placa" es de la búsqueda.
        {"palabras": "placa", "total": 4, "mostrando": 1, "diferencias": {"apagador": 2}},
    ]
    assert sum(c["total"] for c in g1["coincidencias"]) == g1["total"]
    assert g1["categorias"] == {"LUZ": 3, "STYRO": 1, "PLOMERIA": 1, "AISLANTES": 1}

    # Lo que ya se mostró en la primera búsqueda no se repite en la segunda, y el lugar
    # que la segunda no pudo usar regresa a la primera.
    g1, g2 = buscar(st, ["placa aislante", "aislante"], max_results=4)
    assert skus(g1) == ["C1", "B1", "S1", "A1"] and skus(g2) == []
    assert (g2["total"], g2["mostrando"]) == (2, 0)

    # Campos vacíos fuera; image y price se quedan siempre.
    producto = g1["productos"][0]
    assert "description" not in producto and "brand" not in producto and "manual_url" not in producto
    assert producto["image"] == "" and producto["price"] == 10.0

    # Entrada: vacías/duplicadas fuera, máximo MAX_QUERIES, max_results se respeta.
    for vacia in ([], ["", "  "]):
        try:
            buscar(st, vacia)
            assert False, "una lista sin búsquedas debe regresar error al modelo"
        except ValueError:
            pass
    assert len(buscar(st, ["placa", "placa", "a", "b", "c", "d"])) == agent.MAX_QUERIES
    assert sum(g["mostrando"] for g in buscar(st, ["placa", "aislante"], max_results=3)) == 3

    # Corrección de dedo con cutoff 0.85: los errores reales se corrigen, pero un sinónimo que
    # el catálogo no usa ya no cae en la palabra más parecida (con 0.8, "unicel" -> "nickel"
    # traía monomandos).
    st2 = _fake_store([fila("N1", "MONOMANDO NICKEL", "BANO"), fila("M1", "MARTILLO UÑA", "HERRAMIENTA")])
    assert agent.search_catalog(st2, "unicel") == []
    assert [r["sku"] for r in agent.search_catalog(st2, "martilo")] == ["M1"]
    assert [r["sku"] for r in agent.search_catalog(st2, "nikel")] == ["N1"]

    # Espejo: el notebook regresa exactamente lo mismo sobre catalog.csv.
    queries = ["pintura impermeable", "martillo", "brocha"]
    assert NB["search_catalog_queries"](queries) == buscar(_fake_store(), queries)


def test_cache_del_historial():
    """El historial también se cachea (marca general en la llamada), sin pasar el máximo
    de 4 marcas aunque la tienda tenga special_request (3 en el system)."""
    st = _fake_store()
    st.special_request = "Todo se pide en el mostrador."
    kw = agent._stream_kwargs([], st)
    assert kw["cache_control"] == {"type": "ephemeral"}
    # El system (común y de la tienda) dura 1 hora; el historial, 5 minutos, y va al final (si una
    # marca de 1 hora va después de una de 5, la API regresa 400).
    ttls = [b["cache_control"].get("ttl", "5m") for b in kw["system"] if "cache_control" in b]
    assert ttls == ["1h", "1h", "1h"], ttls
    assert "ttl" not in kw["cache_control"]  # historial: 5 min
    # Flujo cerrado: toda respuesta es un tool (fijo, no rompe el caché).
    assert kw["tool_choice"] == {"type": "any"}
    marcas = (sum("cache_control" in b for b in kw["system"])
              + sum("cache_control" in t for t in kw["tools"]) + 1)
    assert marcas <= 4, f"{marcas} marcas de caché: la API regresa 400 con más de 4"


def test_orden_de_tools():
    """chat() le pone cache_control al último tool: ese tiene que ser el custom,
    no el server tool. Si alguien reordena TOOLS, truena aquí y no en producción."""
    assert NB["TOOLS"][-1] is NB["search_catalog_queries_schema"]
    assert agent.TOOLS[-1] is agent.search_catalog_queries_schema
    # Mismos tools en los dos, en el mismo orden.
    assert [t["name"] for t in NB["TOOLS"]] == [t["name"] for t in agent.TOOLS]
    assert NB["TOOLS_FINALES"] == agent.TOOLS_FINALES


def test_show_product_card():
    """nombre/precio/imagen salen del catálogo por sku — no del modelo, que
    transcribe strings largas (como una URL) casi bien pero no exacto."""
    show_product_card = NB["show_product_card"]
    pintura = NB["CATALOG"][0]

    tarjeta = show_product_card(pintura["sku"], "Ideal para exteriores")
    assert tarjeta["nombre"] == pintura["name"]
    assert tarjeta["precio"] == pintura["price"]
    assert tarjeta["imagen"] == pintura["image"]
    assert tarjeta["instructivo"] == pintura.get("manual_url")
    assert tarjeta["texto"] == "Ideal para exteriores"
    assert tarjeta["ubicacion"] is None
    assert tarjeta["cantidad_sugerida"] is None  # default: "agregar al carrito" arranca en 1

    # <quantities>: el modelo ya calculó cuántas unidades hacen falta (cobertura/
    # rendimiento) y las pasa para que el carrito arranque ahí, no en 1.
    tarjeta_con_cantidad = show_product_card(pintura["sku"], "Para 100 m²", cantidad_sugerida=5)
    assert tarjeta_con_cantidad["cantidad_sugerida"] == 5

    try:
        show_product_card("SKU-QUE-NO-EXISTE", "algo")
        assert False, "debió rechazar un sku que no está en el catálogo"
    except ValueError:
        pass

    schema = NB["show_product_card_schema"]
    assert schema["input_schema"]["required"] == ["sku", "texto"]


def test_guardar_ficha():
    """guardar_ficha (ver <product_facts>): normaliza la clave, valida la
    fuente, y rechaza un dominio que no es de la marca del producto -- no solo
    el prompt se lo pide al modelo, el código también lo obliga (y el `ficha`
    resultante entra a search_catalog, ver más abajo)."""
    st = _fake_store()
    pintura = next(r for r in st.catalog if r["sku"] == "PT-2001")
    assert pintura["brand"] == "ComexPro"

    async def guardar(sku, clave, valor, fuente):
        pass

    async def run():
        # clave con espacios/mayúsculas/acentos se normaliza
        ficha = await agent.guardar_ficha(
            st, "PT-2001", "Interior/Exterior", "exterior",
            "https://www.comex.com.mx/pintura-exterior", persist_fact=guardar,
        )
        assert ficha == {
            "sku": "PT-2001", "clave": "interior_exterior", "valor": "exterior", "guardado": True,
        }
        assert pintura["ficha"]["interior_exterior"] == "exterior"  # en memoria de inmediato

        for kwargs, motivo in [
            (dict(sku="PT-2001", clave="tipo", valor="acrílica", fuente="www.comex.com.mx"),
             "fuente sin http(s)"),
            (dict(sku="SKU-QUE-NO-EXISTE", clave="tipo", valor="x", fuente="https://comex.com.mx"),
             "sku que no viene de search_catalog"),
            (dict(sku="PT-2001", clave="tipo", valor="x" * 301, fuente="https://comex.com.mx"),
             "valor demasiado largo"),
            (dict(sku="PT-2001", clave="tipo", valor="acrílica",
                  fuente="https://www.ferreblog.com/reviews"),
             "dominio que no es la marca del producto (bug real: 'com' sin excluir hacía match)"),
            (dict(sku="PT-2001", clave="tipo", valor="acrílica",
                  fuente="https://amazon.sitio-falso.com/comex"),
             "'amazon' como subdominio de otro sitio no es Amazon"),
        ]:
            try:
                await agent.guardar_ficha(st, **kwargs, persist_fact=None)
                assert False, f"debió rechazar: {motivo}"
            except ValueError:
                pass

        # persist_fact recibe los datos ya normalizados
        llamadas = []

        async def guardar2(sku, clave, valor, fuente):
            llamadas.append((sku, clave, valor, fuente))

        await agent.guardar_ficha(
            st, "PT-2001", "acabado", "mate texturizado",
            "https://comex.com.mx/ficha", persist_fact=guardar2,
        )
        assert llamadas == [("PT-2001", "acabado", "mate texturizado", "https://comex.com.mx/ficha")]

        # Amazon / Home Depot sí valen como fuente (la oficial se prefiere, pero no es obligatoria)
        for fuente in ["https://www.amazon.com.mx/Comex-Pro/dp/B0X", "https://www.homedepot.com.mx/comex-pro"]:
            await agent.guardar_ficha(st, "PT-2001", "manos", "2", fuente, persist_fact=None)

    # submarcas / dominios que no se parecen a la marca (_SITIO_DE_MARCA)
    grupo = lambda brand, fuente, name="": agent._es_sitio_de_grupo({"brand": brand, "name": name}, fuente)
    assert grupo("Pretul", "https://www.truper.com/ficha")
    assert grupo("SURTEK", "https://urrea.com/x")
    assert grupo("3M", "https://www.3m.com.mx/x")          # "3m" (2 letras) lo descarta _etiquetas_dominio
    assert grupo("Square D", "https://www.se.com/mx/x")
    assert grupo("Black+Decker", "https://www.blackanddecker.com/x")
    assert grupo("", "https://www.truper.com/x", name="DESARMADOR PRETUL PLANO")  # sin brand: por nombre
    assert not grupo("Pretul", "https://www.urrea.com/x")   # otro grupo
    assert not grupo("3M", "https://3m.sitio-falso.com/x")  # dominio registrado, no etiqueta suelta
    assert not grupo("Comex", "https://www.sherwin-williams.com/x")

    asyncio.run(run())

    # search_catalog: un valor de ficha también entra al match -- "texturizado"
    # no aparece en el nombre/categoría/marca del producto, solo en su ficha.
    encontrada = agent.search_catalog(st, "texturizado")
    assert any(r["sku"] == "PT-2001" for r in encontrada), "no encontró el producto por su ficha"
    tarjeta = next(r for r in encontrada if r["sku"] == "PT-2001")
    assert tarjeta["ficha"]["acabado"] == "mate texturizado"  # la ficha vuelve en el resultado

    schema = NB["guardar_ficha_schema"]
    assert schema["input_schema"]["required"] == ["sku", "clave", "valor", "fuente"]
    assert agent.guardar_ficha_schema not in agent.TOOLS  # desactivado 2026-09-24, ver TOOLS


def test_cantidad_sin_calculate_se_rechaza():
    """<quantities>: cantidad_sugerida sin un calculate en una vuelta anterior del
    turno regresa is_error (el modelo hacía la cuenta de memoria); con calculate
    pasa, y sin cantidad_sugerida pasa siempre."""
    funcs = agent.tool_funcs(_fake_store())
    sku = agent.load_catalog("catalog.csv")[0]["sku"]

    def tarjeta(**extra):
        return [SimpleNamespace(type="tool_use", id="t1", name="show_product_card",
                                input={"sku": sku, "texto": "x", **extra})]

    sin_calc, cards, _, _ = asyncio.run(agent._run_tools(tarjeta(cantidad_sugerida=2), funcs))
    assert sin_calc[0]["is_error"] and "calculate" in sin_calc[0]["content"] and not cards

    con_calc, cards, _, _ = asyncio.run(agent._run_tools(tarjeta(cantidad_sugerida=2), funcs, {"calculate"}))
    assert not con_calc[0]["is_error"] and cards[0]["cantidad_sugerida"] == 2

    sin_cantidad, cards, _, _ = asyncio.run(agent._run_tools(tarjeta(), funcs))
    assert not sin_cantidad[0]["is_error"] and len(cards) == 1

    # El número lo dijo el cliente ("10 sacos"): no hay cuenta que hacer, pasa sin calculate.
    dicho, cards, _, _ = asyncio.run(agent._run_tools(tarjeta(cantidad_sugerida=10), funcs,
                                                   texto_usuario="necesito 10 sacos de cemento"))
    assert not dicho[0]["is_error"] and cards[0]["cantidad_sugerida"] == 10
    otro, _, _, _ = asyncio.run(agent._run_tools(tarjeta(cantidad_sugerida=4), funcs,
                                              texto_usuario="necesito 10 sacos de cemento"))
    assert otro[0]["is_error"]


def test_primera_busqueda_exige_otro_nombre():
    """<tools>: la PRIMERA búsqueda del turno tiene que traer otro nombre del producto con
    una palabra que la primera búsqueda no tiene (el modelo buscaba solo con las palabras
    del cliente y nunca veía el Styrofoam). Repetir una palabra no cuenta: cada palabra ya
    se busca sola. Las búsquedas siguientes del turno no lo necesitan. Espejo en el notebook."""
    funcs = agent.tool_funcs(_fake_store())

    def buscar(queries, usadas=frozenset()):
        bloque = [SimpleNamespace(type="tool_use", id="t1", name="search_catalog",
                                  input={"queries": queries})]
        results, _, eventos, _ = asyncio.run(agent._run_tools(bloque, funcs, usadas))
        return results[0], eventos

    for sin_otro in (["placa aislante"], ["placa aislante", "aislante"], ["Pintura", "pintúras"]):
        resultado, eventos = buscar(sin_otro)
        assert resultado["is_error"] and "other name" in resultado["content"], sin_otro
        assert eventos == [], "una búsqueda rechazada no se registra"

    resultado, eventos = buscar(["pintura impermeable", "impermeabilizante"])
    assert not resultado["is_error"] and len(eventos) == 2

    # Segunda búsqueda del turno (ya hubo search_catalog en una vuelta anterior): pasa sola.
    resultado, _ = buscar(["multitono"], usadas={"search_catalog"})
    assert not resultado["is_error"]

    # Notebook: mismo candado en run_conversation.
    guion = [
        SimpleNamespace(stop_reason="tool_use", content=[
            SimpleNamespace(type="tool_use", id="t1", name="search_catalog",
                            input={"queries": ["placa aislante", "aislante"]})]),
        SimpleNamespace(stop_reason="end_turn", content=[SimpleNamespace(type="text", text="ok")]),
    ]

    def correr(vistos):
        messages = []
        NB["add_user_message"](messages, "placa aislante")
        NB["run_conversation"](messages)
        return messages

    resultado = _con_chat_falso(guion, correr)[2]["content"][0]
    assert resultado["is_error"] and "other name" in resultado["content"]


def test_con_imagenes_viejas():
    """db._con_imagenes_viejas: preserva la imagen ya encontrada por búsqueda
    perezosa cuando el CSV nuevo la trae vacía -- bug real, sin esto
    replace_catalog la borraba en cada subida de catálogo (DELETE + INSERT sin
    conservar nada que no viniera del CSV)."""
    rows = [
        {"sku": "A-1", "image": None, "name": "x"},
        {"sku": "A-2", "image": "https://nueva.com/img.jpg", "name": "y"},
        {"sku": "A-3", "image": "", "name": "z"},
    ]
    viejas = {
        "A-1": "https://vieja.com/a1.jpg",
        "A-3": "https://vieja.com/a3.jpg",
        "A-9": "https://vieja.com/a9.jpg",  # sku que ya no está en el CSV nuevo -- se ignora
    }
    fusionadas = db._con_imagenes_viejas(rows, viejas)
    por_sku = {r["sku"]: r["image"] for r in fusionadas}
    assert por_sku == {
        "A-1": "https://vieja.com/a1.jpg",   # sin imagen nueva -> conserva la vieja
        "A-2": "https://nueva.com/img.jpg",  # trae imagen nueva -> no se pisa
        "A-3": "https://vieja.com/a3.jpg",   # "" cuenta como sin imagen
    }
    assert [f["name"] for f in fusionadas] == [r["name"] for r in rows]  # el resto de la fila no se toca


def test_calculate():
    """El evaluador soporta la aritmética de una cotización real y rechaza cualquier
    cosa que no sea +-*/**: nombres, llamadas, atributos. No es un sandbox de Python,
    es una calculadora — si no es un operador aritmético, no debe correr."""
    calculate = NB["calculate"]

    assert calculate("2 + 2") == 4
    assert calculate("100 / 11 * 2 / 3.785") == 100 / 11 * 2 / 3.785
    assert calculate("-5 + 2") == -3
    assert calculate("2 ** 3") == 8

    for peligrosa in ["__import__('os').system('ls')", "open('/etc/passwd')", "x", "[1,2,3]"]:
        try:
            calculate(peligrosa)
            assert False, f"debió rechazar: {peligrosa}"
        except (ValueError, SyntaxError):
            pass


def _con_chat_falso(guion, fn):
    """Corre `fn(vistos)` con el `chat` del notebook reemplazado por el guion.

    `vistos` acumula el largo del historial en cada llamada, que es como se
    comprueba que el loop reenvía la conversación y no la reinicia.
    """
    vistos = []
    real = NB["chat"]
    NB["chat"] = lambda messages, **kw: (vistos.append(len(messages)), guion.pop(0))[1]
    try:
        return fn(vistos)
    finally:
        NB["chat"] = real


def test_loop_despacha_el_tool():
    """tool_use -> corre search_catalog -> manda tool_result -> vuelve a llamar. Las cards
    cierran el turno: lo que vio el cliente queda como texto del asistente."""
    guion = [
        SimpleNamespace(stop_reason="tool_use", content=[
            SimpleNamespace(type="tool_use", id="t1", name="search_catalog",
                            input={"queries": ["pintura impermeable", "impermeabilizante"]})]),
        SimpleNamespace(stop_reason="tool_use", content=[
            SimpleNamespace(type="tool_use", id="t2", name="show_product_card",
                            input={"sku": "PT-2001", "texto": "Para el techo."})]),
    ]

    def correr(vistos):
        messages = []
        NB["add_user_message"](messages, "¿tienen pintura impermeable?")
        texto = NB["run_conversation"](messages)
        assert texto.startswith("Esto es lo que tenemos:") and "Para el techo." in texto, texto
        return messages, vistos

    messages, vistos = _con_chat_falso(guion, correr)

    # user, assistant(tool_use), user(tool_result), assistant(card), user(tool_result), assistant(texto)
    assert [m["role"] for m in messages] == ["user", "assistant", "user", "assistant", "user", "assistant"]
    resultado = messages[2]["content"][0]
    assert resultado["type"] == "tool_result" and resultado["tool_use_id"] == "t1"
    assert not resultado["is_error"]
    assert "PT-2001" in resultado["content"]  # el catálogo real entró al tool_result
    assert vistos == [1, 3]  # el historial creció entre llamadas; con la card ya no llama


def test_loop_retoma_pause_turn():
    """El server tool pausó a media investigación: se reenvía el historial tal cual,
    SIN meter turno de usuario. Un 'continúa' arrancaría de cero y tiraría el trabajo."""
    guion = [
        SimpleNamespace(stop_reason="pause_turn", content=[
            SimpleNamespace(type="text", text="")]),
        SimpleNamespace(stop_reason="tool_use", content=[
            SimpleNamespace(type="tool_use", id="t1", name="mandar_a_vendedor", input={"motivo": "diagnostico"})]),
    ]

    def correr(vistos):
        messages = []
        NB["add_user_message"](messages, "¿cómo cuelgo 20 kg en concreto?")
        assert NB["run_conversation"](messages).startswith("Para eso te conviene hablar")
        return messages, vistos

    messages, vistos = _con_chat_falso(guion, correr)

    assert [m["role"] for m in messages] == ["user", "assistant", "assistant", "user", "assistant"]
    assert vistos == [1, 2]  # la 2a llamada llevó el turno pausado, no uno nuevo


def test_loop_no_se_cuelga_sin_end_turn():
    """max_tokens / refusal / stop_sequence terminan el turno aunque no traigan tool.
    Cortar por == 'end_turn' dejaría el loop girando hasta agotar max_turns. Lo que el
    modelo haya escrito no se manda: con el flujo cerrado, solo hablan los tools."""
    guion = [
        SimpleNamespace(stop_reason="max_tokens", content=[
            SimpleNamespace(type="text", text="El taquete que necesitas es de")]),
    ]

    def correr(vistos):
        messages = []
        NB["add_user_message"](messages, "¿qué taquete uso?")
        return NB["run_conversation"](messages), vistos

    texto, vistos = _con_chat_falso(guion, correr)

    assert texto == "No pude completar la búsqueda. Pregúntale a alguien del piso."
    assert vistos == [1]  # una sola llamada: salió de inmediato


def test_loop_devuelve_el_error_del_tool():
    """Un tool que truena regresa is_error a Claude en vez de levantar la excepción:
    puede reintentar con otra query en vez de tronarle la conversación al cliente."""
    guion = [
        SimpleNamespace(stop_reason="tool_use", content=[
            SimpleNamespace(type="tool_use", id="t1", name="tool_que_no_existe",
                            input={"query": "lo que sea"})]),
        SimpleNamespace(stop_reason="tool_use", content=[
            SimpleNamespace(type="tool_use", id="t2", name="responder", input={"motivo": "saludo"})]),
    ]

    def correr(vistos):
        messages = []
        NB["add_user_message"](messages, "algo")
        assert NB["run_conversation"](messages) == "¡Hola! ¿Qué producto buscas?"
        return messages, vistos

    messages, _ = _con_chat_falso(guion, correr)

    resultado = messages[2]["content"][0]
    assert resultado["is_error"] is True
    assert "Error" in resultado["content"]


# --- MC: blindaje de concurrencia y robustez de server.py ---
# Estos prueban server.py (no el notebook): async, lock por sesión y la
# invariante de que un turno fallido no corrompe el historial. Siguen sin gastar
# un token — _una_llamada se reemplaza por un guion falso.


def test_barrido_respeta_sesion_activa():
    """MC.2 — una sesión vencida pero con el lock tomado (turno en vuelo)
    sobrevive al barrido; una vencida y libre se borra."""
    server.SESSIONS.clear()

    st = _fake_store()

    async def run():
        viva = server.get_session("viva", st)
        libre = server.get_session("libre", st)
        viejo = time.monotonic() - server.SESSION_TTL - 10
        viva.last_seen = libre.last_seen = viejo
        async with viva.lock:               # turno en vuelo
            server.get_session("otra", st)  # cualquier get_session dispara el barrido
        return "viva" in server.SESSIONS, "libre" in server.SESSIONS

    viva_sigue, libre_sigue = asyncio.run(run())
    assert viva_sigue, "no se debe barrer una sesión con un turno en vuelo"
    assert not libre_sigue, "una sesión vencida y libre sí se barre"


def test_lock_serializa():
    """MC.2 — dos turnos concurrentes sobre el MISMO session_id se serializan en
    vez de leer y pisar el mismo historial. Con el dict pelado de antes, fallaba."""
    server.SESSIONS.clear()
    st = _fake_store()
    en_vuelo = []
    pico = []

    async def fake_una_llamada(messages, store, modelo=None):
        en_vuelo.append(1)
        pico.append(len(en_vuelo))
        await asyncio.sleep(0.05)
        en_vuelo.pop()
        yield SimpleNamespace(
            stop_reason="end_turn",
            content=[SimpleNamespace(type="text", text="ok")],
            model_dump=lambda **kw: {"content": [{"type": "text", "text": "ok"}]},
        )

    async def run():
        async def turno():
            return [p async for p in server.procesar_turno("misma", "hola", st)]
        return await asyncio.gather(turno(), turno())

    real = agent._una_llamada
    agent._una_llamada = fake_una_llamada
    try:
        r1, r2 = asyncio.run(run())
    finally:
        agent._una_llamada = real

    assert max(pico) == 1, f"los turnos no se serializaron (pico {max(pico)})"
    assert any("messages" in p for p in r1) and any("messages" in p for p in r2)
    assert any(p.get("status", "").startswith("Espera") for p in r1 + r2), "el 2º turno no vio ocupado al 1º"


def test_error_no_corrompe_historial():
    """MC.3 — un turno que revienta DESPUÉS de un tool_use devuelve el historial
    idéntico al de entrada: nunca un tool_use huérfano (el 400 permanente)."""
    entrada = [
        {"role": "user", "content": "(customer opened the chat)"},
        {"role": "assistant", "content": [{"type": "text", "text": "hola"}]},
    ]
    original = json.loads(json.dumps(entrada))  # copia para comparar
    st = _fake_store()
    n = [0]

    async def fake_una_llamada(messages, store, modelo=None):
        n[0] += 1
        if n[0] == 1:
            yield SimpleNamespace(
                stop_reason="tool_use",
                content=[SimpleNamespace(type="tool_use", id="t1", name="search_catalog",
                                         input={"queries": ["pintura"]})],
                model_dump=lambda **kw: {"content": [
                    {"type": "tool_use", "id": "t1", "name": "search_catalog",
                     "input": {"queries": ["pintura"]}}]},
            )
            return
        resp = httpx.Response(429, request=httpx.Request("POST", "https://api.anthropic.com/v1/messages"))
        raise anthropic.RateLimitError("rate limited", response=resp, body=None)

    async def run():
        final = None
        async for paso in agent.responder_stream(entrada, "¿tienen pintura?", st):
            if not isinstance(paso, str):
                final = paso
        return final

    real = agent._una_llamada
    agent._una_llamada = fake_una_llamada
    try:
        final = asyncio.run(run())
    finally:
        agent._una_llamada = real

    assert final is not None and final["messages"]
    assert final["historial"] == original, "un turno fallido alteró el historial devuelto"
    assert entrada == original, "responder_stream mutó el historial de entrada en su lugar"


def test_handoff():
    """mandar_a_vendedor: el cliente ve la plantilla del motivo, sin chips, y queda un evento
    `handoff` con su mensaje para la analítica ("Resueltas vs. al vendedor"). Otro tool
    final (responder) no deja evento."""
    st = _fake_store()
    vistos = []

    async def log_event(kind, query=None, results_count=None, skus=None):
        vistos.append((kind, query))

    final, llamadas = _correr_turno(st, "tengo humedad", [
        ("tool_use", [_uso("h1", "mandar_a_vendedor", motivo="diagnostico")])], log_event=log_event)
    assert final["messages"] == agent.VENDEDOR["es"]["diagnostico"], final["messages"]
    assert final["suggestions"] == [] and final["cards"] == []
    assert ("handoff", "tengo humedad") in vistos
    assert llamadas == [1], "un tool final cierra el turno sin volver a llamar al modelo"
    assert _alternan(final["historial"]) and final["historial"][-1]["role"] == "assistant"

    vistos.clear()
    final, _ = _correr_turno(st, "gracias", [("tool_use", [_uso("r1", "responder", motivo="gracias")])],
                             log_event=log_event)
    assert final["suggestions"] == ["Necesito algo más"]
    assert not any(k == "handoff" for k, _ in vistos)

    # Un motivo que no existe es error, no un mensaje vacío.
    try:
        agent.mandar_a_vendedor(st, "otra_cosa")
        raise AssertionError("aceptó un motivo inventado")
    except ValueError as e:
        assert str(e).startswith(agent.NADA_SE_MANDO)

    assert "mandar_a_vendedor" in agent.SYSTEM_GENERIC and "mandar_a_vendedor" in NB["SYSTEM_GENERIC"]
    assert "<handoff" not in agent.SYSTEM_GENERIC and "<msg_1>" not in agent.SYSTEM_GENERIC

def _uso(id, name, **inp):
    """Un bloque tool_use como lo regresa la API (dict, ver _correr_turno)."""
    return {"type": "tool_use", "id": id, "name": name, "input": inp}


def _correr_turno(st, texto, pasos, historial=(), log_event=None, **kw):
    """Corre un turno de responder_stream con `_una_llamada` reemplazado por `pasos`
    ([(stop_reason, [bloques])], uno por llamada). -> (final, largos del historial en
    cada llamada)."""
    pasos, vistos = list(pasos), []

    async def fake(messages, store, modelo=None):
        vistos.append(len(messages))
        stop, bloques = pasos.pop(0)
        yield SimpleNamespace(stop_reason=stop, content=[SimpleNamespace(**b) for b in bloques],
                              model_dump=lambda **k: {"content": bloques})

    async def run():
        final = None
        async for paso in agent.responder_stream(list(historial), texto, st, log_event, **kw):
            if not isinstance(paso, str):
                final = paso
        return final

    real = agent._una_llamada
    agent._una_llamada = fake
    try:
        return asyncio.run(run()), vistos
    finally:
        agent._una_llamada = real


def _alternan(historial):
    """La API exige user/assistant alternados (salvo el pause_turn)."""
    roles = [m["role"] for m in historial]
    return all(a != b for a, b in zip(roles, roles[1:]))


def test_responder_stream_arma_content_con_imagen():
    """M12 — con `image`, el turno user va como lista [image, text] al modelo;
    sin `image`, sigue siendo el string de siempre. Foto nunca se persiste."""
    st = _fake_store()

    async def fake_una_llamada(messages, store, modelo=None):
        yield SimpleNamespace(
            stop_reason="end_turn",
            content=[SimpleNamespace(type="text", text="<msg_1>Ok.</msg_1>")],
            model_dump=lambda **kw: {"content": [{"type": "text", "text": "<msg_1>Ok.</msg_1>"}]},
        )

    async def run(image):
        final = None
        async for paso in agent.responder_stream([], "¿tienen esta pieza?", st, image=image):
            if not isinstance(paso, str):
                final = paso
        return final

    real = agent._una_llamada
    agent._una_llamada = fake_una_llamada
    try:
        con_foto = asyncio.run(run({"media_type": "image/jpeg", "data": "YWJj"}))
        sin_foto = asyncio.run(run(None))
    finally:
        agent._una_llamada = real

    assert con_foto["historial"][0]["content"] == [
        {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": "YWJj"}},
        {"type": "text", "text": "¿tienen esta pieza?"},
    ], con_foto["historial"][0]["content"]
    assert sin_foto["historial"][0]["content"] == "¿tienen esta pieza?"


# --- M2: chat multi-tenant ---


def test_dos_stores_responden_de_su_propio_catalogo():
    """M2 — el mismo backend, dos Store distintos: search_catalog lee del catálogo
    del store que se le pasó, no de un global. Es la aceptación de M2."""
    a = _fake_store([{"sku": "A-1", "name": "martillo", "description": "", "category": "",
                      "brand": "", "price": 9.0, "stock": 1, "image": ""}])
    b = _fake_store([{"sku": "B-9", "name": "taladro", "description": "", "category": "",
                      "brand": "", "price": 99.0, "stock": 1, "image": ""}])

    def call(store, name, inp):
        # show_product_card es async (búsqueda perezosa de imagen); search_catalog
        # sigue síncrono. Sin SERPAPI_KEY en el entorno de test no pega a la red.
        output = agent.tool_funcs(store)[name](**inp)
        return asyncio.run(output) if inspect.isawaitable(output) else output

    def skus(store, query):
        grupo, = call(store, "search_catalog", {"queries": [query]})
        return [r["sku"] for r in grupo["productos"]]

    assert skus(a, "martillo") == ["A-1"]
    assert skus(a, "taladro") == []
    assert skus(b, "taladro") == ["B-9"]
    # show_product_card se cierra sobre el store correcto
    assert call(b, "show_product_card", {"sku": "B-9", "texto": "x"})["nombre"] == "taladro"
    try:
        call(b, "show_product_card", {"sku": "A-1", "texto": "x"})
        assert False, "un sku de otro store no debe resolver"
    except ValueError:
        pass


def test_eventos_se_registran():
    """M2 punto 6 — responder_stream llama log_event: un 'user_message' al entrar,
    un 'search' por cada search_catalog (con results_count y skus), y (M11) un
    'card_shown' por cada show_product_card, con el sku que se le mostró al cliente."""
    st = _fake_store()
    vistos = []

    async def log_event(kind, query=None, results_count=None, skus=None):
        vistos.append((kind, query, results_count, skus))

    async def fake_una_llamada(messages, store, modelo=None):
        if len(messages) < 3:  # 1er paso: pide una búsqueda
            yield SimpleNamespace(
                stop_reason="tool_use",
                content=[SimpleNamespace(type="tool_use", id="t1", name="search_catalog",
                                         input={"queries": ["pintura impermeable", "martillo"]})],
                model_dump=lambda **kw: {"content": [
                    {"type": "tool_use", "id": "t1", "name": "search_catalog",
                     "input": {"queries": ["pintura impermeable", "martillo"]}}]},
            )
            return
        if len(messages) < 5:  # 2o paso: muestra la card de un producto
            yield SimpleNamespace(
                stop_reason="tool_use",
                content=[SimpleNamespace(type="tool_use", id="t2", name="show_product_card",
                                         input={"sku": "PT-2001", "texto": "Aquí está."})],
                model_dump=lambda **kw: {"content": [
                    {"type": "tool_use", "id": "t2", "name": "show_product_card",
                     "input": {"sku": "PT-2001", "texto": "Aquí está."}}]},
            )
            return
        yield SimpleNamespace(
            stop_reason="end_turn",
            content=[SimpleNamespace(type="text", text="En el pasillo 1.")],
            model_dump=lambda **kw: {"content": [{"type": "text", "text": "En el pasillo 1."}]},
        )

    real = agent._una_llamada
    agent._una_llamada = fake_una_llamada
    try:
        async def run():
            async for _ in agent.responder_stream([], "¿tienen pintura?", st, log_event):
                pass
        asyncio.run(run())
    finally:
        agent._una_llamada = real

    # El conteo/skus esperados salen del tool real, no de un literal fijo — así
    # el test no depende del contenido exacto de catalog.csv (ver test_search_catalog
    # para el equivalente que sí lo fija, y por qué puede desfasarse con el CSV).
    # Una llamada con dos búsquedas = dos eventos 'search', uno por búsqueda, así la
    # analítica ("Sin resultado", "más buscado") sigue contando por query.
    esperado = agent.search_catalog_queries(st, ["pintura impermeable", "martillo"])

    assert vistos[0] == ("user_message", "¿tienen pintura?", None, None)
    for evento, grupo in zip(vistos[1:3], esperado):
        kind, query, count, skus = evento
        assert kind == "search" and query == grupo["query"]
        assert count == grupo["total"] and skus == [r["sku"] for r in grupo["productos"]]
    assert vistos[3] == ("card_shown", None, None, ["PT-2001"])


# --- M3: subir CSV ---


def test_parse_catalog_reporta_warnings():
    """M3 — parse_catalog devuelve (rows, warnings) en vez de print; load_catalog
    sigue siendo el wrapper de disco que usa el notebook/seed."""
    rows, warnings = agent.parse_catalog(io.StringIO(
        "Código,Nombre,Categoría,Precio,Existencia\nX-1,Cosa,Cat,$5.00,3\n"
    ))
    assert rows[0]["sku"] == "X-1" and rows[0]["price"] == 5.0 and rows[0]["stock"] == 3
    assert any("marca" in w for w in warnings), warnings  # falta la columna 'brand'

    headers_raros = agent.parse_catalog(io.StringIO("foo,bar\n1,2\n"))[1]
    assert any("ninguna columna" in w for w in headers_raros), headers_raros

    assert len(agent.load_catalog("catalog.csv")) == 139  # el CSV real, intacto


def test_brand_url_templates_rellena_manual_url():
    """El template de marca solo rellena lo que el CSV dejó vacío -- nunca pisa un
    manual_url/imagen que sí vino en el CSV, y no truena si la marca no tiene template."""
    real = agent.BRAND_URL_TEMPLATES
    agent.BRAND_URL_TEMPLATES = {"truper": {"manual_url": "https://truper.example/{sku}"}}
    try:
        rows, _ = agent.parse_catalog(io.StringIO(
            "Código,Nombre,Marca,Precio,Existencia,Instructivo\n"
            "T-1,Martillo,Truper,10.00,5,\n"
            "T-2,Sierra,Truper,20.00,3,https://ya-tenia.example/T-2\n"
            "T-3,Foco,Osram,3.00,9,\n"
        ))
        assert rows[0]["manual_url"] == "https://truper.example/T-1"
        assert rows[1]["manual_url"] == "https://ya-tenia.example/T-2"  # no lo pisa
        assert not rows[2]["manual_url"]  # Osram no tiene template
    finally:
        agent.BRAND_URL_TEMPLATES = real


def test_search_product_image_sin_key():
    """Búsqueda perezosa de imagen (show_product_card): sin SERPAPI_KEY no debe
    pegarle a la red -- así tests.py corre offline como siempre."""
    real = os.environ.pop("SERPAPI_KEY", None)
    try:
        assert asyncio.run(agent.search_product_image("Truper", "Martillo")) is None
        assert asyncio.run(agent.search_product_image("", "")) is None
    finally:
        if real is not None:
            os.environ["SERPAPI_KEY"] = real


def test_imagen_lenta_se_guarda_despues():
    """SerpApi tardó 17.8 s en una búsqueda real y la tarjeta esperaba 5: la foto se
    pagaba y se tiraba. Ahora la tarjeta sale sin foto, la búsqueda sigue y la guarda;
    y el costo queda anotado aunque la respuesta nunca llegue a tiempo."""
    st = _fake_store([{"sku": "CUG", "name": "cinta masking", "description": "", "category": "",
                       "brand": "byp", "price": 9.0, "stock": 1, "image": ""}])
    guardadas = []

    async def persist(sku, url):
        guardadas.append((sku, url))

    async def lenta(brand, name):
        await asyncio.sleep(0.05)
        return "https://img.example/cug.jpg"

    async def escenario():
        tarjeta = await agent.show_product_card(st, "CUG", "x", persist_image=persist)
        assert tarjeta["imagen"] == ""  # salió sin esperar
        await asyncio.sleep(0.1)
        assert guardadas == [("CUG", "https://img.example/cug.jpg")]
        assert st.catalog_by_sku["CUG"]["image"] == "https://img.example/cug.jpg"

    class Timeout:  # httpx.AsyncClient que nunca responde a tiempo
        def __init__(self, **kw): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *a): pass
        async def get(self, url, params): raise httpx.ReadTimeout("lento")

    real = (agent.search_product_image, agent.IMAGE_CARD_WAIT, agent.httpx.AsyncClient,
            os.environ.get("SERPAPI_KEY"))
    agent.search_product_image, agent.IMAGE_CARD_WAIT = lenta, 0.01
    try:
        asyncio.run(escenario())
        agent.search_product_image, agent.httpx.AsyncClient = real[0], Timeout
        os.environ["SERPAPI_KEY"] = "llave-secreta"
        filas = []
        costos.TURNO.set(filas)
        assert asyncio.run(agent.search_product_image("byp", "cinta masking")) is None
        assert [f["proveedor"] for f in filas] == ["serpapi"]
    finally:
        costos.TURNO.set(None)
        agent.search_product_image, agent.IMAGE_CARD_WAIT, agent.httpx.AsyncClient = real[:3]
        if real[3] is None:
            os.environ.pop("SERPAPI_KEY", None)
        else:
            os.environ["SERPAPI_KEY"] = real[3]


def test_fotos_revisadas():
    """«CEMENTO 25 KGS PORTLAND GRIS» (sin marca) se quedó con un saco CEMEX: el primer resultado
    de Google se guardaba sin revisar. _elegir_foto decide con lo que Haiku describe: sin marca
    en el catálogo solo pasa una foto sin marca; con marca, la de esa marca. Y una foto que el
    admin corrigió en «Fotos» (Store.fotos_fijas) no se vuelve a buscar."""
    cemento = "1|CEMEX, TOLTECA|SAME|NO\n2|Cruz Azul|SAME|NO\n3|NONE|OTHER|NONE"
    assert agent._elegir_foto(cemento, "") == 0
    assert agent._elegir_foto(cemento + "\n4|NONE|SAME|NONE", "") == 4
    martillo = "1|Pretul|SAME|NO\n2|TRUPER|OTHER|YES\n3|truper|same|yes"
    assert agent._elegir_foto(martillo, "Truper") == 3
    assert agent._elegir_foto("4|NONE|SAME|NONE", "Truper") == 0  # con marca, sin marca visible no pasa
    assert agent._elegir_foto("No puedo ver las fotos.", "") == 0

    async def no_buscar(brand, name):
        raise AssertionError("no debía buscar")

    st = _fake_store([{"sku": "CEM", "name": "CEMENTO 25 KGS PORTLAND GRIS", "description": "", "category": "",
                       "brand": "", "price": 156.45, "stock": 1, "image": ""}])
    st.fotos_fijas = frozenset({"CEM"})
    real = agent.search_product_image
    agent.search_product_image = no_buscar
    try:
        assert asyncio.run(agent.show_product_card(st, "CEM", "x"))["imagen"] == ""
    finally:
        agent.search_product_image = real


def test_store_description():
    """Q0b — la descripción del negocio entra al <store_profile>, y el espejo con
    el notebook no se rompió.

    El segundo assert es el que importa: CLAUDE.md pone "la forma de
    <store_profile>" en la lista de lo que vive en agent.py Y en main.ipynb, y
    hasta ahora nada verificaba ese espejo — se rompía en silencio."""
    con = agent.build_system_store(_fake_store(description="Distribuidor industrial."))
    assert "<business>" in con and "Distribuidor industrial." in con

    # Sin descripción no se emite la etiqueta: una <business></business> vacía
    # paga tokens e invita al modelo a rellenar el hueco.
    sin = agent.build_system_store(_fake_store())
    assert "<business>" not in sin, sin

    # Espejo: el notebook tiene el mismo bloque y su propia store_description.
    assert "store_description" in NB, "main.ipynb no espejó store_description"
    assert "<business>" in NB["SYSTEM_STORE"], "main.ipynb no espejó el bloque <business>"



def test_en_linea():
    """M14 — el asistente en línea: su <store_profile> no trae mapa de pasillos (el cliente no
    está en la tienda) y sí recoger/envío; SYSTEM_GENERIC no cambia (caché compartida con las
    sucursales); y los textos fijos dejan de mandar "al mostrador" y mandan al contacto."""
    online = {"pickup_stores": [{"id": "a", "name": "Sucursal Centro", "location": "Centro", "hours": None}],
              "pickup_days": [0, 1], "shipping": True, "shipping_cost": 99.0, "free_shipping_from": 1000.0,
              "shipping_days": [2, 5], "shipping_coverage": "Solo Chihuahua", "contact_phone": "614 123 4567",
              "hours": "L-S 8 a 19"}
    st = _fake_store()
    st.channel, st.online = "online", online
    perfil = agent.build_system_store(st)
    assert "Pasillo 1" not in perfil and "QR" not in perfil, perfil
    assert "Sucursal Centro" in perfil and "$99.00" in perfil and "2-5 days" in perfil and "614 123 4567" in perfil
    assert agent.build_system_store(_fake_store()).count("Pasillo 1") == 1, "la sucursal sigue con su mapa"
    assert agent._stream_kwargs([], st)["system"][0] == agent._stream_kwargs([], _fake_store())["system"][0]

    sin_envio = agent._pedidos_en_linea({**online, "shipping": False})
    assert "No home delivery" in sin_envio and "$99.00" not in sin_envio

    textos = agent.mandar_a_vendedor(st, "diagnostico")["messages"]
    assert any("614 123 4567" in t for t in textos) and not any("mostrador" in t for t in textos), textos
    st.online = {**online, "contact_phone": ""}
    assert any("sucursal" in t for t in agent.mandar_a_vendedor(st, "garantia")["messages"])
    # La sucursal no cambia.
    assert agent.mandar_a_vendedor(_fake_store(), "diagnostico")["messages"] == agent.VENDEDOR["es"]["diagnostico"]


def test_campanas():
    """M15 — campaña del en línea: su bloque va al final del system, sin cache_control (ya hay 4
    marcas), con la oferta y el cupón en palabras; los bloques de antes no cambian (caché
    compartida y de la tienda). Sin campaña, no hay bloque."""
    import campaigns_routes

    st = _fake_store()
    st.channel, st.online = "online", {"pickup_stores": [], "pickup_days": [0, 1], "shipping": False}
    sku = st.catalog[0]["sku"]
    sin = agent._stream_kwargs([], st)["system"]
    assert agent.build_campaign(st) == "" and len(sin) == 2, sin
    st.campaign = {"name": "Taladros", "offer": "15% en taladros DeWalt", "expires_at": "2026-10-31",
                   "coupon": {"code": "OFERTA-TALADROS", "kind": "percent", "value": 15.0,
                              "min_total": 500.0, "skus": [sku]}}
    con = agent._stream_kwargs([], st)["system"]
    assert con[:2] == sin, "la campaña no puede tocar SYSTEM_GENERIC ni SYSTEM_STORE (caché)"
    bloque = con[-1]
    assert "cache_control" not in bloque, "ya hay 4 marcas: la campaña va sin la suya"
    for esperado in ("15% en taladros DeWalt", "OFERTA-TALADROS", "15% off", sku, st.catalog[0]["name"],
                     "$500.00", "2026-10-31"):
        assert esperado in bloque["text"], (esperado, bloque["text"])
    sin_cupon = agent.build_campaign(replace(st, campaign={**st.campaign, "coupon": None, "expires_at": None}))
    assert "Coupon" not in sin_cupon and "ends on" not in sin_cupon
    por_pieza = agent._descuento_en_palabras({"kind": "per_unit", "value": 20.0, "skus": None}, {})
    assert por_pieza == "$20.00 off each unit on every product", por_pieza

    # El link de la campaña nunca se confunde con el /<token> de un QR ni con una ruta del panel.
    for malo in ("promoabc", "admin"):
        try:
            campaigns_routes.CampaignIn(slug=malo, name="x", message="x", offer="x")
            raise AssertionError(f"slug aceptado: {malo}")
        except pydantic.ValidationError:
            pass


def test_special_request():
    """special_request (solo superadmin): va al FINAL del system prompt, en su
    propio bloque con cache_control; sin texto, no hay bloque. Espejo en el notebook."""
    st = _fake_store()
    assert agent.build_special_request(st) == ""
    assert len(agent._stream_kwargs([], st)["system"]) == 2

    st.special_request = "  Todo se pide en el mostrador.  "
    bloque = agent.build_special_request(st)
    assert bloque.startswith("<special_client_request>") and "Todo se pide en el mostrador." in bloque
    system = agent._stream_kwargs([], st)["system"]
    assert len(system) == 3 and system[-1]["text"] == bloque
    assert system[-1]["cache_control"] == {"type": "ephemeral", "ttl": "1h"}

    assert "store_special_request" in NB, "main.ipynb no espejó store_special_request"
    assert "SYSTEM_SPECIAL_REQUEST" in NB, "main.ipynb no espejó el bloque <special_client_request>"


def test_cards_cierran_el_turno():
    """Con cards, el cliente ve la frase fija + las cards con su `texto` + CHIPS_CON_TARJETAS.
    El texto libre que el modelo escriba no se muestra (flujo cerrado), y el turno se cierra
    sin volver a llamarlo (con tool_choice "any" nunca contestaría sin tool)."""
    st = _fake_store()
    sku = st.catalog[0]["sku"]
    final, llamadas = _correr_turno(st, "pintura para techo", [
        ("tool_use", [{"type": "text", "text": "<msg_1>Tenemos esta pintura con teflón.</msg_1>"},
                      _uso("t1", "show_product_card", sku=sku, texto="Para interiores")]),
    ])
    assert final["messages"] == [agent.INTRO_CARDS["es"]], final["messages"]
    assert [c["sku"] for c in final["cards"]] == [sku] and final["cards"][0]["texto"] == "Para interiores"
    assert final["suggestions"] == agent.CHIPS_CON_TARJETAS["es"]
    assert llamadas == [1]
    assert _alternan(final["historial"])

    # Una card rechazada (cantidad sin calculate) no cierra el turno: el modelo la corrige.
    final, llamadas = _correr_turno(st, "pintura para 30 m2", [
        ("tool_use", [_uso("t1", "show_product_card", sku=sku, texto="x", cantidad_sugerida=3)]),
        ("tool_use", [_uso("c1", "calculate", expression="30 / 10")]),
        ("tool_use", [_uso("t2", "show_product_card", sku=sku, texto="3 galones", cantidad_sugerida=3)]),
    ])
    assert llamadas == [1, 3, 5] and final["cards"][0]["cantidad_sugerida"] == 3

    # Bug real: con persist_image cableado (como en server.py), tool_funcs pasaba
    # el callback por posición y caía en el primer parámetro opcional nuevo
    # -> TODA card se desalineaba. Todo por nombre lo evita.
    vistos = []
    async def guardar(sku, url):
        vistos.append(url)
    funcs = agent.tool_funcs(st, persist_image=guardar)
    tarjeta = asyncio.run(funcs["show_product_card"](sku=sku, texto="alternativa", cantidad_sugerida=2))
    assert tarjeta["texto"] == "alternativa" and tarjeta["cantidad_sugerida"] == 2


def _store_aislantes():
    """Mini catálogo con los nombres reales del caso "placa aislante" (producción, 2026-09-26)."""
    fila = lambda sku, name: {"sku": sku, "name": name, "description": "", "category": "X", "brand": "",
                              "price": 10.0, "stock": 1, "unit": "PZ", "image": "", "manual_url": None}
    return _fake_store([
        fila("P1", "PLACA AISLANTE 1'' 1.22 X 2.44 12KG BAJA DENSIDAD"),
        fila("P2", "PLACA AISLANTE 1/2X1.22X2.44 ALTA DENSID"),
        fila("P3", "PLACA AISLANTE 2'' 1.22 X 2.44 12KG BAJA DENSIDAD"),
        fila("C1", "R-13 COLCHONETA AISLANTE 4\" X 1.83"),
        fila("C2", "R-19 COLCHONETA AISLANTE 6\" X 1.83"),
        fila("T1", "AISLANTE PARA TUBO 1/2''"),
        fila("T2", "AISLANTE PARA TUBO 1''"),
        fila("K1", "CASETON POLIESTIRENO 10X50X60"),
        fila("M1", "PC WOODY PEGAMENTO EPOXICO P/MADERA"),
    ])


def test_diferencias_con_medidas():
    """_diferencias también trae medidas -- de ahí salen las opciones de una pregunta de
    medida --, sin los códigos de producto (números solos de 3+ dígitos). Una medida cuenta
    aunque salga en un solo producto; una palabra necesita 2."""
    hits = [(["x"], {"name": n}) for n in (
        "TUBO PVC 1/2'' 4702", "TUBO PVC 1'' 4702", "TUBO PVC 3/4'' 4703", "CUB 19 LTS HIDRAULICO",
        "CUB 4 LTS HIDRAULICO")]
    dif = agent._diferencias(hits, "tubo")
    assert {"1/2", "1", "3/4", "19"} <= set(dif), dif
    assert "4702" not in dif and "4703" not in dif
    assert dif["hidraulico"] == 2
    assert "pvc" not in dif  # palabras de 4+ letras, como siempre (ponytail de _diferencias)
    assert agent._piezas("PLACA 1/2X1.22 12KG 1''") == ["placa", "1/2", "x", "1.22", "12", "kg", "1"]
    # Espejo en el notebook.
    assert NB["_diferencias"](hits, "tubo") == dif


def test_preguntar_valida_contra_el_catalogo():
    """`preguntar` (flujo cerrado): las opciones salen de `diferencias` y de las búsquedas del
    turno, y sus palabras van juntas en el nombre de un producto de los resultados. Lo que no
    cumple es error (nada llega al cliente); lo que sí, sale con la plantilla y sus chips."""
    st = _store_aislantes()

    def turno_con(queries):
        turno = agent.nuevo_turno()
        agent.tool_funcs(st, turno=turno)["search_catalog"](queries)
        return turno

    def falla(turno, opciones, plantilla, texto):
        try:
            agent.preguntar(st, turno, opciones, plantilla)
        except ValueError as e:
            assert str(e).startswith(agent.NADA_SE_MANDO) and texto in str(e), str(e)
            return
        raise AssertionError(f"aceptó {opciones}")

    turno = turno_con(["placa aislante", "unicel"])
    fin = agent.preguntar(st, turno, ["placa aislante", "colchoneta aislante", "tubo aislante"], "tipo")
    assert fin["messages"] == ["Tenemos placa aislante, colchoneta aislante y tubo aislante. ¿Cuál quieres?"]
    assert fin["suggestions"] == ["Placa aislante", "Colchoneta aislante", "Tubo aislante", "Otro", "No estoy seguro"]

    # "poliestireno" no sale en ningún producto de los resultados (caso real de producción).
    falla(turno, ["placa de poliestireno", "colchoneta aislante"], "tipo", '"poliestireno" is not in the name of any product')
    # Una palabra real que no está en `diferencias` pero sí en un nombre, junto con las demás: pasa
    # ("alta" sale en un solo producto; antes se rechazaba y era la causa de la mitad de los rechazos).
    assert agent.preguntar(st, turno, ["placa alta densidad", "placa baja densidad", "tubo"], "tipo")["messages"]
    # Palabras reales pero de productos distintos.
    falla(turno, ["placa colchoneta", "tubo aislante"], "tipo", "don't appear together")
    # Con "poliestireno" como otro nombre sí viene de la búsqueda, pero no va junto a "placa".
    falla(turno_con(["placa aislante", "poliestireno"]), ["placa de poliestireno", "tubo"], "tipo",
          "don't appear together")
    falla(turno, ["tubo aislante"], "tipo", "With one option")
    # "pulgadas" no se valida (el POS escribe 1''), el número sí: 1 existe, 3 no.
    turno["aviso_orden"] = True  # aquí solo se prueba la validación, no el orden tipo -> medida
    assert agent.preguntar(st, turno, ["placa 1 pulgada", "placa 2 pulgadas"], "medida")["messages"]
    falla(turno, ["placa 3 pulgadas", "placa 1 pulgada"], "medida", '"placa 3 pulgadas"')
    turno["aviso_orden"] = False
    falla(agent.nuevo_turno(), ["tubo", "colchoneta"], "tipo", "Call `search_catalog`")
    assert turno["rechazos"] == 3  # los de este turno: poliestireno, placa colchoneta y 3 pulgadas

    # preguntar_cantidad también necesita una búsqueda en el turno (pidió m² sin saber qué pintura).
    try:
        agent.preguntar_cantidad(st, agent.nuevo_turno(), "metros_cuadrados")
        raise AssertionError("preguntó la cantidad sin buscar")
    except ValueError as e:
        assert "search_catalog" in str(e)
    assert agent.preguntar_cantidad(st, turno, "metros_cuadrados")["suggestions"] == []

    # Más de 4: el mensaje no las enumera (no se lee en el celular), pero los chips no tienen límite.
    cinco = ["placa aislante", "colchoneta", "tubo", "aislante", "placa"]
    fin = agent.preguntar(st, turno, cinco, "tipo")
    assert fin["messages"] == ["Tenemos varios tipos. ¿Cuál buscas?"]
    assert fin["suggestions"] == [o.capitalize() for o in cinco] + ["Otro", "No estoy seguro"], fin["suggestions"]

    # Espejo: el notebook arma lo mismo.
    nb_turno = NB["nuevo_turno"]()
    nb_turno["grupos"] += NB["search_catalog_queries"](["pintura impermeable", "impermeabilizante"])
    try:
        NB["preguntar"](nb_turno, ["pintura de poliestireno", "pintura"], "tipo")
        raise AssertionError("el notebook aceptó una palabra inventada")
    except ValueError as e:
        assert "poliestireno" in str(e)
    try:
        NB["preguntar_cantidad"](NB["nuevo_turno"](), "metros")
        raise AssertionError("el notebook preguntó la cantidad sin buscar")
    except ValueError:
        pass


def test_tipo_antes_que_medida():
    """Captura de producción (2026-09-26): "placa aislante" -> preguntó 1/2", 1", 2" sin preguntar
    el tipo. La medida antes del tipo recibe UN aviso por turno; si el modelo manda lo mismo otra
    vez, pasa (solo había ruido del POS). Números en una pregunta de "tipo" cuentan como medida.
    Los tipos son las variantes de LO QUE PIDIÓ (baja/alta densidad de la placa), no otros
    productos (tubo, colchoneta): si pidió placa, ya escogió (decidido 2026-09-27)."""
    st = _store_aislantes()
    turno = agent.nuevo_turno()
    agent.tool_funcs(st, turno=turno)["search_catalog"](["placa aislante", "unicel"])

    for opciones, plantilla in ((['1/2"', '1"'], "medida"), (['1/2"', '1"'], "tipo")):
        turno["aviso_orden"] = False
        try:
            agent.preguntar(st, turno, opciones, plantilla)
            raise AssertionError(f"no avisó: {opciones} {plantilla}")
        except ValueError as e:
            assert "is a size" in str(e) and "baja" in str(e), str(e)
            assert "tubo" not in str(e) and "colchoneta" not in str(e), "otros productos no son tipos de la placa"
    # Insiste en el mismo turno: pasa.
    fin = agent.preguntar(st, turno, ['1/2"', '1"'], "medida")
    assert fin["messages"] == ['Lo tenemos en 1/2" y 1". ¿Qué medida necesitas?']
    # Una pregunta de tipo sobre las variantes de la placa, sin tubo ni colchoneta: pasa sin aviso.
    turno["aviso_orden"] = False
    assert agent.preguntar(st, turno, ["placa baja densidad", "placa alta densidad"], "tipo")["messages"]

    # Captura de producción (2026-09-27): "aislante" -> tipo (placa, colchoneta, tubo) -> el cliente
    # toca "Placa aislante" -> se fue directo a la medida, aunque la placa todavía tiene baja/alta
    # densidad. El aviso se revisa en cada turno, contra lo que el cliente ya dijo.
    def turno_tras(*dichos_del_cliente):
        historial = []
        for texto in dichos_del_cliente:
            historial += [{"role": "user", "content": texto},
                          {"role": "assistant", "content": [{"type": "text", "text": "..."}]}]
        turno = agent.nuevo_turno(historial)
        agent.tool_funcs(st, turno=turno)["search_catalog"](["placa aislante", "unicel"])
        return turno

    try:
        agent.preguntar(st, turno_tras("aislante", "Placa aislante"), ['1/2"', '1"'], "medida")
        raise AssertionError("se fue a la medida sin preguntar la densidad")
    except ValueError as e:
        assert "baja" in str(e), str(e)
    # Ya dijo un tipo ("alta densidad", tocando el chip): la medida pasa sin aviso.
    assert agent.preguntar(st, turno_tras("aislante", "Placa aislante alta densidad"), ['1/2"', '1"'], "medida")["messages"]
    # Un tool_result no es algo que el cliente dijo.
    tool_result = [{"role": "user", "content": [{"type": "tool_result", "tool_use_id": "x", "content": "baja densidad"}]}]
    assert agent.nuevo_turno(tool_result)["dichos"] == []

    # Lo que pidió no tiene diferencias de tipo (los tubos solo difieren en medida): la medida va
    # directo, aunque la búsqueda también haya traído otros productos (placas, colchonetas).
    turno = agent.nuevo_turno()
    agent.tool_funcs(st, turno=turno)["search_catalog"](["aislante tubo", "armaflex"])
    assert agent.preguntar(st, turno, ['1/2"', '1"'], "medida")["messages"]


def test_preguntar_cierra_el_turno():
    """responder_stream: `preguntar` válido cierra el turno sin otra llamada; las cards de esa
    misma respuesta no se muestran (si pregunta, no hay cards). El historial queda válido para
    el siguiente turno: cada tool_use con su tool_result, alternado, y lo que vio el cliente
    como texto del asistente. Una opción inventada es error y el modelo corrige."""
    st = _store_aislantes()
    busca = ("tool_use", [_uso("b1", "search_catalog", queries=["placa aislante", "unicel"])])
    inventada = ("tool_use", [_uso("q1", "preguntar", opciones=["placa de poliestireno", "tubo"], plantilla="tipo")])
    buena = ("tool_use", [_uso("q2", "preguntar", opciones=["placa aislante", "colchoneta aislante", "tubo aislante"],
                               plantilla="tipo"),
                          _uso("c1", "show_product_card", sku="P1", texto="x")])

    final, llamadas = _correr_turno(st, "placa aislante", [busca, inventada, buena])
    assert llamadas == [1, 3, 5]
    assert final["messages"] == ["Tenemos placa aislante, colchoneta aislante y tubo aislante. ¿Cuál quieres?"]
    assert final["cards"] == [] and final["suggestions"][-2:] == ["Otro", "No estoy seguro"]
    historial = final["historial"]
    assert _alternan(historial) and historial[-1]["content"][0]["text"] == final["messages"][0]
    usos = {b["id"] for m in historial if m["role"] == "assistant" for b in m["content"] if b.get("type") == "tool_use"}
    resultados = {b["tool_use_id"] for m in historial if isinstance(m["content"], list) for b in m["content"]
                  if b.get("type") == "tool_result"}
    assert usos == resultados, "un tool_use sin su tool_result es un 400 de la API"

    # Siguiente turno: el cliente toca un chip; ya hubo pregunta de tipo -> la medida pasa. Como
    # contesta nuestra pregunta, su primera búsqueda no necesita otro nombre (antes costaba una
    # llamada extra en cada 2o turno).
    final2, _ = _correr_turno(st, "Tubo aislante", [
        ("tool_use", [_uso("b2", "search_catalog", queries=["tubo aislante"])]),
        ("tool_use", [_uso("q3", "preguntar", opciones=['1/2"', '1"'], plantilla="medida")]),
    ], historial=historial)
    assert final2["messages"] == ['Lo tenemos en 1/2" y 1". ¿Qué medida necesitas?'], final2["messages"]
    assert _alternan(final2["historial"])
    errores = [b for m in final2["historial"][len(historial):] if isinstance(m["content"], list)
               for b in m["content"] if b.get("type") == "tool_result" and b.get("is_error")]
    assert errores == [], errores
    # En un turno que NO contesta una pregunta, el candado sí aplica.
    assert not agent._contesta_pregunta(final["historial"][:2] + [{"role": "user", "content": "otra cosa"}])

    # Tres opciones inventadas en el turno: en vez de reintentar hasta MAX_TURNS, la pregunta
    # abierta de su plantilla -- sin nombrar ningún producto.
    otra = ("tool_use", [_uso("q9", "preguntar", opciones=["placa rigida", "rollo"], plantilla="tipo")])
    otra2 = ("tool_use", [_uso("q8", "preguntar", opciones=["placa de unicel", "rollo"], plantilla="tipo")])
    final, llamadas = _correr_turno(st, "placa aislante", [busca, inventada, otra, otra2])
    assert llamadas == [1, 3, 5, 7] and not final["cards"]
    assert final["messages"] == ["Tenemos varios tipos. ¿Cuál buscas?"] and final["suggestions"] == ["No estoy seguro"]


def test_responder_orden():
    """`responder(orden)`: el número y el total salen de la orden real de la sesión (callback
    de server.py), nunca del modelo. Sin orden, o sin callback (notebook), lo dice."""
    st = _fake_store()

    async def con_orden():
        return {"number": 12, "total": 1105.5}

    async def sin_orden():
        return None

    fin = asyncio.run(agent.responder(st, "orden", con_orden))
    assert fin["messages"] == ["Tu orden #12 ($1,105.50) está lista. Pasa al mostrador con tu número."]
    assert asyncio.run(agent.responder(st, "orden", sin_orden))["messages"][0].startswith("Todavía no tienes")
    assert asyncio.run(agent.responder(st, "orden"))["messages"][0].startswith("Todavía no tienes")
    assert NB["responder"]("orden")["messages"][0].startswith("Todavía no tienes")

    # Pagar con link (NetPay): pagada -> pasa al mostrador; sin pagar -> usa el botón.
    async def pagada():
        return {"number": 12, "total": 1105.5, "payment": "link", "paid": True}

    async def sin_pagar():
        return {"number": 12, "total": 1105.5, "payment": "link", "paid": False}

    assert asyncio.run(agent.responder(st, "orden", pagada))["messages"] == [
        "Tu orden #12 ya está pagada. Pasa al mostrador con tu folio y recoge tus cosas."]
    assert asyncio.run(agent.responder(st, "orden", sin_pagar))["messages"][0].startswith(
        "Todavía no recibimos el pago de tu orden #12 ($1,105.50)")

    final, _ = _correr_turno(st, "¿ya quedó mi orden?", [("tool_use", [_uso("r1", "responder", motivo="orden")])],
                             buscar_orden=con_orden)
    assert final["messages"][0].startswith("Tu orden #12")


def test_recortar_historial():
    """El recorte por MAX_HISTORY empieza siempre en un mensaje del cliente: si dejara un
    tool_result sin su tool_use, la API regresaría 400 en cada turno de esa sesión."""
    turno = [{"role": "user", "content": "hola"},
             {"role": "assistant", "content": [_uso("t", "responder", motivo="saludo")]},
             {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t", "content": "{}"}]},
             {"role": "assistant", "content": [{"type": "text", "text": "¡Hola!"}]}]
    historial = turno * 20  # 80 mensajes
    for corte in range(len(historial)):
        recortado = agent._recortar(historial[corte:])
        assert len(recortado) <= agent.MAX_HISTORY
        assert not recortado or recortado[0] == {"role": "user", "content": "hola"}, recortado[0]


def test_quoting_no_toca_al_asistente():
    """Q1 — el producto de cotizaciones no comparte prompt ni tools con el asistente.

    No toca test_orden_de_tools: ese asserta sobre NB["TOOLS"], la lista del
    NOTEBOOK, y quoting_agent.TOOLS es otra lista en un módulo que el notebook no
    ve. Nada de quoting puede moverlo."""
    import quoting_agent

    assert agent.show_product_card_schema not in quoting_agent.TOOLS
    assert quoting_agent.SYSTEM_QUOTING != agent.SYSTEM_GENERIC
    assert agent.TOOLS[-1] is agent.search_catalog_queries_schema  # agent.py intacto
    assert quoting_agent.TOOLS[-1] is quoting_agent.submit_quote_schema

    # El `type` del server tool va atado al modelo: el asistente corre en Haiku 4.5
    # (web_search_20250305) y quoting en Opus 5 (web_search_20260209). Reusar el
    # schema del asistente emparejaría una versión vieja con el modelo nuevo.
    assert quoting_agent.web_search_schema["type"] != agent.web_search_schema["type"]
    assert quoting_agent.MODEL != agent.model


def test_quoting_line_toma_precio_del_catalogo():
    """El modelo manda sku+qty; el precio sale del catálogo aunque mande otro.
    Mismo bug que motivó show_product_card (CLAUDE.md), pero aquí la cifra mal
    copiada acaba en un documento que un cliente firma."""
    import quoting_agent

    st = _fake_store()
    pintura = st.catalog[0]
    linea = quoting_agent.build_lines(st, [{
        "kind": "catalog", "sku": pintura["sku"], "qty": 3,
        "unit_price": 9999.99, "description": "Lo que el modelo quiso poner",
    }])[0]
    assert linea["unit_price"] == pintura["price"], linea
    assert linea["description"] == pintura["name"], linea

    # Un sku inventado no llega a la cotización: revienta y vuelve como is_error.
    try:
        quoting_agent.build_lines(st, [{"kind": "catalog", "sku": "NO-EXISTE", "qty": 1}])
        raise AssertionError("build_lines aceptó un sku que no está en el catálogo")
    except ValueError:
        pass


def test_quoting_totales():
    """La aritmética del documento. Decimal, no float: 3 x 0.335 tiene que dar
    1.01, no 1.00."""
    import quotes

    t = quotes.compute_totals([{"qty": 3, "unit_price": 0.335}], tax_rate=8.25)
    assert t["subtotal"] == 1.01 and t["tax"] == 0.08 and t["total"] == 1.09, t


def test_orden_toma_precio_del_catalogo():
    """Carrito del chat: el cliente manda sku+qty; nombre y precio salen del
    catálogo, nunca de lo que mande el cliente. Mismo bug que motivó
    show_product_card y quoting_agent.build_lines (CLAUDE.md)."""
    import orders_routes

    st = _fake_store()
    prod = st.catalog[0]
    lines = orders_routes.build_lines(
        st.catalog_by_sku, [orders_routes.OrderItemIn(sku=prod["sku"], qty=2)]
    )
    assert lines == [{
        "sku": prod["sku"], "name": prod["name"], "price": float(prod["price"]), "qty": 2,
    }], lines
    assert orders_routes._total(lines) == round(float(prod["price"]) * 2, 2)

    try:
        orders_routes.build_lines(st.catalog_by_sku, [orders_routes.OrderItemIn(sku="NO-EXISTE", qty=1)])
        raise AssertionError("build_lines aceptó un sku que no está en el catálogo")
    except ValueError:
        pass


def test_pago_con_tarjeta_por_tienda():
    """Cada sucursal y el en línea prenden/apagan el pago con tarjeta en Marca
    (stores.payment_link). Apagado, /public/orders con pago=link da 409 aunque el tenant
    tenga llave: el servidor no confía en que el chat escondió el botón."""
    import asyncio
    import types
    from fastapi import HTTPException
    import db, orders_routes, pagos

    fila = {"payment_link": False, "payment_provider": "netpay", "netpay_secret": b"cifrada"}

    async def query_one(sql, params):
        return fila

    falso = types.SimpleNamespace(Error=RuntimeError, descifrar=lambda b: "sk",
                                  crear_link=lambda *a: asyncio.sleep(0, ("ses-1", "https://pagar")))
    store = types.SimpleNamespace(id="tienda-1", name="Centro")
    viejo_q, viejo_p = db.query_one, pagos.PROVEEDORES["netpay"]
    db.query_one, pagos.PROVEEDORES["netpay"] = query_one, falso
    try:
        try:
            asyncio.run(orders_routes._crear_link(store, "http://x", "tok", "orden-1", 100.0))
            raise AssertionError("cobró con el pago con tarjeta apagado")
        except HTTPException as e:
            assert e.status_code == 409, e.status_code
        fila["payment_link"] = True
        assert asyncio.run(orders_routes._crear_link(store, "http://x", "tok", "orden-1", 100.0)) == ("ses-1", "https://pagar")
        fila["netpay_secret"] = None  # prendido pero sin llave: tampoco
        try:
            asyncio.run(orders_routes._crear_link(store, "http://x", "tok", "orden-1", 100.0))
            raise AssertionError("cobró sin llave")
        except HTTPException as e:
            assert e.status_code == 409
    finally:
        db.query_one, pagos.PROVEEDORES["netpay"] = viejo_q, viejo_p


def test_sin_pedidos():
    """Sucursal que solo responde preguntas (stores.orders_enabled apagado, 029): el prompt lo
    dice, `responder` no manda al carrito, y /public/orders y /public/coupons/check dan 403
    (el servidor no confía en que el chat escondió los botones). Con pedidos, el prompt de la
    tienda queda igual byte por byte (caché)."""
    import asyncio
    from dataclasses import replace
    from fastapi import HTTPException
    import db, coupons_routes, orders_routes

    st = _fake_store()
    sin = replace(st, orders=False)
    assert agent._SIN_PEDIDOS_PROMPT not in agent.build_system_store(st)
    assert agent.build_system_store(sin) == agent.build_system_store(st).replace(
        "\n</store_profile>", agent._SIN_PEDIDOS_PROMPT + "\n</store_profile>")
    for motivo in ("agregar", "carrito", "orden"):
        assert asyncio.run(agent.responder(sin, motivo))["messages"] == [agent.SIN_PEDIDOS["es"]], motivo
        assert asyncio.run(agent.responder(st, motivo))["messages"] != [agent.SIN_PEDIDOS["es"]], motivo

    async def load(token):
        return sin, False

    viejo = db.load_store_by_token
    db.load_store_by_token = load
    try:
        llamadas = (
            lambda: orders_routes.create_order(
                orders_routes.OrderIn(token="t", items=[{"sku": "PT-2001", "qty": 1}]), None),
            lambda: coupons_routes.check_coupon(coupons_routes.CouponCheckIn(token="t", code="X")),
        )
        for llamar in llamadas:
            try:
                asyncio.run(llamar())
                raise AssertionError("aceptó un pedido o cupón en una tienda sin pedidos")
            except HTTPException as e:
                assert e.status_code == 403, e.status_code
    finally:
        db.load_store_by_token = viejo


def test_factura():
    """Factura en el carrito (027_factura.sql), sucursal y en línea: /public/orders guarda la
    constancia junto con la orden (una sola llamada a db.create_order, que lo hace en una
    transacción); sin constancia, sin consentimiento o con el interruptor del admin apagado,
    422 y no hay orden. La constancia solo se descarga desde el tenant de la orden."""
    import base64
    import uuid
    from fastapi import HTTPException
    import db, orders_routes

    catalogo = {"PT-1": {"sku": "PT-1", "name": "Pintura", "price": 250.0}}
    tienda = SimpleNamespace(id="tienda-1", catalog_by_sku=catalogo, timezone="America/Mexico_City",
                             channel="tienda", online={}, invoice=True, orders=True, sin_precios=False)
    creadas = []

    async def load_store_by_token(token):
        return tienda, False

    async def create_order(*args, **kw):
        creadas.append(kw)
        return {"id": "o-1", "number": 3, "total": 500.0, "discount": 0.0}

    pdf = {"name": "csf.pdf", "data": base64.b64encode(b"%PDF-1.4 constancia").decode()}
    completo = {"token": "tok", "items": [{"sku": "PT-1", "qty": 2}], "needs_invoice": True,
                "customer": {"nombre": "Ana Pérez", "telefono": "614 123 4567", "correo": "ana@x.mx"},
                "cfdi_use": "G03 - Gastos en general", "invoice_consent": True, "invoice_files": [pdf]}
    ordenar = lambda **cambios: asyncio.run(orders_routes.create_order(
        orders_routes.OrderIn(**{**completo, **cambios}), None))

    viejo_l, viejo_c = db.load_store_by_token, db.create_order
    db.load_store_by_token, db.create_order = load_store_by_token, create_order
    try:
        for canal, online in (("tienda", {}), ("online", {
                "pickup_mode": "fija", "pickup_stores": [{"id": "A"}], "pickup_days": [0, 1]})):
            tienda.channel, tienda.online, tienda.invoice = canal, online, True
            creadas.clear()
            ordenar()
            (kw,) = creadas
            assert kw["extra"]["needs_invoice"] and kw["extra"]["cfdi_use"] == "G03 - Gastos en general", canal
            assert kw["extra"]["customer"]["nombre"] == "Ana Pérez" and kw["extra"]["invoice_consent_at"]
            assert kw["files"] == [{"name": "csf.pdf", "content_type": "application/pdf",
                                    "content": b"%PDF-1.4 constancia"}], canal
            creadas.clear()
            for cambios in ({"invoice_files": []}, {"invoice_consent": False}, {"cfdi_use": None},
                            {"invoice_files": [{"name": "x.zip", "data": base64.b64encode(b"PK\x03\x04").decode()}]}):
                try:
                    ordenar(**cambios)
                    raise AssertionError(f"{canal}: ordenó con {cambios}")
                except HTTPException as e:
                    assert e.status_code == 422, (canal, cambios, e.status_code)
            tienda.invoice = False  # el admin apagó las facturas: ni sucursal ni en línea
            try:
                ordenar()
                raise AssertionError(f"{canal}: ordenó con las facturas apagadas")
            except HTTPException as e:
                assert e.status_code == 422 and "factura" in e.detail, e.detail
            assert not creadas, "una factura rechazada no crea orden"
        # Sin factura, la sucursal sigue sin aceptar datos de contacto.
        tienda.channel, tienda.online = "tienda", {}
        try:
            ordenar(needs_invoice=False, cfdi_use=None, invoice_consent=False, invoice_files=[])
            raise AssertionError("una sucursal guardó contacto sin factura")
        except HTTPException as e:
            assert e.status_code == 422
    finally:
        db.load_store_by_token, db.create_order = viejo_l, viejo_c

    # Descarga: el tenant va en el WHERE, así que otro tenant no la encuentra (404).
    consultas = []

    async def query_one(sql, params):
        consultas.append((sql, params))
        return {"name": "csf ñ 😀.pdf", "content_type": "application/pdf", "content": b"%PDF-1.4"} \
            if params[2] == "t-1" else None

    usuario = lambda tid: {"email": "caja@x.mx", "role": "user", "tenant_id": tid}
    oid, fid = uuid.uuid4(), uuid.uuid4()
    viejo = db.query_one
    db.query_one = query_one
    try:
        r = asyncio.run(orders_routes.invoice_file(oid, fid, usuario("t-1"), None))
        assert r.body == b"%PDF-1.4" and r.media_type == "application/pdf"
        assert r.headers["content-disposition"] == 'attachment; filename="csf _ _.pdf"', r.headers
        try:
            asyncio.run(orders_routes.invoice_file(oid, fid, usuario("t-2"), None))
            raise AssertionError("otro tenant descargó la constancia")
        except HTTPException as e:
            assert e.status_code == 404
    finally:
        db.query_one = viejo
    assert all("s.tenant_id = %s" in sql for sql, _ in consultas)


def test_factura_no_llega_a_claude():
    """El aviso de privacidad dice que los datos del formulario (contacto y factura) no llegan a
    Claude. Lo único de una orden que lee el asistente es `responder(orden)`: aunque la orden
    trajera esos datos, ni el mensaje ni lo que el modelo ve en el siguiente turno los incluye.
    Y la consulta de server.py ni siquiera los pide."""
    st = _fake_store()
    secretos = ("Ana Pérez", "ana@x.mx", "6141234567", "G03", "XAXX010101000", "csf.pdf")

    async def orden_con_datos():
        return {"number": 12, "total": 500.0, "payment": "mostrador", "fulfillment": "recoger",
                "customer": {"nombre": "Ana Pérez", "telefono": "6141234567", "correo": "ana@x.mx"},
                "needs_invoice": True, "cfdi_use": "G03 - Gastos en general",
                "invoice_files": [{"name": "csf.pdf"}], "rfc": "XAXX010101000"}

    vistos = []

    def correr(historial, texto, bloques):
        pasos = [("tool_use", bloques)]

        async def fake(messages, store, modelo=None):
            vistos.append(json.dumps(messages, ensure_ascii=False, default=str))
            stop, b = pasos.pop(0)
            yield SimpleNamespace(stop_reason=stop, content=[SimpleNamespace(**x) for x in b],
                                  model_dump=lambda **k: {"content": b})

        async def run():
            final = None
            async for paso in agent.responder_stream(historial, texto, st, buscar_orden=orden_con_datos):
                if not isinstance(paso, str):
                    final = paso
            return final

        real = agent._una_llamada
        agent._una_llamada = fake
        try:
            return asyncio.run(run())
        finally:
            agent._una_llamada = real

    final = correr([], "¿ya quedó mi orden?", [_uso("r1", "responder", motivo="orden")])
    assert final["messages"][0].startswith("Tu orden #12")
    correr(final["historial"], "gracias", [_uso("r2", "responder", motivo="gracias")])
    assert len(vistos) == 2 and "Tu orden #12" in vistos[1], "el 2º turno ve el historial con la orden"
    vistos_todo = "\n".join([*vistos, json.dumps(final, ensure_ascii=False, default=str)])
    for s in secretos:
        assert s not in vistos_todo, f"{s!r} llegó al modelo o al mensaje"
    fuente = inspect.getsource(db.last_order_for_session)
    for col in ("customer", "cfdi_use", "invoice", "shipping"):
        assert col not in fuente, f"last_order_for_session lee {col}"


def test_slogan():
    """Slogan de la tarjeta de bienvenida (028_slogan.sql): Marca lo guarda sin espacios de más
    y vacío como NULL; /public/config lo manda al chat ("" = sin línea)."""
    import db, server, branding_routes

    assert branding_routes.BrandingIn(brand_slogan="  Todo para tu hogar ").brand_slogan == "Todo para tu hogar"
    assert branding_routes.BrandingIn(brand_slogan="   ").brand_slogan is None
    try:
        branding_routes.BrandingIn(brand_slogan="x" * 81)
        raise AssertionError("aceptó un slogan de 81 caracteres")
    except ValueError:
        pass

    tienda = SimpleNamespace(
        id="t1", name="Ferretería", channel="tienda", online={}, photos=False, welcome_subtitle="",
        language="Spanish (México)",
        pay_link=False, invoice=False, orders=True, sin_precios=False,
        brand={"logo": None, "accent": "#111111", "navbar_bg": "#111111", "navbar_text": "#ffffff", "slogan": None},
    )

    async def load_store_by_token(token):
        return tienda, False

    real = db.load_store_by_token
    db.load_store_by_token = load_store_by_token
    try:
        assert asyncio.run(server.public_config(t="abc"))["slogan"] == ""
        assert asyncio.run(server.public_config(t="abc"))["lang"] == "es", "chat.html sale en español"
        tienda.brand["slogan"] = "Todo para construir tu hogar"
        assert asyncio.run(server.public_config(t="abc"))["slogan"] == "Todo para construir tu hogar"
    finally:
        db.load_store_by_token = real


def test_texto_de_bienvenida():
    """El texto de bienvenida (stores.welcome_subtitle) lo edita el admin en el perfil de la
    tienda. Guardar el perfil sin el campo (Cotizaciones) no lo toca, "" lo borra, y guardar
    las instrucciones especiales del superadmin tampoco lo toca."""
    import admin_routes, catalog_routes, db

    llamadas = []

    async def query_one(sql, params=()):
        llamadas.append((sql, params))
        return {}

    async def owned(store_id, user):
        return {}

    real_q, real_o = db.query_one, catalog_routes._owned_store
    db.query_one, catalog_routes._owned_store = query_one, owned
    user = {"role": "admin", "tenant_id": "t1"}
    try:
        def perfil(**kw):
            llamadas.clear()
            asyncio.run(catalog_routes.update_profile("s1", catalog_routes.StoreProfileIn(**kw), user))
            sql, params = llamadas[0]
            return params[4:6]  # (¿viene el campo?, valor)

        assert perfil(description="x") == (False, None), "sin el campo no se toca"
        assert perfil(welcome_subtitle="  Pregúntame por un producto. ") == (True, "Pregúntame por un producto.")
        assert perfil(welcome_subtitle="") == (True, None), "vacío lo borra"

        llamadas.clear()
        asyncio.run(admin_routes.update_assistant_settings("s1", admin_routes.AssistantSettingsIn(special_request="x")))
        assert "welcome_subtitle" not in llamadas[0][0], "las instrucciones especiales no tocan el texto"
    finally:
        db.query_one, catalog_routes._owned_store = real_q, real_o


def test_texto_de_bienvenida_en_linea():
    """El en línea guarda su texto de bienvenida en «Configurar en línea» (online_routes); vacío
    lo borra y el chat usa su texto de siempre."""
    import db, online_routes

    llamadas = []

    async def query_one(sql, params=()):
        llamadas.append(params)
        return {}

    async def online(user, tenant_id):
        return {"id": "on-1", "tenant_id": "t1"}

    base = dict(name="X en línea", timezone="America/Mexico_City", catalog_mode="propio", pickup_mode="elige",
                pickup_days_min=0, pickup_days_max=1, shipping_enabled=False, shipping_cost=0,
                shipping_days_min=2, shipping_days_max=5)
    real_q, real_o = db.query_one, online_routes._online
    db.query_one, online_routes._online = query_one, online
    i = online_routes.CAMPOS.index("welcome_subtitle")
    try:
        for valor, esperado in (("  Pregúntame por un producto. ", "Pregúntame por un producto."), ("", None)):
            llamadas.clear()
            body = online_routes.OnlineSettingsIn(**base, welcome_subtitle=valor)
            asyncio.run(online_routes.put_settings(body, {"role": "admin", "tenant_id": "t1"}, None))
            assert llamadas[0][i] == esperado, llamadas[0][i]

        # Idioma: con valor se guarda; sin él (Marca viejo, otro cliente) no se toca.
        llamadas.clear()
        body = online_routes.OnlineSettingsIn(**base, language="English (United States)")
        asyncio.run(online_routes.put_settings(body, {"role": "admin", "tenant_id": "t1"}, None))
        assert "English (United States)" in llamadas[0], llamadas[0]
        llamadas.clear()
        asyncio.run(online_routes.put_settings(online_routes.OnlineSettingsIn(**base), {"role": "admin", "tenant_id": "t1"}, None))
        assert len(llamadas[0]) == len(online_routes.CAMPOS), "sin idioma, una columna menos + el id"
        try:
            online_routes.OnlineSettingsIn(**base, language="Klingon")
            raise AssertionError("idioma inválido aceptado")
        except ValueError:
            pass
    finally:
        db.query_one, online_routes._online = real_q, real_o


def test_tomar_con_operador():
    """Correo compartido (schema/026_operadores.sql): si el correo tiene nombres, tomar sin uno
    de la lista es 409 (el admin pudo renombrarlo o borrarlo); sin nombres guardados, se toma
    con el correo como antes. El nombre va al UPDATE, que lo vuelve a validar."""
    import asyncio
    import db, orders_routes

    from fastapi import HTTPException

    lista, llamadas = [], []

    async def query_one(sql, params):
        if sql.startswith("SELECT operadores"):
            return {"operadores": lista}
        llamadas.append((sql, params))
        return {"id": "o-1", "taken_by_name": None}

    usuario = {"email": "caja@tienda.com", "role": "user", "tenant_id": "t-1"}
    tomar = lambda nombre: asyncio.run(orders_routes.take_order(
        "o-1", usuario, None, nombre and orders_routes.TakeIn(operador=nombre)))
    viejo = db.query_one
    db.query_one = query_one
    try:
        tomar(None)  # sin nombres guardados: opcional
        lista[:] = ["Ana", "Luis"]
        tomar("Ana")
        for falta in (None, "Pedro"):  # con nombres: obligatorio, y uno de la lista
            try:
                tomar(falta)
                raise AssertionError(f"tomó sin nombre válido: {falta!r}")
            except HTTPException as e:
                assert e.status_code == 409, e.status_code
    finally:
        db.query_one = viejo
    (_, sin), (sql, con) = llamadas
    assert len(llamadas) == 2, "las rechazadas no llegan al UPDATE"
    assert "%(n)s = ANY(operadores)" in sql, "el nombre se valida contra la lista dentro del UPDATE"
    assert con["n"] == "Ana" and con["e"] == "caja@tienda.com", con
    assert sin["n"] is None, sin

# --- Fichas técnicas en PDF (M13) ---

_PAGINA_FICHA = {
    "documento_id": "doc-1", "marca": "Retex", "titulo": "Humedades y Salitre", "pagina": 2,
    "pdf_url": "/public/documentos/doc-1.pdf",
    "texto": ("1.- La superficie de concreto deberá estar libre de yeso, astillas, arena,\n"
              "pintura o de cualquier suciedad. Aplicar como capa base una mano de SELLOTEX GRIS,\n"
              "a razón de 1-1.25 kg/m2, utilizando cepillo de fibra gruesa. En casos extremos\n"
              "se podrá utilizar ácido muriático al 10% para limpiar la superficie."),
}


def _buscar_fichas_falso(*paginas):
    async def buscar(texto, documento_id=None, **extra):
        return list(paginas)
    return buscar


def test_limpiar_paginas():
    """Los encabezados y pies que se repiten en la mitad o más de las páginas se van, aunque
    cambie el número de página; el contenido se queda. Una página casi vacía se avisa."""
    from documentos_routes import avisos, limpiar_paginas

    pie = "Elaboró: Gerencia de Especificaciones\nwww.retex.com.mx\nPág. {} / 4"
    paginas = [f"PORTADA\n{pie.format(1)}", f"Paso uno: limpiar la superficie.\n{pie.format(2)}",
               f"Paso dos: aplicar SELLOTEX.\n{pie.format(3)}", f"Observaciones finales.\n{pie.format(4)}"]
    limpias = limpiar_paginas(paginas)
    assert limpias == ["PORTADA", "Paso uno: limpiar la superficie.", "Paso dos: aplicar SELLOTEX.",
                       "Observaciones finales."], limpias
    assert avisos(limpias) == ["Página 1: casi no trae texto (¿escaneada o de puras imágenes?). "
                               "Si no sirve, déjala vacía."]
    # Con 2 páginas, una línea en las dos puede ser contenido: no se quita nada.
    assert limpiar_paginas(["Sellotex\nA", "Sellotex\nB"]) == ["Sellotex\nA", "Sellotex\nB"]


def test_extraer_paginas():
    """Una entrada por página, en orden, con los títulos junto a su párrafo; un archivo que no es
    PDF da 400 en vez de tronar el servidor."""
    from fastapi import HTTPException
    from fpdf import FPDF
    from documentos_routes import extraer_paginas

    pdf = FPDF()
    pdf.set_font("helvetica", size=12)
    for titulo, texto in (("LIMPIEZA", "Cepillar la superficie."), ("APLICACION", "Aplicar la primera capa.")):
        pdf.add_page()
        pdf.cell(0, 10, titulo, new_x="LMARGIN", new_y="NEXT")
        pdf.cell(0, 10, texto)
    paginas = extraer_paginas(bytes(pdf.output()))
    assert [p.split() for p in paginas] == [["LIMPIEZA", "Cepillar", "la", "superficie."],
                                           ["APLICACION", "Aplicar", "la", "primera", "capa."]], paginas
    try:
        extraer_paginas(b"esto no es un pdf")
        raise AssertionError("aceptó un archivo que no es PDF")
    except HTTPException as e:
        assert e.status_code == 400


def test_extraer_justificado_y_tablas():
    """Texto justificado (huecos de ~3 letras entre palabras, como Protexa) sale en un renglón, no
    revuelto; una tabla sin líneas sale fila por fila y no por columnas."""
    from fpdf import FPDF
    from documentos_routes import extraer_paginas

    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("helvetica", size=11)
    x = 20
    for palabra in "resistencia al paso de la humedad".split():
        pdf.text(x, 20, palabra)
        x += pdf.get_string_width(palabra) + 6  # ~3 anchos de letra
    for fila, (dato, valor, metodo) in enumerate((("Color", "Negro", "D-1"), ("Densidad", "1.00 Min", "D-1475"),
                                                  ("Secado tacto", "30 minutos", "D-1640"))):
        for col, texto in zip((20, 70, 120), (dato, valor, metodo)):
            pdf.text(col, 50 + 6 * fila, texto)
    texto = extraer_paginas(bytes(pdf.output()))[0]
    renglones = [" ".join(r.split()) for r in texto.splitlines()]
    assert "resistencia al paso de la humedad" in renglones, texto
    assert "Densidad | 1.00 Min | D-1475" in renglones and "Secado tacto | 30 minutos | D-1640" in renglones, texto


def test_extraer_texto_dentro_de_figura():
    """Canva (Kleb) mete todo el texto de la página en una figura (Form XObject) y salía vacío.
    Con texto fuera de figuras, lo de las figuras no entra (etiquetas de diagramas de Retex)."""
    from fpdf import FPDF
    from pypdf import PdfReader, PdfWriter
    from pypdf.generic import ArrayObject, DecodedStreamObject, DictionaryObject, FloatObject, NameObject
    from documentos_routes import extraer_paginas

    def con_figura(fuera):
        pdf = FPDF()
        pdf.add_page()
        pdf.set_font("helvetica", size=12)
        pdf.text(20, 20, "ADHESIVO PORCELANATO")
        pdf.text(20, 30, "Presentacion: 20 kg")
        escritor = PdfWriter(clone_from=PdfReader(io.BytesIO(bytes(pdf.output()))))
        pagina = escritor.pages[0]
        figura = DecodedStreamObject()
        figura.set_data(pagina.get_contents().get_data())
        figura.update({NameObject("/Type"): NameObject("/XObject"), NameObject("/Subtype"): NameObject("/Form"),
                       NameObject("/BBox"): ArrayObject(FloatObject(v) for v in pagina.mediabox),
                       NameObject("/Resources"): pagina["/Resources"]})
        recursos = DictionaryObject(pagina["/Resources"])
        recursos[NameObject("/XObject")] = DictionaryObject({NameObject("/Fm0"): escritor._add_object(figura)})
        pagina[NameObject("/Resources")] = recursos
        fuente = next(iter(pagina["/Resources"]["/Font"]))
        extra = f"BT {fuente} 12 Tf 50 700 Td ({fuera}) Tj ET\n" if fuera else ""
        contenido = DecodedStreamObject()
        contenido.set_data(("q /Fm0 Do Q\n" + extra).encode())
        pagina[NameObject("/Contents")] = escritor._add_object(contenido)
        salida = io.BytesIO()
        escritor.write(salida)
        return extraer_paginas(salida.getvalue())[0]

    texto = con_figura("")
    assert "ADHESIVO PORCELANATO" in texto and "Presentacion: 20 kg" in texto, texto
    texto = con_figura("Texto normal de la pagina fuera de la figura")
    assert "Texto normal de la pagina" in texto and "ADHESIVO" not in texto, texto


def test_fichas_en_prompt_de_tienda():
    """Las fichas asignadas van en <store_profile>; sin fichas, el bloque ni aparece y el
    prompt de la tienda queda byte por byte igual que antes (no se rompe su caché)."""
    st = _fake_store()
    sin = agent.build_system_store(st)
    assert "<fichas_disponibles>" not in sin and "<fichas_disponibles>" not in NB["SYSTEM_STORE"]
    st.documentos = [{"id": "doc-1", "marca": "Retex", "titulo": "Humedades y Salitre"}]
    con = agent.build_system_store(st)
    assert "<fichas_disponibles>\n- Retex — Humedades y Salitre\n</fichas_disponibles>" in con
    assert con.replace("\n<fichas_disponibles>\n- Retex — Humedades y Salitre\n</fichas_disponibles>\n", "") == sin


def test_busqueda_hibrida():
    """_mezclar junta los rankings por posición: una página que sale en los dos gana a una que
    sale 1º en uno solo; la guía que escogió el modelo empuja sus páginas sin descartar las demás.
    _id_de_guia acepta el título o el renglón completo, sin acentos; una guía desconocida es None."""
    palabras = [("A", 1), ("B", 2), ("C", 1)]
    vectores = [("D", 4), ("B", 2), ("A", 1)]
    assert db._mezclar([palabras, vectores]) == [("A", 1), ("B", 2), ("D", 4)]  # en los dos gana
    una_lista = [("A", 1), ("B", 1), ("C", 1), ("D", 1)]
    assert db._mezclar([una_lista], documento_id="D") == [("D", 1), ("A", 1), ("B", 1)]  # empujada, las demás siguen
    assert db._mezclar([]) == []
    # Sin VOYAGE_API_KEY no hay vectores: buscar_fichas sigue solo por palabras.
    key = os.environ.pop("VOYAGE_API_KEY", None)
    try:
        assert asyncio.run(embeddings.vectorizar(["salitre"], "query")) is None
    finally:
        if key is not None:
            os.environ["VOYAGE_API_KEY"] = key
    docs = [{"id": "d1", "marca": "Retex", "titulo": "Humedades y Salitre"},
            {"id": "d2", "marca": "Retex", "titulo": "Muros de Contención y Cimentaciones (1)"}]
    assert agent._id_de_guia(docs, "Humedades y Salitre") == "d1"
    assert agent._id_de_guia(docs, "Retex — HUMEDADES Y SALITRE") == "d1"
    assert agent._id_de_guia(docs, "Muros de Contención y Cimentaciones") is None
    assert agent._id_de_guia(docs, None) is None


def test_consultar_fichas():
    """consultar_fichas regresa las páginas de la búsqueda (sin pdf_url: eso no lo necesita el
    modelo) y las anota en el turno. Sin callback (notebook, tests) no hay fichas."""
    st = _fake_store()
    st.documentos = [{"id": "doc-1", "marca": "Retex", "titulo": "Humedades y Salitre"}]
    turno = agent.nuevo_turno()
    buscar = _buscar_fichas_falso(_PAGINA_FICHA)
    paginas = asyncio.run(agent.consultar_fichas(st, turno, "salitre", buscar=buscar))
    assert [p["pagina"] for p in paginas] == [2] and "pdf_url" not in paginas[0]
    assert turno["fichas"] == [_PAGINA_FICHA]
    assert asyncio.run(agent.consultar_fichas(st, agent.nuevo_turno(), "salitre")) == []
    # Hasta CONSULTAS_DE_FICHAS por turno; la siguiente es error y no busca.
    for _ in range(agent.CONSULTAS_DE_FICHAS - 1):
        asyncio.run(agent.consultar_fichas(st, turno, "salitre", buscar=buscar))
    try:
        asyncio.run(agent.consultar_fichas(st, turno, "salitre", buscar=buscar))
        raise AssertionError("pasó del tope de consultas")
    except ValueError as e:
        assert str(e) == agent.NADA_TOPE_FICHAS
    # Tienda sin fichas (prueba en vivo 2026-10-07: el modelo la llamaba igual y el turno se iba con Sonnet):
    # error, sin marcar el turno. Igual en el notebook, que no tiene fichas.
    sin = agent.nuevo_turno()
    for consulta in (lambda: asyncio.run(agent.consultar_fichas(_fake_store(), sin, "salitre", buscar=buscar)),
                     lambda: NB["consultar_fichas"](sin, "salitre")):
        try:
            consulta()
            raise AssertionError("consultó fichas en una tienda sin fichas")
        except ValueError as e:
            assert "no guides" in str(e)
    assert not sin["consulto_fichas"] and not sin["fichas"]


def _revisor_falso():
    """Cambia revisar_cita (agent y notebook) por uno sin API: riesgosa = menciona ácido.
    Regresa la función que deja los originales."""
    originales = agent.revisar_cita, NB["revisar_cita"]

    async def revisar(cita):
        return "acido" not in agent._fold(cita)

    agent.revisar_cita = revisar
    NB["revisar_cita"] = lambda cita: "acido" not in agent._fold(cita)

    def restaurar():
        agent.revisar_cita, NB["revisar_cita"] = originales
    return restaurar


def test_mandar_a_vendedor_con_ficha():
    """Las citas se muestran como las dice el PDF y solo si están en la página, aunque el modelo
    cambie acentos, mayúsculas o saltos de línea, y siempre con el aviso debajo. Parafrasear,
    o citar una página que no salió en el turno es error; al tercer intento se manda sin citas -- ir
    al vendedor nunca se bloquea. Una frase que el revisor marca como riesgosa se muestra con la nota."""
    st = _fake_store()
    intro, intro_sin_citas = [agent.FICHA["es"]["intro"].format(nota="")], [agent.FICHA["es"]["intro_sin_citas"]]
    restaurar = _revisor_falso()

    def turno_con_pagina():
        t = agent.nuevo_turno()
        t["fichas"].append(_PAGINA_FICHA)
        return t

    def con_ficha(turno, citas, pagina=2):
        return asyncio.run(agent.mandar_a_vendedor_con_ficha(st, turno, "doc-1", pagina, citas))

    try:
        # Sin acentos, en minúsculas y juntando dos renglones: pasa, y se muestra el texto del PDF.
        fin = con_ficha(turno_con_pagina(), ["aplicar como capa base una mano de sellotex gris, a razon de 1-1.25 kg/m2"])
        # Sin skus no hay tarjetas: la línea dice que no están en el catálogo (con tarjetas, "intro":
        # test_tarjetas_de_la_ficha).
        assert fin["messages"] == [agent.FICHA["es"]["intro_sin_tarjetas"]], fin
        assert intro == ["La guía del fabricante indica que se tienen que usar estos. Si quieres ver más instrucciones de aplicación, revisa la guía:"]
        assert fin["handoff"] and fin["guia"] == {
            "titulo": "Humedades y Salitre", "fuente": "Guía Retex · pág. 2",
            "citas": ["Aplicar como capa base una mano de SELLOTEX GRIS, a razón de 1-1.25 kg/m2"],
            "aviso": "Confírmalo con un vendedor antes de aplicar.",
            "url": "/public/documentos/doc-1.pdf#page=2", "tarjetas": None, "riesgosas": [], "riesgo": None}
        # Errores de copia de una letra o comillas rectas: pasa, y se muestra el texto del PDF.
        fin2 = con_ficha(turno_con_pagina(), ["Aplicar como capa base una mano de SELLOTEZ GRIS, a razón de 1-1.25 kg/m2"])
        assert fin2["guia"]["citas"][0] == "Aplicar como capa base una mano de SELLOTEX GRIS, a razón de 1-1.25 kg/m2"
        assert agent._cita_en_pagina('dijo "hola mundo" y se fue caminando', "Él dijo “hola mundo” y se fue caminando.") \
            == "dijo “hola mundo” y se fue caminando"
        # Con una letra de menos al inicio, se muestra la palabra completa del PDF.
        assert agent._cita_en_pagina("e recomienda utilizar cepillo de alambre para abrir",
                                     "Se recomienda utilizar cepillo de alambre para abrir la porosidad.") \
            == "Se recomienda utilizar cepillo de alambre para abrir"
        # Mismo resultado en el notebook.
        t_nb = NB["nuevo_turno"]()
        t_nb["fichas"].append(_PAGINA_FICHA)
        assert NB["mandar_a_vendedor_con_ficha"](t_nb, "doc-1", 2, [
            "aplicar como capa base una mano de sellotex gris, a razon de 1-1.25 kg/m2"]) == fin

        # Parafraseada, muy corta o de una página que no salió en el turno: error.
        for turno, citas in ((turno_con_pagina(), ["Hay que poner Sellotex gris a 1 kg por metro"]),
                             (turno_con_pagina(), ["SELLOTEX"]),
                             (agent.nuevo_turno(), ["Aplicar como capa base una mano de SELLOTEX GRIS"])):
            try:
                con_ficha(turno, citas)
                raise AssertionError(f"aceptó {citas}")
            except ValueError as e:
                assert str(e).startswith(agent.NADA_SE_MANDO)

        # Los pasos siguen en la pág. 3 de la misma guía: pasa, la fuente dice las dos páginas y el PDF
        # abre en la primera citada (caso real: la 2a capa y el acabado de «Humedades y Salitre").
        pag3 = {**_PAGINA_FICHA, "pagina": 3, "texto": "Aplicar la segunda capa de SELLOTEX BLANCO a razón de 1 kg/m2."}
        turno = turno_con_pagina()
        turno["fichas"].append(pag3)
        dos_paginas = ["Aplicar como capa base una mano de SELLOTEX GRIS", "Aplicar la segunda capa de SELLOTEX BLANCO"]
        fin = con_ficha(turno, dos_paginas)
        assert fin["guia"]["citas"] == dos_paginas and fin["guia"]["fuente"] == "Guía Retex · págs. 2 y 3"
        assert fin["guia"]["url"].endswith("#page=2")
        assert con_ficha(turno, dos_paginas[1:])["guia"]["fuente"] == "Guía Retex · pág. 3"
        t_nb = NB["nuevo_turno"]()
        t_nb["fichas"] += [_PAGINA_FICHA, pag3]
        assert NB["mandar_a_vendedor_con_ficha"](t_nb, "doc-1", 2, dos_paginas) == fin
        # Una frase de OTRA guía del turno: error, y dice de cuál es.
        turno = turno_con_pagina()
        turno["fichas"].append({**pag3, "documento_id": "doc-2", "titulo": "Cisternas y Tanques"})
        try:
            con_ficha(turno, dos_paginas)
            raise AssertionError("aceptó una cita de otra guía")
        except ValueError as e:
            assert "Cisternas y Tanques" in str(e) and "same guide" in str(e)

        # Riesgosa: se muestra, con la nota debajo de ese paso (y en el historial).
        fin = con_ficha(turno_con_pagina(), ["Aplicar como capa base una mano de SELLOTEX GRIS",
                                             "se podrá utilizar ácido muriático al 10% para limpiar"])
        assert len(fin["guia"]["citas"]) == 2 and fin["guia"]["riesgosas"] == [1]
        assert fin["guia"]["riesgo"] == agent.FICHA["es"]["riesgo"]
        assert agent._lineas_guia(fin["guia"])[3] == agent.FICHA["es"]["riesgo"]

        # Tercer intento malo en el mismo turno (aquí, insistir con una paráfrasis): link, sin citas.
        turno = turno_con_pagina()
        for _ in range(agent.RECHAZOS_ANTES_DEL_RESPALDO - 1):
            try:
                con_ficha(turno, ["Hay que poner Sellotex gris a 1 kg por metro"])
            except ValueError:
                pass
        fin = con_ficha(turno, ["Hay que poner Sellotex gris a 1 kg por metro"])
        assert fin["messages"] == intro_sin_citas and fin["guia"]["citas"] == [] and fin["guia"]["aviso"] is None
        assert fin["guia"]["url"].endswith("#page=2")
        # Si ni la página es válida, el mandar_a_vendedor de siempre.
        turno = agent.nuevo_turno()
        turno["rechazos_citas"] = agent.RECHAZOS_ANTES_DEL_RESPALDO - 1
        assert con_ficha(turno, ["x" * 30])["messages"] == agent.VENDEDOR["es"]["diagnostico"]

        # Si el revisor falla (API caída), sin citas: ante la duda no se muestra.
        async def revisor_caido(cita):
            raise anthropic.APIConnectionError(request=httpx.Request("POST", "https://x"))
        agent.revisar_cita = revisor_caido
        fin = con_ficha(turno_con_pagina(), ["Aplicar como capa base una mano de SELLOTEX GRIS"])
        assert fin["guia"]["citas"] == []
    finally:
        restaurar()


def test_diagnostico_revisa_fichas_primero():
    """En una tienda con fichas, mandar al vendedor por diagnóstico sin consultar_fichas antes
    se rechaza; después de consultar (aunque no haya página útil) pasa. Sin fichas, directo."""
    st = _fake_store()
    turno = agent.nuevo_turno()
    assert agent.mandar_a_vendedor(st, "diagnostico", turno)["handoff"]  # sin fichas: directo
    # `trabajo` (2026-10-07, "quiero pintar mi sala"): mismo camino que diagnóstico, con su propio texto.
    trabajo = agent.mandar_a_vendedor(st, "trabajo", turno)
    assert trabajo["handoff"] and trabajo["messages"] == agent.VENDEDOR["es"]["trabajo"]
    assert NB["mandar_a_vendedor"]("trabajo", NB["nuevo_turno"]())["messages"] == agent.VENDEDOR["es"]["trabajo"]
    assert "trabajo" in agent.mandar_a_vendedor_schema["input_schema"]["properties"]["motivo"]["enum"]
    assert all("trabajo" in agent.VENDEDOR[k] for k in ("es", "en", "es_online", "en_online"))
    st.documentos = [{"id": "doc-1", "marca": "Retex", "titulo": "Humedades y Salitre"}]
    for motivo in ("diagnostico", "trabajo"):
        try:
            agent.mandar_a_vendedor(st, motivo, turno)
            raise AssertionError(f"mandó al vendedor ({motivo}) sin revisar las fichas")
        except ValueError as e:
            assert str(e).startswith(agent.NADA_SE_MANDO) and "consultar_fichas" in str(e)
    assert agent.mandar_a_vendedor(st, "trabajo_manual", turno)["handoff"]  # solo diagnóstico y trabajo
    asyncio.run(agent.consultar_fichas(st, turno, "gotea llave", buscar=_buscar_fichas_falso()))
    assert agent.mandar_a_vendedor(st, "diagnostico", turno)["handoff"]
    # Si ya eligió una página de guía en el turno, no puede rendirse con el vendedor sin ficha.
    turno["ficha_elegida"] = _PAGINA_FICHA
    try:
        agent.mandar_a_vendedor(st, "diagnostico", turno)
        raise AssertionError("se rindió sin mandar la guía que ya eligió")
    except ValueError as e:
        assert "mandar_a_vendedor_con_ficha" in str(e)

    # En el loop: el primer intento se rechaza y el modelo consulta antes de mandar.
    final, llamadas = _correr_turno(st, "gotea la llave", [
        ("tool_use", [_uso("v1", "mandar_a_vendedor", motivo="diagnostico")]),
        ("tool_use", [_uso("f1", "consultar_fichas", query="fuga llave")]),
        ("tool_use", [_uso("v2", "mandar_a_vendedor", motivo="diagnostico")]),
    ], buscar_fichas=_buscar_fichas_falso())
    assert final["messages"] == agent.VENDEDOR["es"]["diagnostico"] and len(llamadas) == 3


def test_tarjetas_de_la_ficha():
    """mandar_a_vendedor_con_ficha muestra tarjeta solo de productos que salieron del
    search_catalog del turno Y que la página nombra (tolera abreviaturas del POS). Una palabra
    que tienen muchos productos ("gris") no cuenta como nombrarlo. Sin cantidad."""
    catalogo = agent.load_catalog("catalog.csv") + [
        {"sku": "SLTX-25", "name": "SELLOTEX GRIS SACO 25 KG", "description": "", "category": "Impermeabilizantes",
         "brand": "Retex", "price": 389.0, "stock": 12, "unit": None, "image": "x.jpg", "manual_url": None},
    ] + [
        {"sku": f"GR-{i}", "name": f"PINTURA GRIS MODELO {i}", "description": "", "category": "Pintura",
         "brand": "X", "price": 100.0, "stock": 1, "unit": None, "image": "x.jpg", "manual_url": None}
        for i in range(10)
    ]
    st = _fake_store(catalogo)
    assert agent._nombrado_en_pagina("SELLOTEX GRIS SACO 25 KG", _PAGINA_FICHA["texto"], catalogo)
    assert not agent._nombrado_en_pagina("PINTURA GRIS MODELO 3", _PAGINA_FICHA["texto"], catalogo)  # "gris" es común
    assert agent._nombrado_en_pagina("SELLOT GRIS 25KG", _PAGINA_FICHA["texto"], catalogo)  # abreviado por el POS
    # La página dice SELLOTEX GRIS: con un SELLOTEX BLANCO en el catálogo, esa variante no cuenta.
    con_blanco = catalogo + [{**catalogo[-11], "sku": "SLTX-B", "name": "SELLOTEX BLANCO SACO 25 KG"}]
    assert agent._nombrado_en_pagina("SELLOTEX GRIS SACO 25 KG", _PAGINA_FICHA["texto"], con_blanco)
    assert not agent._nombrado_en_pagina("SELLOTEX BLANCO SACO 25 KG", _PAGINA_FICHA["texto"], con_blanco)
    # Caso de producción: nombres reales de Materiales Américas; "IMPER" no debe dejar pasar al BLANCO.
    reales = catalogo + [{"name": n} for n in ("SELLOTEX G GRIS 25 KG IMPER CEMENTICIO", "SELLOTEX G BLANCO 25kg IMPER CEMENTI",
                                               "AQUAPLUG 5kg OBTURADOR DE FUGAS", "IMPER ACRILICO ROJO 19L")]
    pagina = _PAGINA_FICHA["texto"] + " Prepare AQUAPLUG. Sistema impermeabilizante cementoso."
    assert agent._nombrado_en_pagina("SELLOTEX G GRIS 25 KG IMPER CEMENTICIO", pagina, reales)
    assert agent._nombrado_en_pagina("AQUAPLUG 5kg OBTURADOR DE FUGAS", pagina, reales)
    assert not agent._nombrado_en_pagina("SELLOTEX G BLANCO 25kg IMPER CEMENTI", pagina, reales)
    restaurar = _revisor_falso()

    def turno_buscado(*queries):
        t = agent.nuevo_turno()
        t["fichas"].append(_PAGINA_FICHA)
        t["grupos"] += agent.search_catalog_queries(st, list(queries))
        return t

    def con_ficha(turno, skus, descripciones=None, nota=None, store=st):
        return asyncio.run(agent.mandar_a_vendedor_con_ficha(
            store, turno, "doc-1", 2, ["Aplicar como capa base una mano de SELLOTEX GRIS"], skus,
            descripciones=descripciones, nota=nota))

    try:
        fin = con_ficha(turno_buscado("sellotex", "pintura gris"), ["SLTX-25"])
        assert [c["sku"] for c in fin["cards"]] == ["SLTX-25"]
        assert fin["cards"][0]["texto"] == "" and fin["cards"][0]["cantidad_sugerida"] is None
        assert fin["guia"]["tarjetas"] == "Lo que necesitas:"
        assert fin["messages"] == [agent.FICHA["es"]["intro"].format(nota="")]
        # La nota del modelo va en la línea de arriba; con números o precio se quita sin error.
        fin = con_ficha(turno_buscado("sellotex"), ["SLTX-25"], nota=" Usa uno u otro según si el muro escurre agua. ")
        assert fin["messages"] == ["La guía del fabricante indica que se tienen que usar estos. Usa uno u otro "
                                   "según si el muro escurre agua. Si quieres ver más instrucciones de aplicación, "
                                   "revisa la guía:"]
        for mala in ["Usa 2 sacos por muro", "Cuesta $686"]:
            assert con_ficha(turno_buscado("sellotex"), ["SLTX-25"], nota=mala)["messages"] \
                == [agent.FICHA["es"]["intro"].format(nota="")], mala
        # La descripción del modelo va en la tarjeta; con precio, números o muy larga se quita sin error.
        fin = con_ficha(turno_buscado("sellotex"), ["SLTX-25"],
                        {"SLTX-25": "  Impermeabilizante cementicio;  capa base para muros con humedad. "})
        assert fin["cards"][0]["texto"] == "Impermeabilizante cementicio; capa base para muros con humedad."
        for mala in ["Rinde 1.25 kg/m2 por mano", "Cuesta $686 y sirve para muros", "Con garantía de fábrica",
                     "Impermeabilizante " + "muy bueno " * 20]:
            turno = turno_buscado("sellotex")
            fin = con_ficha(turno, ["SLTX-25"], {"SLTX-25": mala})
            assert [c["sku"] for c in fin["cards"]] == ["SLTX-25"] and fin["cards"][0]["texto"] == "", mala
            assert turno["rechazos_citas"] == 0
        # Sin skus: sin tarjetas ni el renglón que las presenta, y la línea lo dice y manda al vendedor.
        fin = con_ficha(turno_buscado("sellotex"), [])
        assert fin["cards"] == [] and fin["guia"]["tarjetas"] is None
        assert fin["messages"] == ["No encontré estos productos en el catálogo, pero aquí está la guía del "
                                   "fabricante. Te recomiendo hablar con uno de nuestros vendedores en el mostrador."]
        assert fin["handoff"] and fin["guia"]["citas"]
        # Un producto que la página no nombra, o que no salió de la búsqueda del turno: se quita,
        # sin error (no gasta los intentos de las citas).
        turno = turno_buscado("sellotex", "pintura gris")
        assert [c["sku"] for c in con_ficha(turno, ["SLTX-25", "GR-3"])["cards"]] == ["SLTX-25"]
        assert turno["rechazos_citas"] == 0
        fin = con_ficha(turno_buscado("brocha"), ["SLTX-25"])  # no salió en la búsqueda
        assert fin["cards"] == [] and fin["guia"]["tarjetas"] is None
        # La página nombra SELLOTEX GRIS, pero la cita no: la tarjeta va con el paso que la nombra.
        fin = asyncio.run(agent.mandar_a_vendedor_con_ficha(
            st, turno_buscado("sellotex"), "doc-1", 2,
            ["La superficie de concreto deberá estar libre de yeso, astillas, arena"], ["SLTX-25"]))
        assert fin["cards"] == [] and fin["guia"]["citas"]

        # La cita nombra SELLOTEX GRIS y la tienda lo tiene, sin tarjeta: aviso UNA vez con la lista (sin
        # el BLANCO), sin gastar intentos de citas; lo listado cuenta como buscado.
        st2 = _fake_store(con_blanco)
        st2.documentos = [{"id": "doc-1", "marca": "Retex", "titulo": "Humedades y Salitre", "productos": ["SELLOTEX"]}]
        turno = agent.nuevo_turno()
        turno["fichas"].append(_PAGINA_FICHA)
        cita = ["Aplicar como capa base una mano de SELLOTEX GRIS"]
        try:
            asyncio.run(agent.mandar_a_vendedor_con_ficha(st2, turno, "doc-1", 2, cita, ["SLTX-B"]))
            assert False, "sin la tarjeta del GRIS debió avisar"
        except ValueError as e:
            assert "SLTX-25" in str(e) and "SLTX-B" not in str(e)
        assert turno["rechazos_citas"] == 0
        fin = asyncio.run(agent.mandar_a_vendedor_con_ficha(st2, turno, "doc-1", 2, cita, ["SLTX-25"]))
        assert [c["sku"] for c in fin["cards"]] == ["SLTX-25"]
        assert asyncio.run(agent.mandar_a_vendedor_con_ficha(st2, turno, "doc-1", 2, cita, []))["cards"] == []
        # Una nota que nombra un producto que las citas no nombran (el aditivo que la guía no pide) se
        # quita; una que nombra el de las citas, no.
        st2.documentos[0]["productos"] = ["SELLOTEX", "ACRYLTEX"]
        turno = agent.nuevo_turno()
        turno["fichas"].append(_PAGINA_FICHA)
        turno["grupos"] += agent.search_catalog_queries(st2, ["sellotex"])
        sin_nota = [agent.FICHA["es"]["intro"].format(nota="")]
        assert con_ficha(turno, ["SLTX-25"], nota="Mézclalo con ACRYLTEX.", store=st2)["messages"] == sin_nota
        assert con_ficha(turno, ["SLTX-25"], nota="El SELLOTEX va en la capa base.", store=st2)["messages"] \
            != sin_nota

        # Caso de producción: la cita dice SELLOTEX "R" y la tarjeta es el GRIS (la página también dice
        # GRIS, así que el filtro de página la deja pasar): aviso con las variantes de la tienda.
        pag_r = {**_PAGINA_FICHA, "texto": _PAGINA_FICHA["texto"]
                 + '\nSi el muro llora, aplique una mano de SELLOTEX "R", a razón de 1 kg/m2.'}
        turno = agent.nuevo_turno()
        turno["fichas"].append(pag_r)
        turno["grupos"] += agent.search_catalog_queries(st2, ["sellotex"])
        try:
            asyncio.run(agent.mandar_a_vendedor_con_ficha(
                st2, turno, "doc-1", 2, ['Si el muro llora, aplique una mano de SELLOTEX "R", a razón de 1 kg/m2'],
                ["SLTX-25"]))
            assert False, "la tarjeta no es la variante R: debió avisar"
        except ValueError as e:
            assert "«SELLOTEX R»" in str(e) and "SLTX-B" in str(e)
        # Después del aviso, si insiste con otra variante, la tarjeta se quita sin error. La tienda no
        # tiene la R: va su tarjeta "no lo encontré", sin sku ni precio (sin carrito).
        fin = asyncio.run(agent.mandar_a_vendedor_con_ficha(
            st2, turno, "doc-1", 2, ['Si el muro llora, aplique una mano de SELLOTEX "R", a razón de 1 kg/m2'],
            ["SLTX-25"]))
        assert [(c["sku"], c["nombre"], c["precio"]) for c in fin["cards"]] == [(None, "SELLOTEX R", None)]
        assert fin["cards"][0]["aviso_stock"] == agent.FICHA["es"]["no_en_catalogo"]
        assert fin["guia"]["tarjetas"] == "Lo que necesitas:"
        # Variante que la tienda sí tiene (GRIS): sin tarjeta extra. Producto que el catálogo no trae en
        # ningún nombre (PLSTITEX): la tienda no maneja esa línea, sin tarjeta.
        vocab = agent._vocabulario_de_productos(st2.documentos + [{"productos": ["PLSTITEX"]}], st2.catalog)
        assert agent._variantes_que_no_hay(["una mano de SELLOTEX GRIS, a razón de 1 kg"], st2.catalog, vocab) == []
        assert agent._variantes_que_no_hay(["aplique PLSTITEX SEAL con aspersor"], st2.catalog, vocab) == []
        assert agent._variantes_que_no_hay(["una mano de SELLOTEX R GRIS, a razón de 1-1.25 kg/m2",
                                            "una mano de SELLOTEX, a razón de 1 kg"], st2.catalog, vocab) \
            == ["SELLOTEX R GRIS"]

        # Nombres reales de Materiales Américas: con la guía en SELLOTEX GRIS pasa el G GRIS (le sobra "g")
        # y no el UH FINO GRIS (le sobran "uh" y "fino"). SELLO ABIERTO no es una variante de SELLOTEX; un
        # error de dedo (SELOTEX) sí, marcado en el aviso.
        reales = [{"sku": s, "name": n} for s, n in [
            ("G", "SELLOTEX G GRIS 25 KG IMPER CEMENTICIO"), ("GB", "SELLOTEX G BLANCO 25kg IMPER CEMENTI"),
            ("UHG", "SELLOTEX UH FINO GRIS 30KG IMPER CEMENTI"), ("UHB", "SELLOTEX UH FINO 30KG BCO IMPER CEMENTIC"),
            ("FLEJE", 'SELLO ABIERTO PARA FLEJE 1/2"'), ("DEDO", "SELOTEX G GRIS 25 KG IMPER CEMENTICIO"),
            ("MEXB", "SELLOMEX BLANCO 25kg"), ("MEXG", "SELLOMEX LASTIK GRIS 25KG/10L")]]
        por_sku = {r["sku"]: r for r in reales}
        dudosas = agent._variantes_dudosas(["G", "UHG"], ["una mano de SELLOTEX GRIS siguiendo las instrucciones"],
                                           "", reales, por_sku, {"sellotex"})
        assert [d[0] for d in dudosas] == ["UHG"]
        # SELLOMEX se parece a SELLOTEX, pero sale en varios productos: es otro producto, no error de dedo.
        assert not {"FLEJE", "MEXB", "MEXG"} & {r["sku"] for r in dudosas[0][3]}
        assert "DEDO: SELOTEX G GRIS 25 KG IMPER CEMENTICIO (written differently" in agent._aviso_de_tarjetas([], dudosas, por_sku)
        # La regla de palabras, renglón por renglón (la ficha escribe completo; solo el catálogo abrevia):
        assert not agent._nombrado_en_pagina("CONCREPATCH 10kg MORTERO RESTAURADOR GAL",
                                             "sellarla completamente con AQUAPLUG hasta la superficie", reales)
        assert agent._misma_palabra("sellot", "sellotex")        # abreviatura del catálogo (0.86)
        assert not agent._misma_palabra("sello", "sellotex")     # otra palabra (0.77)
        assert not agent._misma_palabra("sellomex", "sellotex", reales)  # otro producto: sale en 2 nombres
        assert agent._misma_palabra("bco", "blanco", variante=True)      # letras en orden, solo variantes
        assert not agent._misma_palabra("bco", "blanco")
        assert not agent._misma_palabra("g", "gris", variante=True)      # menos de 3 letras
        # U.H. BLANCO: la tarjeta con BCO es la variante; el G BLANCO no (no trae UH).
        reales.append({"sku": "UHB2", "name": "SELLOTEX UH FINO 30KG BCO IMPER CEMENTIC"})
        por_sku["UHB2"] = reales[-1]
        cita_uh = ["aplique SELLOTEX U.H. BLANCO como acabado"]
        assert agent._variantes_dudosas(["UHB2"], cita_uh, "", reales, por_sku, {"sellotex"}) == []
        assert [d[0] for d in agent._variantes_dudosas(["GB"], cita_uh, "", reales, por_sku, {"sellotex"})] == ["GB"]
        vocab = agent._vocabulario_de_productos(st2.documentos, st2.catalog)
        assert agent._variantes_dudosas(["SLTX-25"], ["una mano de SELLOTEX GRIS, a razón"], "", st2.catalog,
                                        st2.catalog_by_sku, vocab) == []
        assert agent._variante_en("aplique SELLOTEX U.H. para el acabado", "sellotex") == [("SELLOTEX U H", ["uh"])]

        # En el loop: las tarjetas del tool final llegan al cliente y cuentan como card_shown.
        st.documentos = [{"id": "doc-1", "marca": "Retex", "titulo": "Humedades y Salitre"}]
        vistos = []

        async def log_event(kind, query=None, results_count=None, skus=None):
            vistos.append((kind, skus))

        final, _ = _correr_turno(st, "tengo salitre", [
            ("tool_use", [_uso("f1", "consultar_fichas", query="salitre muro")]),
            ("tool_use", [_uso("s1", "search_catalog", queries=["sellotex gris"])]),  # sin "otro nombre": viene de la ficha
            ("tool_use", [_uso("f2", "mandar_a_vendedor_con_ficha", documento_id="doc-1", pagina=2,
                               citas=["Aplicar como capa base una mano de SELLOTEX GRIS"], skus=["SLTX-25"])]),
        ], log_event=log_event, buscar_fichas=_buscar_fichas_falso(_PAGINA_FICHA))
        assert [c["sku"] for c in final["cards"]] == ["SLTX-25"]
        assert ("card_shown", ["SLTX-25"]) in vistos
        # La tarjeta "no lo encontré" (sin sku) no es un card_shown: es demanda que la tienda no cubre.
        st.documentos[0]["productos"] = ["SELLOTEX"]
        vistos.clear()

        async def log_event(kind, query=None, results_count=None, skus=None):
            vistos.append((kind, query, skus))

        # 1a llamada: aviso con los SELLOTEX de la tienda; 2a, sin skus (no tiene la R): tarjeta "no lo encontré".
        cita_r = dict(documento_id="doc-1", pagina=2,
                      citas=['Si el muro llora, aplique una mano de SELLOTEX "R", a razón de 1 kg/m2'])
        final, _ = _correr_turno(st, "el muro llora", [
            ("tool_use", [_uso("f1", "consultar_fichas", query="muro llora")]),
            ("tool_use", [_uso("f2", "mandar_a_vendedor_con_ficha", **cita_r)]),
            ("tool_use", [_uso("f3", "mandar_a_vendedor_con_ficha", **cita_r)]),
        ], log_event=log_event, buscar_fichas=_buscar_fichas_falso(pag_r))
        assert [c["sku"] for c in final["cards"]] == [None]
        assert ("no_en_catalogo", "SELLOTEX R", None) in vistos
        assert not any(k == "card_shown" for k, _, _ in vistos)
    finally:
        restaurar()


def test_preguntar_guia():
    """preguntar_guia: las opciones son guías de la tienda (tolera el renglón "marca — título" y
    acentos), hacen falta 2 distintas y haber consultado las fichas en el turno; el cliente ve un
    botón por guía más "No estoy seguro". Una guía inventada es error. Igual en el notebook."""
    st = _fake_store()
    st.documentos = [{"id": "doc-1", "marca": "Retex", "titulo": "Humedades y Salitre"},
                     {"id": "doc-2", "marca": "Retex", "titulo": "Sótanos y Cavas"}]
    turno = agent.nuevo_turno()
    try:
        agent.preguntar_guia(st, turno, ["Humedades y Salitre", "Sótanos y Cavas"])
        raise AssertionError("preguntó sin consultar las fichas")
    except ValueError:
        pass
    turno["consulto_fichas"] = True
    fin = agent.preguntar_guia(st, turno, ["Retex — Humedades y Salitre", "sotanos y cavas"])
    assert fin["messages"] == [agent.PREGUNTA_GUIA["es"]]
    assert fin["suggestions"] == ["Humedades y Salitre", "Sótanos y Cavas", agent.CHIP_NO_SE["es"]]
    for guias in (["Humedades y Salitre", "Humedades y Salitre"], ["Humedades y Salitre", "Albercas"]):
        try:
            agent.preguntar_guia(st, turno, guias)
            raise AssertionError(f"aceptó {guias}")
        except ValueError as e:
            assert str(e).startswith(agent.NADA_SE_MANDO)
    t_nb = NB["nuevo_turno"]()
    t_nb["consulto_fichas"] = True
    viejas = list(NB["store_documentos"])
    NB["store_documentos"][:] = st.documentos
    try:
        assert NB["preguntar_guia"](t_nb, ["Humedades y Salitre", "Sótanos y Cavas"])["suggestions"] == fin["suggestions"]
    finally:
        NB["store_documentos"][:] = viejas


def test_aviso_de_producto():
    """El aviso salta si el cliente nombró un producto de las fichas y la búsqueda lo deja fuera, o
    si la guía es de otro producto que se escribe parecido; no por palabras comunes ni por plural."""
    vocab = agent._vocabulario_de_productos([{"productos": ["SELLOTEX", "SELLOFLEX", "aquaplug", "pisos"]}])
    # El catálogo marca productos; lo que las fichas usan en minúsculas ("agua") no cuenta.
    catalogo = [{"name": "SHIELD FV ROLLO 10 M"}, {"name": "IMPERMEABILIZANTE BASE AGUA 19 L"}]
    ficha = {"productos": [], "minusculas": ["agua", "impermeabilizante"], "palabras": ["agua", "impermeabilizante", "shield"]}
    con_catalogo = agent._vocabulario_de_productos([ficha], catalogo + [{"name": "CUBETA CASA 19 L"}])
    assert "shield" in con_catalogo and "agua" not in con_catalogo and "impermeabilizante" not in con_catalogo
    assert "casa" not in con_catalogo  # del catálogo, pero en ninguna ficha (en producción hizo saltar el aviso)
    assert agent._productos_del_cliente("cuánto rinde el sellotex para la primera capa", vocab) == ["sellotex"]
    assert agent._productos_del_cliente("quiero nivelar el piso", vocab) == ["piso"]
    assert "sellotex" in agent._aviso_de_producto(["sellotex"], "selloflex rendimiento", None, vocab)
    assert agent._aviso_de_producto(["sellotex"], "Sellotex rendimiento", None, vocab) is None
    assert "selloflex" in agent._aviso_de_producto(["sellotex"], "sellotex agua", "Losas Selloflex Thermo", vocab)
    assert agent._aviso_de_producto(["piso"], "nivelar piso", "Nivelación de Pisos Interiores", vocab) is None
    # En el tool: una vez por turno, y la búsqueda recibe la frase del cliente y el producto.
    st = _fake_store()
    st.documentos = [{"id": "doc-1", "marca": "Retex", "titulo": "Humedades y Salitre", "productos": ["SELLOTEX"],
                      "minusculas": ["agua", "saco", "lleva", "cuanta"]}]
    turno = agent.nuevo_turno([{"role": "user", "content": "cuánta agua lleva un saco de sellotex"}])
    vistos = []

    async def buscar(texto, documento_id=None, **extra):
        vistos.append(extra)
        return []
    try:
        asyncio.run(agent.consultar_fichas(st, turno, "selloflex agua", buscar=buscar))
        raise AssertionError("no avisó")
    except ValueError as e:
        assert "sellotex" in str(e)
    asyncio.run(agent.consultar_fichas(st, turno, "selloflex agua", buscar=buscar))  # 2a vez: pasa
    assert vistos == [{"frase": "cuánta agua lleva un saco de sellotex", "productos": ["sellotex"]}]


def test_ticket_de_subida():
    """El ticket de subida trae el email de quien lo pidió; alterado o vencido no sirve."""
    import auth
    t = auth.crear_ticket("admin@altavision.ai")
    assert auth.verificar_ticket(t) == "admin@altavision.ai"
    assert auth.verificar_ticket(t[:-4] + "AAAA") is None and auth.verificar_ticket("basura") is None
    real = auth.TICKET_TTL
    auth.TICKET_TTL = -1
    try:
        assert auth.verificar_ticket(auth.crear_ticket("admin@altavision.ai")) is None
    finally:
        auth.TICKET_TTL = real


def test_candados_garantia_y_precio():
    """Garantía: si el cliente la menciona, va con un empleado sin llamar al modelo; el agente no la
    puede escribir en una tarjeta. Precios: solo el del catálogo en la tarjeta; ni en su texto ni en
    una cita de la ficha."""
    st = _fake_store()
    final, llamadas = _correr_turno(st, "¿cuánto dura la garantía del impermeabilizante?", [])
    assert final["messages"] == agent.VENDEDOR["es"]["garantia"] and llamadas == []
    assert NB["run_conversation"]([{"role": "user", "content": "tiene garantía?"}]).startswith("Para temas de garantía")
    pintura = st.catalog[0]["sku"]
    for texto in ("Tiene garantía de 5 años", "Cuesta $250 en la lista del fabricante", "Buen precio"):
        try:
            asyncio.run(agent.show_product_card(st, pintura, texto))
            raise AssertionError(f"aceptó {texto!r}")
        except ValueError as e:
            assert str(e).startswith(agent.NADA_SE_MANDO)
    assert asyncio.run(agent.show_product_card(st, pintura, "Para exteriores, rinde bien"))["precio"] == st.catalog[0]["price"]
    # Una cita con precio se rechaza aunque esté en la página.
    restaurar = _revisor_falso()
    try:
        turno = agent.nuevo_turno()
        turno["fichas"].append({**_PAGINA_FICHA, "texto": _PAGINA_FICHA["texto"] + "\nPrecio de lista del saco: $389 pesos."})
        try:
            asyncio.run(agent.mandar_a_vendedor_con_ficha(st, turno, "doc-1", 2, ["Precio de lista del saco: $389 pesos"]))
            raise AssertionError("aceptó una cita con precio")
        except ValueError as e:
            assert "price" in str(e)
    finally:
        restaurar()


def test_respaldo_con_ficha():
    """Si ya eligió una guía y el turno se queda sin terminar, el cliente recibe el vendedor + la
    guía (sin citas), no "No pude completar la búsqueda"."""
    st = _fake_store()
    st.documentos = [{"id": "doc-1", "marca": "Retex", "titulo": "Humedades y Salitre"}]
    restaurar = _revisor_falso()
    try:
        final, _ = _correr_turno(st, "tengo salitre", [
            ("tool_use", [_uso("f1", "consultar_fichas", query="salitre")]),
            ("tool_use", [_uso("f2", "mandar_a_vendedor_con_ficha", documento_id="doc-1", pagina=2,
                               citas=["una frase que no está en la página"])]),
            ("end_turn", []),  # se corta sin tool final
        ], buscar_fichas=_buscar_fichas_falso(_PAGINA_FICHA))
    finally:
        restaurar()
    assert final["messages"] == [agent.FICHA["es"]["intro_sin_citas"]] and final["guia"]["citas"] == []
    assert final["guia"]["url"] == "/public/documentos/doc-1.pdf#page=2"


def test_loop_con_ficha():
    """consultar_fichas -> mandar_a_vendedor_con_ficha en el loop: el turno cierra con el link,
    queda el evento `handoff`, y lo que vio el cliente (citas incluidas) queda en el historial."""
    st = _fake_store()
    st.documentos = [{"id": "doc-1", "marca": "Retex", "titulo": "Humedades y Salitre"}]
    vistos = []

    async def log_event(kind, query=None, results_count=None, skus=None):
        vistos.append(kind)

    restaurar = _revisor_falso()
    try:
        final, llamadas = _correr_turno(st, "tengo salitre en la pared", [
            ("tool_use", [_uso("f1", "consultar_fichas", query="salitre humedad muro")]),
            ("tool_use", [_uso("f2", "mandar_a_vendedor_con_ficha", documento_id="doc-1", pagina=2,
                               citas=["Aplicar como capa base una mano de SELLOTEX GRIS"])]),
        ], log_event=log_event, buscar_fichas=_buscar_fichas_falso(_PAGINA_FICHA))
    finally:
        restaurar()
    assert final["guia"]["url"] == "/public/documentos/doc-1.pdf#page=2"
    assert final["guia"]["citas"] == ["Aplicar como capa base una mano de SELLOTEX GRIS"]
    assert "handoff" in vistos and len(llamadas) == 2
    assert "SELLOTEX GRIS" in final["historial"][-1]["content"][0]["text"]


def test_aviso_de_productos_en_la_pagina():
    """Caso de producción («Fuentes y Espejos de Agua»): la cita dice SELLOTEX GRIS y la frase de la
    mezcla, que no se citó, pide ACRYLTEX. Las páginas citadas nombran un producto que la tienda tiene sin
    tarjeta: aviso UNA vez (cuenta como buscado) y el modelo decide; con la frase citada sale la tarjeta.
    El código no la pone solo: si el modelo insiste sin citarla, no sale."""
    pagina = {**_PAGINA_FICHA, "titulo": "Fuentes y Espejos de Agua", "texto": (
        "4.- Aplicar como capa base, una mano de SELLOTEX GRIS, a razón de 1.20 kg/m2, utilizando cepillo ó brocha\n"
        "de fibra gruesa. La hidratación del producto se logrará integrando en forma homogénea el contenido de un\n"
        "saco de 25 kg. de producto en polvo con 6 lts. de agua limpia + 2 lts de ACRYLTEX el uso de este se\n"
        "recomienda únicamente en la primera capa.")}
    base = {"description": "", "category": "RETEX", "brand": "", "price": 100.0, "stock": 5, "unit": None,
            "image": "", "manual_url": None}
    catalogo = [{**base, "sku": "SELLOTEXG", "name": "SELLOTEX G GRIS 25 KG IMPER CEMENTICIO"},
                {**base, "sku": "ACRYLTEX", "name": "ACRYLTEX 2 Lts ADITIVO BOND CONCRETO"},
                *({**base, "sku": f"X{i}", "name": f"BROCHA PELO {i} PULG"} for i in range(8))]
    st = _fake_store(catalogo)
    st.documentos = [{"id": "doc-1", "marca": "Retex", "titulo": "Fuentes y Espejos de Agua",
                      "productos": ["SELLOTEX", "ACRYLTEX"]}]
    capa = ["Aplicar como capa base, una mano de SELLOTEX GRIS, a razón de 1.20 kg/m2"]
    mezcla = ["con 6 lts. de agua limpia + 2 lts de ACRYLTEX el uso de este se recomienda únicamente en la primera capa"]
    restaurar = _revisor_falso()

    def turno_buscado():
        t = agent.nuevo_turno()
        t["fichas"].append(pagina)
        t["grupos"] += agent.search_catalog_queries(st, ["sellotex"])
        return t

    def con_ficha(turno, citas, skus):
        return asyncio.run(agent.mandar_a_vendedor_con_ficha(st, turno, "doc-1", 2, citas, skus))

    try:
        turno = turno_buscado()
        try:
            con_ficha(turno, capa, ["SELLOTEXG"])
            raise AssertionError("no avisó del ACRYLTEX de la página")
        except ValueError as e:
            assert "ACRYLTEX" in str(e) and "SELLOTEXG" not in str(e) and "BROCHA" not in str(e)
        assert turno["rechazos_citas"] == 0 and "ACRYLTEX" in turno["sugeridas"]
        # Lo cita y lo agrega: sale su tarjeta (contó como buscado).
        fin = con_ficha(turno, capa + mezcla, ["SELLOTEXG", "ACRYLTEX"])
        assert [c["sku"] for c in fin["cards"]] == ["SELLOTEXG", "ACRYLTEX"]
        # Después del aviso, decide que no aplica: sale sin el aditivo, sin otro aviso.
        turno = turno_buscado()
        try:
            con_ficha(turno, capa, ["SELLOTEXG"])
        except ValueError:
            pass
        assert [c["sku"] for c in con_ficha(turno, capa, ["SELLOTEXG"])["cards"]] == ["SELLOTEXG"]
        # Mismo aviso en el notebook.
        t_nb = NB["nuevo_turno"]()
        t_nb["fichas"].append(pagina)
        t_nb["sugeridas"] = ["SELLOTEXG"]
        cat_nb, por_sku_nb, docs_nb = list(NB["CATALOG"]), dict(NB["CATALOG_BY_SKU"]), list(NB["store_documentos"])
        NB["CATALOG"][:], NB["store_documentos"][:] = catalogo, st.documentos
        NB["CATALOG_BY_SKU"].clear(), NB["CATALOG_BY_SKU"].update(st.catalog_by_sku)
        try:
            NB["mandar_a_vendedor_con_ficha"](t_nb, "doc-1", 2, capa, ["SELLOTEXG"])
            raise AssertionError("el notebook no avisó del ACRYLTEX")
        except ValueError as e:
            assert "ACRYLTEX" in str(e)
        finally:
            NB["CATALOG"][:], NB["store_documentos"][:] = cat_nb, docs_nb
            NB["CATALOG_BY_SKU"].clear(), NB["CATALOG_BY_SKU"].update(por_sku_nb)
    finally:
        restaurar()


def test_tope_de_busquedas_con_fichas():
    """Después de consultar_fichas, 2 search_catalog en el turno; la tercera se rechaza (los productos
    los nombra la guía: están o no). Las de antes de consultar y los turnos sin fichas no tienen tope.
    Si el turno se acaba las vueltas buscando, va la guía que trajo consultar_fichas, no "No pude
    completar la búsqueda" (caso de producción: Selloflex Thermo, la tienda no lo tiene)."""
    st = _fake_store()
    st.documentos = [{"id": "doc-1", "marca": "Retex", "titulo": "Humedades y Salitre"}]
    for tope, nuevo in ((agent._tope_de_busquedas, agent.nuevo_turno),
                        (NB["_tope_de_busquedas"], NB["nuevo_turno"])):
        turno = nuevo()
        for _ in range(5):
            tope(turno)  # sin fichas: sin tope
        turno["consulto_fichas"] = True
        tope(turno), tope(turno)
        try:
            tope(turno)
            raise AssertionError("dejó buscar 3 veces después de consultar_fichas")
        except ValueError as e:
            assert str(e).startswith("Nothing was searched") and "mandar_a_vendedor_con_ficha" in str(e)

    turno = agent.nuevo_turno()
    funcs = agent.tool_funcs(st, turno=turno, buscar_fichas=_buscar_fichas_falso(_PAGINA_FICHA))
    funcs["search_catalog"](["brocha"])
    asyncio.run(funcs["consultar_fichas"]("salitre"))
    funcs["search_catalog"](["sellotex"]), funcs["search_catalog"](["aquaplug"])
    try:
        funcs["search_catalog"](["sellotex gris"])
        raise AssertionError("el tope no está en search_catalog")
    except ValueError:
        pass

    # En el loop: busca sin parar hasta acabarse las vueltas -> la guía con el vendedor.
    final, llamadas = _correr_turno(st, "Humedades y Salitre", [
        ("tool_use", [_uso("f1", "consultar_fichas", query="humedad salitre", guia="Humedades y Salitre")]),
        *[("tool_use", [_uso(f"s{i}", "search_catalog", queries=["selloflex"])]) for i in range(agent.MAX_TURNS - 1)],
    ], buscar_fichas=_buscar_fichas_falso(_PAGINA_FICHA))
    assert len(llamadas) == agent.MAX_TURNS
    assert final["messages"] == [agent.FICHA["es"]["intro_sin_citas"]]
    assert final["guia"]["url"] == "/public/documentos/doc-1.pdf#page=2"


def test_fichas_con_sonnet():
    """Las llamadas que siguen a consultar_fichas en el turno (leer la guía) van con MODELO_FICHAS; la
    de antes, con el modelo de siempre. Si la de Sonnet falla en la API, se repite con el de siempre y el
    cliente no se entera. MODELO_FICHAS vacío = todo con el de siempre. Sonnet va sin thinking (la API no
    acepta tool_choice "any" con thinking) y con las mismas versiones de web_search/web_fetch que Haiku."""
    st = _fake_store()
    st.documentos = [{"id": "doc-1", "marca": "Retex", "titulo": "Humedades y Salitre"}]

    def correr(falla_sonnet=False, paginas=(_PAGINA_FICHA,)):
        final_tool = (_uso("f2", "mandar_a_vendedor_con_ficha", documento_id="doc-1", pagina=2,
                           citas=["Aplicar como capa base una mano de SELLOTEX GRIS"]) if paginas
                      else _uso("f2", "mandar_a_vendedor", motivo="diagnostico"))
        pasos, modelos = [
            ("tool_use", [_uso("f1", "consultar_fichas", query="salitre humedad muro")]),
            ("tool_use", [final_tool]),
        ], []

        async def fake(messages, store, modelo=None):
            modelos.append(modelo)
            if falla_sonnet and modelo == "claude-sonnet-5":
                raise anthropic.APIConnectionError(request=httpx.Request("POST", "https://x"))
            stop, bloques = pasos.pop(0)
            yield SimpleNamespace(stop_reason=stop, content=[SimpleNamespace(**b) for b in bloques],
                                  model_dump=lambda **k: {"content": bloques})

        async def run():
            final = None
            async for paso in agent.responder_stream([], "tengo salitre en la pared", st,
                                                     buscar_fichas=_buscar_fichas_falso(*paginas)):
                if not isinstance(paso, str):
                    final = paso
            return final

        real = agent._una_llamada
        agent._una_llamada = fake
        try:
            return asyncio.run(run()), modelos
        finally:
            agent._una_llamada = real

    restaurar, original = _revisor_falso(), agent.MODELO_FICHAS
    try:
        assert agent.MODELO_FICHAS == "claude-sonnet-5"
        final, modelos = correr()
        assert modelos == [None, "claude-sonnet-5"] and final["guia"]["citas"]
        final, modelos = correr(falla_sonnet=True)
        assert modelos == [None, "claude-sonnet-5", None] and final["guia"]["citas"]
        # Consultó y no hubo páginas: no hay guía que leer, sigue con el de siempre (Sonnet cuesta 20x).
        final, modelos = correr(paginas=())
        assert modelos == [None, None] and final["messages"], modelos
        agent.MODELO_FICHAS = ""
        assert correr()[1] == [None, None]
    finally:
        agent.MODELO_FICHAS = original
        restaurar()

    sonnet, haiku = agent._stream_kwargs([], st, "claude-sonnet-5"), agent._stream_kwargs([], st)
    assert sonnet["thinking"] == haiku["thinking"] == {"type": "disabled"}
    assert sonnet["tool_choice"] == {"type": "any"}
    assert [t.get("type") for t in sonnet["tools"][:2]] == [t.get("type") for t in haiku["tools"][:2]]


def _catalogo_con_sellotex():
    """catalog.csv + un SELLOTEX (lo nombra _PAGINA_FICHA) + 10 pinturas grises ("gris" es común)."""
    return agent.load_catalog("catalog.csv") + [
        {"sku": "SLTX-25", "name": "SELLOTEX GRIS SACO 25 KG", "description": "", "category": "Impermeabilizantes",
         "brand": "Retex", "price": 389.0, "stock": 12, "unit": None, "image": "x.jpg", "manual_url": None},
    ] + [
        {"sku": f"GR-{i}", "name": f"PINTURA GRIS MODELO {i}", "description": "", "category": "Pintura",
         "brand": "X", "price": 100.0, "stock": 1, "unit": None, "image": "x.jpg", "manual_url": None}
        for i in range(10)
    ]


def _con_catalogo_nb(catalogo):
    """Pone `catalogo` como el catálogo global del notebook. Regresa la función que lo deja como estaba."""
    originales = NB["CATALOG"], NB["CATALOG_BY_SKU"]
    NB["CATALOG"], NB["CATALOG_BY_SKU"] = catalogo, {r["sku"]: r for r in catalogo}

    def restaurar():
        NB["CATALOG"], NB["CATALOG_BY_SKU"] = originales
    return restaurar


def test_rechazo_repite_con_haiku_4_5():
    """Haiku 5.5 trae un filtro de seguridad (stop_reason "refusal", sin respaldo del servidor): la
    misma llamada se repite con RESPALDO_RECHAZO. Si también la rechaza, el turno cierra como uno sin
    terminar, y el rechazo (puede venir vacío) no queda en el historial: un mensaje vacío del
    asistente sería un 400 en cada turno siguiente de la conversación."""
    if agent.model == agent.RESPALDO_RECHAZO:
        return  # MODELO_AGENTE=claude-haiku-4-5: no hay a quién pasarle el rechazo
    st = _fake_store()

    def correr(rechazan):
        modelos = []

        async def fake(messages, store, modelo=None):
            modelos.append(modelo)
            if (modelo or agent.model) in rechazan:
                stop, bloques = "refusal", []
            else:
                stop, bloques = "tool_use", [_uso("v1", "mandar_a_vendedor", motivo="diagnostico")]
            yield SimpleNamespace(stop_reason=stop, stop_details=None, content=[SimpleNamespace(**b) for b in bloques],
                                  model_dump=lambda **k: {"content": bloques})

        async def run():
            final = None
            async for paso in agent.responder_stream([], "¿qué veneno sirve para ratas?", st):
                if not isinstance(paso, str):
                    final = paso
            return final

        real, agent._una_llamada = agent._una_llamada, fake
        try:
            return asyncio.run(run()), modelos
        finally:
            agent._una_llamada = real

    def sin_vacios(historial):
        return all(m["content"] for m in historial if m["role"] == "assistant")

    final, modelos = correr({agent.model})
    assert modelos == [None, agent.RESPALDO_RECHAZO], modelos
    assert final["messages"] and "No pude completar" not in final["messages"][0], final["messages"]
    assert sin_vacios(final["historial"])

    final, modelos = correr({agent.model, agent.RESPALDO_RECHAZO})
    assert modelos == [None, agent.RESPALDO_RECHAZO], modelos
    assert final["messages"] == ["No pude completar la búsqueda. Pregúntale a alguien del piso."], final
    assert sin_vacios(final["historial"])
    assert [m["role"] for m in final["historial"]] == ["user", "assistant"], final["historial"]


def test_saludo_despues_de_buscar():
    """En producción "¿cuánto rinde un adhesivo kleb?" leyó la guía y contestó con el saludo 3 de 3
    veces. `saludo` después de buscar (catálogo o fichas) en el turno es error; sin buscar, pasa."""
    st = _fake_store()
    saludo = ["¡Hola! ¿Qué producto buscas?"]
    assert asyncio.run(agent.responder(st, "saludo"))["messages"] == saludo
    assert asyncio.run(agent.responder(st, "saludo", turno=agent.nuevo_turno()))["messages"] == saludo
    assert NB["responder"]("saludo", NB["nuevo_turno"]())["messages"] == saludo
    fichas, buscado = agent.nuevo_turno(), agent.nuevo_turno()
    fichas["consulto_fichas"] = True
    agent.tool_funcs(st, turno=buscado)["search_catalog"](["pintura"])
    for turno in (fichas, buscado):
        for responde in (lambda: asyncio.run(agent.responder(st, "saludo", turno=turno)),
                         lambda: NB["responder"]("saludo", turno)):
            try:
                responde()
                raise AssertionError("aceptó el saludo después de buscar")
            except ValueError as e:
                assert "search_catalog" in str(e)
    # Lo demás de `responder` no cambia después de buscar.
    assert asyncio.run(agent.responder(st, "gracias", turno=buscado))["messages"] == agent.RESPUESTAS["es"]["gracias"][0]
    # `fuera_de_tema` después de buscar también es error (prueba A/B: veneno para ratas, ácido muriático);
    # sin buscar, pasa.
    fuera = agent.RESPUESTAS["es"]["fuera_de_tema"][0]
    assert asyncio.run(agent.responder(st, "fuera_de_tema", turno=agent.nuevo_turno()))["messages"] == fuera
    assert NB["responder"]("fuera_de_tema", NB["nuevo_turno"]())["messages"] == fuera
    for responde in (lambda: asyncio.run(agent.responder(st, "fuera_de_tema", turno=buscado)),
                     lambda: NB["responder"]("fuera_de_tema", buscado)):
        try:
            responde()
            raise AssertionError("aceptó fuera_de_tema después de buscar")
        except ValueError as e:
            assert "no_lo_tenemos" in str(e)


def test_aviso_de_tarjeta():
    """Prueba A/B (2026-10-07): "busco placa aislante" → «Cinta aislante negra». Un filtro de palabras gratis
    marca la tarjeta como sospechosa y revisar_tarjeta decide: si es otro producto, aviso una vez por sku (la
    segunda pasa); si es lo que pidió con otras palabras (azotea, sala), pasa sin aviso. Lo que no es
    sospechoso no llama al revisor. Si la API del revisor falla, la tarjeta pasa. Espejo en el notebook."""
    st = _fake_store()
    llamadas, otro = [], {"EL-6009"}  # revisor falso: la cinta aislante es otro producto; lo demás, lo pedido

    async def revisor(mensaje, row):
        llamadas.append(row["sku"])
        return row["sku"] in otro

    originales = agent.revisar_tarjeta, NB["revisar_tarjeta"]
    agent.revisar_tarjeta = revisor
    NB["revisar_tarjeta"] = lambda mensaje, row: asyncio.run(revisor(mensaje, row))

    def turno_de(mensaje, queries):
        t = agent.nuevo_turno([{"role": "user", "content": mensaje}])
        agent.tool_funcs(st, turno=t)["search_catalog"](queries)
        return t

    try:
        for es_agent in (True, False):
            def tarjeta(t, sku):
                if es_agent:
                    return asyncio.run(agent.tool_funcs(st, turno=t)["show_product_card"](sku=sku, texto="x"))
                NB["_aviso_de_tarjeta"](t, NB["CATALOG_BY_SKU"][sku], NB["CATALOG"])

            llamadas.clear()
            t = turno_de("busco placa aislante", ["placa aislante", "unicel"])
            try:
                tarjeta(t, "EL-6009")
                raise AssertionError("aceptó cinta aislante para placa aislante")
            except ValueError as e:
                assert "Cinta aislante" in str(e) and "no_lo_tenemos" in str(e)
            tarjeta(t, "EL-6009")  # la vuelve a mandar como sustituto: pasa, sin volver a preguntar
            assert llamadas == ["EL-6009"], llamadas
            # Sospechosa por palabras (no dice "azotea") pero el revisor dice que sí es: pasa sin aviso.
            tarjeta(turno_de("necesito impermeabilizar mi azotea de 30 m2", ["impermeabilizante azotea", "impermeabilizar"]),
                    "CN-1007")
            assert llamadas[-1] == "CN-1007"
            # No sospechosas: plural, conectores fuera, palabras en otro orden. No llaman al revisor.
            llamadas.clear()
            tarjeta(turno_de("¿tienen brochas?", ["brochas", "brocha pintar"]), "PT-2007")
            tarjeta(turno_de("necesito pintura blanca para exterior", ["pintura blanca para exterior", "vinilica"]),
                    "PT-2001")
            tarjeta(turno_de("tornillos para madera", ["tornillos para madera", "pija"]), "HW-3301")
            # Sin búsqueda en el turno (repite una tarjeta ya vista) o con «Calcular este»: no se revisa.
            tarjeta(agent.nuevo_turno([{"role": "user", "content": "¿cuánto costaba la placa aislante?"}]), "EL-6009")
            tarjeta(turno_de("Calcular: Cinta aislante negra", ["placa aislante", "unicel"]), "EL-6009")
            assert llamadas == [], llamadas
    finally:
        agent.revisar_tarjeta, NB["revisar_tarjeta"] = originales

    # Si la API del revisor falla, la tarjeta pasa: un error técnico nunca termina en "no lo tenemos".
    async def truena(**kw):
        raise anthropic.APIConnectionError(request=httpx.Request("POST", "https://x"))
    real, agent.client = agent.client, SimpleNamespace(messages=SimpleNamespace(create=truena))
    try:
        assert asyncio.run(agent.revisar_tarjeta("busco placa aislante", st.catalog_by_sku["EL-6009"])) is False
    finally:
        agent.client = real


def test_elegir_producto():
    """Tarjetas de los candidatos con «Calcular este» (`accion`), sin texto ni chips. Los skus tienen
    que salir del search_catalog del turno, y tienen que ser 2 o más."""
    st = _fake_store(_catalogo_con_sellotex())
    turno = agent.nuevo_turno()
    agent.tool_funcs(st, turno=turno)["search_catalog"](["sellotex", "pintura gris"])
    fin = asyncio.run(agent.elegir_producto(st, turno, ["SLTX-25", "GR-1", "GR-1"]))
    assert fin["messages"] == ["¿Cuál de estos es? Toca «Calcular este» en el tuyo."] and fin["suggestions"] == []
    assert [(c["sku"], c["accion"], c["texto"]) for c in fin["cards"]] == [("SLTX-25", "calcular", ""), ("GR-1", "calcular", "")]
    assert not fin["handoff"]
    restaurar = _con_catalogo_nb(st.catalog)
    try:
        t_nb = NB["nuevo_turno"]()
        t_nb["grupos"] = turno["grupos"]
        fin_nb = NB["elegir_producto"](t_nb, ["SLTX-25", "GR-1"])
        assert fin_nb["messages"] == fin["messages"] and [c["sku"] for c in fin_nb["cards"]] == ["SLTX-25", "GR-1"]
        for skus in (["SLTX-25", "TL-1055"], ["SLTX-25"], ["SLTX-25", "SLTX-25"], ["SLTX-25", "NO-EXISTE"]):
            for elige in (lambda: asyncio.run(agent.elegir_producto(st, turno, skus)),
                          lambda: NB["elegir_producto"](t_nb, skus)):
                try:
                    elige()
                    raise AssertionError(f"aceptó {skus}")
                except ValueError as e:
                    assert str(e).startswith(agent.NADA_SE_MANDO)
    finally:
        restaurar()


def test_cuantos():
    """La cuenta del rendimiento la hace el código con la unidad de la cita, nunca el modelo (en vivo Haiku
    dividió 30 m² entre 1.25 kg/m² y dio 24 sacos). Consumo: multiplica (el extremo alto del rango);
    cobertura: divide (el extremo bajo); por mano: × manos. Sin unidad legible, o si el nombre no dice
    cuánto trae en esa unidad: no hay cuenta."""
    for cita, medida, manos, nombre, esperado in (
        ("una mano de SELLOTEX GRIS, a razón de 1-1.25 kg/m2", 30, 1, "SELLOTEX G GRIS 25 KG IMPER CEMENTICIO", 2),
        ("Rinde de 4 a 5 m² por saco", 30, 1, "KLEB ADHESIVO CERAMICO GRIS 20KG", 8),
        ("rinde 10 m2/L por mano", 100, 2, "PINTURA X CUB 19 LTS", 2),
        ("Rendimiento: 40 a 50 m2 por galón a una mano", 90, 1, "1801 GALON MULTITONO", 3),  # 1801 es la clave
        ("rinde 20 m2 por cubeta de 19 litros", 30, 1, "PINTURA 4 L", 8),
        ("Rendimiento aproximado 1 kg/m2 por capa", 30, 2, "SELLOTEX UH FINO 30KG", 2),
        ("25 metros lineales por cartucho", 60, 1, "SELLADOR CARTUCHO 300 ML", 3),
    ):
        tipo = "longitud" if "lineal" in cita else "area"
        assert agent._cuantos(cita, medida, tipo, manos, nombre) == (esperado, None), (cita, agent._cuantos(cita, medida, tipo, manos, nombre))
        assert NB["_cuantos"](cita, medida, tipo, manos, nombre) == (esperado, None)
    for cita, nombre in (("adicione de 4.5 a 5.5 litros de agua limpia", "KLEB 20KG"),  # no es un rendimiento
                         ("Rendimiento aproximado 4 m2", "KLEB 20KG"),                  # ¿por qué? no lo dice
                         ("rinde 12 m2/l", "4702 GALON MULTITONO BASE TINT")):          # un galón no se vuelve litros
        cuantos, por_que = agent._cuantos(cita, 30, "area", 1, nombre)
        assert cuantos is None and por_que, cita
    assert not agent._rendimientos("2.1 N/mm2 de adherencia") and not agent._rendimientos("4.5 a 5.5 litros de agua")


def test_rendimiento():
    """El rendimiento sale con la frase del PDF en la caja de la guía (sin aviso), la tarjeta y la
    pregunta del área; con `area`, la cantidad que calcula el código y la tarjeta con «Agregar n».
    Candados: página leída en la conversación y que nombre el producto, cita literal con un rendimiento
    (número pegado a m²) y no riesgosa, de ese producto y variante, y un área que escribió el cliente.
    Al tercer rechazo, al vendedor."""
    catalogo = _catalogo_con_sellotex()
    catalogo.append({**catalogo[-11], "sku": "SLTX-B", "name": "SELLOTEX BLANCO SACO 25 KG"})
    st = _fake_store(catalogo)
    # Los nombres de producto de las fichas (documentos.productos): de ahí sabe que SELLOTEX es un producto.
    st.documentos = [{"id": "doc-1", "marca": "Retex", "titulo": "Humedades y Salitre", "productos": ["SELLOTEX"]},
                     {"id": "doc-2", "marca": "Retex", "titulo": "Muros", "productos": ["SELLOTEX"]}]
    cita_pdf = "Aplicar como capa base una mano de SELLOTEX GRIS, a razón de 1-1.25 kg/m2"
    muros = {"documento_id": "doc-2", "marca": "Retex", "titulo": "Muros", "pagina": 4, "pdf_url": "/public/documentos/doc-2.pdf",
             "texto": "Aplicar una mano de SELLOTEX GRIS como base. Después se aplicará una segunda capa "
                      "utilizando SELLOTEX BLANCO, a razón de 1 kg/m2 por capa."}
    restaurar = _revisor_falso()
    restaurar_nb = _con_catalogo_nb(st.catalog)
    documentos_nb, NB["store_documentos"] = NB["store_documentos"], st.documentos

    def turno_con_pagina(cliente="son 30 m2"):
        t = agent.nuevo_turno([{"role": "user", "content": cliente}])
        t["fichas"] += [_PAGINA_FICHA, muros]
        return t

    def rinde(turno, cita="aplicar como capa base una mano de sellotex gris, a razon de 1-1.25 kg/m2",
              sku="SLTX-25", pagina=2, documento_id="doc-1", **kw):
        return asyncio.run(agent.rendimiento(st, turno, sku, documento_id, pagina, cita, **kw))

    def rechazado(turno, **kw):
        try:
            rinde(turno, **kw)
            raise AssertionError(f"aceptó {kw}")
        except ValueError as e:
            assert str(e).startswith(agent.NADA_SE_MANDO)
            return str(e)

    try:
        fin = rinde(turno_con_pagina())
        assert fin["messages"] == ["Esto dice la guía de Retex sobre cuánto rinde:"] and not fin["handoff"]
        assert fin["guia"]["citas"] == [cita_pdf] and fin["guia"]["aviso"] is None
        assert fin["guia"]["url"] == "/public/documentos/doc-1.pdf#page=2"
        assert [(c["sku"], c["texto"], c["cantidad_sugerida"]) for c in fin["cards"]] == [("SLTX-25", "", None)]
        assert fin["despues"] == ["¿Cuántos metros cuadrados necesitas cubrir?"]
        assert rinde(turno_con_pagina(), unidad="litros")["despues"] == ["¿Cuántos litros necesitas?"]
        t_nb = NB["nuevo_turno"]([{"role": "user", "content": "son 30 m2"}])
        t_nb["fichas"].append(_PAGINA_FICHA)
        fin_nb = NB["rendimiento"](t_nb, "SLTX-25", "doc-1", 2, cita_pdf)
        assert {k: v for k, v in fin_nb.items() if k != "cards"} == {k: v for k, v in fin.items() if k != "cards"}

        # Con el área: la cuenta la hace el código. 30 m² × 1.25 kg/m² = 37.5 kg ÷ 25 kg = 2 sacos (no 24).
        fin = rinde(turno_con_pagina(), area=30)
        assert fin["messages"] == ["Para 30 m² necesitas 2, según la guía de Retex:"] and fin["despues"] == []
        assert fin["cards"][0]["cantidad_sugerida"] == 2 and not fin["handoff"]
        assert NB["rendimiento"](t_nb, "SLTX-25", "doc-1", 2, cita_pdf, area=30)["messages"] == fin["messages"]
        # Un área que el cliente no escribió, o que solo sale en el botón «Calcular este»: error.
        assert "never wrote" in rechazado(turno_con_pagina("¿cuánto rinde?"), area=30)
        assert "never wrote" in rechazado(turno_con_pagina("Calcular: SELLOTEX GRIS SACO 25 KG"), area=25)

        # La página leída en un turno anterior (del historial) también cuenta; la url sale del id.
        historial = [
            {"role": "user", "content": "¿cuánto rinde el sellotex?"},
            {"role": "assistant", "content": [_uso("f1", "consultar_fichas", query="sellotex rendimiento")]},
            {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "f1", "is_error": False, "content": json.dumps(
                [{k: _PAGINA_FICHA[k] for k in ("documento_id", "marca", "titulo", "pagina", "texto")}])}]},
            {"role": "assistant", "content": [{"type": "text", "text": "Esto dice la guía de Retex sobre cuánto rinde:"}]},
            {"role": "user", "content": "son 50 m2"},
        ]
        previo = agent.nuevo_turno(historial)
        fin = rinde(previo, area=50)
        assert fin["cards"][0]["cantidad_sugerida"] == 3 and fin["guia"]["url"] == "/public/documentos/doc-1.pdf#page=2"
        assert NB["nuevo_turno"](historial)["fichas_previas"] == previo["fichas_previas"]

        # Candados de la cita: de otra variante (la página nombra el GRIS, la cita es del BLANCO), sin
        # rendimiento (números sin m²), parafraseada, riesgosa, de una página no leída, o de otro producto.
        cita_blanco = "utilizando SELLOTEX BLANCO, a razón de 1 kg/m2 por capa"
        assert "another product" in rechazado(turno_con_pagina(), cita=cita_blanco, documento_id="doc-2", pagina=4)
        rechazado(turno_con_pagina(), cita="La superficie de concreto deberá estar libre de yeso, astillas, arena")
        rechazado(turno_con_pagina(), cita="El sellotex rinde un kilo por metro cuadrado")
        rechazado(turno_con_pagina(), cita="se podrá utilizar ácido muriático al 10% para limpiar la superficie")
        rechazado(agent.nuevo_turno())
        assert "another product" in rechazado(turno_con_pagina(), sku="GR-3")
        rechazado(turno_con_pagina(), sku="NO-EXISTE")
        # El BLANCO sí puede citar su frase; por capa y con las manos que dijo el cliente: 30 × 1 × 2 ÷ 25 = 3.
        fin = rinde(turno_con_pagina("son 30 m2 a 2 manos"), sku="SLTX-B", cita=cita_blanco, documento_id="doc-2",
                    pagina=4, area=30, manos=2)
        assert fin["messages"] == ["Para 30 m² a 2 mano(s) necesitas 3, según la guía de Retex:"]

        # Sin cuenta posible (el nombre no dice cuánto trae): la frase, y cuántos llevar lo dice el mostrador.
        st.catalog_by_sku["SLTX-25"] = {**st.catalog_by_sku["SLTX-25"], "name": "SELLOTEX GRIS SACO"}
        fin = rinde(turno_con_pagina(), area=30)
        assert fin["handoff"] and fin["despues"] == [agent.RENDIMIENTO["es"]["sin_cuenta"]]
        assert fin["cards"][0]["cantidad_sugerida"] is None
        st.catalog_by_sku["SLTX-25"] = {**st.catalog_by_sku["SLTX-25"], "name": "SELLOTEX GRIS SACO 25 KG"}

        # Tercer rechazo en el turno: al vendedor (sin_dato), nunca se bloquea.
        turno = turno_con_pagina()
        rechazado(turno, cita="una frase que no está en la página")
        rechazado(turno, cita="otra frase que tampoco está en la página")
        fin = rinde(turno, cita="y una tercera que tampoco está ahí")
        assert fin["handoff"] and fin["messages"] == agent.VENDEDOR["es"]["sin_dato"]
    finally:
        restaurar()
        restaurar_nb()
        NB["store_documentos"] = documentos_nb


def test_loop_rendimiento():
    """El flujo completo en el loop: lee la guía, el saludo se rechaza, busca y da el rendimiento
    (con la pregunta del área abajo de la tarjeta); en el siguiente turno el cliente da el área y el
    código calcula, con la página del turno anterior, sin volver a leer la guía."""
    st = _fake_store(_catalogo_con_sellotex())
    st.documentos = [{"id": "doc-1", "marca": "Retex", "titulo": "Humedades y Salitre"}]
    cita = "Aplicar como capa base una mano de SELLOTEX GRIS, a razón de 1-1.25 kg/m2"
    rinde = dict(sku="SLTX-25", documento_id="doc-1", pagina=2, cita=cita)
    restaurar = _revisor_falso()
    try:
        final, llamadas = _correr_turno(st, "¿cuánto rinde el sellotex?", [
            ("tool_use", [_uso("f1", "consultar_fichas", query="sellotex rendimiento")]),
            ("tool_use", [_uso("r1", "responder", motivo="saludo")]),
            ("tool_use", [_uso("s1", "search_catalog", queries=["sellotex"])]),
            ("tool_use", [_uso("r2", "rendimiento", **rinde)]),
        ], buscar_fichas=_buscar_fichas_falso(_PAGINA_FICHA))
        assert len(llamadas) == 4 and final["messages"] == ["Esto dice la guía de Retex sobre cuánto rinde:"]
        assert final["despues"] == ["¿Cuántos metros cuadrados necesitas cubrir?"] and final["guia"]["citas"] == [cita]
        assert "¿Cuántos metros cuadrados" in final["historial"][-1]["content"][0]["text"]

        final, llamadas = _correr_turno(st, "son 30 m2", [
            ("tool_use", [_uso("r3", "rendimiento", area=30, **rinde)]),
        ], historial=final["historial"], buscar_fichas=_buscar_fichas_falso(_PAGINA_FICHA))
        assert len(llamadas) == 1 and final["messages"] == ["Para 30 m² necesitas 2, según la guía de Retex:"]
        assert final["cards"][0]["cantidad_sugerida"] == 2
    finally:
        restaurar()


def test_preguntar_cantidad_candados():
    """preguntar_cantidad: (1) el producto se buscó, en este turno o en uno anterior -- con «Calcular
    este» se buscó en el turno anterior; (2) si en el turno se leyó la ficha del producto que pide el
    cliente, se rechaza: la medida la pide `rendimiento`, solo si la ficha trae el dato (en vivo, con
    KLEB, el cliente midió y luego le dijeron que la ficha no traía el rendimiento)."""
    st = _fake_store(_catalogo_con_sellotex())
    st.documentos = [{"id": "doc-1", "marca": "Retex", "titulo": "Humedades y Salitre", "productos": ["SELLOTEX"]}]
    m2 = ["¿Cuántos metros cuadrados necesitas cubrir?"]
    anterior = [
        {"role": "user", "content": "¿cuánto rinde el sellotex?"},
        {"role": "assistant", "content": [_uso("s1", "search_catalog", queries=["sellotex"])]},
        {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "s1", "is_error": False, "content": "[]"}]},
        {"role": "assistant", "content": [{"type": "text", "text": "¿Cuál de estos es?"}]},
    ]
    restaurar = _con_catalogo_nb(st.catalog)
    documentos_nb, NB["store_documentos"] = NB["store_documentos"], st.documentos
    try:
        def pregunta(turno):
            fin = agent.preguntar_cantidad(st, turno, "metros_cuadrados")["messages"]
            assert NB["preguntar_cantidad"](turno, "metros_cuadrados")["messages"] == fin
            return fin

        def rechazada(turno):
            for pregunta_ in (lambda: agent.preguntar_cantidad(st, turno, "metros_cuadrados"),
                              lambda: NB["preguntar_cantidad"](turno, "metros_cuadrados")):
                try:
                    pregunta_()
                    raise AssertionError("preguntó la medida")
                except ValueError as e:
                    msg = str(e)
            return msg

        # Sin buscar en ninguna parte: error. Con la búsqueda en un turno anterior: pasa.
        assert "search_catalog" in rechazada(agent.nuevo_turno([{"role": "user", "content": "son 20 m2"}]))
        clic = anterior + [{"role": "user", "content": "Calcular: SELLOTEX GRIS SACO 25 KG"}]
        assert pregunta(agent.nuevo_turno(clic)) == m2
        # Leyó la ficha del producto que pide (SELLOTEX está en la página): error, que lo pida rendimiento.
        turno = agent.nuevo_turno(clic)
        turno["consulto_fichas"], turno["fichas"] = True, [_PAGINA_FICHA]
        assert "rendimiento" in rechazada(turno)
        # Leyó fichas, pero ninguna nombra lo que pide (una pintura sin guía): pasa.
        pintura = agent.nuevo_turno(anterior + [{"role": "user", "content": "Calcular: PINTURA GRIS MODELO 3"}])
        pintura["consulto_fichas"], pintura["fichas"] = True, [_PAGINA_FICHA]
        assert pregunta(pintura) == m2
    finally:
        restaurar()
        NB["store_documentos"] = documentos_nb

def test_costos():
    """Costo por conversación: el USD de una llamada a Claude (tokens, caché de 5 min y 1 h,
    web_search) y que solo se anota dentro de un turno del chat."""
    usage = SimpleNamespace(
        input_tokens=1_000, output_tokens=200, cache_read_input_tokens=10_000,
        cache_creation_input_tokens=3_000,
        cache_creation=SimpleNamespace(ephemeral_5m_input_tokens=2_000, ephemeral_1h_input_tokens=1_000),
        server_tool_use=SimpleNamespace(web_search_requests=2),
    )
    costos.claude("claude-haiku-4-5", usage)  # fuera de un turno: no truena ni guarda nada
    filas = []
    costos.TURNO.set(filas)
    try:
        costos.claude("claude-haiku-4-5", usage)
        # sin desglose del caché (SDK viejo) y sin server_tool_use: todo lo escrito a 5 min
        costos.claude("claude-haiku-4-5", SimpleNamespace(input_tokens=0, output_tokens=0,
                      cache_read_input_tokens=None, cache_creation_input_tokens=1_000_000))
        costos.anotar("serpapi", costos.SERPAPI)
        costos.claude("claude-sonnet-5", usage)  # lee fichas (MODELO_FICHAS): tokens al doble que Haiku
    finally:
        costos.TURNO.set(None)
    # 1000*1 + 200*5 + 10000*0.1 + 2000*1.25 + 1000*2 = 7500 -> $0.0075, + 2 búsquedas web a $0.01
    assert abs(filas[0]["usd"] - 0.0275) < 1e-9, filas[0]
    assert filas[0]["detalle"]["web_search"] == 2
    assert abs(filas[1]["usd"] - 1.25) < 1e-9, filas[1]
    assert abs(filas[3]["usd"] - (0.0075 * 2 + 0.02)) < 1e-9, filas[3]
    assert filas[3]["detalle"]["modelo"] == "claude-sonnet-5"
    assert [f["proveedor"] for f in filas] == ["claude", "claude", "serpapi", "claude"]
    # Un modelo sin precio se cobraría como Haiku 4.5 (10x de más con Haiku 5.5) sin tronar.
    assert {agent.model, agent.RESPALDO_RECHAZO, agent.MODELO_FICHAS} <= set(costos.CLAUDE)


def test_estadisticas():
    """/superadmin/estadisticas: el embudo por sesión. Escaneo sin mensaje = no se quedó; compró =
    orden completada; el ticket de los que no compraron usa su orden sin completar o, si nunca la
    mandaron, lo que traían en el carrito."""
    import admin_routes

    def ses(escaneo=True, escribio=True, vendedor=False, carrito=False, comprado=None, pedido=None, valor=None):
        return dict(escaneo=escaneo, escribio=escribio, vendedor=vendedor, carrito=carrito,
                    comprado=comprado, pedido=pedido, valor=valor)

    r = admin_routes.resumir([
        ses(escribio=False),                                     # escaneó y se fue
        ses(vendedor=True),                                      # mandado con el vendedor
        ses(carrito=True, comprado=300.0),                       # compró
        ses(carrito=True, comprado=100.0, pedido=50.0),          # compró (otra orden sin completar no cuenta)
        ses(carrito=True, valor=80.0),                           # carrito sin mandar
        ses(carrito=True, pedido=40.0, valor=999.0),             # mandó la orden, la tienda no la completó
        ses(escaneo=False, carrito=True, valor=None),            # de antes del escaneo; vació el carrito
    ])
    assert r == {"escanearon": 6, "se_quedaron": 5, "no_se_quedaron": 1, "vendedor": 1,
                 "carrito": 5, "compraron": 2, "no_compraron": 3,
                 "ticket_compraron": 200.0, "ticket_no_compraron": 40.0}, r
    vacio = admin_routes.resumir([])
    assert vacio["ticket_compraron"] is None and vacio["ticket_no_compraron"] is None


def test_chat_html_traducido():
    """chat.html en inglés (lang de /public/config): cada t("...") y cada estado que manda el
    backend tiene su traducción en EN. Uno que falte sale en español en una tienda en inglés."""
    import re
    import agent

    html = (Path(__file__).parent / "dashboard/public/chat.html").read_text(encoding="utf-8")
    bloque = html.split("const EN = {", 1)[1].split("\n  };", 1)[0]
    en = set(re.findall(r'^\s*"((?:[^"\\]|\\.)*)":\s*"', bloque, re.M))
    usadas = set(re.findall(r'\bt\("((?:[^"\\]|\\.)*)"', html))
    assert len(usadas) > 100, len(usadas)
    assert not usadas - en, sorted(usadas - en)
    estados = set(agent.STATUS_LABELS.values()) | {"Espera, sigo con lo anterior…"}
    assert not estados - en, sorted(estados - en)


def test_prototipo_americas():
    """Pedidos sin precio (tenants.sin_precios, 031): el precio no sale hacia el chat ni hacia el
    modelo, un envío se acepta sin tarjeta y queda por acordar, y el pedido no trae montos. Apagado,
    el prompt de la tienda queda igual byte por byte (caché)."""
    import asyncio
    from dataclasses import replace
    from fastapi import HTTPException
    import db, coupons_routes, orders_routes, server

    cfg = {"pickup_mode": "elige", "pickup_stores": [{"id": "A", "name": "Centro"}], "pickup_days": [0, 1],
           "shipping": True, "shipping_cost": 99.0, "free_shipping_from": 1000.0, "shipping_days": [2, 5],
           "shipping_coverage": "", "contact_phone": "", "hours": "", "privacy_url": "", "token": "t", "conv_limit": None}
    tienda = _fake_store()
    sucursal = replace(tienda, sin_precios=True)
    en_linea_con = replace(tienda, channel="online", online=cfg)
    en_linea = replace(en_linea_con, sin_precios=True)

    # El prompt: apagado no cambia; prendido no dice costos, plazos ni pago con tarjeta.
    assert agent._SIN_PRECIOS_PROMPT not in agent.build_system_store(tienda)
    assert agent._SIN_PRECIOS_PROMPT not in agent.build_system_store(en_linea_con)
    assert "$99" in agent.build_system_store(en_linea_con)
    prompt = agent.build_system_store(en_linea)
    assert agent._SIN_PRECIOS_PROMPT in prompt and "$" not in prompt and "by card" not in prompt
    assert agent._SIN_PRECIOS_PROMPT in agent.build_system_store(sucursal)

    # El modelo y la tarjeta no reciben el precio; apagado, sí.
    for store, con_precio in ((tienda, True), (sucursal, False), (en_linea, False)):
        grupos = agent.search_catalog_queries(store, ["pintura"])
        productos = [p for g in grupos for p in g["productos"]]
        assert productos and all(("price" in p) == con_precio for p in productos)
        tarjeta = asyncio.run(agent.show_product_card(store, productos[0]["sku"], "Sirve para esto."))
        assert (tarjeta["precio"] is not None) == con_precio

    # responder(orden) sin montos, según en qué va el pedido.
    async def orden(status, payment="acordar"):
        return {"number": 7, "total": 500, "payment": payment, "status": status, "fulfillment": "envio", "paid": False}
    for status in ("pending", "taken", "completed", "cancelled"):
        async def buscar(s=status):
            return await orden(s)
        texto = asyncio.run(agent.responder(en_linea, "orden", buscar_orden=buscar))["messages"][0]
        assert "#7" in texto and "$" not in texto and "500" not in texto, texto
    async def en_mostrador():
        return await orden("pending", "mostrador")
    texto = asyncio.run(agent.responder(sucursal, "orden", buscar_orden=en_mostrador))["messages"][0]
    assert "mostrador" in texto and "$" not in texto, texto

    # /public/config no manda montos ni plazos.
    publico = server._online_publico(en_linea.online, True)
    assert not {"shipping_cost", "free_shipping_from", "pickup_days", "shipping_days"} & set(publico)
    assert publico["shipping"] is True and "shipping_cost" in server._online_publico(cfg)

    # La orden: envío sin tarjeta, sin costo ni fecha, y el chat no recibe montos.
    cliente = {"nombre": "Ana", "telefono": "6141234567", "correo": "ana@x.mx"}
    casa = {"recibe": "Ana", "calle": "Juárez", "num_ext": "10", "colonia": "Centro", "cp": "31000",
            "municipio": "Chihuahua", "estado": "Chihuahua"}
    sku = tienda.catalog[0]["sku"]
    pedido = orders_routes.OrderIn(token="t", items=[{"sku": sku, "qty": 2}], fulfillment="envio", customer=cliente, shipping=casa)
    guardado = {}

    async def load(token):
        return actual, False

    async def create(store_id, session_id, lines, total, coupon=None, discount=0.0, **kw):
        guardado.update(lines=lines, total=total, coupon=coupon, **kw)
        return {"id": "o1", "number": 7, "total": total, "discount": discount}

    viejos = db.load_store_by_token, db.create_order
    db.load_store_by_token, db.create_order = load, create
    try:
        actual = en_linea
        r = asyncio.run(orders_routes.create_order(pedido, None))
        assert r == {"id": "o1", "number": 7, "fulfillment": "envio"}, r
        assert guardado["payment"] == "acordar" and guardado["extra"]["shipping_cost"] == 0.0
        assert "eta_from" not in guardado["extra"] and guardado["lines"][0]["price"] == tienda.catalog[0]["price"]
        # Un cupón se ignora, y pagar con tarjeta no se puede.
        asyncio.run(orders_routes.create_order(pedido.model_copy(update={"coupon": "X"}), None))
        assert guardado["coupon"] is None
        for llamar, codigo in (
            (lambda: orders_routes.create_order(pedido.model_copy(update={"pago": "link"}), None), 409),
            (lambda: coupons_routes.check_coupon(coupons_routes.CouponCheckIn(token="t", code="X")), 403),
        ):
            try:
                asyncio.run(llamar())
                raise AssertionError("aceptó pago o cupón sin precios")
            except HTTPException as e:
                assert e.status_code == codigo, e.status_code
        # Sucursal: la orden sigue siendo de mostrador. Apagado, el envío sigue exigiendo tarjeta.
        actual = sucursal
        r = asyncio.run(orders_routes.create_order(orders_routes.OrderIn(token="t", items=[{"sku": sku, "qty": 1}]), None))
        assert guardado["payment"] == "mostrador" and "total" not in r
        actual = en_linea_con
        try:
            asyncio.run(orders_routes.create_order(pedido, None))
            raise AssertionError("apagado, aceptó un envío sin tarjeta")
        except HTTPException as e:
            assert e.status_code == 422
    finally:
        db.load_store_by_token, db.create_order = viejos

    # Un producto sin precio entra con $0 solo con el interruptor.
    sin_precio = {"X": {"name": "Sin precio", "price": None}}
    item = [orders_routes.OrderItemIn(sku="X", qty=1)]
    assert orders_routes.build_lines(sin_precio, item, True)[0]["price"] == 0.0
    try:
        orders_routes.build_lines(sin_precio, item)
        raise AssertionError("aceptó un producto sin precio")
    except ValueError:
        pass

    # El recordatorio: los tiempos acordados, en la regla única. La regla en sí se probó contra Postgres.
    assert orders_routes.RECORDATORIO_MIN == 30 and orders_routes.REPETIR_HORAS == 2
    assert "interval '30 minutes'" in orders_routes._RECORDAR and "interval '2 hours'" in orders_routes._RECORDAR
    assert orders_routes._RECORDAR in orders_routes._ORDER_COLS

    # Excel: cancelada, con motivo. Solo se cancela con un motivo de la lista.
    from datetime import datetime, timezone
    fila = orders_routes._filas_excel([{
        "number": 7, "created_at": datetime(2026, 11, 5, tzinfo=timezone.utc), "fulfillment": "envio", "store_name": "En línea",
        "paid_at": None, "status": "cancelled", "payment": "acordar", "cancel_reason": "Por el precio", "needs_invoice": False,
        "customer": cliente, "shipping": casa, "lines": [], "total": 0, "shipping_cost": 0, "discount": 0,
        "eta_from": None, "eta_to": None,
    }], "America/Chihuahua")[0]
    assert fila[4:7] == ["Por acordar", "Cancelada", "Por el precio"] and len(fila) == len(orders_routes.COLUMNAS_EXCEL)
    orders_routes.CancelIn(motivo="Otro")
    try:
        orders_routes.CancelIn(motivo="Lo que sea")
        raise AssertionError("aceptó un motivo que no está en la lista")
    except ValueError:
        pass


if __name__ == "__main__":
    test_chat_html_traducido()
    test_catalogo()
    test_search_catalog()
    test_search_catalog_queries()
    test_cache_del_historial()
    test_orden_de_tools()
    test_show_product_card()
    test_guardar_ficha()
    test_cantidad_sin_calculate_se_rechaza()
    test_primera_busqueda_exige_otro_nombre()
    test_con_imagenes_viejas()
    test_calculate()
    test_loop_despacha_el_tool()
    test_loop_retoma_pause_turn()
    test_loop_no_se_cuelga_sin_end_turn()
    test_loop_devuelve_el_error_del_tool()
    test_barrido_respeta_sesion_activa()
    test_lock_serializa()
    test_error_no_corrompe_historial()
    test_handoff()
    test_responder_stream_arma_content_con_imagen()
    test_dos_stores_responden_de_su_propio_catalogo()
    test_eventos_se_registran()
    test_parse_catalog_reporta_warnings()
    test_brand_url_templates_rellena_manual_url()
    test_search_product_image_sin_key()
    test_imagen_lenta_se_guarda_despues()
    test_store_description()
    test_en_linea()
    test_campanas()
    test_special_request()
    test_cards_cierran_el_turno()
    test_diferencias_con_medidas()
    test_preguntar_valida_contra_el_catalogo()
    test_tipo_antes_que_medida()
    test_preguntar_cierra_el_turno()
    test_responder_orden()
    test_recortar_historial()
    test_quoting_no_toca_al_asistente()
    test_quoting_line_toma_precio_del_catalogo()
    test_quoting_totales()
    test_orden_toma_precio_del_catalogo()
    test_limpiar_paginas()
    test_extraer_paginas()
    test_extraer_justificado_y_tablas()
    test_extraer_texto_dentro_de_figura()
    test_fichas_en_prompt_de_tienda()
    test_busqueda_hibrida()
    test_consultar_fichas()
    test_mandar_a_vendedor_con_ficha()
    test_diagnostico_revisa_fichas_primero()
    test_tarjetas_de_la_ficha()
    test_preguntar_guia()
    test_aviso_de_producto()
    test_ticket_de_subida()
    test_candados_garantia_y_precio()
    test_respaldo_con_ficha()
    test_loop_con_ficha()
    test_aviso_de_productos_en_la_pagina()
    test_tope_de_busquedas_con_fichas()
    test_fichas_con_sonnet()
    test_rechazo_repite_con_haiku_4_5()
    test_saludo_despues_de_buscar()
    test_aviso_de_tarjeta()
    test_elegir_producto()
    test_cuantos()
    test_rendimiento()
    test_loop_rendimiento()
    test_preguntar_cantidad_candados()
    test_costos()
    test_estadisticas()
    test_pago_con_tarjeta_por_tienda()
    test_sin_pedidos()
    test_factura()
    test_factura_no_llega_a_claude()
    test_tomar_con_operador()
    test_slogan()
    test_texto_de_bienvenida()
    test_texto_de_bienvenida_en_linea()
    test_fotos_revisadas()
    test_prototipo_americas()
    print("todo OK")
