from fabula.controllers.chat import PULSE, ChatController
from fabula.models.conversation import Conversation, Message
from fabula.models.conversation_store import ConversationStore
from fabula.models.tarot import label
from fabula.models.narrator_prompt import LENGTH_REMINDER
from fabula.models.plots import PLOTS


class FakeClient:
    """Sustituye a OllamaClient: no necesita Ollama encendido. Guarda lo que recibió."""
    model = "fake:7b"


    def __init__(self):
        self.received = None

    def stream_chat(self, messages):
        self.received = messages
        yield from ["ho", "la"]


class BrokenClient:
    model = "fake:7b"

    def stream_chat(self, messages):
        raise OSError("connection refused")
        yield  # convierte la función en generador


def make(tmp_path, client=None):
    store = ConversationStore(tmp_path / "test.db", "eres un narrador")
    return ChatController(client or FakeClient(), store, max_context_tokens=8192, stories_dir=tmp_path / "partidas"), store


def test_send_guarda_pregunta_respuesta_y_titulo(tmp_path):
    controller, store = make(tmp_path)
    conv = controller.create()
    out = "".join(controller.send(conv.id, "¿Qué es una clase?"))
    assert out == "hola"
    saved = store.get(conv.id)
    assert [(m.role, m.content) for m in saved.messages] == [("user", "¿Qué es una clase?"), ("assistant", "hola")]
    assert saved.title == "¿Qué es una clase?"


def test_el_modelo_recibe_prompt_e_historial(tmp_path):
    client = FakeClient()
    controller, _ = make(tmp_path, client)
    conv = controller.create()
    "".join(controller.send(conv.id, "primera"))
    "".join(controller.send(conv.id, "segunda"))
    assert [m.role for m in client.received] == ["system", "user", "assistant", "system", "user"]
    assert client.received[-2].content == LENGTH_REMINDER  # la longitud, recordada justo antes de la acción
    assert client.received[0].content == "eres un narrador"


def test_si_ollama_falla_no_guarda_nada(tmp_path):
    controller, store = make(tmp_path, BrokenClient())
    conv = controller.create()
    out = "".join(controller.send(conv.id, "hola"))
    assert "No puedo hablar con la IA" in out
    assert store.get(conv.id).messages == []


def test_conversaciones_independientes_y_borrado(tmp_path):
    controller, _ = make(tmp_path)
    a, b = controller.create(), controller.create()
    "".join(controller.send(a.id, "solo en A"))
    assert controller.get(b.id).messages == []
    assert controller.delete(a.id)
    assert controller.get(a.id) is None
    assert [c["id"] for c in controller.list_conversations()] == [b.id]
    assert controller.send(a.id, "hola") is None  # conversación que ya no existe


def test_vaciar_olvida_mensajes_pero_conserva_la_conversacion(tmp_path):
    controller, _ = make(tmp_path)
    conv = controller.create()
    "".join(controller.send(conv.id, "algo que olvidar"))
    assert controller.clear(conv.id)
    cleared = controller.get(conv.id)
    assert cleared.messages == [] and cleared.title == "Nueva partida"
    assert not controller.clear(999)


def test_borrar_todas(tmp_path):
    controller, _ = make(tmp_path)
    for _ in range(3):
        "".join(controller.send(controller.create().id, "hola"))
    controller.delete_all()
    assert controller.list_conversations() == []


def test_context_window_recorta_lo_antiguo_y_conserva_lo_reciente():
    conv = Conversation("sistema", messages=[Message("user", "x" * 3000) for _ in range(10)])
    window = conv.context_window(max_tokens=3000)  # caben ~2 mensajes de 1000 tokens
    assert window[0].role == "system"
    assert 1 < len(window) < 11
    assert window[1:] == conv.messages[-(len(window) - 1):]  # son los más recientes, en orden


def test_context_window_incluye_siempre_el_ultimo_mensaje():
    conv = Conversation("sistema", messages=[Message("user", "x" * 100_000)])
    assert len(conv.context_window(max_tokens=100)) == 2


def test_sin_modelo_elegido_avisa_y_no_guarda(tmp_path):
    client = FakeClient()
    client.model = None
    controller, store = make(tmp_path, client)
    conv = controller.create()
    assert "elige un modelo" in "".join(controller.send(conv.id, "hola"))
    assert client.received is None and store.get(conv.id).messages == []


class StoryClient(FakeClient):
    """Narra siempre lo mismo y devuelve, turno a turno, los análisis indicados."""

    def __init__(self, analyses):
        super().__init__()
        self.analyses = list(analyses)
        self.analyst_calls = []

    def chat_json(self, messages, schema, temperature=0, max_tokens=500):
        self.analyst_calls.append(messages[0].content)
        return self.analyses.pop(0)


def analysis(presentes=(), pensamiento=("=", ""), cronica=""):
    return {"presentes": list(presentes),
            "pensamiento": {"tono": pensamiento[0], "texto": pensamiento[1]}, "cronica": cronica}


MIRA = {"nombre": "Mira", "quien": "posadera de El Cuervo", "quiere": "marcharse al sur"}


def play(controller, conv_id, text):
    "".join(controller.send(conv_id, text))
    return controller.analyze_last(conv_id)


def test_fichas_pensamientos_y_recuerdos_a_lo_largo_de_la_partida(tmp_path):
    client = StoryClient([
        analysis(presentes=[MIRA]),                               # 1.ª aparición: aún sin ficha
        analysis(presentes=[MIRA]),                               # 2.ª: se crea la ficha
        analysis(presentes=[MIRA], pensamiento=("+", "Por fin alguien amable."),
                 cronica="Le regalaste un anillo a Mira."),
    ])
    controller, store = make(tmp_path, client)
    conv = controller.create()
    book = controller.story(conv.id).characters

    assert play(controller, conv.id, "Entro en la posada")["messages"] == []
    assert book.all() == []

    result = play(controller, conv.id, "Pido una habitación")
    assert result["messages"][0]["role"] == "note" and "Mira" in result["messages"][0]["content"]
    mira = book.all()[0]
    assert (mira.name, mira.description, mira.sections["Quiere"]) == ("Mira", "posadera de El Cuervo", "marcharse al sur")

    result = play(controller, conv.id, "Le regalo un anillo")
    assert "lo que Mira piensa" in client.analyst_calls[-1]  # Python eligió a Mira para pensar
    assert result["messages"] == [{"role": "thought", "content": "**Mira** (+) «Por fin alguien amable.»"}]
    mira = book.all()[0]
    assert mira.thoughts == ["(+) «Por fin alguien amable.»"]
    assert mira.memories == ["(Turno 3) Le regalaste un anillo a Mira. — «Por fin alguien amable.»"]
    assert "Le regalaste un anillo" in controller.story(conv.id).chronicle_path.read_text(encoding="utf-8")

    # el pensamiento se guarda para el jugador, pero nunca se envía al narrador
    roles = [m.role for m in store.get(conv.id).messages]
    assert "thought" in roles and "note" in roles
    "".join(controller.send(conv.id, "Hablo con Mira"))
    sent = client.received
    assert all(m.role in ("system", "user", "assistant") for m in sent)
    fichas = next(m.content for m in sent if "Personajes en escena" in m.content)
    assert sent[-3].content == fichas and sent[-1].content == "Hablo con Mira"  # lo que cambia, al final
    assert "### Mira" in fichas and "Por fin alguien amable" in fichas


def test_no_se_analiza_dos_veces_el_mismo_turno(tmp_path):
    client = StoryClient([analysis(presentes=[MIRA])])
    controller, _ = make(tmp_path, client)
    conv = controller.create()
    play(controller, conv.id, "hola")
    assert controller.analyze_last(conv.id) == {"messages": []}
    assert len(client.analyst_calls) == 1


def test_si_el_analista_falla_el_turno_se_conserva(tmp_path):
    class FailingAnalyst(FakeClient):
        def chat_json(self, messages, schema, temperature=0, max_tokens=500):
            raise ValueError("no es JSON")
    controller, store = make(tmp_path, FailingAnalyst())
    conv = controller.create()
    result = play(controller, conv.id, "hola")
    assert "No se pudieron actualizar" in result["error"]
    assert [m.role for m in store.get(conv.id).messages] == ["user", "assistant"]


def test_reiniciar_y_borrar_eliminan_las_fichas(tmp_path):
    client = StoryClient([analysis(presentes=[MIRA]), analysis(presentes=[MIRA])])
    controller, _ = make(tmp_path, client)
    conv = controller.create()
    play(controller, conv.id, "uno")
    play(controller, conv.id, "dos")
    folder = controller.story(conv.id).folder
    assert folder.exists()
    controller.clear(conv.id)
    assert not folder.exists()


ARIA = {"generos": ["Fantasía oscura", "Dark romance"], "tono": "lento y opresivo", "intensidad": "intensa",
        "evitar": "arañas", "mecanicas": "sí", "obsesion": "nunca", "fantasia": "contenida", "situacion": "", "amenaza_vigente": "", "amenaza_acecho": "", "interes": "", "interes_pronombres": "", "muerte": "no", "imagenes": "no", "trama": [], "ritmo": "equilibrado", "duracion": "",
        "ambientacion": [], "registro": "", "tramas_libres": {},
        "nombre": "Aria", "pronombres": "ella", "eres": "ladrona que huye de su gremio", "pesa": "", "buscas": "",
        "aspecto": "pelo rapado", "quien": "", "edad": "", "aptitudes": [], "interes_edad": "", "interes_quien": "", "estilo_retratos": "", "relaciones": []}


def test_la_historia_elegida_llega_al_narrador_en_cada_turno(tmp_path):
    client = StoryClient([analysis(), analysis()])
    controller, store = make(tmp_path, client)
    conv = controller.create()
    assert controller.start_story(conv.id, ARIA)
    assert store.get(conv.id).title == "Aria · Fantasía oscura / Dark romance"
    assert controller.story(conv.id).load_setup() == ARIA | {"mundo": None}
    for text in ["Empieza la historia", "Miro alrededor"]:
        play(controller, conv.id, text)
        setup_msg = next(m.content for m in client.received if m.content.startswith("Tipo de historia"))
        assert all(w in setup_msg for w in ("Fantasía oscura", "Aria", "ladrona", "arañas", "no suavices"))
    assert store.get(conv.id).title == "Aria · Fantasía oscura / Dark romance"  # el primer mensaje ya no cambia el título
    assert not controller.start_story(999, ARIA)


