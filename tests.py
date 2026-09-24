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


def test_orden_de_tools():
    """chat() le pone cache_control al último tool: ese tiene que ser el custom,
    no el server tool. Si alguien reordena TOOLS, truena aquí y no en producción."""
    assert NB["TOOLS"][-1] is NB["search_catalog_schema"]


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

    # paso/kit: sin llamar mostrar_pasos, una card es una alternativa —
    # paso None, kit False. El caso con paso real se prueba en
    # test_mostrar_pasos_y_paso, que necesita mostrar_pasos llamado antes.
    assert tarjeta["paso"] is None
    assert tarjeta["kit"] is False

    try:
        show_product_card("SKU-QUE-NO-EXISTE", "algo")
        assert False, "debió rechazar un sku que no está en el catálogo"
    except ValueError:
        pass

    schema = NB["show_product_card_schema"]
    assert schema["input_schema"]["required"] == ["sku", "texto"]


def test_mostrar_pasos_y_paso():
    """mostrar_pasos + `paso` en show_product_card: una lista de pasos por turno,
    y cada card apunta a un paso real de esa lista — si no, ValueError, igual que
    un sku que no existe (llega a Claude como is_error y lo corrige solo)."""
    mostrar_pasos = NB["mostrar_pasos"]
    show_product_card = NB["show_product_card"]
    sku = NB["CATALOG"][0]["sku"]

    try:
        assert NB["_PASOS_TURNO"] is None  # nada de un test anterior colándose aquí

        # sin mostrar_pasos, `paso` no vale
        try:
            show_product_card(sku, "algo", paso=1)
            assert False, "debió rechazar paso sin mostrar_pasos"
        except ValueError:
            pass

        tarjeta = mostrar_pasos(["Raspa lo suelto.", "Pinta con la brocha."])
        assert tarjeta == {"type": "pasos", "pasos": ["Raspa lo suelto.", "Pinta con la brocha."]}

        # una segunda lista en el mismo turno: error (el modelo debe usar la que ya mandó)
        try:
            mostrar_pasos(["Otra cosa."])
            assert False, "debió rechazar una segunda lista en el mismo turno"
        except ValueError:
            pass

        # paso fuera de rango
        try:
            show_product_card(sku, "algo", paso=3)
            assert False, "debió rechazar paso 3 con solo 2 pasos"
        except ValueError:
            pass

        # paso válido -> kit se deriva de paso, no es un parámetro aparte
        card = show_product_card(sku, "Para pintar", paso=2)
        assert card["paso"] == 2 and card["kit"] is True

        # sin paso sigue siendo una alternativa normal
        alterna = show_product_card(sku, "otra opción")
        assert alterna["paso"] is None and alterna["kit"] is False
    finally:
        NB["_PASOS_TURNO"] = None  # no contaminar los tests que corren después

    # límites de mostrar_pasos: muy pocos pasos, demasiados, uno muy largo
    for pasos in ([], ["uno"], ["x"] * 9):
        try:
            mostrar_pasos(pasos)
            assert False, f"debió rechazar {len(pasos)} pasos"
        except ValueError:
            pass
    try:
        mostrar_pasos(["a" * 161, "b"])
        assert False, "debió rechazar un paso de más de 160 caracteres"
    except ValueError:
        pass
    assert NB["_PASOS_TURNO"] is None  # ningún rechazo de arriba debió dejar estado a medias

    schema = NB["mostrar_pasos_schema"]
    assert schema["input_schema"]["required"] == ["pasos"]
    props = NB["show_product_card_schema"]["input_schema"]["properties"]
    assert "kit" not in props and "paso" in props
    assert NB["TOOLS"].index(NB["mostrar_pasos_schema"]) < NB["TOOLS"].index(NB["search_catalog_schema"])

    # agent.py (versión async/multi-store): mismo contrato, vía tool_funcs + turno.
    st = _fake_store()
    sku2 = st.catalog[0]["sku"]
    turno = {}
    funcs = agent.tool_funcs(st, turno=turno)
    try:
        asyncio.run(funcs["show_product_card"](sku=sku2, texto="algo", paso=1))
        assert False, "debió rechazar paso sin mostrar_pasos"
    except ValueError:
        pass
    assert funcs["mostrar_pasos"](["Uno.", "Dos.", "Tres."]) == {
        "type": "pasos", "pasos": ["Uno.", "Dos.", "Tres."],
    }
    assert turno["pasos"] == ["Uno.", "Dos.", "Tres."]
    try:
        funcs["mostrar_pasos"](["Otra vez."])
        assert False, "debió rechazar una segunda lista en el mismo turno"
    except ValueError:
        pass
    try:
        asyncio.run(funcs["show_product_card"](sku=sku2, texto="algo", paso=4))
        assert False, "debió rechazar paso 4 con solo 3 pasos"
    except ValueError:
        pass
    tarjeta = asyncio.run(funcs["show_product_card"](sku=sku2, texto="Paso 3", paso=3))
    assert tarjeta["paso"] == 3 and tarjeta["kit"] is True
    alterna = asyncio.run(funcs["show_product_card"](sku=sku2, texto="otra opción"))
    assert alterna["paso"] is None and alterna["kit"] is False

    turno2 = {}
    funcs2 = agent.tool_funcs(st, turno=turno2)
    for pasos in ([], ["uno"], ["x"] * 9):
        try:
            funcs2["mostrar_pasos"](pasos)
            assert False, f"debió rechazar {len(pasos)} pasos"
        except ValueError:
            pass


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
                  fuente="https://www.homedepot.com/reviews"),
             "dominio que no es la marca del producto (bug real: 'com' sin excluir hacía match)"),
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

    asyncio.run(run())

    # search_catalog: un valor de ficha también entra al match -- "texturizado"
    # no aparece en el nombre/categoría/marca del producto, solo en su ficha.
    encontrada = agent.search_catalog(st, "texturizado")
    assert any(r["sku"] == "PT-2001" for r in encontrada), "no encontró el producto por su ficha"
    tarjeta = next(r for r in encontrada if r["sku"] == "PT-2001")
    assert tarjeta["ficha"]["acabado"] == "mate texturizado"  # la ficha vuelve en el resultado

    schema = NB["guardar_ficha_schema"]
    assert schema["input_schema"]["required"] == ["sku", "clave", "valor", "fuente"]
    assert agent.TOOLS.index(agent.guardar_ficha_schema) < agent.TOOLS.index(agent.search_catalog_schema)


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
                            input={"query": "pintura impermeable"})]),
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
                                         input={"query": "pintura"})],
                model_dump=lambda **kw: {"content": [
                    {"type": "tool_use", "id": "t1", "name": "search_catalog",
                     "input": {"query": "pintura"}}]},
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

    assert [r["sku"] for r in call(a, "search_catalog", {"query": "martillo"})] == ["A-1"]
    assert call(a, "search_catalog", {"query": "taladro"}) == []
    assert [r["sku"] for r in call(b, "search_catalog", {"query": "taladro"})] == ["B-9"]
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
                                         input={"query": "pintura impermeable"})],
                model_dump=lambda **kw: {"content": [
                    {"type": "tool_use", "id": "t1", "name": "search_catalog",
                     "input": {"query": "pintura impermeable"}}]},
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
    esperado = agent.search_catalog(st, "pintura impermeable")

    assert vistos[0] == ("user_message", "¿tienen pintura?", None, None)
    kind, query, count, skus = vistos[1]
    assert kind == "search" and query == "pintura impermeable"
    assert count == len(esperado) and skus == [r["sku"] for r in esperado]
    assert vistos[2] == ("card_shown", None, None, ["PT-2001"])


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
    """Bug real: el modelo escribió los pasos y pidió show_product_card en el
    MISMO mensaje, y el loop solo tomaba el texto de la última vuelta — llegaban
    las cards sin nada arriba. Ahora cuentan los <msg_n> de todas las vueltas."""
    st = _fake_store()
    sku = st.catalog[0]["sku"]
    vuelta1 = [
        {"type": "text", "text": "déjame buscar<msg_1>Necesitas estas 2 cosas:</msg_1>"
                                 "<msg_2>1. Raspa.\n2. Pinta.</msg_2>"},
        {"type": "tool_use", "id": "t0", "name": "mostrar_pasos",
         "input": {"pasos": ["Raspa.", "Pinta."]}},
        {"type": "tool_use", "id": "t1", "name": "show_product_card",
         "input": {"sku": sku, "texto": "Paso 2 — para pintar", "paso": 2}},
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
    assert final["messages"] == ["Necesitas estas 2 cosas:", "1. Raspa.\n2. Pinta."], final["messages"]
    # Con cards, los chips son fijos (CHIPS_CON_TARJETAS) — el chip que el
    # modelo escribió en la vuelta 2 ("Quiero otra marca") se descarta.
    assert final["suggestions"] == agent.CHIPS_CON_TARJETAS["es"]
    assert [c["sku"] for c in final["cards"]] == [sku]
    assert final["cards"][0]["paso"] == 2 and final["cards"][0]["kit"] is True
    assert final["pasos"] == ["Raspa.", "Pinta."]

    # Bug real: con persist_image cableado (como en server.py), tool_funcs pasaba
    # el callback por posición y caía en el primer parámetro opcional nuevo
    # (pasó con `kit`, ahora es `paso`) -> TODA card se desalineaba. Todo por
    # nombre lo evita.
    async def guardar(sku, url):
        pass
    turno2 = {"pasos": ["uno"]}
    funcs = agent.tool_funcs(st, persist_image=guardar, turno=turno2)
    assert asyncio.run(funcs["show_product_card"](sku=sku, texto="alternativa"))["kit"] is False
    assert asyncio.run(funcs["show_product_card"](sku=sku, texto="del kit", paso=1))["kit"] is True

    # fallback de siempre: sin <msg_n> en ninguna vuelta, el texto de la última va entero
    assert agent.juntar_vueltas(["", "Hola"]) == (["Hola"], [])

    # notebook: run_conversation también junta el texto de todas las vueltas
    guion_nb = [
        SimpleNamespace(stop_reason="tool_use", content=[
            SimpleNamespace(type="text", text="Primero esto."),
            SimpleNamespace(type="tool_use", id="t1", name="search_catalog", input={"query": "pintura"})]),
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

    sin_card = [{"type": "text", "text": "<msg_1>¿De dónde viene el agua?</msg_1>"
                                         "<suggested_1>Es lluvia</suggested_1>"
                                         "<suggested_2>Es tubería</suggested_2>"
                                         "<suggested_3>No sé</suggested_3>"}]
    final = asyncio.run(correr(_turno(sin_card)))
    assert not final["cards"] and final["suggestions"] == ["Es lluvia", "Es tubería", "No sé"]


def test_quoting_no_toca_al_asistente():
    """Q1 — el producto de cotizaciones no comparte prompt ni tools con el asistente.

    No toca test_orden_de_tools: ese asserta sobre NB["TOOLS"], la lista del
    NOTEBOOK, y quoting_agent.TOOLS es otra lista en un módulo que el notebook no
    ve. Nada de quoting puede moverlo."""
    import quoting_agent

    assert agent.show_product_card_schema not in quoting_agent.TOOLS
    assert quoting_agent.SYSTEM_QUOTING != agent.SYSTEM_GENERIC
    assert agent.TOOLS[-1] is agent.search_catalog_schema      # agent.py intacto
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
    test_orden_de_tools()
    test_show_product_card()
    test_mostrar_pasos_y_paso()
    test_guardar_ficha()
    test_con_imagenes_viejas()
    test_calculate()
    test_loop_despacha_el_tool()
    test_loop_retoma_pause_turn()
    test_loop_no_se_cuelga_sin_end_turn()
    test_loop_devuelve_el_error_del_tool()
    test_barrido_respeta_sesion_activa()
    test_lock_serializa()
    test_error_no_corrompe_historial()
    test_responder_stream_arma_content_con_imagen()
    test_dos_stores_responden_de_su_propio_catalogo()
    test_eventos_se_registran()
    test_parse_catalog_reporta_warnings()
    test_brand_url_templates_rellena_manual_url()
    test_search_product_image_sin_key()
    test_store_description()
    test_split_reply()
    test_texto_de_todas_las_vueltas()
    test_chips_fijos_con_cards()
    test_quoting_no_toca_al_asistente()
    test_quoting_line_toma_precio_del_catalogo()
    test_quoting_totales()
    test_orden_toma_precio_del_catalogo()
    print("todo OK")
