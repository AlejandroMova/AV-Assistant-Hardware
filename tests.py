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
from pathlib import Path
from types import SimpleNamespace

import anthropic
import httpx

AQUI = Path(__file__).parent
os.chdir(AQUI)  # load_catalog("catalog.csv") y load_dotenv() son relativos

import agent  # noqa: E402 — el cerebro (M2 lo separó de server.py)
import db  # noqa: E402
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
    marcas = (sum("cache_control" in b for b in kw["system"])
              + sum("cache_control" in t for t in kw["tools"]) + 1)
    assert marcas <= 4, f"{marcas} marcas de caché: la API regresa 400 con más de 4"


def test_orden_de_tools():
    """chat() le pone cache_control al último tool: ese tiene que ser el custom,
    no el server tool. Si alguien reordena TOOLS, truena aquí y no en producción."""
    assert NB["TOOLS"][-1] is NB["search_catalog_queries_schema"]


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

    sin_calc, cards, _ = asyncio.run(agent._run_tools(tarjeta(cantidad_sugerida=2), funcs))
    assert sin_calc[0]["is_error"] and "calculate" in sin_calc[0]["content"] and not cards

    con_calc, cards, _ = asyncio.run(agent._run_tools(tarjeta(cantidad_sugerida=2), funcs, {"calculate"}))
    assert not con_calc[0]["is_error"] and cards[0]["cantidad_sugerida"] == 2

    sin_cantidad, cards, _ = asyncio.run(agent._run_tools(tarjeta(), funcs))
    assert not sin_cantidad[0]["is_error"] and len(cards) == 1

    # El número lo dijo el cliente ("10 sacos"): no hay cuenta que hacer, pasa sin calculate.
    dicho, cards, _ = asyncio.run(agent._run_tools(tarjeta(cantidad_sugerida=10), funcs,
                                                   texto_usuario="necesito 10 sacos de cemento"))
    assert not dicho[0]["is_error"] and cards[0]["cantidad_sugerida"] == 10
    otro, _, _ = asyncio.run(agent._run_tools(tarjeta(cantidad_sugerida=4), funcs,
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
        results, _, eventos = asyncio.run(agent._run_tools(bloque, funcs, usadas))
        return results[0], eventos

    for sin_otro in (["placa aislante"], ["placa aislante", "aislante"], ["Pintura", "pintúras"]):
        resultado, eventos = buscar(sin_otro)
        assert resultado["is_error"] and "otro nombre" in resultado["content"], sin_otro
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
    assert resultado["is_error"] and "otro nombre" in resultado["content"]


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
    """tool_use -> corre search_catalog -> manda tool_result -> vuelve a llamar."""
    guion = [
        SimpleNamespace(stop_reason="tool_use", content=[
            SimpleNamespace(type="tool_use", id="t1", name="search_catalog",
                            input={"queries": ["pintura impermeable", "impermeabilizante"]})]),
        SimpleNamespace(stop_reason="end_turn", content=[
            SimpleNamespace(type="text", text="Pasillo de pintura.")]),
    ]

    def correr(vistos):
        messages = []
        NB["add_user_message"](messages, "¿tienen pintura impermeable?")
        assert NB["run_conversation"](messages) == "Pasillo de pintura."
        return messages, vistos

    messages, vistos = _con_chat_falso(guion, correr)

    # user, assistant(tool_use), user(tool_result), assistant(texto)
    assert len(messages) == 4, len(messages)
    resultado = messages[2]["content"][0]
    assert resultado["type"] == "tool_result" and resultado["tool_use_id"] == "t1"
    assert not resultado["is_error"]
    assert "PT-2001" in resultado["content"]  # el catálogo real entró al tool_result
    assert vistos == [1, 3]  # el historial creció entre llamadas


def test_loop_retoma_pause_turn():
    """El server tool pausó a media investigación: se reenvía el historial tal cual,
    SIN meter turno de usuario. Un 'continúa' arrancaría de cero y tiraría el trabajo."""
    guion = [
        SimpleNamespace(stop_reason="pause_turn", content=[
            SimpleNamespace(type="text", text="")]),
        SimpleNamespace(stop_reason="end_turn", content=[
            SimpleNamespace(type="text", text="Taquete de expansión, pasillo 7.")]),
    ]

    def correr(vistos):
        messages = []
        NB["add_user_message"](messages, "¿cómo cuelgo 20 kg en concreto?")
        assert NB["run_conversation"](messages) == "Taquete de expansión, pasillo 7."
        return messages, vistos

    messages, vistos = _con_chat_falso(guion, correr)

    assert [m["role"] for m in messages] == ["user", "assistant", "assistant"]
    assert vistos == [1, 2]  # la 2a llamada llevó el turno pausado, no uno nuevo


def test_loop_no_se_cuelga_sin_end_turn():
    """max_tokens / refusal / stop_sequence terminan igual que end_turn.
    Cortar por == 'end_turn' dejaría el loop girando hasta agotar max_turns."""
    guion = [
        SimpleNamespace(stop_reason="max_tokens", content=[
            SimpleNamespace(type="text", text="El taquete que necesitas es de")]),
    ]

    def correr(vistos):
        messages = []
        NB["add_user_message"](messages, "¿qué taquete uso?")
        return NB["run_conversation"](messages), vistos

    texto, vistos = _con_chat_falso(guion, correr)

    assert texto == "El taquete que necesitas es de"
    assert vistos == [1]  # una sola llamada: salió de inmediato


def test_loop_devuelve_el_error_del_tool():
    """Un tool que truena regresa is_error a Claude en vez de levantar la excepción:
    puede reintentar con otra query en vez de tronarle la conversación al cliente."""
    guion = [
        SimpleNamespace(stop_reason="tool_use", content=[
            SimpleNamespace(type="tool_use", id="t1", name="tool_que_no_existe",
                            input={"query": "lo que sea"})]),
        SimpleNamespace(stop_reason="end_turn", content=[
            SimpleNamespace(type="text", text="Perdón, no encontré eso.")]),
    ]

    def correr(vistos):
        messages = []
        NB["add_user_message"](messages, "algo")
        assert NB["run_conversation"](messages) == "Perdón, no encontré eso."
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
    """<handoff/> (ver <simple_or_complex>): el cliente nunca ve la etiqueta, los
    chips se van aunque el modelo los escriba, y queda un evento `handoff` con
    el mensaje del cliente para la analítica."""
    st = _fake_store()
    vistos = []

    async def log_event(kind, query=None, results_count=None, skus=None):
        vistos.append((kind, query))

    texto = ("<msg_1>Para eso te conviene hablar con un vendedor.</msg_1>\n<handoff />"
             "<suggested_1>Ok</suggested_1>")

    async def fake_una_llamada(messages, store, modelo=None):
        yield SimpleNamespace(stop_reason="end_turn", content=[SimpleNamespace(type="text", text=texto)],
                              model_dump=lambda **kw: {"content": [{"type": "text", "text": texto}]})

    async def run(pregunta):
        final = None
        async for paso in agent.responder_stream([], pregunta, st, log_event):
            if not isinstance(paso, str):
                final = paso
        return final

    real = agent._una_llamada
    agent._una_llamada = fake_una_llamada
    try:
        final = asyncio.run(run("tengo humedad"))
    finally:
        agent._una_llamada = real

    assert final["messages"] == ["Para eso te conviene hablar con un vendedor."], final["messages"]
    assert final["suggestions"] == []
    assert ("handoff", "tengo humedad") in vistos
    assert "<handoff/>" in agent.SYSTEM_GENERIC and "<handoff/>" in NB["SYSTEM_GENERIC"]

    # sin la etiqueta, no hay evento
    texto = "<msg_1>Está en el pasillo 1.</msg_1>"
    vistos.clear()
    agent._una_llamada = fake_una_llamada
    try:
        asyncio.run(run("¿tienen brochas?"))
    finally:
        agent._una_llamada = real
    assert not any(k == "handoff" for k, _ in vistos)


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
    assert system[-1]["cache_control"] == {"type": "ephemeral"}

    assert "store_special_request" in NB, "main.ipynb no espejó store_special_request"
    assert "SYSTEM_SPECIAL_REQUEST" in NB, "main.ipynb no espejó el bloque <special_client_request>"


def test_split_reply():
    """Venta por problema — split_reply() separa las burbujas <msg_n> y los
    chips <suggested_n> del texto del modelo, y no se cuelga con un tag roto a
    media escritura (max_tokens cortando el mensaje). Camino web, no cerebro
    (ver CLAUDE.md): solo se verifica que el PROMPT (SYSTEM_GENERIC) sí esté
    espejado en el notebook."""
    mensajes, chips = agent.split_reply(
        "<msg_1>Checa el aireador.</msg_1><msg_2>Puede ser la válvula.</msg_2>"
        "<suggested_1>Es de baño</suggested_1>"
        "<suggested_2>Ya lo limpié</suggested_2><suggested_3>Muéstrame llaves</suggested_3>"
    )
    assert mensajes == ["Checa el aireador.", "Puede ser la válvula."]
    assert chips == ["Es de baño", "Ya lo limpié", "Muéstrame llaves"]

    # Un chip por tipo que nombra la pregunta (hasta 4) + "No estoy seguro / otro": pasan 5,
    # un sexto se corta.
    seis = "".join(f"<suggested_{i}>c{i}</suggested_{i}>" for i in range(1, 7))
    _, chips = agent.split_reply("<msg_1>¿Cuál buscas?</msg_1>" + seis)
    assert chips == ["c1", "c2", "c3", "c4", "c5"] and agent.MAX_CHIPS == 5

    # Sin <msg_n> (no debería pasar, pero por si acaso): todo el texto se manda
    # como un solo mensaje en vez de perderse.
    assert agent.split_reply("Hola") == (["Hola"], [])

    # Tag roto a media escritura (max_tokens cortó ahí) — se tira la cola en
    # vez de mostrarle el tag literal al cliente.
    assert agent.split_reply("<msg_1>Hola</msg_1><msg_2>corta") == (["Hola"], [])
    assert agent.split_reply("<msg_1>Hola</msg_1><suggested_1>corta") == (["Hola"], [])

    # Espejo: el notebook lleva las mismas instrucciones de <msg_n>/<suggested_n>.
    assert "<msg_1>" in agent.SYSTEM_GENERIC and "<suggested_1>" in agent.SYSTEM_GENERIC
    assert "<msg_1>" in NB["SYSTEM_GENERIC"], "main.ipynb no espejó las burbujas <msg_n>"
    assert "<suggested_1>" in NB["SYSTEM_GENERIC"], "main.ipynb no espejó los mensajes sugeridos"


def test_texto_de_todas_las_vueltas():
    """Bug real: el modelo escribió su texto y pidió show_product_card en el
    MISMO mensaje, y el loop solo tomaba el texto de la última vuelta — llegaban
    las cards sin nada arriba. Ahora cuentan los <msg_n> de todas las vueltas."""
    st = _fake_store()
    sku = st.catalog[0]["sku"]
    vuelta1 = [
        {"type": "text", "text": "déjame buscar<msg_1>Tenemos esta pintura.</msg_1>"
                                 "<msg_2>Está en el pasillo 3.</msg_2>"},
        {"type": "tool_use", "id": "t1", "name": "show_product_card",
         "input": {"sku": sku, "texto": "Para interiores"}},
    ]
    vuelta2 = [{"type": "text", "text": "<suggested_1>Quiero otra marca</suggested_1>"}]
    guion = [("tool_use", vuelta1), ("end_turn", vuelta2)]

    def _ns(bloque):
        return SimpleNamespace(**bloque)

    async def fake_una_llamada(messages, store, modelo=None):
        stop, bloques = guion.pop(0)
        yield SimpleNamespace(stop_reason=stop, content=[_ns(b) for b in bloques],
                              model_dump=lambda **kw: {"content": bloques})

    async def run():
        final = None
        async for paso in agent.responder_stream([], "techo dañado", st):
            if not isinstance(paso, str):
                final = paso
        return final

    real = agent._una_llamada
    agent._una_llamada = fake_una_llamada
    try:
        final = asyncio.run(run())
    finally:
        agent._una_llamada = real

    # el texto de la vuelta 1 llega; el texto suelto ("déjame buscar") no
    assert final["messages"] == ["Tenemos esta pintura.", "Está en el pasillo 3."], final["messages"]
    # Con cards, los chips son fijos (CHIPS_CON_TARJETAS) — el chip que el
    # modelo escribió en la vuelta 2 ("Quiero otra marca") se descarta.
    assert final["suggestions"] == agent.CHIPS_CON_TARJETAS["es"]
    assert [c["sku"] for c in final["cards"]] == [sku]

    # Bug real: con persist_image cableado (como en server.py), tool_funcs pasaba
    # el callback por posición y caía en el primer parámetro opcional nuevo
    # -> TODA card se desalineaba. Todo por nombre lo evita.
    vistos = []
    async def guardar(sku, url):
        vistos.append(url)
    funcs = agent.tool_funcs(st, persist_image=guardar)
    tarjeta = asyncio.run(funcs["show_product_card"](sku=sku, texto="alternativa", cantidad_sugerida=2))
    assert tarjeta["texto"] == "alternativa" and tarjeta["cantidad_sugerida"] == 2

    # fallback de siempre: sin <msg_n> en ninguna vuelta, el texto de la última va entero
    assert agent.juntar_vueltas(["", "Hola"]) == (["Hola"], [])

    # reintento tras un tool con error: el modelo reescribe la misma burbuja -> sale una vez
    assert agent.juntar_vueltas(["<msg_1>Tenemos cemento.</msg_1>", "<msg_1>Tenemos cemento.</msg_1>",
                                 "<msg_1>Agrega los 10 sacos.</msg_1>"])[0] == [
        "Tenemos cemento.", "Agrega los 10 sacos."]

    # notebook: run_conversation también junta el texto de todas las vueltas
    guion_nb = [
        SimpleNamespace(stop_reason="tool_use", content=[
            SimpleNamespace(type="text", text="Primero esto."),
            SimpleNamespace(type="tool_use", id="t1", name="search_catalog", input={"queries": ["pintura"]})]),
        SimpleNamespace(stop_reason="end_turn", content=[SimpleNamespace(type="text", text="Y esto.")]),
    ]

    def correr(vistos):
        messages = []
        NB["add_user_message"](messages, "¿tienen pintura?")
        return NB["run_conversation"](messages)

    assert _con_chat_falso(guion_nb, correr) == "Primero esto.\nY esto."


def test_chips_fijos_con_cards():
    """<suggested_replies>: con cards en pantalla el modelo no debe escribir
    <suggested_n> — pero si lo hace de todos modos (o manda un chip prohibido:
    "Listo, voy al mostrador"), responder_stream lo pisa con CHIPS_CON_TARJETAS.
    Sin cards, los chips del modelo sí pasan (son las preguntas de discovery,
    donde sí aportan)."""
    st = _fake_store()
    sku = st.catalog[0]["sku"]

    def _turno(bloques, stop="end_turn"):
        async def fake(messages, store, modelo=None):
            yield SimpleNamespace(stop_reason=stop, content=[SimpleNamespace(**b) for b in bloques],
                                  model_dump=lambda **kw: {"content": bloques})
        return fake

    async def correr(fake):
        real = agent._una_llamada
        agent._una_llamada = fake
        try:
            final = None
            async for paso in agent.responder_stream([], "hola", st):
                if not isinstance(paso, str):
                    final = paso
            return final
        finally:
            agent._una_llamada = real

    con_card = [
        {"type": "text", "text": "<msg_1>Aquí está.</msg_1>"
                                 "<suggested_1>Listo, voy al mostrador</suggested_1>"},
        {"type": "tool_use", "id": "t1", "name": "show_product_card",
         "input": {"sku": sku, "texto": "Ideal para esto"}},
    ]
    # tool_use -> una vuelta más con end_turn (sin más texto ni chips) para cerrar el turno
    guion = [con_card, [{"type": "text", "text": ""}]]
    stops = ["tool_use", "end_turn"]

    async def encadenado(messages, store, modelo=None):
        bloques, stop = guion.pop(0), stops.pop(0)
        yield SimpleNamespace(stop_reason=stop, content=[SimpleNamespace(**b) for b in bloques],
                              model_dump=lambda **kw: {"content": bloques})

    final = asyncio.run(correr(encadenado))
    assert final["cards"] and final["suggestions"] == agent.CHIPS_CON_TARJETAS["es"]

    sin_card = [{"type": "text", "text": "<msg_1>¿Es de baño o cocina?</msg_1>"
                                         "<suggested_1>Es para el baño</suggested_1>"
                                         "<suggested_2>Es para la cocina</suggested_2>"
                                         "<suggested_3>No estoy seguro / otro</suggested_3>"}]
    final = asyncio.run(correr(_turno(sin_card)))
    assert not final["cards"] and final["suggestions"] == ["Es para el baño", "Es para la cocina",
                                                           "No estoy seguro / otro"]


def _store_aislantes():
    fila = lambda sku, name: {"sku": sku, "name": name, "description": "", "category": "X", "brand": "",
                              "price": 10.0, "stock": 1, "unit": "PZ", "image": "", "manual_url": None}
    return _fake_store([
        fila("P1", "PLACA AISLANTE 1'' 1.22 X 2.44 12KG BAJA DENSIDAD"),
        fila("P2", "PLACA AISLANTE 1/2X1.22X2.44 ALTA DENSID"),
        fila("C1", "R-13 COLCHONETA AISLANTE 4\" X 1.83"),
        fila("T1", "AISLANTE PARA TUBO 1/2''"),
        fila("T2", "AISLANTE PARA TUBO 1''"),
        fila("K1", "CASETON POLIESTIRENO 10X50X60"),
        fila("M1", "PC WOODY PEGAMENTO EPOXICO P/MADERA"),
    ])


def test_candados_de_preguntas():
    """Candado 1 (_chips_descuadrados): cada chip es UNA opción de la pregunta y cada opción
    de la lista tiene chip. Candado 2 (_frases_inventadas): lo que dice que hay sale de los
    nombres de los resultados, con las palabras juntas en un mismo producto. Casos reales
    de la prueba en vivo con "placa aislante" (2026-09-26)."""
    st = _store_aislantes()
    otro = agent.CHIP_OTRO
    pregunta = ["¿Cuál buscas: placa aislante, colchoneta o aislante para tubo?"]

    assert agent._chips_descuadrados(pregunta, ["Placa aislante", "Colchoneta", "Aislante para tubo", otro]) == []
    # Chips en voz del cliente: "Es para el baño" es la opción "baño".
    assert agent._chips_descuadrados(["¿Es de baño o cocina?"], ["Es para el baño", "Es para la cocina", otro]) == []
    # "para pisos y cerámica" es UNA opción: la " y " no la parte.
    assert agent._chips_descuadrados(["Tenemos para madera y para pisos y cerámica."], ["Para pisos y cerámica", otro]) == []
    # Dos opciones en un chip.
    malos = agent._chips_descuadrados(['¿De qué grosor: de 1/2", 1" o 2"?'], ['De 1/2"', 'De 1" o 2"', otro])
    assert any('"De 1" o 2""' in m for m in malos), malos
    # Un chip que la pregunta no dice, y una opción sin chip.
    malos = agent._chips_descuadrados(pregunta, ["Placa aislante", "Placa rígida", otro])
    assert any('"Placa rígida"' in m for m in malos) and any('"colchoneta"' in m for m in malos), malos

    buscado = ["placa aislante", "poliestireno"]
    assert agent._frases_inventadas(["Tenemos placa aislante, colchoneta y aislante para tubo."], st, buscado) == []
    # Nombre abreviado del POS: "ALTA DENSID" es "alta densidad".
    assert agent._frases_inventadas(["Hay de baja y alta densidad en varios espesores."], st, buscado) == []
    # "poliestireno" sí salió en los resultados (casetón), pero no junto a "placa aislante".
    assert agent._frases_inventadas(["Tenemos placa aislante de poliestireno."], st, buscado) == ["Tenemos placa aislante de poliestireno"]
    # Dos tipos juntados en uno, y una palabra que ningún nombre dice ("rígida" no, "techo" sí
    # es del catálogo pero no de los resultados -- aquí solo cuenta la que es de producto).
    assert agent._frases_inventadas(["y también colchonetas aislantes para tubos"], st, buscado) == ["y también colchonetas aislantes para tubos"]


def test_candado_de_preguntas_reintenta():
    """responder_stream: una pregunta que no pasa los candados no se manda -- el modelo la
    reescribe una vez; el intento rechazado y el aviso no quedan en el historial. Si el
    segundo intento también falla, se manda (no se deja colgado al cliente)."""
    st = _store_aislantes()
    busca = [{"type": "tool_use", "id": "b1", "name": "search_catalog",
              "input": {"queries": ["placa aislante", "unicel"]}}]
    mala = [{"type": "text", "text": "<msg_1>Tenemos placa aislante de poliestireno.</msg_1>"
                                     "<msg_2>¿De qué grosor la quieres?</msg_2>"
                                     "<suggested_1>De 1 o 2 pulgadas</suggested_1>"
                                     "<suggested_2>No estoy seguro</suggested_2>"}]
    buena = [{"type": "text", "text": "<msg_1>¿Cuál buscas: placa aislante, colchoneta o aislante para tubo?</msg_1>"
                                      "<suggested_1>Placa aislante</suggested_1>"
                                      "<suggested_2>Colchoneta</suggested_2>"
                                      "<suggested_3>Aislante para tubo</suggested_3>"
                                      "<suggested_4>No estoy seguro / otro</suggested_4>"}]

    def correr(guion):
        stops = ["tool_use"] + ["end_turn"] * (len(guion) - 1)
        vistos, eventos = [], []

        async def fake(messages, store, modelo=None):
            vistos.append(len(messages))
            bloques, stop = guion.pop(0), stops.pop(0)
            yield SimpleNamespace(stop_reason=stop, content=[SimpleNamespace(**b) for b in bloques],
                                  model_dump=lambda **kw: {"content": bloques})

        async def log_event(kind, query=None, **kw):
            eventos.append(kind)

        async def run():
            final = None
            async for paso in agent.responder_stream([], "placa aislante", st, log_event):
                if not isinstance(paso, str):
                    final = paso
            return final

        real = agent._una_llamada
        agent._una_llamada = fake
        try:
            return asyncio.run(run()), vistos, eventos
        finally:
            agent._una_llamada = real

    final, vistos, eventos = correr([busca, mala, buena])
    assert len(vistos) == 3, "no reintentó"
    assert final["messages"] == ["¿Cuál buscas: placa aislante, colchoneta o aislante para tubo?"]
    assert final["suggestions"] == ["Placa aislante", "Colchoneta", "Aislante para tubo", agent.CHIP_OTRO]
    assert "candado_tenemos" in eventos and "candado_chips" in eventos
    historial = json.dumps(final["historial"], ensure_ascii=False)
    assert "poliestireno" not in historial and "System check" not in historial
    roles = [m["role"] for m in final["historial"]]
    assert all(a != b for a, b in zip(roles, roles[1:])), roles

    # Dos veces mal: se manda el segundo, con "No estoy seguro / otro" completo.
    final, vistos, _ = correr([busca, mala, json.loads(json.dumps(mala))])
    assert len(vistos) == 3, "reintentó más de una vez"
    assert final["messages"][0] == "Tenemos placa aislante de poliestireno."
    assert final["suggestions"][-1] == agent.CHIP_OTRO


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


if __name__ == "__main__":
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
    test_store_description()
    test_special_request()
    test_split_reply()
    test_texto_de_todas_las_vueltas()
    test_chips_fijos_con_cards()
    test_candados_de_preguntas()
    test_candado_de_preguntas_reintenta()
    test_quoting_no_toca_al_asistente()
    test_quoting_line_toma_precio_del_catalogo()
    test_quoting_totales()
    test_orden_toma_precio_del_catalogo()
    print("todo OK")