def test_el_protagonista_nunca_tiene_ficha(tmp_path):
    aria = {"nombre": "Aria", "quien": "la ladrona", "quiere": ""}
    client = StoryClient([analysis(presentes=[aria, MIRA]), analysis(presentes=[aria, MIRA])])
    controller, _ = make(tmp_path, client)
    conv = controller.create()
    controller.start_story(conv.id, ARIA)
    play(controller, conv.id, "uno")
    play(controller, conv.id, "dos")
    assert [c.name for c in controller.story(conv.id).characters.all()] == ["Mira"]
    assert "Aria" in client.analyst_calls[-1]  # el analista sabe cómo se llama el jugador


def test_historia_md_editada_a_mano(tmp_path):
    from fabula.models.story import Story
    story = Story(tmp_path / "p")
    assert story.load_setup() is None
    story.save_setup(ARIA)
    text = story.setup_path.read_text(encoding="utf-8").replace("Aria", "Aria la Roja")
    story.setup_path.write_text(text, encoding="utf-8")
    assert story.load_setup()["nombre"] == "Aria la Roja"


WORLD_JSON = {
    "nombre": "Brumagris",
    "situacion": "Un valle donde la niebla guarda las voces de los muertos. Nadie habla alto de noche.",
    "amenaza_vigente": "La niebla avanza cada noche hacia el pueblo.",
    "amenaza_acecho": "Los muertos de la niebla están a punto de recordar sus nombres.",
    "estilo_nombres": "Nombres cortos y ásperos: Orsk, Nela, Bram, Tieva.",
    "rostro_aprovecha": {"nombre": "Orsk", "pronombres": "él", "quien": "contrabandista de faroles", "quiere": "vender luz cara",
                         "oculta": "alimenta la niebla"},
    "rostro_acecho": {"nombre": "Tieva", "pronombres": "ella", "quien": "médium joven", "quiere": "hablar con su madre muerta",
                      "oculta": "conoce el nombre de todos"},
    "rostro_cambia": {"nombre": "Bram", "quien": "campanero viejo", "quiere": "despejar el valle",
                      "oculta": "tiene miedo"},
    "interes_romantico": {"nombre": "Nela", "quien": "cazadora de ecos", "quiere": "vengar a su hermano",
                          "oculta": "trabaja para Orsk", "choque": "cree que la protagonista mató a su hermano"},
    "arranque": {"objetivo": "conseguir aceite para el farol de casa", "motivo": "sin luz la niebla entra",
                 "ubicacion": "el pueblo de Grisal"},
    "mision": {"descripcion": "Encender la vieja campana del valle", "rostro": "Bram"},
    "localizaciones": [{"nombre": "El Muelle Mudo", "descripcion": "tablones húmedos y faroles apagados",
                        "objetivo": "recoger aceite"},
                       {"nombre": "La Abadía", "descripcion": "campanas sin badajo", "objetivo": "encontrar el badajo"},
                       {"nombre": "La Abadía", "descripcion": "repetida"}, "basura"],
    "secreto": "La protagonista ya murió una vez.",
}


FRAME_JSON = {
    "reglas": {"manda": "el campanero, que decide cuándo suena la campana", "normas": "nadie sale de noche sin farol",
               "prohibido": "decir el nombre de un muerto en voz alta: te echan del pueblo",
               "sustento": "la pesca y el aceite", "medios": "faroles, barcas y campanas"},
    "capas": {"todos_saben": "la niebla se lleva a quien sale sin luz", "rumor": "los muertos hablan en la niebla",
              "verdad": "La protagonista ya murió una vez."},
    "fantastico": [{"que": "la niebla guarda las voces de los muertos", "conocido": True,
                    "puede": "repetir lo que dijeron", "no_puede": "tocar a nadie con luz",
                    "precio": "quien la escucha olvida", "dia_a_dia": "faroles en cada puerta",
                    "amenazas": "avanza cada noche"}],
}


class WorldClient(StoryClient):
    def chat_json(self, messages, schema, temperature=0, max_tokens=500):
        if "ya están usados o prohibidos" in messages[0].content:
            return {"nombres": []}  # renombrado: sin propuestas, el mundo se queda como estaba
        if "Diseñas el marco" in messages[0].content:  # primera llamada del mundo: el marco
            self.frame_prompt = self.world_prompt = messages[0].content
            self.frame_schema = schema
            return WORLD_JSON | FRAME_JSON
        if "Diseñas el mundo" in messages[0].content:  # segunda: las personas, la misión y los lugares
            self.world_temperature = temperature
            self.people_prompt = messages[0].content
            self.world_prompt = getattr(self, "frame_prompt", "") + messages[0].content  # lo que ve el mundo entero
            self.world_schema = schema
            return WORLD_JSON
        return super().chat_json(messages, schema, temperature, max_tokens)


class FreePlotClient(WorldClient):
    """Como WorldClient, pero además inventa la plantilla de una trama libre (con un rol que no vale)."""
    def chat_json(self, messages, schema, temperature=0, max_tokens=500):
        if "Diseñas la plantilla de trama" in messages[0].content:
            self.plot_prompt = messages[0].content
            self.inventing = dict(self.controller.inventing)  # lo que vería la página mientras tanto
            return {"motor": "ajustar cuentas con quien te lo quitó todo", "pasos": ["La herida", "El plan", "El precio"],
                    "titulos": {"amenaza_vigente": "La deuda de sangre"},
                    "roles": {"rostro_aprovecha": "es tu interés romántico"}}
        return super().chat_json(messages, schema, temperature, max_tokens)


def test_una_trama_sin_plantilla_la_inventa_la_ia_y_se_guarda(tmp_path):
    client = FreePlotClient([analysis()])
    controller, _ = make(tmp_path, client)
    client.controller = controller
    conv = controller.create()
    controller.start_story(conv.id, ARIA | {"generos": ["Venganza", "Misterio"], "ambientacion": ["Pueblo o vida rural"],
                                            "registro": "melancolico", "fantasia": "ninguna"})
    result = controller.create_world(conv.id)
    assert "Trama: venganza" in client.plot_prompt and "melancólica" in client.plot_prompt
    assert list(client.inventing.values()) == ["venganza"]  # la página avisa de que se está inventando la trama
    assert controller.plot_status(conv.id) is None  # y deja de hacerlo al terminar
    assert "TRAMA: venganza, ajustar cuentas" in client.world_prompt  # el mundo se crea ya con la trama inventada
    assert "Pueblo o vida rural" in client.world_prompt and "Sin fantasía" in client.world_prompt
    assert "**La deuda de sangre:**" in result["world"]
    setup = controller.story(conv.id).load_setup()
    assert setup["trama"] == ["venganza", "misterio"] and setup["registro"] == "melancolico"
    plot = setup["tramas_libres"]["venganza"]
    assert plot["pasos"] == ["La herida", "El plan", "El precio"]  # leída de trama.json
    assert plot["roles"]["rostro_aprovecha"] == PLOTS["aventura"]["roles"]["rostro_aprovecha"]  # el rol que no valía
    assert plot["camino"]["Copas"] == list(PLOTS["aventura"]["camino"]["Copas"])  # lo que faltaba, de la base
    titles = [t for t, _ in controller._steps(setup)]
    assert "La herida" in titles and "El precio" in titles
    faces = {c.name: c.sections.get("Pronombres") for c in controller.story(conv.id).characters.all()}
    assert faces["Tieva"] == "ella" and faces["Orsk"] == "él"  # el género, en la ficha (y de ahí, al retrato)


def test_un_hilo_sin_plantilla_no_gasta_una_llamada(tmp_path):
    client = WorldClient([analysis()])
    controller, _ = make(tmp_path, client)
    conv = controller.create()
    controller.start_story(conv.id, ARIA | {"generos": ["Misterio", "Competición"]})
    controller.create_world(conv.id)  # WorldClient no sabe inventar tramas: si lo intentara, fallaría
    assert "Con un hilo de competición" in client.world_prompt


def test_el_mundo_sigue_la_maquina_y_crea_los_rostros(tmp_path):
    client = WorldClient([analysis(presentes=[{"nombre": "Bram", "quien": "", "quiere": ""}]) | {"lugar": "El Muelle Mudo"},
                          analysis()])
    controller, _ = make(tmp_path, client)
    conv = controller.create()
    assert controller.create_world(conv.id) is None  # sin historia elegida todavía
    controller.start_story(conv.id, ARIA | {"amenaza_vigente": "la niebla"})
    result = controller.create_world(conv.id)
    assert client.world_temperature > 0  # «Otro mundo» tiene que dar algo distinto
    assert "Amenaza vigente: la niebla" in client.world_prompt  # la idea del jugador se respeta
    assert "interes_romantico" in client.world_schema["properties"]  # Dark romance → interés romántico
    assert "choque" not in client.world_schema["properties"]["interes_romantico"]["properties"]  # aún no hay protagonista

    assert "TRAMA: romance" in client.world_prompt and "lo que separa al protagonista" in client.world_prompt
    assert controller.story(conv.id).load_setup()["trama"] == ["romance"]  # Dark romance → trama romántica, guardada
    shown = result["world"]
    assert "**Lo que os separa:**" in shown  # las etiquetas, según la trama
    assert all(w in shown for w in ("Brumagris", "Orsk", "Tieva", "Bram", "Nela", "La niebla avanza", "recordar sus nombres"))
    assert "ya murió" not in shown and "alimenta la niebla" not in shown  # los secretos no se enseñan

    story = controller.story(conv.id)
    world = story.load_setup()["mundo"]
    assert world["localizaciones"] == ["El Muelle Mudo: tablones húmedos y faroles apagados | Objetivo: recoger aceite",
                                       "La Abadía: campanas sin badajo | Objetivo: encontrar el badajo"]
    faces = {c.name: c for c in story.characters.all()}
    assert set(faces) == {"Orsk", "Tieva", "Bram", "Nela"}  # los rostros nacen con su ficha
    assert faces["Nela"].sections["Choca contigo"] == "cree que la protagonista mató a su hermano"
    assert "Oculta: trabaja para Orsk" in faces["Nela"].card("")

    play(controller, conv.id, "Empieza la historia")
    first = next(m.content for m in client.received if m.content.startswith("Tipo de historia"))
    assert "Brumagris" in first and "ya murió" in first and "médium joven" not in first  # rostros: solo en las fichas
    scene = client.received[-3].content
    assert "Paso de la aventura (1/" in scene and "Prólogo" in scene and "Grisal" in scene
    assert "- Nela (interés romántico)" in scene  # fuera de escena, con su papel
    play(controller, conv.id, "Sigo")
    second = next(m.content for m in client.received if m.content.startswith("Tipo de historia"))
    assert second == first  # la parte fija no cambia entre turnos: Ollama la reutiliza (caché)
    scene = client.received[-3].content
    assert "El encuentro" in scene and "Bram" in scene and "Nela en un primer encuentro" in scene  # el prólogo duró 1 turno
    assert "Lugar actual: El Muelle Mudo: tablones húmedos" in scene
    kind, streak = story.load_state()["pulso"]  # tras el prólogo, Python echa el pulso y apunta la racha
    assert streak == 1 and PULSE[kind].partition("{tension}")[0] in scene

    controller.start_story(conv.id, ARIA)  # cambiar los datos borra el mundo y sus rostros
    assert story.load_setup()["mundo"] is None and story.characters.all() == []


def test_los_pasos_avanzan_cuando_se_cumplen_o_por_tiempo(tmp_path):
    done = analysis() | {"paso_cumplido": True}
    client = WorldClient([analysis(), done, analysis(), done] + [analysis() | {"resumen": "algo pasó"}] * 12)
    controller, _ = make(tmp_path, client)
    conv = controller.create()
    controller.start_story(conv.id, ARIA)
    controller.create_world(conv.id)
    story = controller.story(conv.id)
    play(controller, conv.id, "prólogo")
    assert story.load_state()["paso"] == 1  # el prólogo dura un turno
    play(controller, conv.id, "uno")
    assert story.load_state()["paso"] == 1  # cumplido, pero aún no lleva los turnos mínimos
    play(controller, conv.id, "dos")
    play(controller, conv.id, "tres")
    assert story.load_state()["paso"] == 2  # cumplido y con los turnos mínimos
    for i in range(10):
        play(controller, conv.id, f"vuelta {i}")
    assert story.load_state()["paso"] == 3  # sin cumplirse, pasa igualmente al llegar al máximo


def test_tirada_del_mundo_y_cartas_de_cada_paso(tmp_path):
    client = WorldClient([analysis()] * 3)
    controller, _ = make(tmp_path, client)
    conv = controller.create()
    controller.start_story(conv.id, ARIA | {"amenaza_vigente": "la niebla"})
    result = controller.create_world(conv.id)
    positions = [c["posicion"] for c in result["tirada"]]
    assert "amenaza_vigente" not in positions  # la respondió el jugador: no saca carta
    assert "interes_romantico" in positions and len(positions) == 8  # Dark romance → interés romántico
    assert "Cartas del tarot" in client.world_prompt and result["tirada"][0]["carta"].split(" —")[0] in client.world_prompt
    story = controller.story(conv.id)
    state = story.load_state()
    assert len(state["cartas_pasos"]) == 6 and result["prologo"]  # prólogo, misión, 2 lugares, amenaza y clímax
    assert len(story.load_setup()["mundo"]["tirada"]) == 8  # también en historia.md, legible

    panel = controller.sheets(conv.id)["cartas_pasos"]
    assert panel[0]["carta"] and not panel[1]["carta"]  # solo el prólogo está boca arriba
    shown = play(controller, conv.id, "Empieza")  # el prólogo dura un turno: se llega a «El encuentro»
    cards = story.load_state()["cartas_pasos"]
    assert f"Carta de este paso: {cards[0]['carta']}" in client.received[-3].content
    assert {"role": "tarot", "content": f"**El encuentro** · {label(cards[1]['carta'], cards[1]['invertida'])}"}         in shown["messages"]
    assert controller.sheets(conv.id)["cartas_pasos"][1]["carta"]  # y en el panel ya se ve


def test_si_falla_crear_el_mundo_se_avisa(tmp_path):
    class Broken(FakeClient):
        def chat_json(self, messages, schema, temperature=0, max_tokens=500):
            raise OSError("apagado")
    controller, _ = make(tmp_path, Broken())
    conv = controller.create()
    controller.start_story(conv.id, ARIA)
    assert "No se pudo crear el mundo" in controller.create_world(conv.id)["error"]


def test_historia_md_con_mundo_se_lee_por_secciones(tmp_path):
    from fabula.models.story import Story
    from fabula.models.world import parse
    story = Story(tmp_path / "p")
    world, _ = parse(WORLD_JSON)
    story.save_setup(ARIA | {"mundo": world})
    loaded = story.load_setup()
    assert loaded["nombre"] == "Aria" and loaded["mundo"]["nombre"] == "Brumagris"  # «Nombre:» en dos secciones
    assert loaded["generos"] == ["Fantasía oscura", "Dark romance"]
    assert loaded == ARIA | {"mundo": world}


class SummaryClient(StoryClient):
    def __init__(self):
        super().__init__([])
        self.summaries = 0

    def chat_json(self, messages, schema, temperature=0, max_tokens=500):
        if "Resume estos turnos" in messages[0].content:
            self.summaries += 1
            assert "turno 1" in messages[1].content and "turno 4" in messages[1].content
            return {"resumen": "Llegaste al pueblo y le prometiste a Mira volver."}
        return analysis()


def test_los_turnos_antiguos_se_resumen_y_dejan_de_enviarse_enteros(tmp_path):
    client = SummaryClient()
    controller, _ = make(tmp_path, client)
    conv = controller.create()
    for i in range(1, 11):
        play(controller, conv.id, f"turno {i}")
    assert client.summaries == 0  # 10 turnos: aún caben enteros
    play(controller, conv.id, "turno 11")
    assert client.summaries == 1
    story = controller.story(conv.id)
    assert story.load_summary() == ["Llegaste al pueblo y le prometiste a Mira volver."]
    play(controller, conv.id, "turno 12")
    sent = [m.content for m in client.received]
    assert any(t.startswith("Lo que ha pasado hasta ahora") and "prometiste" in t for t in sent)
    assert "turno 4" not in sent and "turno 5" in sent  # los 4 primeros ya solo van resumidos


def test_una_partida_nueva_no_hereda_restos_de_una_borrada_con_el_mismo_numero(tmp_path):
    controller, _ = make(tmp_path)
    old = controller.create()
    controller.start_story(old.id, ARIA)
    leftover = controller.story(old.id).folder
    controller.store.delete(old.id)  # como si la carpeta no se hubiera podido borrar
    assert leftover.exists()
    new = controller.create()
    assert new.id == old.id  # SQLite reutiliza el número
    assert controller.story(new.id).load_setup() is None and not leftover.exists()


def test_fichas_para_el_panel_sin_spoilers_salvo_que_se_pidan(tmp_path):
    nela = {"nombre": "Nela", "quien": "", "quiere": ""}
    client = WorldClient([analysis(presentes=[nela], cronica="Le salvaste la vida a Nela.") | {"lugar": "El Muelle Mudo"},
                          analysis(presentes=[nela], pensamiento=("+", "No esperaba esto.")) | {"lugar": "Taberna del Ahogado"}])
    controller, _ = make(tmp_path, client)
    conv = controller.create()
    assert controller.sheets(conv.id)["mundo"] is None  # partida sin empezar: nada que mostrar todavía
    controller.start_story(conv.id, ARIA)
    controller.create_world(conv.id)
    play(controller, conv.id, "Empieza la historia")
    play(controller, conv.id, "Le tiendo la mano")  # Nela ya estaba en escena: le toca pensar

    sheets = controller.sheets(conv.id)
    assert sheets["protagonista"]["nombre"] == "Aria" and sheets["mundo"]["nombre"] == "Brumagris"
    assert "secreto" not in sheets["mundo"] and sheets["paso"] == ""  # sin spoilers
    nela = sheets["personajes"][0]  # los que están en escena van primero
    assert nela["nombre"] == "Nela" and nela["en_escena"] and "oculta" not in nela
    assert nela["papel"] == "interés romántico" and nela["choque"].startswith("cree que")
    assert nela["pensamientos"] == ["(+) «No esperaba esto.»"] and sheets["cronica"] == ["(Turno 1) Le salvaste la vida a Nela."]

    secret = controller.sheets(conv.id, spoilers=True)
    assert secret["mundo"]["secreto"] == "La protagonista ya murió una vez."
    assert secret["personajes"][0]["oculta"] == "trabaja para Orsk" and secret["paso"] == "El encuentro"
    assert controller.sheets(999) is None


def test_lugares_del_panel_con_estas_aqui_visitados_y_descubiertos(tmp_path):
    nela = {"nombre": "Nela", "quien": "", "quiere": ""}
    client = WorldClient([analysis(presentes=[nela]) | {"lugar": "El Muelle Mudo"},
                          analysis(presentes=[nela]) | {"lugar": "Taberna del Ahogado"}])
    controller, _ = make(tmp_path, client)
    conv = controller.create()
    controller.start_story(conv.id, ARIA)
    controller.create_world(conv.id)
    play(controller, conv.id, "uno")
    play(controller, conv.id, "dos")
    places = {p["nombre"]: p for p in controller.sheets(conv.id)["lugares"]}
    assert places["El Muelle Mudo"] | {} == {"nombre": "El Muelle Mudo", "descripcion": "tablones húmedos y faroles apagados",
                                            "quien": "", "reglas": "", "objetivo": "recoger aceite", "mision": True, "aqui": False, "visitado": True}
    assert not places["La Abadía"]["visitado"]
    assert places["Taberna del Ahogado"]["aqui"] and not places["Taberna del Ahogado"]["mision"]  # descubierto


def test_un_rostro_que_tambien_es_el_interes_romantico_es_una_sola_ficha(tmp_path):
    from fabula.models.world import parse
    romance = {"nombre": "Bram", "quien": "campanero viejo de manos grandes", "quiere": "que no te vayas",
               "oculta": "tiene miedo", "choque": "te quiere encerrar para protegerte"}
    world, faces = parse(WORLD_JSON | {"interes_romantico": romance})
    assert [f["nombre"] for f in faces] == ["Orsk", "Tieva", "Bram"]  # Bram una sola vez
    bram = faces[-1]
    assert bram["papel"] == "intenta cambiar las cosas frente a la amenaza vigente y interés romántico"
    assert bram["quien"] == "campanero viejo de manos grandes"  # la descripción más completa, no las dos pegadas
    assert bram["quiere"] == "despejar el valle que no te vayas" and bram["oculta"] == "tiene miedo"
    assert bram["choque"] == "te quiere encerrar para protegerte"
    assert world["rostros"][-1].endswith("interés romántico")  # los pasos de la aventura lo reconocen

    class SameFaceClient(WorldClient):
        def chat_json(self, messages, schema, temperature=0, max_tokens=500):
            data = super().chat_json(messages, schema, temperature, max_tokens)
            return data | {"interes_romantico": romance} if "Diseñas el mundo" in messages[0].content else data

    controller, _ = make(tmp_path, SameFaceClient([analysis()]))
    conv = controller.create()
    controller.start_story(conv.id, ARIA)
    assert controller.create_world(conv.id)["world"].count("**Bram**") == 1  # en la vista previa, una vez
    story = controller.story(conv.id)
    assert [c.name for c in story.characters.all()] == ["Bram", "Orsk", "Tieva"]
    assert story.characters.all()[0].sections["Papel"].endswith("y interés romántico")


def test_los_nombres_usados_no_se_repiten_en_el_siguiente_mundo(tmp_path):
    client = WorldClient([analysis(presentes=[MIRA]), analysis(presentes=[MIRA])])
    controller, _ = make(tmp_path, client)
    first = controller.create()
    controller.start_story(first.id, ARIA)
    controller.create_world(first.id)
    play(controller, first.id, "uno")
    play(controller, first.id, "dos")  # Mira aparece dos veces: se le crea ficha
    used = controller.used_names.all()
    assert {"Brumagris", "Orsk", "Tieva", "Bram", "Nela", "El Muelle Mudo", "Mira"} <= set(used)

    second = controller.create()
    controller.start_story(second.id, ARIA)
    controller.create_world(second.id)
    assert "Brumagris" in client.world_prompt and "Mira" in client.world_prompt  # prohibidos en el siguiente mundo
    assert "Varkas" in client.world_prompt  # y los favoritos de Gemma, siempre


def test_registro_de_nombres(tmp_path):
    from fabula.models.used_names import UsedNames
    names = UsedNames(tmp_path / "n.json")
    assert names.all() == []
    names.add("Orsk", "Nela", " ", "orsk")
    names.add("Bram", "Nela")
    assert names.all() == ["Orsk", "Bram", "Nela"]  # sin repetir (ni por mayúsculas); lo reciente, al final


def test_todo_se_pide_en_espanol_de_espana(tmp_path):
    from fabula.models.narrator_prompt import LANGUAGE, NARRATOR_PROMPT
    client = WorldClient([analysis()])
    controller, _ = make(tmp_path, client)
    conv = controller.create()
    controller.start_story(conv.id, ARIA)
    controller.create_world(conv.id)
    play(controller, conv.id, "Empieza la historia")
    assert "español de España" in LANGUAGE
    assert LANGUAGE in NARRATOR_PROMPT  # narrador (en los tests se usa un prompt de ejemplo)
    assert LANGUAGE in client.world_prompt  # creador de mundos
    assert LANGUAGE in client.analyst_calls[-1]  # analista (pensamientos, recuerdos, crónica)


def test_solo_piensan_los_que_han_presenciado_lo_ocurrido(tmp_path):
    nela = {"nombre": "Nela", "quien": "", "quiere": ""}
    client = WorldClient([
        analysis(presentes=[nela]),                                            # 1: Nela está
        analysis(presentes=[], pensamiento=("-", "Se ha ido sin mí.")),       # 2: Nela se marcha a mitad de escena
        analysis(presentes=[], pensamiento=("=", "Me han hablado de ella.")),  # 3: solo la nombran
    ])
    controller, _ = make(tmp_path, client)
    conv = controller.create()
    controller.start_story(conv.id, ARIA)
    controller.create_world(conv.id)
    play(controller, conv.id, "Empieza la historia")
    assert play(controller, conv.id, "Me despido de Nela y me voy")["messages"] == []  # se fue: no piensa
    play(controller, conv.id, "Le pregunto a Bram por Nela")
    assert "lo que Nela piensa" not in client.analyst_calls[-1]  # nombrarla no basta para que piense
    nela_card = next(c for c in controller.story(conv.id).characters.all() if c.name == "Nela")
    assert nela_card.thoughts == []


def test_sentimientos_iniciales_cambios_obsesivo_secreto_y_subtexto(tmp_path):
    from fabula.models.characters import CharacterBook

    class FeelingsClient(WorldClient):
        def chat_json(self, messages, schema, temperature=0, max_tokens=500):
            data = super().chat_json(messages, schema, temperature, max_tokens)
            if "Diseñas el mundo" in messages[0].content:
                data = dict(data)
                data["rostro_cambia"] = data["rostro_cambia"] | {"aparenta": "amable con todos"}
                data["sentimientos_propios"] = [{"nombre": "Miedo", "oculto": True}, {"nombre": "lealtad", "oculto": False}]
            return data

    nela = {"nombre": "Nela", "quien": "", "quiere": "", "hacia_ti": {"afinidad": "+", "confianza": "-", "miedo": "+"}}
    bram = {"nombre": "Bram", "quien": "", "quiere": "", "hacia_ti": {"afinidad": "-"}}
    client = FeelingsClient([analysis(presentes=[nela, bram]), analysis(presentes=[nela, bram])])
    controller, _ = make(tmp_path, client)
    # el azar elige a Nela de obsesiva (y, para el interés romántico, lo primero que haya)
    controller.rng.choice = lambda xs: next((f for f in xs if isinstance(f, dict) and f["nombre"] == "Nela"), xs[0])
    conv = controller.create()
    controller.start_story(conv.id, ARIA | {"obsesion": "siempre"})  # «siempre»: hay un obsesivo secreto seguro
    controller.create_world(conv.id)
    story = controller.story(conv.id)
    book = {c.name: c for c in story.characters.all()}
    assert book["Nela"].feelings == {"afinidad": 4.5, "confianza": 2.5, "atracción": 4.0, "obsesión": 4.0,
                                     "miedo": 1.0, "lealtad": 1.0}  # interés romántico y, además, obsesiva en secreto (ya se le nota)
    assert book["Bram"].sections["Aparenta"] == "amable con todos"
    assert story.load_state()["obsesivos"] == ["Nela"]

    assert play(controller, conv.id, "Empieza la historia")["emociones"] == {}  # medio punto: sin cambiar de tramo
    shown = play(controller, conv.id, "Le regalo a Nela mi capa")["emociones"]  # para los bocadillos de la página
    assert shown["Bram"] == [{"sentimiento": "afinidad", "sube": False, "oculto": False}]
    assert {"sentimiento": "confianza", "sube": False, "oculto": False} in shown["Nela"]
    assert all(e["sentimiento"] != "obsesión" for e in shown["Nela"])  # sube medio punto, sin cambiar de tramo
    nela_now = CharacterBook.find("Nela", story.characters.all())
    assert nela_now.feelings == {"afinidad": 5.5, "confianza": 1.5, "atracción": 4.0, "obsesión": 5.0,
                                 "miedo": 2.0, "lealtad": 1.0}  # medio punto por turno; la obsesión sube sola
    assert CharacterBook.find("Bram", story.characters.all()).feelings["afinidad"] == 3.5

    "".join(controller.send(conv.id, "Miro a Nela"))
    scene = client.received[-3].content
    assert "Aparenta: amable con todos" in scene and "recela de ti" in scene  # palabras, no números
    assert "5.5" not in scene and "obsesión (cierta" not in scene
    assert "Oculta: obsesión (fijación clara): Le cuesta disimular" in scene and "miedo (poco)" in scene

    panel = {c["nombre"]: c for c in controller.sheets(conv.id)["personajes"]}
    names = [f["nombre"] for f in panel["Nela"]["sentimientos"]]
    assert names == ["afinidad", "confianza", "atracción", "lealtad"]  # sin spoilers: ni obsesión ni miedo
    secret = {c["nombre"]: c for c in controller.sheets(conv.id, spoilers=True)["personajes"]}
    assert {"obsesión", "miedo"} <= {f["nombre"] for f in secret["Nela"]["sentimientos"]}
    assert "atracción" in [f["nombre"] for f in panel["Bram"]["sentimientos"]]  # cualquiera es romanceable


def test_si_gemma_repite_un_nombre_prohibido_se_le_pide_otro_y_se_sustituye_en_todo(tmp_path):
    from fabula.models.world import rename_repeated, parse

    class Renamer:
        def __init__(self):
            self.prompts = []

        def chat_json(self, messages, schema, temperature=0, max_tokens=500):
            self.prompts.append(messages[0].content)
            return {"nombres": [{"viejo": "Orsk", "nuevo": "Tavin"}, {"viejo": "Brumagris", "nuevo": "Cendal"}]}

    world, faces = parse(WORLD_JSON)
    client = Renamer()
    world, faces = rename_repeated(client, world, faces, ["Orskel", "Brumagris", "Varkas"])
    assert client.prompts[0].startswith("Estos nombres de una historia ya están usados o prohibidos: Brumagris, Orsk.")
    assert world["nombre"] == "Cendal" and world["rostros"][0].startswith("Tavin:")
    assert faces[0]["nombre"] == "Tavin" and "Orsk" not in str(world) + str(faces)
    assert faces[1]["nombre"] == "Tieva"  # lo que no estaba repetido no se toca

    client = Renamer()
    assert rename_repeated(client, world, faces, ["Zzz"]) == (world, faces) and client.prompts == []  # nada repetido


def test_ficha_del_protagonista_aptitudes_y_definidores(tmp_path):
    from fabula.models.world import fix_points
    assert fix_points([3, 3, 3, 3]) == [1, 1, 1, 1] and fix_points([0, 0, 0, 0]) == [1, 1, 1, 1]
    assert fix_points([9, 0, -2, 0]) == [3, 1, 0, 0] and sum(fix_points([2, 5, 1, 0])) == 4

    class Client(WorldClient):
        def chat_json(self, messages, schema, temperature=0, max_tokens=500):
            data = super().chat_json(messages, schema, temperature, max_tokens)
            if "Diseñas el mundo" in messages[0].content:
                data = data | {"aptitudes": {"ingenio": 3, "empatía": 3},  # faltan dos y se pasa de 4
                               "definidores": {"eres": "otra cosa", "pesa": "Vendí a mi hermano", "buscas": ""}}
            return data
    client = Client([analysis()])
    controller, _ = make(tmp_path, client)
    conv = controller.create()
    controller.start_story(conv.id, ARIA)
    sheet = controller.create_world(conv.id)["ficha"]
    assert "ladrona que huye de su gremio" in client.world_prompt and "pelo rapado" in client.world_prompt
    assert [a["palo"] for a in sheet["aptitudes"]] == ["Espadas", "Bastos", "Copas", "Oros"]
    assert [a["nombre"] for a in sheet["aptitudes"]] == ["Ingenio", "Vigor", "Empatía", "Saber"]  # nombres fijos
    assert sum(a["puntos"] for a in sheet["aptitudes"]) == 4 and all(0 <= a["puntos"] <= 3 for a in sheet["aptitudes"])
    # lo que escribió el jugador manda; lo que dejó vacío lo propone la IA
    assert sheet["definidores"] == {"eres": "ladrona que huye de su gremio", "pesa": "Vendí a mi hermano", "buscas": ""}

    assert controller.save_player(conv.id, [0, 1, 3, 0], ["", "sobre todo con las manos", "", ""],
                                  {"eres": "ladrona", "pesa": "Vendí a mi hermano", "buscas": "Irme al sur",
                                   "aspecto": "pelo rapado"})
    setup = controller.story(conv.id).load_setup()
    assert setup["pesa"] == "" and setup["buscas"] == "Irme al sur"  # sin tocar, sigue siendo propuesta del mundo
    controller.start_story(conv.id, ARIA | {"eres": "", "aspecto": ""})  # «Cambiar datos» no borra tu personaje
    assert controller.story(conv.id).load_setup()["eres"] == "ladrona"
    controller.create_world(conv.id)
    controller.save_player(conv.id, [0, 1, 3, 0], ["", "sobre todo con las manos", "", ""],
                           {"eres": "ladrona", "pesa": "Vendí a mi hermano", "buscas": "Irme al sur",
                            "aspecto": "pelo rapado"})
    shown = controller.sheets(conv.id)["protagonista"]
    assert [(a["puntos"], a["descripcion"]) for a in shown["aptitudes"]] == [
        (0, ""), (1, "sobre todo con las manos"), (3, ""), (0, "")]
    play(controller, conv.id, "Empieza")
    setup_msg = next(m.content for m in client.received if m.content.startswith("Tipo de historia"))
    assert "Lo que te pesa: Vendí a mi hermano" in setup_msg and "Aspecto: pelo rapado" in setup_msg
    assert "Vigor" not in setup_msg  # las aptitudes son números: al narrador no le llegan


def test_prueba_arbitro_mano_resultado_y_narracion(tmp_path):
    verdict = {"riesgo": True, "aptitud": "empatía", "dificultad": "difícil", "motivo": "que el guardia te deje pasar"}
    client = WorldClient([verdict, analysis(), analysis()])
    controller, store = make(tmp_path, client)
    conv = controller.create()
    controller.start_story(conv.id, ARIA)
    controller.create_world(conv.id)
    controller.save_player(conv.id, [0, 1, 2, 1], ["", "", "mentir con calma", ""], {})

    v = controller.judge(conv.id, "Convenzo al guardia de que soy su prima")
    assert v == {"riesgo": True, "aptitud": "Empatía", "palo": "Copas", "dificultad": "difícil",
                 "motivo": "que el guardia te deje pasar", "estorba": False}
    assert "Empatía: mentir con calma" in client.analyst_calls[-1]  # el árbitro conoce tus especialidades

    dealt = controller.start_trial(conv.id, "Copas", "difícil")
    assert len(dealt["mano"]) == 4 and dealt["aptitud"] == "Empatía"  # 2 puntos en Empatía + 2
    assert controller.play_card(conv.id, "Carta que no tengo") is None
    played = controller.play_card(conv.id, dealt["mano"][0])
    assert played["resultado"] in ("total", "complicacion", "fallo") and "Prueba de Empatía" in played["mensajes"][0]
    assert controller.play_card(conv.id, dealt["mano"][1]) is None  # ya está jugada
    state = controller.story(conv.id).load_state()
    assert len(state["mazos"]["descarte_numeros"]) == 4 + 3  # tu mano y las 3 del mundo (difícil), ya jugadas

    play_turn = "".join(controller.send(conv.id, "Convenzo al guardia de que soy su prima", "retirarse", "lo abrazo"))
    assert play_turn == "hola"
    sent = client.received[-3].content
    assert sent.startswith("Prueba de Empatía (difícil)")
    if played["resultado"] == "complicacion":
        assert "se retira a tiempo" in sent
    if played["resultado"] == "total":
        assert "«lo abrazo»" in sent
    assert "prueba" not in controller.story(conv.id).load_state()  # narrada: se olvida
    roles = [m.role for m in store.get(conv.id).messages]
    # el resultado (y, si fallas, la Influencia recuperada) se ve en el chat antes de la narración
    assert roles == ["tarot"] * len(played["mensajes"]) + ["user", "assistant"]


def test_sin_mecanicas_nunca_hay_riesgo(tmp_path):
    client = WorldClient([])
    controller, _ = make(tmp_path, client)
    conv = controller.create()
    controller.start_story(conv.id, ARIA | {"mecanicas": "no"})
    controller.create_world(conv.id)
    assert controller.judge(conv.id, "Le ataco") == {"riesgo": False} and client.analyst_calls == []


def test_influencia_se_juega_se_gasta_y_se_recupera(tmp_path):
    client = WorldClient([])
    controller, store = make(tmp_path, client)
    conv = controller.create()
    controller.start_story(conv.id, ARIA)
    controller.create_world(conv.id)
    story = controller.story(conv.id)
    influence = story.load_state()["influencia"]
    assert len(influence) == 3 and controller.sheets(conv.id)["protagonista"]["influencia"] == influence

    dealt = controller.start_trial(conv.id, "Copas", "fácil")
    assert dealt["influencia"] == influence  # en la prueba también puedes jugarlas
    played = controller.play_card(conv.id, influence[0])
    assert "(de tu Influencia)" in played["mensajes"][0]
    state = story.load_state()
    left = state["influencia"]
    assert influence[0] not in left  # se gasta
    assert influence[0] in state["mazos"]["descarte_numeros"]
    if played["resultado"] == "fallo":  # un fallo devuelve una carta
        assert len(left) == 3 and "Consecuencia" in played["mensajes"][1] and "Recuperas" in played["mensajes"][2]
    else:
        assert len(left) == 2
    held = left + state["mazos"]["numeros"] + state["mazos"]["descarte_numeros"]
    assert sorted(held) == sorted(set(held)) and len(held) == 40  # ninguna carta duplicada ni perdida


def test_pronombres_del_interes_romantico(tmp_path):
    client = WorldClient([analysis()])
    controller, _ = make(tmp_path, client)
    conv = controller.create()
    controller.start_story(conv.id, ARIA | {"interes_pronombres": "elle"})
    controller.create_world(conv.id)
    assert "sus pronombres son «elle»" in client.world_prompt
    nela = next(c for c in controller.story(conv.id).characters.all() if c.name == "Nela")
    assert "Pronombres: elle" in nela.card("") and "; elle)" in nela.line()  # el narrador los recibe siempre
    assert next(p for p in controller.sheets(conv.id)["personajes"] if p["nombre"] == "Nela")["pronombres"] == "elle"


def test_el_objetivo_actual_empieza_en_el_arranque_y_lo_actualiza_el_analista(tmp_path):
    client = WorldClient([analysis(), analysis() | {"objetivo": "Encontrar el badajo en La Abadía."}, analysis()])
    controller, _ = make(tmp_path, client)
    conv = controller.create()
    controller.start_story(conv.id, ARIA)
    controller.create_world(conv.id)
    assert controller.sheets(conv.id)["objetivo"] == "conseguir aceite para el farol de casa"  # el del arranque
    assert controller.sheets(conv.id)["progreso"] == {"aventura": 1, "paso": 1, "total": 6}  # sin contar «Después»
    assert play(controller, conv.id, "Empieza")["objetivo"] == "conseguir aceite para el farol de casa"  # sin cambios
    assert "cópialo: «conseguir aceite para el farol de casa»" in client.analyst_calls[-1]
    assert play(controller, conv.id, "Voy a la abadía")["objetivo"] == "Encontrar el badajo en La Abadía"
    play(controller, conv.id, "Sigo")
    assert controller.sheets(conv.id)["objetivo"] == "Encontrar el badajo en La Abadía"  # se mantiene
    assert controller.sheets(conv.id)["progreso"]["paso"] == 2  # el prólogo duró un turno


def _trial_until(controller, conv_id, result):
    """Repite pruebas hasta que una salga con el resultado pedido (el azar es de verdad). Devuelve (reparto, jugada)."""
    for _ in range(200):
        dealt = controller.start_trial(conv_id, "Bastos", "difícil")
        for card in dealt["mano"]:
            from fabula.models.trial import resolve
            if resolve(card, dealt["mundo"], "Bastos") == result:
                return dealt, controller.play_card(conv_id, card)
        controller.play_card(conv_id, dealt["mano"][0])
        "".join(controller.send(conv_id, "otra vez"))
    raise AssertionError("no salió " + result)


def test_consecuencias_al_fallar_y_al_aceptar_un_precio(tmp_path):
    client = WorldClient([analysis() | {"consecuencia": "Un tobillo torcido."}] + [analysis()] * 400)
    controller, store = make(tmp_path, client)
    conv = controller.create()
    controller.start_story(conv.id, ARIA)
    controller.create_world(conv.id)
    story = controller.story(conv.id)
    story.save_state(story.load_state() | {"consecuencias": [None] * 6})

    _, played = _trial_until(controller, conv.id, "fallo")
    slots = played["consecuencias"]
    marked = [s for s in slots if s]
    assert len(marked) == 1 and marked[0]["tipo"] == "física"  # Vigor (Bastos) → física
    assert any("Consecuencia leve" in m or "Consecuencia moderada" in m or "Consecuencia grave" in m
               for m in played["mensajes"])
    "".join(controller.send(conv.id, "Salto el muro"))
    sent = client.received[-3].content
    assert "Le deja una consecuencia" in sent and "física" in sent
    controller.analyze_last(conv.id)
    marked = [s for s in story.load_state()["consecuencias"] if s]
    assert marked[0]["texto"] == "Un tobillo torcido"  # el analista le pone nombre
    "".join(controller.send(conv.id, "Sigo"))
    assert "Consecuencias del protagonista" in client.received[-3].content and "tobillo" in client.received[-3].content

    _trial_until(controller, conv.id, "complicacion")
    before = sum(1 for s in story.load_state()["consecuencias"] if s)
    chosen = controller.choose(conv.id, "precio")
    assert sum(1 for s in chosen["consecuencias"] if s) == min(before + 1, 6)  # el precio deja una (leve)
    assert controller.choose(conv.id, "precio") is None  # ya está elegido


def test_con_muerte_llenar_la_sexta_casilla_cierra_la_historia(tmp_path):
    client = WorldClient([analysis()] * 400)
    controller, store = make(tmp_path, client)
    conv = controller.create()
    controller.start_story(conv.id, ARIA | {"muerte": "sí"})
    controller.create_world(conv.id)
    story = controller.story(conv.id)
    full = [{"gravedad": g, "tipo": "física", "texto": "herida"} for g in ["leve"] * 2 + ["moderada"] * 2 + ["grave"] * 2]
    story.save_state(story.load_state() | {"consecuencias": full})
    _, played = _trial_until(controller, conv.id, "fallo")
    assert played["final"] is True
    "".join(controller.send(conv.id, "Resisto"))
    assert "final dramático" in client.received[-3].content
    assert story.load_state()["terminada"] is True
    assert "ha terminado" in "".join(controller.send(conv.id, "¿Y ahora?"))  # ya no se narra más


NEXT_JSON = {
    "cambio": "La campana suena de nuevo y la niebla se ha retirado al pantano.",
    "situacion": "El valle respira, pero el pantano crece.", "amenaza_vigente": "Los pantaneros cobran peaje.",
    "amenaza_acecho": "El pantano llegará al pueblo en otoño.",
    "rostro_aprovecha": {"nombre": "Orsk", "pronombres": "él", "quien": "contrabandista de faroles", "aparenta": "arrepentido",
                         "quiere": "cobrar el peaje", "oculta": "sigue alimentando la niebla"},
    "rostro_acecho": {"nombre": "Ilda", "quien": "barquera nueva", "aparenta": "servicial", "quiere": "el pantano",
                      "oculta": "es pantanera"},
    "rostro_cambia": {"nombre": "Bram", "quien": "campanero viejo", "aparenta": "tranquilo", "quiere": "drenar",
                      "oculta": "tiene miedo"},
    "arranque": {"objetivo": "hablar con los pantaneros", "motivo": "el peaje", "ubicacion": "el embarcadero"},
    "mision": {"descripcion": "Negociar el fin del peaje", "rostro": "Ilda"},
    "localizaciones": [{"nombre": "El Embarcadero", "descripcion": "tablas podridas", "objetivo": "encontrar a Ilda"},
                       {"nombre": "La Isla Baja", "descripcion": "juncos", "objetivo": "hablar con los pantaneros"}],
    "capas": {"todos_saben": "", "rumor": "la niebla se ha ido al pantano", "verdad": "El pantano es la niebla."},
    "resumen": "Te enfrentas a Orsk, cuyos planes provocarán la ruina.",
    "lecturas": {},
}


class NextClient(WorldClient):
    def chat_json(self, messages, schema, temperature=0, max_tokens=500):
        if "Continúas una historia" in messages[0].content:
            self.next_prompt = messages[0].content
            return NEXT_JSON
        return super().chat_json(messages, schema, temperature, max_tokens)


def _to_climax(controller, conv_id):
    story = controller.story(conv_id)
    steps = controller._steps(story.load_setup())
    story.save_state(story.load_state() | {"paso": len(steps) - 2, "turnos_en_paso": 0, "turno": 5})
    return steps


def test_el_climax_se_resuelve_llenando_el_reloj_y_luego_eliges(tmp_path):
    client = NextClient([analysis() | {"paso_cumplido": True}] * 400)
    controller, store = make(tmp_path, client)
    conv = controller.create()
    controller.start_story(conv.id, ARIA)
    controller.create_world(conv.id)
    story = controller.story(conv.id)
    steps = _to_climax(controller, conv.id)
    assert controller.sheets(conv.id)["reloj"] == {"valor": 0, "total": 4}
    "".join(controller.send(conv.id, "Me enfrento a Orsk"))
    assert "No lo resuelvas por tu cuenta" in client.received[-3].content
    controller.analyze_last(conv.id)
    assert story.load_state()["paso"] == len(steps) - 2  # el analista no puede cerrar el clímax: hace falta el reloj

    for _ in range(60):  # éxitos totales hasta llenar el reloj (2 casillas cada uno)
        _, played = _trial_until(controller, conv.id, "total")
        "".join(controller.send(conv.id, "Golpeo"))
        result = controller.analyze_last(conv.id)
        if result["fin_aventura"]:
            break
    assert any("lo consigues" in m.content for m in store.get(conv.id).messages if m.role == "tarot")
    assert story.load_state()["paso"] == len(steps) - 1 and controller.sheets(conv.id)["fin_aventura"]

    assert controller.end_story(conv.id) and not controller.end_story(conv.id)
    "".join(controller.send(conv.id, "Termina la historia."))
    assert "epílogo" in client.received[-1].content or "epílogo" in client.received[-2].content
    assert story.load_state()["terminada"] is True


def test_otra_aventura_en_el_mismo_mundo_con_los_mismos_personajes(tmp_path):
    client = NextClient([analysis() | {"paso_cumplido": True}] * 400)
    controller, store = make(tmp_path, client)
    conv = controller.create()
    controller.start_story(conv.id, ARIA | {"mecanicas": "no"})  # sin mecánicas, el clímax lo cierra el analista
    controller.create_world(conv.id)
    story = controller.story(conv.id)
    world_name = story.load_setup()["mundo"]["nombre"]
    steps = _to_climax(controller, conv.id)
    story.save_state(story.load_state() | {"consecuencias": [None, None, {"gravedad": "moderada", "tipo": "física",
                                           "texto": "brazo roto"}, None, {"gravedad": "grave", "tipo": "social",
                                           "texto": "marcada"}, None]})
    assert controller.next_adventure(conv.id) is None  # aún no ha terminado la aventura
    for _ in range(3):
        play(controller, conv.id, "Lucho")
    assert story.load_state()["fin_aventura"]

    result = controller.next_adventure(conv.id)
    assert "El mundo cambia" in result["mensajes"][0] and "la niebla se ha retirado" in result["mensajes"][0]
    assert "Nela" in client.next_prompt and world_name in client.next_prompt  # conoce a los personajes y el mundo
    assert "continúa si la aventura no la resolvió" in client.next_prompt  # las amenazas pueden seguir
    assert "el mismo secreto si el protagonista aún no lo ha descubierto" in client.next_prompt
    setup, state = story.load_setup(), story.load_state()
    # las capas de verdad se actualizan; la que no llega, se queda como estaba; las reglas, intactas
    assert setup["mundo"]["secreto"] == "El pantano es la niebla."
    assert setup["mundo"]["rumor"] == "la niebla se ha ido al pantano"
    assert setup["mundo"]["todos_saben"] == "la niebla se lleva a quien sale sin luz"
    assert setup["mundo"]["normas"] == "nadie sale de noche sin farol"
    assert setup["mundo"]["nombre"] == world_name and setup["mundo"]["mision"] == "Negociar el fin del peaje"
    assert state["paso"] == 0 and state["aventura"] == 2 and "fin_aventura" not in state
    assert state["objetivo"] == "hablar con los pantaneros"
    marks = [c for c in state["consecuencias"] if c]
    assert [m["texto"] for m in marks] == ["marcada"]  # la moderada se cura; la grave sigue
    book = {c.name: c for c in story.characters.all()}
    assert "Ilda" in book and book["Orsk"].sections["Quiere"] == "cobrar el peaje"  # nueva y de siempre
    assert book["Nela"].sections["Papel"].endswith("interés romántico")  # lo sigue siendo
    assert book["Tieva"].sections["Papel"] == ""  # sin papel en esta aventura
    assert "Ilda" in " ".join(setup["mundo"]["rostros"])


def test_aspecto_y_caracter_por_separado(tmp_path):
    from fabula.models.characters import LOOKS, Character
    nuevo = {"nombre": "Lio", "quien": "barquero gruñón", "aspecto": "alto, con un parche en el ojo", "quiere": ""}
    client = WorldClient([analysis(presentes=[nuevo]), analysis(presentes=[nuevo | {"aspecto": ""}])])
    controller, _ = make(tmp_path, client)
    conv = controller.create()
    controller.start_story(conv.id, ARIA)
    controller.create_world(conv.id)
    assert "aspecto (edad aproximada" in client.world_prompt
    play(controller, conv.id, "Hola")
    play(controller, conv.id, "Sigo")  # segunda aparición: nace su ficha, con el aspecto de la primera
    lio = next(c for c in controller.story(conv.id).characters.all() if c.name == "Lio")
    assert lio.description == "barquero gruñón" and lio.sections[LOOKS] == "alto, con un parche en el ojo"
    assert "Aspecto: alto, con un parche" in lio.card("")


def test_retratos_una_tanda_por_los_que_faltan(tmp_path):
    painted = []

    def painter(jobs):
        for path, text, seed in jobs:
            assert "Personaje:" in text and seed >= 0
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"png")
            painted.append(path.name)

    client = WorldClient([])
    controller, _ = make(tmp_path, client)
    controller.painter = painter
    conv = controller.create()
    controller.start_story(conv.id, ARIA)  # sin retratos elegidos: no se pinta nada
    controller.create_world(conv.id)
    assert controller.paint_portraits(conv.id) == {"pintados": []} and painted == []

    controller.start_story(conv.id, ARIA | {"imagenes": "sí"})
    controller.create_world(conv.id)
    assert sorted(controller.paint_portraits(conv.id)["pintados"]) == ["Bram", "Nela", "Orsk", "Tieva"]
    assert sorted(painted) == ["bram.png", "nela.png", "orsk.png", "tieva.png"]
    assert controller.paint_portraits(conv.id) == {"pintados": []}  # ya están: no se repintan
    sheet = next(p for p in controller.sheets(conv.id)["personajes"] if p["nombre"] == "Nela")
    assert sheet["retrato"].startswith(f"/conversations/{conv.id}/retratos/nela.png?v=")
    assert controller.portrait_file(conv.id, "nela.png") is not None

    seeds = []
    controller.painter = lambda jobs: seeds.extend(seed for _, _, seed in jobs) or painter(jobs)
    assert controller.repaint_portrait(conv.id, "Nela")["retrato"].startswith(f"/conversations/{conv.id}/retratos/")
    controller.repaint_portrait(conv.id, "Nela")
    assert len(set(seeds)) == 2  # cada vez, otra semilla
    assert controller.repaint_portrait(conv.id, "Nadie") is None

    controller.create_world(conv.id)  # «Otro mundo»: los retratos del anterior se borran
    assert controller.portrait_file(conv.id, "nela.png") is None


def test_las_leves_se_curan_a_los_cinco_turnos(tmp_path):
    client = WorldClient([analysis()] * 10)
    controller, store = make(tmp_path, client)
    conv = controller.create()
    controller.start_story(conv.id, ARIA | {"mecanicas": "no"})  # sin el reloj del clímax de por medio
    controller.create_world(conv.id)
    story = controller.story(conv.id)
    hurt = {"gravedad": "leve", "tipo": "física", "texto": "un tobillo torcido", "turno": 1}
    bad = {"gravedad": "moderada", "tipo": "social", "texto": "mala fama", "turno": 1}
    story.save_state(story.load_state() | {"consecuencias": [hurt, None, bad, None, None, None]})
    story.save_state(story.load_state() | {"paso": 1, "turnos_en_paso": 0})  # pasado el prólogo, sin cambiar de paso
    for turn in ("uno", "dos", "tres", "cuatro"):  # turno 1: la acaba de recibir
        play(controller, conv.id, turn)
    assert story.load_state()["consecuencias"][0] is not None
    result = play(controller, conv.id, "cinco")  # turno 5: se cura
    assert story.load_state()["consecuencias"][0] is None
    assert any("Se te pasa: un tobillo torcido" in m["content"] for m in result["messages"])
    assert story.load_state()["consecuencias"][2] is not None  # la moderada sigue hasta el final de la aventura


def test_las_leves_tambien_se_curan_al_cambiar_de_paso(tmp_path):
    client = WorldClient([analysis() | {"paso_cumplido": True}] * 5)
    controller, store = make(tmp_path, client)
    conv = controller.create()
    controller.start_story(conv.id, ARIA | {"mecanicas": "no", "ritmo": "trepidante"})
    controller.create_world(conv.id)
    story = controller.story(conv.id)
    hurt = {"gravedad": "leve", "tipo": "física", "texto": "un tobillo torcido", "turno": 1}
    story.save_state(story.load_state() | {"consecuencias": [hurt] + [None] * 5, "paso": 1, "turnos_en_paso": 0})
    play(controller, conv.id, "uno")
    assert story.load_state()["consecuencias"][0] is not None
    play(controller, conv.id, "dos")  # el paso se cumple (con su mínimo de turnos, 2 si es trepidante): cambia la escena y se cura
    assert story.load_state()["paso"] == 2 and story.load_state()["consecuencias"][0] is None


def test_la_trama_pone_los_pasos_el_camino_y_el_fallo():
    from fabula.controllers.chat import ChatController
    from fabula.models.world import adventure_steps, parse
    world, _ = parse(WORLD_JSON)
    cards = [{"carta": "As de Oros", "invertida": False}] * 2 + [{"carta": "Dos de Copas", "invertida": False},
                                                                  {"carta": "Rey de Espadas", "invertida": True}]
    steps = adventure_steps(world, "Aria", "Nela", ["misterio", "romance"], cards)
    assert [t for t, _ in steps][1] == "El caso" and steps[-3][0] == "El giro" and steps[-2][0] == "La revelación"
    assert "un testigo que se abre" in steps[2][1] and "un momento con Nela" in steps[2][1]  # Copas del derecho + hilo
    assert "una pista contradictoria" in steps[3][1]  # Espadas invertida
    old = adventure_steps(world, "Aria")  # partidas de antes de las tramas: como siempre
    assert old[1][0] == "La misión" and "un peligro físico" in old[2][1]
    fail = {"palo": "Copas", "dificultad": "media", "resultado": "fallo"}
    told = ChatController._trial_message(fail, "", "", {"trama": ["romance"]}).content
    assert "se enfría" in told and "amenaza" not in told
    assert "la amenaza avanza" in ChatController._trial_message(fail | {"palo": "Oros"}, "", "", {}).content


def test_el_pulso_lo_echa_python_con_topes_segun_el_ritmo(tmp_path):
    from fabula.models.world import parse
    controller, _ = make(tmp_path, StoryClient([]))
    world, _ = parse(WORLD_JSON)
    setup = ARIA | {"mundo": world}
    n = len(controller._steps(setup))
    controller.rng.random = lambda: 0.0  # el azar diría siempre «tensión»
    assert controller._pulse(setup, {"paso": 2}) == "tension"
    assert controller._pulse(setup, {"paso": 2, "pulso": ["tension", 2]}) == "respiro"  # equilibrado: 2 seguidas
    assert controller._pulse(setup | {"ritmo": "trepidante"}, {"paso": 2, "pulso": ["tension", 2]}) == "tension"
    assert controller._pulse(setup | {"ritmo": "tranquilo"}, {"paso": 2, "pulso": ["tension", 1]}) == "respiro"
    controller.rng.random = lambda: 0.99  # y ahora, siempre «respiro»
    assert controller._pulse(setup, {"paso": 2, "pulso": ["respiro", 1]}) == "respiro"
    assert controller._pulse(setup, {"paso": 2, "pulso": ["respiro", 2]}) == "tension"  # el conflicto no tarda
    assert controller._pulse(setup | {"ritmo": "trepidante"}, {"paso": 2, "pulso": ["respiro", 1]}) == "tension"
    assert controller._pulse(setup | {"ritmo": ""}, {"paso": 2, "pulso": ["respiro", 2]}) == "tension"  # partidas de antes
    # el prólogo, el giro, el clímax y las pruebas traen su propio pulso
    for state in ({"paso": 0}, {"paso": n - 3}, {"paso": n - 2}, {"paso": 2, "prueba": {"resultado": "fallo"}}):
        assert controller._pulse(setup, state) == ""


def test_el_narrador_recibe_nombres_libres_sin_los_que_ya_tienen_dueño(tmp_path):
    class NamesClient(WorldClient):
        def chat_json(self, messages, schema, temperature=0, max_tokens=500):
            data = super().chat_json(messages, schema, temperature, max_tokens)
            if "Diseñas el mundo" in messages[0].content:
                assert "nombres_libres" in schema["properties"]
                data = dict(data) | {"nombres_libres": ["Ramiro", "Orsk", "Elara", "Mira", "Lucía López", "ramiro"]}
            return data

    client = NamesClient([analysis(presentes=[MIRA]), analysis()])
    controller, _ = make(tmp_path, client)
    conv = controller.create()
    controller.start_story(conv.id, ARIA)
    controller.create_world(conv.id)
    world = controller.story(conv.id).load_setup()["mundo"]
    assert world["nombres_libres"] == ["Ramiro", "Mira", "Lucía"]  # sin rostros, prohibidos ni repetidos
    play(controller, conv.id, "Empieza")  # aparece Mira: queda pendiente de ficha, así que ya tiene dueña
    "".join(controller.send(conv.id, "Sigo"))
    scene = client.received[-3].content
    assert "Nombres libres: si aparece alguien nuevo, dale el primero que encaje: Ramiro, Lucía." in scene


def test_la_descripcion_del_protagonista_guia_el_mundo_y_su_retrato(tmp_path):
    client = WorldClient([analysis()])
    controller, _ = make(tmp_path, client)
    conv = controller.create()
    who = "la cartera del pueblo, que lee a escondidas las cartas ajenas; pelo rapado"
    controller.start_story(conv.id, ARIA | {"quien": who, "aspecto": ""})
    controller.create_world(conv.id)
    assert who in client.world_prompt and "deben encajar con ello" in client.world_prompt
    setup = controller.story(conv.id).load_setup()
    assert setup["quien"] == who  # se guarda en historia.md
    assert controller._protagonist(setup).sections["Aspecto"] == who  # sin aspecto en la ficha, su retrato la usa
    assert who in controller._setup_message(controller.story(conv.id)).content  # y el narrador la tiene presente


# --- lo que salió de la primera prueba con amigas (diciembre de 2026) ---

def test_volver_a_una_partida_sin_empezar_ensena_su_mundo(tmp_path):
    controller, _ = make(tmp_path, WorldClient([]))
    conv = controller.create()
    controller.start_story(conv.id, ARIA)
    assert controller.world_preview(conv.id)["setup"]["nombre"] == "Aria"  # sin mundo: para rellenar el formulario
    created = controller.create_world(conv.id)
    again = controller.world_preview(conv.id)  # p. ej. tras crear otra partida mientras se generaba
    assert again["world"] == created["world"] and again["tirada"] == created["tirada"]
    assert again["ficha"] == created["ficha"] and again["prologo"] == created["prologo"]
    controller.world_progress[conv.id] = 10
    assert controller.world_preview(conv.id) == {"creando": True}


def test_el_reparto_del_jugador_sobrevive_a_otro_mundo_y_a_cambiar_datos(tmp_path):
    controller, _ = make(tmp_path, WorldClient([]))
    conv = controller.create()
    controller.start_story(conv.id, ARIA)
    controller.create_world(conv.id)
    proposed = [a["puntos"] for a in controller.create_world(conv.id)["ficha"]["aptitudes"]]
    mine = [3, 1, 0, 0] if proposed != [3, 1, 0, 0] else [0, 0, 1, 3]
    assert controller.save_player(conv.id, mine, ["", "", "", ""], {"eres": "cartera curiosa"})
    assert [a["puntos"] for a in controller.create_world(conv.id)["ficha"]["aptitudes"]] == mine  # «Otro mundo»
    controller.start_story(conv.id, ARIA | {"eres": ""})  # «Cambiar datos»
    sheet = controller.create_world(conv.id)["ficha"]
    assert [a["puntos"] for a in sheet["aptitudes"]] == mine and sheet["definidores"]["eres"] == "cartera curiosa"


def test_otra_propuesta_para_un_campo_del_personaje(tmp_path):
    class RerollClient(WorldClient):
        def chat_json(self, messages, schema, temperature=0, max_tokens=500):
            if "Ayudas a crear el protagonista" in messages[0].content:
                self.reroll_prompt = messages[0].content
                return {"texto": "Remiendo redes y oigo lo que el puerto calla."}
            return super().chat_json(messages, schema, temperature, max_tokens)

    client = RerollClient([])
    controller, _ = make(tmp_path, client)
    conv = controller.create()
    controller.start_story(conv.id, ARIA)
    assert controller.reroll_player(conv.id, "eres", "ladrona") is None  # sin mundo, nada
    controller.create_world(conv.id)
    assert controller.reroll_player(conv.id, "eres", "ladrona") == "Remiendo redes y oigo lo que el puerto calla."
    assert "distinto de esto: ladrona" in client.reroll_prompt and "oficio o su don" in client.reroll_prompt


def test_con_un_protagonista_menor_no_hay_romance_ni_obsesion(tmp_path):
    from fabula.models.world import is_minor, wants_romance
    assert is_minor({"edad": "11"}) and is_minor({"edad": "una niña"}) and not is_minor({"edad": "unos 30"})
    assert not is_minor({}) and not wants_romance(ARIA | {"edad": "12"}) and wants_romance(ARIA)
    client = WorldClient([])
    controller, _ = make(tmp_path, client)
    conv = controller.create()
    controller.start_story(conv.id, ARIA | {"edad": "10", "obsesion": "siempre"})
    controller.create_world(conv.id)
    assert "menor de edad" in client.world_prompt and "Edad: 10" in client.world_prompt
    assert "interes_romantico" not in client.world_schema["properties"]
    assert "obsesivos" not in controller.story(conv.id).load_state()


def test_quien_es_el_interes_romantico_lo_sortea_python(tmp_path):
    from fabula.models.world import romance_rule
    assert "alguien nuevo" in romance_rule("", "nuevo")
    assert "Es el rostro_acecho: usa exactamente su mismo nombre" in romance_rule("", "rostro_acecho")
    client = WorldClient([])
    controller, _ = make(tmp_path, client)
    controller.rng.choice = lambda xs: "rostro_cambia" if "rostro_cambia" in xs else xs[0]
    conv = controller.create()
    controller.start_story(conv.id, ARIA | {"interes_quien": "uno de los rostros"})
    controller.create_world(conv.id)
    assert "Es el rostro_cambia" in client.world_prompt


def test_la_edad_del_interes_romantico_y_siempre_adulto(tmp_path):
    client = WorldClient([])
    controller, _ = make(tmp_path, client)
    conv = controller.create()
    controller.start_story(conv.id, ARIA | {"interes_edad": "unos 40"})
    controller.create_world(conv.id)
    assert "edad aproximada: unos 40" in client.world_prompt and "siempre adulto" in client.world_prompt
    controller.start_story(conv.id, ARIA | {"interes_edad": "16"})  # un menor no puede ser interés romántico
    controller.create_world(conv.id)
    assert "edad aproximada: 16" not in client.world_prompt


def test_el_obsesivo_deja_senales_aunque_no_este_en_escena(tmp_path):
    client = WorldClient([analysis()])
    controller, _ = make(tmp_path, client)
    conv = controller.create()
    controller.start_story(conv.id, ARIA | {"obsesion": "siempre"})
    controller.create_world(conv.id)
    story = controller.story(conv.id)
    lurker = story.load_state()["obsesivos"][0]
    controller.rng.random = lambda: 0.0  # el azar dice que hoy se nota
    scene = controller._scene_message(story, story.load_state() | {"presentes": []}, "Miro el mar").content
    assert f"{lurker} no está en escena, pero se nota su atención" in scene


def test_el_jugador_elige_las_relaciones_que_se_siguen(tmp_path):
    from fabula.models.world import relations
    assert relations({}) == ["afinidad", "confianza", "atracción", "obsesión"]  # partidas de antes: todas
    assert relations({"relaciones": ["obsesión", "afinidad"]}) == ["afinidad", "obsesión"]
    assert relations({"relaciones": ["afinidad", "atracción", "obsesión"], "edad": "12"}) == ["afinidad"]
    client = WorldClient([analysis()])
    controller, _ = make(tmp_path, client)
    conv = controller.create()
    controller.start_story(conv.id, ARIA | {"relaciones": ["afinidad", "confianza"], "obsesion": "siempre"})
    controller.create_world(conv.id)
    story = controller.story(conv.id)
    assert story.load_setup()["relaciones"] == ["afinidad", "confianza"]
    assert "obsesivos" not in story.load_state()  # sin obsesión marcada, nunca hay obsesivo secreto
    for c in story.characters.all():
        assert not {"atracción", "obsesión"} & set(c.feelings)


def test_los_papeles_se_ensenan_como_etiquetas_separadas(tmp_path):
    from fabula.models.world import parse, public_view, role_tags
    assert role_tags("rival amable: tiene sus razones y interés romántico") == ["rival amable: tiene sus razones",
                                                                                "interés romántico"]
    assert role_tags("sospechoso") == ["sospechoso"] and role_tags("") == []
    romance = {"nombre": "Bram", "quien": "herrero", "quiere": "", "oculta": "", "aspecto": "alto"}
    world, faces = parse(WORLD_JSON | {"interes_romantico": romance})
    shown = public_view(world, faces)
    assert "*intenta cambiar las cosas frente a la amenaza vigente* · *interés romántico*" in shown
    assert "vigente y interés romántico" not in shown


def test_en_una_ambientacion_realista_los_nombres_son_reales(tmp_path):
    """Antes, siempre «inventados y raros»: terror en una ciudad de hoy con Caelum, Belenus e Ivoris."""
    from fabula.models.world import realistic
    from fabula.models import portraits
    from fabula.models.characters import LOOKS, Character
    assert realistic({"ambientacion": ["Contemporánea urbana"]}) and realistic({"ambientacion": ["Urbano"]})
    assert realistic({"ambientacion": [], "fantasia": "ninguna"})
    assert not realistic({"ambientacion": ["Contemporánea urbana", "Fantasía"]}) and not realistic({"ambientacion": []})
    client = WorldClient([])
    controller, _ = make(tmp_path, client)
    conv = controller.create()
    controller.start_story(conv.id, ARIA | {"ambientacion": ["Contemporánea urbana"]})
    controller.create_world(conv.id)
    assert "Nombres de personas reales y corrientes" in client.world_prompt and "raros" not in client.world_prompt
    controller.start_story(conv.id, ARIA | {"ambientacion": ["Fantasía"]})
    controller.create_world(conv.id)
    assert "Nombres inventados, raros" in client.world_prompt
    ilo = Character("Ilo", "herrero", {LOOKS: "calvo"})
    assert "Retrato en pintura" in portraits.prompt(ilo, {"ambientacion": ["Contemporánea urbana"]})
    assert "Retrato de fantasía" in portraits.prompt(ilo, {"ambientacion": ["Fantasía"]})


# --- la ficha del mundo (PLAN.md, 13) ---

def test_el_mundo_se_crea_en_dos_llamadas_marco_y_personas(tmp_path):
    client = WorldClient([analysis()])
    controller, _ = make(tmp_path, client)
    conv = controller.create()
    controller.start_story(conv.id, ARIA)
    controller.create_world(conv.id)
    # primero el marco: cómo funciona, sus capas de verdad y lo fantástico
    assert "reglas" in client.frame_schema["properties"] and "fantastico" in client.frame_schema["properties"]
    assert "rostro_aprovecha" not in client.frame_schema["properties"]
    # después, sobre ese marco, las personas, la misión y los lugares
    assert "El marco:" in client.people_prompt and "nadie sale de noche sin farol" in client.people_prompt
    assert "la niebla guarda las voces de los muertos" in client.people_prompt
    assert "Si algo choca, manda este orden" in client.people_prompt  # un solo orden de prioridad
    assert "por encima de todo" not in client.world_prompt
    assert "reglas" in client.world_schema["properties"]["localizaciones"]["items"]["properties"]


def test_sin_fantasia_no_se_pide_nada_fantastico(tmp_path):
    client = WorldClient([analysis()])
    controller, _ = make(tmp_path, client)
    conv = controller.create()
    controller.start_story(conv.id, ARIA | {"fantasia": "ninguna"})
    controller.create_world(conv.id)
    assert "fantastico" not in client.frame_schema["properties"]
    assert "capas" in client.frame_schema["properties"]  # las reglas y los secretos, en todas las historias


def test_la_ficha_del_mundo_se_guarda_y_la_recibe_el_narrador(tmp_path):
    from fabula.models.world import narrator_view
    client = WorldClient([analysis()])
    controller, _ = make(tmp_path, client)
    conv = controller.create()
    controller.start_story(conv.id, ARIA)
    controller.create_world(conv.id)
    world = controller.story(conv.id).load_setup()["mundo"]  # releído de historia.md
    assert world["prohibido"].startswith("decir el nombre de un muerto")
    assert world["rumor"] == "los muertos hablan en la niebla"
    assert world["secreto"] == "La protagonista ya murió una vez."  # la tercera capa
    assert world["fantastico"][0].startswith("la niebla guarda las voces de los muertos (conocido)")
    view = narrator_view(world)
    assert "Cómo funciona: Quién manda: el campanero" in view and "no inventes nada más imposible" in view


def test_lo_fantastico_oculto_no_sale_en_el_panel_sin_spoilers(tmp_path):
    client = WorldClient([analysis()])
    controller, _ = make(tmp_path, client)
    conv = controller.create()
    controller.start_story(conv.id, ARIA)
    controller.create_world(conv.id)
    story = controller.story(conv.id)
    setup = story.load_setup()
    setup["mundo"]["fantastico"].append("un pacto con la niebla (oculto) | Precio: un recuerdo")
    story.save_setup(setup)
    assert len(controller.sheets(conv.id)["mundo"]["fantastico"]) == 1
    assert len(controller.sheets(conv.id, spoilers=True)["mundo"]["fantastico"]) == 2


def test_los_lugares_llevan_quien_y_reglas():
    from fabula.models.world import _places, place_parts
    line = _places([{"nombre": "El Muelle Mudo", "descripcion": "muelle con faroles rotos", "quien": "Orsk",
                     "reglas": "nadie pesca de noche", "objetivo": "recoger aceite"}])[0]
    assert line == ("El Muelle Mudo: muelle con faroles rotos | Quién: Orsk | Reglas: nadie pesca de noche "
                    "| Objetivo: recoger aceite")
    assert place_parts(line) == {"nombre": "El Muelle Mudo", "descripcion": "muelle con faroles rotos",
                                 "quien": "Orsk", "reglas": "nadie pesca de noche", "objetivo": "recoger aceite"}
    assert place_parts("La Abadía: campanas | Objetivo: el badajo")["objetivo"] == "el badajo"  # los de antes


def test_las_cartas_de_las_tensiones_sortean_semillas_de_su_palo():
    import random
    from fabula.models.tarot import SEEDS
    from fabula.models.world import conflict_hint
    rng = random.Random(1)
    hint = conflict_hint({"posicion": "amenaza_vigente", "carta": "Seis de Oros", "invertida": True}, rng)
    offered = hint.partition("sin copiarla): ")[2].split("; ")
    assert len(offered) == 3 and set(offered) <= set(SEEDS["Oros"])
    # distintas partidas, distintas semillas
    assert len({conflict_hint({"posicion": "situacion", "carta": "Rey de Espadas"}, rng) for _ in range(5)}) > 1
    everything = {s for suit in SEEDS.values() for s in suit}  # los mayores, comodines: de todos los palos
    offered = conflict_hint({"posicion": "amenaza_acecho", "carta": "La Torre"}, rng).partition("sin copiarla): ")[2]
    assert set(offered.split("; ")) <= everything
    assert conflict_hint({"posicion": "rostro_cambia", "carta": "As de Copas"}, rng) == ""  # no es una tensión


def test_el_interes_romantico_casi_siempre_es_alguien_nuevo_salvo_que_se_elija():
    import random
    from fabula.models.world import ROMANCE_FACES, romance_slot
    rng = random.Random(7)
    slots = [romance_slot({}, rng) for _ in range(1000)]
    assert 600 < slots.count("nuevo") < 800 and set(slots) - {"nuevo"} <= set(ROMANCE_FACES)  # al azar: unas 7 de 10
    assert {romance_slot({"interes_quien": "alguien nuevo"}, rng) for _ in range(50)} == {"nuevo"}
    assert {romance_slot({"interes_quien": "uno de los rostros"}, rng) for _ in range(50)} == set(ROMANCE_FACES)
