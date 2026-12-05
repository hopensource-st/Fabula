import random
import shutil
import threading
from collections.abc import Iterator
from pathlib import Path

from fabula.models.analyst import analyze, summarize
from fabula.models.characters import (CLASH, HIDES, LOOKS, MEMORIES, PRONOUNS, ROLE, SEEMS, THOUGHTS, WANTS, Character, CharacterBook,
                                      mentioned, same_person, slug)
from fabula.models.conversation import Conversation, Message
from fabula.models import feelings as feel
from fabula.models.conversation_store import ConversationStore
from fabula.models.llm_client import OllamaClient
from fabula.models.story import Story
from fabula.models.tarot import discard, draw, draw_vision, label, new_decks
from fabula.models import trial
from fabula.models import consequences as conseq
from fabula.models import plots, portraits
from fabula.models.narrator_prompt import LENGTH_REMINDER
from fabula.models.used_names import UsedNames
from fabula.models.world import (APTITUDES, INTENSITY, generate_next, DEFINERS, FANTASY, POSITIONS, ROMANCE_ROLE, adventure_kinds, adventure_steps, aptitude_lines, aptitudes,
                                 card_name, custom_feelings, definers, free_names, generate as generate_world, narrator_view, place_line,
                                 is_minor, MINOR_RULE, relations, role_tags, kinds, player_line, public_view, scale_rule, spread_positions, titles, wants_romance,
                                 DURATIONS, generate_missions, mission_index, reroll_player)


MAX_PRESENT = 3          # personajes en escena con ficha completa para el narrador
MAX_ABSENT = 6           # personajes fuera de escena que se le recuerdan (los vistos más recientemente)
RECENT_TURNS = 6         # turnos que el narrador recibe enteros; los anteriores, resumidos
SUMMARY_CHUNK = 4        # turnos que se resumen de una vez (en 2-3 frases)
LOG_SENT = 12            # líneas del registro de la aventura que recibe el narrador (una por paso terminado)
SUMMARY_SENT = 15        # trozos de resumen que se envían (~40 tokens cada uno)
# turnos mínimos en cada paso de la aventura según el ritmo (con 2, saltaba de un asunto a otro sin cerrar ninguno)
MIN_STEP_TURNS = {"tranquilo": 4, "equilibrado": 3, "trepidante": 2}
MAX_STEP_TURNS = 10      # si en estos turnos no se cumple el paso, se pasa al siguiente igualmente
INFLUENCE_MAX = 3        # cartas de Influencia: se empieza con estas y no se pasa de aquí
OBSESSION_CHANCE = {"nunca": 0.0, "a veces": 0.25, "siempre": 1.0}  # de que haya un obsesivo secreto
# con qué obsesión empieza: con 4 ya se le nota («le cuesta disimular»); con 1 pasaba desapercibido muchos turnos
OBSESSION_START = 4.0
OBSESSION_SIGNS = 0.35  # probabilidad, cada turno que no está en escena, de que deje alguna señal
CLIMAX_CLOCK = 4         # casillas del reloj del clímax: un éxito total marca 2 y uno con precio, 1
CLIMAX_TURN_LIMIT = 20   # si en estos turnos no se llena el reloj, el clímax termina igualmente (que nunca se atasque)
APPEARANCES_TO_CREATE = 2  # turnos distintos en que debe salir un nombre para crearle ficha (evita figurantes)
PENDING_FORGET = 20      # turnos sin volver a salir tras los que se olvida un nombre pendiente
# el pulso de cada turno lo echa Python a suertes, según el ritmo elegido (no la IA, que tiende a meter peligro siempre):
# ritmo → (probabilidad de tensión, máximo de turnos de tensión seguidos, máximo de respiros seguidos)
RHYTHM = {"tranquilo": (0.35, 1, 3), "equilibrado": (0.5, 2, 2), "trepidante": (0.65, 3, 1)}
WORLD_CHARS = 5500       # lo que suele ocupar el JSON de un mundo: para enseñar el avance en porcentaje
SLOW_WORLD = ("La IA de este ordenador ha tardado demasiado en crear el mundo. Prueba el modelo Ligero o, mejor, "
              "una IA de internet: pulsa «Cambiar» junto al modelo y elige «En internet, con tu clave».")
PROTAGONIST_FILE = "protagonista.png"  # su retrato (no tiene ficha); ningún personaje se llama así por slug
PORTRAIT_MAX_BYTES = 8 * 1024 * 1024  # retratos que pone el jugador (la página ya los reduce antes de enviarlos)
IMAGE_SIGNATURES = (b"\x89PNG", b"\xff\xd8\xff", b"GIF8", b"RIFF")  # PNG, JPG, GIF y WEBP (RIFF…WEBP)
EVENT_TURNS = (1, 4)    # turnos mínimos y máximos de un paso que mueve el mundo (Q3, Q5, Q6): un golpe, no una escena
PULSE = {
    # «tension» se completa con la tensión propia de la trama (plots.py: en romance, emocional, no peligro)
    "tension": "Pulso de este turno: tensión. Trae {tension}, aunque sea pequeño.",
    "prueba_suave": "Ya ha habido mucha tensión seguida: narra el resultado de la prueba sin añadir complicaciones "
                    "nuevas, y que al final la escena respire.",
    "respiro": "Pulso de este turno: respiro. Nada de peligros ni problemas nuevos: calma, cercanía, humor, un "
               "descubrimiento o un momento entre personajes. Cierra con un gancho suave (una pregunta, una mirada, "
               "una invitación).",
}


class ChatController:
    """Coordina la Vista con los modelos: partidas guardadas, sus fichas de personajes y el cliente de Ollama.

    Cada turno tiene dos pasos:
      1. send():         el narrador cuenta lo que pasa (en streaming, para leerlo según se escribe).
      2. analyze_last(): el analista lee ese turno y Python actualiza las fichas.
    """

    def __init__(self, client: OllamaClient, store: ConversationStore, max_context_tokens: int, stories_dir: Path,
                 painter=None):
        self.client = client  # se reciben desde fuera: en los tests se cambian por otros
        self.store = store
        self.stories_dir = stories_dir
        self.used_names = UsedNames(stories_dir.parent / "nombres_usados.json")  # para no repetirlos entre partidas
        # se reserva un cuarto del contexto para que quepa la respuesta del modelo
        self.history_tokens = max_context_tokens * 3 // 4
        self.rng = random.Random()
        self._analysis_lock = threading.Lock()  # dos análisis a la vez escribirían las mismas fichas
        # la tarjeta gráfica no da para narrar y pintar a la vez: quien la use, la coge entera
        self._gpu_lock = threading.Lock()
        self.painter = painter  # pinta una tanda de retratos (image_setup.paint); None si no hay motor de imágenes
        self.world_progress: dict[int, int] = {}  # partida → caracteres que lleva escritos el mundo que se crea
        self.inventing: dict[int, str] = {}  # partida → trama libre que la IA está inventando (antes del mundo)

    def world_status(self, conversation_id: int) -> int | None:
        """Cuánto lleva escrito la IA del mundo que se está creando (caracteres), o None si no se está creando."""
        return self.world_progress.get(conversation_id)

    def plot_status(self, conversation_id: int) -> str | None:
        """La trama libre que la IA está inventando para esta partida, o None si no está en ello."""
        return self.inventing.get(conversation_id)

    def story(self, conversation_id: int) -> Story:
        return Story(self.stories_dir / str(int(conversation_id)))

    # --- partidas ---

    def list_conversations(self) -> list[dict]:
        return self.store.list()

    def create(self) -> Conversation:
        conversation = self.store.create()
        # SQLite reutiliza los números de partidas borradas: si quedó algo de una anterior con este número
        # (p. ej. Windows no dejó borrar una ficha abierta), se limpia para no heredar sus personajes
        self.story(conversation.id).delete()
        return conversation

    def get(self, conversation_id: int) -> Conversation | None:
        return self.store.get(conversation_id)

    def start_story(self, conversation_id: int, setup: dict) -> bool:
        """Guarda lo elegido al empezar (tipo de historia y protagonista). Devuelve False si la partida no existe.
        El mundo se borra: hay que generarlo de nuevo para lo elegido."""
        if not self.store.rename(conversation_id, f"{setup['nombre']} · {' / '.join(setup['generos'] + setup.get('ambientacion', []))}"):
            return False
        story = self.story(conversation_id)
        before = story.load_setup() or {}  # «Cambiar datos»: lo que el jugador ya escribió de su personaje se conserva
        kept = {k: before[k] for k in (*DEFINERS, "aspecto", "aptitudes") if not setup.get(k) and before.get(k)}
        story.save_setup(setup | kept | {"mundo": None})
        story.characters.clear()  # los rostros pertenecen al mundo, que hay que crear de nuevo
        shutil.rmtree(self._portraits_dir(story), ignore_errors=True)
        return True

    def create_world(self, conversation_id: int) -> dict | None:
        """Genera (o vuelve a generar, con «Otro mundo») el mundo de la historia a partir de una tirada de cartas nueva.
        Devuelve {"world": markdown sin el secreto, "tirada": [...], "prologo": carta}
        o {"error": ...}; None si la partida no existe o no tiene historia elegida."""
        story = self.story(conversation_id)
        setup = story.load_setup()
        if setup is None or self.store.get(conversation_id) is None:
            return None
        if not self.client.model:
            return {"error": "Primero elige un modelo de IA."}
        # la trama se decide una vez, aquí, y se guarda: así la partida no cambia de estructura a mitad
        setup["trama"] = plots.detect(setup["generos"], wants_romance(setup))
        decks = new_decks(self.rng)
        spread = [{"posicion": key} | draw_vision(decks, self.rng) for key in spread_positions(setup)]
        self.world_progress[conversation_id] = 0
        try:
            # las tramas sin plantilla las inventa la IA antes del mundo, que ya se crea con ellas
            if setup["trama"][0] not in plots.PLOTS:  # la principal es libre: tarda, y la página lo dice
                self.inventing[conversation_id] = setup["trama"][0]
            setup["tramas_libres"] = plots.invent(self.client, setup, kinds(setup), scale_rule(setup))
            self.inventing.pop(conversation_id, None)
            world, faces = generate_world(self.client, setup, spread, used=self.used_names.recent(), rng=self.rng,
                                          on_progress=lambda n: self.world_progress.__setitem__(conversation_id, n))
        except TimeoutError:
            return {"error": SLOW_WORLD}
        except (OSError, ValueError) as e:
            return {"error": SLOW_WORLD if "timed out" in str(e) else f"No se pudo crear el mundo: {e}"}
        finally:
            self.world_progress.pop(conversation_id, None)
            self.inventing.pop(conversation_id, None)
        world["aptitudes_ia"] = world["aptitudes"]  # lo propuesto: para saber si el jugador lo cambia (save_player)
        if setup.get("aptitudes"):
            world["aptitudes"] = setup["aptitudes"]
        story.save_setup(setup | {"mundo": world})
        story.save_plots(setup["tramas_libres"])
        story.characters.clear()  # «Otro mundo»: fuera los rostros del anterior
        shutil.rmtree(self._portraits_dir(story), ignore_errors=True)
        custom = custom_feelings(world)
        # obsesión secreta (se elige en el formulario; idea del motor LW): uno de los rostros, al azar, está obsesionado
        # contigo y lo esconde. Quién es (y si lo hay, con «a veces») solo lo sabe estado.json
        chance = (OBSESSION_CHANCE.get(setup.get("obsesion"), OBSESSION_CHANCE["a veces"])
                  if "obsesión" in relations(setup) else 0.0)  # sin obsesión entre las relaciones, nunca
        obsessive = self.rng.choice(faces)["nombre"] if faces and self.rng.random() < chance else ""
        for face in faces:  # los rostros nacen con su ficha completa
            sections = {ROLE: face["papel"], SEEMS: face.get("aparenta", ""), WANTS: face.get("quiere", ""),
                        HIDES: face.get("oculta", "")}
            if face.get("choque"):
                sections[CLASH] = face["choque"]
            if face.get("aspecto"):
                sections[LOOKS] = face["aspecto"]
            if face["papel"].endswith(ROMANCE_ROLE[1]) and setup.get("interes_pronombres"):  # los elige el jugador
                sections[PRONOUNS] = setup["interes_pronombres"]
            elif face.get("pronombres"):
                sections[PRONOUNS] = face["pronombres"]
            character = Character(face["nombre"], face.get("quien", ""), sections | {THOUGHTS: "", MEMORIES: ""})
            start = {k: v for k, v in (feel.ROMANCE_START if face["papel"].endswith(ROMANCE_ROLE[1])
                                       else feel.START).items() if k in relations(setup)}
            if face["nombre"] == obsessive:
                start["obsesión"] = OBSESSION_START
            character.set_feelings(start | {name: feel.CUSTOM_START for name, _ in custom})
            story.characters.save(character)
        # una carta boca abajo por cada paso de la aventura (menos «Después», que es juego libre); se revelan al llegar
        steps = [draw_vision(decks, self.rng) for _ in self._steps(setup | {"mundo": world})[:-1]]
        # la Influencia: cartas de Números que el jugador guarda (y ve) entre turnos; en una prueba puede jugarlas
        influence = [draw(decks, "numeros", self.rng, keep=True) for _ in range(INFLUENCE_MAX)]
        state = {"mazos": decks, "tirada": spread, "cartas_pasos": steps,  # la aventura empieza en el primer paso
                 "influencia": influence, "consecuencias": conseq.empty()}
        story.save_state(state | ({"obsesivos": [obsessive]} if obsessive else {}))
        self.used_names.add(world["nombre"], *(f["nombre"] for f in faces),
                            *(p.partition(":")[0] for p in world["localizaciones"]))
        return self._preview(setup | {"mundo": world}, story.load_state(), faces)

    def _preview(self, setup: dict, state: dict, faces: list[dict]) -> dict:
        """El mundo recién creado, para la tarjeta de antes de empezar: {"world", "tirada", "ficha", "prologo"}."""
        steps = state.get("cartas_pasos") or []
        return {"world": public_view(setup["mundo"], faces, titles(setup)),
                "tirada": self._spread_view(state.get("tirada", []), setup), "ficha": self._player_sheet(setup),
                "prologo": label(steps[0]["carta"], steps[0]["invertida"]) if steps else ""}

    def world_preview(self, conversation_id: int) -> dict | None:
        """Al volver a una partida sin empezar: {"creando": True} si su mundo se está creando; si ya está creado, lo
        mismo que create_world; además, {"setup": lo elegido} para rellenar el formulario («Cambiar datos»). None si no existe."""
        conversation = self.store.get(conversation_id)
        if conversation is None:
            return None
        if conversation_id in self.world_progress:
            return {"creando": True}
        story = self.story(conversation_id)
        setup = story.load_setup()
        if not setup or not setup.get("mundo"):
            return {"setup": setup}
        world = setup["mundo"]
        faces = [{"nombre": c.name, "papel": c.sections.get(ROLE, ""), "quien": c.description, "choque": c.sections.get(CLASH, "")}
                 for c in story.characters.all()]
        order = [r.partition(":")[0].strip() for r in world.get("rostros", [])]  # en el orden del mundo
        faces.sort(key=lambda f: order.index(f["nombre"]) if f["nombre"] in order else len(order))
        return self._preview(setup, story.load_state(), faces) | {"setup": setup}

    def reroll_player(self, conversation_id: int, key: str, current: str) -> str | None:
        """Otra propuesta para un campo del protagonista (un Definidor o el aspecto). None si no hay mundo.
        Lanza OSError o ValueError si la IA falla."""
        setup = self.story(conversation_id).load_setup()
        if not setup or not setup.get("mundo") or self.store.get(conversation_id) is None:
            return None
        return reroll_player(self.client, setup, key, current)

    @staticmethod
    def _player_sheet(setup: dict) -> dict:
        """Lo que el jugador puede ver y cambiar de su personaje: aptitudes, Definidores y aspecto."""
        return {"aptitudes": aptitudes(setup.get("mundo")), "definidores": definers(setup),
                "aspecto": setup.get("aspecto", "")}

    def save_player(self, conversation_id: int, points: list[int], notes: list[str], defs: dict[str, str]) -> bool:
        """Guarda los cambios del jugador a su ficha en la vista previa del mundo: reparto de las aptitudes
        (se corrige si no suma 4), su descripción, el aspecto y los Definidores. Un Definidor pasa a ser del
        jugador solo si lo ha cambiado: los que no toca siguen siendo propuesta del mundo y «Otro mundo» los renueva.
        False si no hay mundo."""
        story = self.story(conversation_id)
        setup = story.load_setup()
        if not setup or not setup.get("mundo") or self.store.get(conversation_id) is None:
            return False
        setup["mundo"]["aptitudes"] = aptitude_lines(points, notes)
        if setup["mundo"]["aptitudes"] != setup["mundo"].get("aptitudes_ia"):  # las ha cambiado: se conservan
            setup["aptitudes"] = setup["mundo"]["aptitudes"]
        shown = definers(setup)
        for k in DEFINERS:
            value = " ".join(defs.get(k, "").split())
            if value != shown[k]:
                setup[k] = value
        setup["aspecto"] = " ".join(defs.get("aspecto", "").split())
        story.save_setup(setup)
        return True

    @staticmethod
    def _spread_view(spread: list[dict], setup: dict) -> list[dict]:
        names = titles(setup)
        return [{"posicion": c["posicion"], "titulo": names.get(c["posicion"], c["posicion"]),
                 "carta": card_name(c),  # sin palabras clave: se ve cómo la leyó la IA (o, si no lo dijo, su sentido)
                 "lectura": c.get("lectura") or label(c["carta"], c["invertida"]).partition(" — ")[2]} for c in spread]

    def _step_cards(self, setup: dict, state: dict, spoilers: bool) -> list[dict]:
        """Las cartas de los pasos para el panel: las de pasos aún no alcanzados, boca abajo (salvo con spoilers)."""
        steps, cards = self._steps(setup), state.get("cartas_pasos", [])
        return [{"titulo": title, "carta": label(c["carta"], c["invertida"])
                 if i <= state.get("paso", 0) or spoilers else ""}
                for i, ((title, _), c) in enumerate(zip(steps, cards))]

    def delete(self, conversation_id: int) -> bool:
        self.story(conversation_id).delete()
        return self.store.delete(conversation_id)

    def clear(self, conversation_id: int) -> bool:
        """Reinicia la partida: la historia empieza de cero y sus personajes desaparecen."""
        self.story(conversation_id).delete()
        return self.store.clear_messages(conversation_id)

    def delete_all(self) -> None:
        for conversation in self.store.list():
            self.story(conversation["id"]).delete()
        self.store.delete_all()

    # --- fichas para el panel de la página ---

    def sheets(self, conversation_id: int, spoilers: bool = False) -> dict | None:
        """Todo lo que el jugador puede consultar de su partida, listo para mostrar.
        Sin spoilers, se tapan lo que ocultan los personajes y el secreto del mundo."""
        if self.store.get(conversation_id) is None:
            return None
        story = self.story(conversation_id)
        setup = story.load_setup() or {}
        state = story.load_state()
        world = dict(setup.get("mundo") or {})
        if world and not spoilers:
            world.pop("secreto", None)
        present = set(state.get("presentes", []))
        characters = []
        for c in sorted(story.characters.all(), key=lambda c: (c.name not in present, c.name.lower())):
            role = c.sections.get(ROLE, "")
            sheet = {"nombre": c.name, "descripcion": c.description, "en_escena": c.name in present,
                     "papel": role, "papeles": role_tags(role), "aspecto": c.sections.get(LOOKS, ""), "aparenta": c.sections.get(SEEMS, ""), "quiere": c.sections.get(WANTS, ""),
                     "choque": c.sections.get(CLASH, ""), "pronombres": c.sections.get(PRONOUNS, ""), "pensamientos": c.thoughts, "recuerdos": c.memories,
                     "sentimientos": feel.for_panel(c.feelings, self._hidden(setup), spoilers),
                     "retrato": self._portrait_url(conversation_id, story, c)}
            if spoilers:
                sheet["oculta"] = c.sections.get(HIDES, "")
            characters.append(sheet)
        player = {k: setup.get(k, "") for k in ("nombre", "pronombres", "quien", "generos", "ambientacion", "registro", "tono", "intensidad")}
        player |= (self._player_sheet(setup) | {"influencia": state.get("influencia", []),
                                                "consecuencias": self._consequences_view(state),
                                                "retrato": self._portrait_url(conversation_id, story, None,
                                                                              self._portraits_dir(story) / PROTAGONIST_FILE),
                                                "pintor": bool(self.painter)}) if setup else {}
        steps = self._steps(setup)
        step = steps[min(state.get("paso", 0), len(steps) - 1)][0] if steps else ""
        return {"protagonista": player if setup else None, "mundo": world or None, "personajes": characters,
                "tirada": self._spread_view(state.get("tirada", []), setup), "etiquetas": titles(setup),
                "cartas_pasos": self._step_cards(setup, state, spoilers),
                "lugares": self._places(world, state),
                "lugar": state.get("lugar", ""), "paso": step if spoilers else "",
                "objetivo": self._goal(setup, state), "reloj": self._clock_view(setup, state),
                "progreso": self._progress_view(setup, state),
                "fin_aventura": bool(state.get("fin_aventura")),
                "cronica": story.load_chronicle(), "resumen": story.load_summary()}

    @staticmethod
    def _places(world: dict, state: dict) -> list[dict]:
        """Lugares de la misión y los que el narrador ha ido añadiendo, con dónde está y dónde ha estado."""
        here = state.get("lugar", "").strip().lower()
        visited = {v.strip().lower() for v in state.get("visitados", [])}
        places = []
        for entry in world.get("localizaciones", []):
            name, _, rest = entry.partition(":")
            desc, _, goal = rest.partition("| Objetivo:")
            places.append({"nombre": name.strip(), "descripcion": desc.strip(), "objetivo": goal.strip(),
                           "mision": True})
        known = {p["nombre"].lower() for p in places}
        places += [{"nombre": v, "descripcion": "", "objetivo": "", "mision": False}
                   for v in state.get("visitados", []) if v.strip().lower() not in known]
        for p in places:
            p["aqui"] = p["nombre"].lower() == here
            p["visitado"] = p["nombre"].lower() in visited
        return places

    # --- paso 1: narrar ---

    def send(self, conversation_id: int, text: str, choice: str = "", own_telling: str = "") -> Iterator[str] | None:
        """Devuelve la narración trozo a trozo, o None si la partida no existe.
        Si hay una prueba resuelta, `choice` es lo elegido en un éxito con complicación («precio» o «retirarse»)
        y `own_telling`, lo que cuenta el jugador de su éxito total («Cuéntalo tú»)."""
        conversation = self.store.get(conversation_id)
        if conversation is None:
            return None
        return self._stream(conversation, text, choice, own_telling)

    def _stream(self, conversation: Conversation, text: str, choice: str = "", own_telling: str = "") -> Iterator[str]:
        if not self.client.model:
            yield "*Primero elige un modelo de IA.*"
            return
        story = self.story(conversation.id)
        state = story.load_state()
        if state.get("terminada"):
            yield "*La historia ha terminado.*"
            return
        # arriba lo que casi no cambia (Ollama lo reutiliza de un turno a otro); abajo lo que cambia cada turno
        extra = [m for m in [self._setup_message(story), self._summary_message(story), self._log_message(story)] if m]
        pulse = self._pulse(story.load_setup() or {}, state)
        tail = [m for m in [self._scene_message(story, state, text, pulse),
                            self._trial_message(state.get("prueba"), choice, own_telling,
                                                story.load_setup() or {})] if m]
        if state.get("final") != "epilogo":
            tail.append(Message("system", LENGTH_REMINDER))
        else:
            tail.append(Message("system", "La aventura ha terminado y el jugador quiere cerrar la historia aquí. "
                                          "Cuenta el final: un epílogo de 100 a 160 palabras con lo que fue del "
                                          "protagonista y de los personajes. No dejes nada abierto ni preguntes."))
        conversation.add("user", text)
        window = conversation.context_window(self.history_tokens, extra, tail, skip=state.get("resumidos", 0))
        reply = []
        try:
            with self._gpu_lock:  # si se están pintando retratos, espera a que acaben
                for chunk in self.client.stream_chat(window):
                    reply.append(chunk)
                    yield chunk
        except OSError as e:  # URLError y los errores de Ollama o de la API son OSError
            yield f"\n\n*No puedo hablar con la IA: {e}*"
            return  # no se guarda nada: así no queda un turno sin respuesta
        self.store.add_message(conversation.id, "user", text)
        self.store.add_message(conversation.id, "assistant", "".join(reply))
        state = story.load_state()
        # la racha del pulso; una prueba narrada cuenta como tensión, y el prólogo, el giro y el clímax la cortan
        kind = "tension" if pulse == "prueba_suave" else pulse or ("tension" if "resultado" in state.get("prueba", {}) else "")
        last, streak = state.get("pulso") or ["", 0]
        state["pulso"] = [kind, streak + 1 if kind == last else 1] if kind else ["", 0]
        if "resultado" in state.get("prueba", {}):  # la prueba ya está narrada
            state.pop("prueba")
        if state.get("final"):  # el final dramático ya está contado: la partida se cierra
            state["terminada"] = True
        if getattr(self.client, "last_usage", None):  # tokens reales, para medir (ver estado.json)
            state["tokens_ultimo_turno"] = self.client.last_usage
        story.save_state(state)

    # --- retratos de los personajes (ver models/portraits.py e image_setup.py) ---

    @staticmethod
    def _portraits_dir(story: Story) -> Path:
        return story.folder / "imagenes"

    def _portrait_path(self, story: Story, character: Character) -> Path:
        return self._portraits_dir(story) / f"{slug(character.name)}.png"

    def _portrait_url(self, conversation_id: int, story: Story, character: Character | None,
                      path: Path | None = None) -> str:
        path = path or self._portrait_path(story, character)
        if not path.exists():
            return ""
        return f"/conversations/{int(conversation_id)}/retratos/{path.name}?v={int(path.stat().st_mtime)}"

    def portrait_file(self, conversation_id: int, filename: str) -> Path | None:
        path = self._portraits_dir(self.story(conversation_id)) / filename
        return path if path.is_file() else None

    def wants_portraits(self, conversation_id: int) -> bool:
        setup = self.story(conversation_id).load_setup() or {}
        return bool(self.painter) and setup.get("imagenes") == "sí"

    def paint_portraits(self, conversation_id: int) -> dict | None:
        """Pinta los retratos que falten (rostros recién creados, personajes nuevos) en una sola tanda: saca a Gemma
        de la tarjeta, arranca el motor, pinta y lo para. Devuelve {"pintados": [nombres]} o {"error"}."""
        story = self.story(conversation_id)
        setup = story.load_setup()
        if setup is None or self.store.get(conversation_id) is None:
            return None
        if not self.wants_portraits(conversation_id):
            return {"pintados": []}
        missing = [c for c in story.characters.all() if not self._portrait_path(story, c).exists()]
        if not missing:
            return {"pintados": []}
        attempts = story.load_state().get("repintados", {})
        error = self._paint(story, setup, missing, attempts)
        return {"pintados": [], "error": error} if error else {"pintados": [c.name for c in missing]}

    def repaint_portrait(self, conversation_id: int, name: str) -> dict | None:
        """«Repintar»: otra semilla para ese personaje (otra cara y otra composición), con lo que diga ahora su ficha
        (si se ha editado el aspecto, cuenta). None si no existe el personaje; {"error"} si no se pudo."""
        story = self.story(conversation_id)
        setup = story.load_setup()
        target = self._portrait_target(story, setup, name) if setup else None
        if target is None or not self.painter:  # con un pintor basta: la protagonista se pinta aunque la partida no
            return None
        character, path = target
        state = story.load_state()
        attempts = state.setdefault("repintados", {})
        attempts[character.name] = attempts.get(character.name, 0) + 1
        story.save_state(state)
        error = self._paint(story, setup, [character], attempts, [path])
        return {"error": error} if error else {"retrato": self._portrait_url(conversation_id, story, character, path)}

    @staticmethod
    def _protagonist(setup: dict) -> Character:
        """La protagonista como si fuera un personaje, para pintarla: su aspecto, lo que es y sus pronombres."""
        who = definers(setup).get("eres") or setup.get("quien", "")
        # sin aspecto en la ficha, su descripción del formulario (puede que hable de su aspecto)
        sections = {LOOKS: setup.get("aspecto") or setup.get("quien", ""), PRONOUNS: setup.get("pronombres", "")}
        return Character(setup.get("nombre") or "Protagonista", who, {k: v for k, v in sections.items() if v})

    def _portrait_target(self, story: Story, setup: dict, name: str) -> tuple[Character, Path] | None:
        """(personaje, archivo de su retrato) para ese nombre; la protagonista va en «protagonista.png»."""
        if setup.get("nombre") and same_person(name, setup["nombre"]):
            return self._protagonist(setup), self._portraits_dir(story) / PROTAGONIST_FILE
        character = CharacterBook.find(name, story.characters.all())
        return (character, self._portrait_path(story, character)) if character else None

    def set_portrait(self, conversation_id: int, name: str, image: bytes) -> dict | None:
        """«Poner imagen»: el jugador pone su propio retrato (de internet o dibujado por él), sin IA de imágenes.
        Sustituye al que hubiera. None si no existe el personaje; {"error"} si no es una imagen."""
        story = self.story(conversation_id)
        setup = story.load_setup()
        target = self._portrait_target(story, setup, name) if setup else None
        if target is None:
            return None
        if len(image) > PORTRAIT_MAX_BYTES or not image.startswith(IMAGE_SIGNATURES):
            return {"error": "Esa imagen no vale: tiene que ser PNG, JPG, WEBP o GIF, de menos de 8 MB."}
        character, path = target
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(image)  # se llama .png aunque sea JPG, como los de Infomaniak: el navegador lo reconoce igual
        return {"retrato": self._portrait_url(conversation_id, story, character, path)}

    def _paint(self, story: Story, setup: dict, characters: list[Character], attempts: dict,
               paths: list[Path] | None = None) -> str:
        """Pinta una tanda (sacando antes a Gemma de la tarjeta). Devuelve el error, o "" si ha ido bien."""
        build = getattr(self.painter, "prompt", portraits.prompt)  # los retratos en internet llevan su prompt corto
        paths = paths or [self._portrait_path(story, c) for c in characters]
        jobs = [(path, build(c, setup, attempts.get(c.name, 0)), portraits.seed(c, attempts.get(c.name, 0)))
                for c, path in zip(characters, paths)]
        with self._gpu_lock:
            try:
                if hasattr(self.client, "unload") and self.client.model:
                    self.client.unload()
                self.painter(jobs)
            except (OSError, ValueError) as e:
                return f"No se pudieron pintar los retratos: {e}"
        return ""

    # --- pruebas: arriesgarse con cartas (ver models/trial.py) ---

    def judge(self, conversation_id: int, text: str) -> dict | None:
        """El árbitro mira si lo que intenta el jugador tiene riesgo. None si la partida no existe.
        Sin mecánicas de juego o sin aptitudes (partidas antiguas), nunca hay riesgo."""
        conversation, setup = self.store.get(conversation_id), self.story(conversation_id).load_setup()
        if conversation is None or setup is None:
            return None
        apt = aptitudes(setup.get("mundo"))
        if setup.get("mecanicas") == "no" or not apt:
            return {"riesgo": False}
        turns = conversation.turns()
        scene = turns[-1].content[-600:] if turns and turns[-1].role == "assistant" else ""
        burdens = [conseq.label(e) for e in conseq.active(self.story(conversation_id).load_state().get("consecuencias"))]
        try:
            return trial.judge(self.client, text, scene, apt, burdens, self._climax_clock(setup, self.story(
                conversation_id).load_state()) is not None)
        except (OSError, ValueError) as e:  # sin árbitro se sigue jugando: el jugador aún puede pulsar «Arriesgar»
            return {"riesgo": False, "error": f"El árbitro no ha respondido: {e}"}

    def has_mechanics(self, conversation_id: int) -> bool:
        """Si la partida juega con pruebas: con mecánicas elegidas y con aptitudes (las antiguas no las tienen)."""
        setup = self.story(conversation_id).load_setup() or {}
        return setup.get("mecanicas") != "no" and bool(aptitudes(setup.get("mundo")))

    def start_trial(self, conversation_id: int, suit: str, difficulty: str, burdened: bool = False) -> dict | None:
        """Reparte una prueba: tu mano (puntos en la aptitud + 2; una menos si te estorba una consecuencia)
        y la carta que juega el mundo."""
        story = self.story(conversation_id)
        setup = story.load_setup()
        if setup is None or self.store.get(conversation_id) is None:
            return None
        state = story.load_state()
        decks = state.get("mazos") or new_decks(self.rng)
        old = state.get("prueba")
        if old and "resultado" not in old:  # una prueba abandonada (p. ej. al recargar): sus cartas vuelven al descarte
            discard(decks, "numeros", old["mano"] + old["robadas_mundo"])
        points = next((a["puntos"] for a in aptitudes(setup.get("mundo")) if a["palo"] == suit), 0)
        state["prueba"] = trial.deal(decks, self.rng, suit, points - (1 if burdened else 0), difficulty)
        state["mazos"] = decks
        story.save_state(state)
        t = state["prueba"]
        return {"mano": t["mano"], "mundo": t["mundo"], "palo": suit, "aptitud": APTITUDES[suit],
                "dificultad": difficulty, "influencia": state.get("influencia", []), "estorba": burdened}

    def play_card(self, conversation_id: int, card: str) -> dict | None:
        """Juega una carta de la mano o de la Influencia (esta se gasta). Devuelve {"resultado", "mensajes",
        "influencia", "consecuencias"}, o None si no hay prueba o la carta no es tuya.
        Un fallo deja una consecuencia, más grave cuanto más pierdas."""
        story = self.story(conversation_id)
        state = story.load_state()
        t = state.get("prueba")
        influence = state.get("influencia", [])
        if not t or "resultado" in t or self.store.get(conversation_id) is None:
            return None
        if card in t["mano"]:
            t["resultado"] = trial.play(state["mazos"], t, card)
            spent = ""
        elif card in influence:
            t["resultado"] = trial.resolve(card, t["mundo"], t["palo"])
            influence.remove(card)
            discard(state["mazos"], "numeros", t["mano"] + t["robadas_mundo"] + [card])
            spent = " (de tu Influencia)"
        else:
            return None
        t["jugada"] = card
        message = (f"**Prueba de {APTITUDES[t['palo']]}** ({t['dificultad']}) · juegas *{card}*{spent} "
                   f"contra *{t['mundo']}* → **{trial.RESULTS[t['resultado']]}**")
        self.store.add_message(conversation_id, "tarot", message)
        messages = [message]
        if t["resultado"] == "fallo":
            gravity = conseq.severity(trial.value(t["mundo"]), trial.value(card))
            messages += self._add_consequence(conversation_id, state, t, gravity)
        elif t["resultado"] == "total":
            messages += self._advance_clock(conversation_id, state, t, 2)
        story.save_state(state)
        return self._trial_update(t, messages, state)

    def choose(self, conversation_id: int, choice: str) -> dict | None:
        """Tras un éxito con complicación: «precio» (lo consigues, con una consecuencia leve) o «retirarse»."""
        story = self.story(conversation_id)
        state = story.load_state()
        t = state.get("prueba")
        if not t or t.get("resultado") != "complicacion" or "eleccion" in t or choice not in ("precio", "retirarse"):
            return None
        t["eleccion"] = choice
        messages = (self._add_consequence(conversation_id, state, t, "leve") + self._advance_clock(
            conversation_id, state, t, 1)) if choice == "precio" else []
        story.save_state(state)
        return self._trial_update(t, messages, state)

    def _trial_update(self, t: dict, messages: list[str], state: dict) -> dict:
        return {"resultado": t["resultado"], "mensajes": [m for m in messages if m],
                "influencia": state.get("influencia", []), "consecuencias": self._consequences_view(state),
                "final": bool(state.get("final"))}

    def _add_consequence(self, conversation_id: int, state: dict, t: dict, gravity: str) -> list[str]:
        """Apunta la consecuencia de la prueba (su tipo sale de la aptitud) y devuelve los avisos del chat.
        Recibir una consecuencia devuelve una carta de Influencia. Con la muerte activada, puede ser el final."""
        setup = self.story(conversation_id).load_setup() or {}
        slots = state.setdefault("consecuencias", conseq.empty())
        slot, dead = conseq.add(slots, gravity, conseq.KIND[t["palo"]], setup.get("muerte") == "sí",
                                state.get("turno", 0) + 1)  # el turno que se va a narrar
        if dead:
            state["final"] = "muerte"
        if slot is None:
            t["consecuencia"] = {"final": True}
            message = "**Es demasiado.** No te quedan fuerzas: la historia llega a su final."
        else:
            entry = slots[slot]
            t["consecuencia"] = {"gravedad": entry["gravedad"], "tipo": entry["tipo"], "final": dead}
            state["consecuencia_pendiente"] = slot  # el analista le pondrá nombre al leer la narración
            message = f"**Consecuencia {entry['gravedad']}** ({entry['tipo']})" + (
                " · **es la última: la historia llega a su final**" if dead else "")
        self.store.add_message(conversation_id, "tarot", message)
        return [message, self._recover_influence(conversation_id, state)]

    def _climax_clock(self, setup: dict, state: dict) -> int | None:
        """Las casillas llenas del reloj del clímax si estamos en el clímax y se juega con mecánicas; si no, None."""
        steps = self._steps(setup)
        if (len(steps) < 2 or state.get("paso", 0) != len(steps) - 2 or setup.get("mecanicas") == "no"
                or not aptitudes(setup.get("mundo"))):
            return None
        return state.get("reloj", 0)

    def _advance_clock(self, conversation_id: int, state: dict, t: dict, amount: int) -> list[str]:
        """En el clímax, un éxito llena casillas del reloj; al llenarse, el clímax se resuelve."""
        clock = self._climax_clock(self.story(conversation_id).load_setup() or {}, state)
        if clock is None or state.get("climax_resuelto"):
            return []
        state["reloj"] = min(CLIMAX_CLOCK, clock + amount)
        dots = "●" * state["reloj"] + "○" * (CLIMAX_CLOCK - state["reloj"])
        message = f"**Reloj del clímax** {dots}"
        if state["reloj"] >= CLIMAX_CLOCK:
            state["climax_resuelto"] = t["climax_resuelto"] = True
            message += " · **¡lo consigues!**"
        self.store.add_message(conversation_id, "tarot", message)
        return [message]

    @staticmethod
    def _consequences_view(state: dict) -> list[dict | None]:
        return [dict(e, etiqueta=conseq.label(e)) if e else None
                for e in state.get("consecuencias") or conseq.empty()]

    def _recover_influence(self, conversation_id: int, state: dict) -> str:
        """Roba una carta de Influencia, sin pasar de INFLUENCE_MAX, y lo avisa en el chat. Devuelve el aviso."""
        influence = state.setdefault("influencia", [])
        if len(influence) >= INFLUENCE_MAX or "mazos" not in state:
            return ""
        influence.append(draw(state["mazos"], "numeros", self.rng, keep=True))
        message = f"Recuperas una carta de Influencia: *{influence[-1]}*"
        self.store.add_message(conversation_id, "tarot", message)
        return message

    @staticmethod
    def _trial_message(t: dict | None, choice: str, own_telling: str, setup: dict) -> Message | None:
        """La prueba resuelta, para el narrador: una o dos líneas, sin números."""
        if not t or "resultado" not in t:
            return None
        result = t["resultado"]
        choice = t.get("eleccion") or choice
        key = (choice if choice in ("precio", "retirarse") else "precio") if result == "complicacion" else result
        # el fallo, según la trama y con qué lo intentaba (en un romance, fallar con Empatía trae celos, no peligros)
        told = (f"No lo consigue y algo cambia a peor: {plots.main(setup)['fallo'][t['palo']]}. Nunca «no pasa nada»."
                if key == "fallo" else trial.NARRATION[key])
        line = f"Prueba de {APTITUDES[t['palo']]} ({t['dificultad']}): {trial.RESULTS[result]}. {told}"
        if result == "total" and own_telling.strip():
            line += f" El jugador cuenta cómo lo consigue: «{' '.join(own_telling.split())}». Respétalo y sigue desde ahí."
        c = t.get("consecuencia")
        if t.get("climax_resuelto") and not (c and c.get("final")):
            line += " Con esto se resuelve el clímax a favor del protagonista: narra el desenlace y lo que le cuesta."
        if c and c.get("final"):
            line += (" Es el golpe final: la historia llega a un final dramático (muerte, captura o exilio, según lo "
                     "ocurrido). Narra ese final y un breve epílogo, sin dejar nada abierto ni preguntar.")
        elif c:
            line += f" Le deja una consecuencia {c['gravedad']} y {c['tipo']}: que se vea en lo que ocurre."
        return Message("system", line + " Narra el resultado de lo que intenta el jugador en su último mensaje.")

    @staticmethod
    def _in_scene(characters: list[Character], state: dict, text: str) -> list[Character]:
        """Los que el analista vio en escena el turno pasado, más los que el jugador nombra ahora."""
        names = state.get("presentes", [])
        return [c for c in characters if c.name in names or mentioned(c.name, text)]

    @staticmethod
    def _setup_message(story: Story) -> Message | None:
        """Tipo de historia, mundo y protagonista: van en cada turno, no solo en el primero, para que no se olviden."""
        setup = story.load_setup()
        if not setup:
            return None
        lines = [f"Tipo de historia: {kinds(setup)}."]
        if setup.get("registro"):  # el tono elegido en el formulario (las partidas de antes no lo tienen)
            lines.append(scale_rule(setup))
        if setup["tono"]:
            lines.append(f"Tono: {setup['tono']}")
        if setup["intensidad"] in INTENSITY:
            lines.append(f"Intensidad {setup['intensidad']}: {INTENSITY[setup['intensidad']]}.")
        if setup["evitar"]:
            lines.append(f"Evita por completo, sin excepciones: {setup['evitar']}.")
        lines.append("Fantasía: " + FANTASY.get(setup.get("fantasia"), FANTASY["contenida"]))
        if is_minor(setup):
            lines.append(MINOR_RULE)
        if setup["mundo"]:
            lines.append(narrator_view(setup["mundo"], titles(setup)))
            main = plots.main(setup)
            lines.append(f"Trama: {main['motor']}. Para cerrar el turno, ganchos propios de esta historia: "
                         f"{plots.fill(main['cierre'])} (varíalos; no siempre una interrupción).")
        who = player_line(setup)
        if who == setup["nombre"]:
            who += " (invéntale un pasado acorde a la historia)"
        lines.append(f"Protagonista (el jugador, a quien narras como «tú»): {who}. "
                     f"Pronombres: {setup['pronombres']}; concuerda el género gramatical "
                     f"y que los demás personajes le llamen por su nombre.")
        return Message("system", "\n".join(lines))

    @staticmethod
    def _romance_name(setup: dict) -> str:
        return next((r.partition(":")[0].strip() for r in (setup.get("mundo") or {}).get("rostros", [])
                     if r.endswith(ROMANCE_ROLE[1])), "")

    def _steps(self, setup: dict, state: dict | None = None) -> list[tuple[str, str]]:
        """Los pasos de la aventura de esta historia (vacío si no tiene mundo). Con `state`, la guía de cada lugar
        dice qué pasa por el camino según su carta; sin él (para los títulos), lo de por defecto."""
        world = setup.get("mundo")
        if not world:
            return []
        return adventure_steps(world, setup.get("nombre", ""), self._romance_name(setup), plots.resolve(setup),
                               (state or {}).get("cartas_pasos", []), setup.get("duracion", ""))

    @staticmethod
    def _kinds(setup: dict) -> list[str]:
        """El tipo de cada paso (ver world.adventure_kinds); vacío si no hay mundo."""
        return adventure_kinds(setup["mundo"], setup.get("duracion", "")) if setup.get("mundo") else []

    def _step_line(self, setup: dict, state: dict) -> str:
        steps = self._steps(setup, state)
        if not steps:
            return ""
        i = min(state.get("paso", 0), len(steps) - 1)
        title, guide = steps[i]
        cards = state.get("cartas_pasos", [])
        card = (f" Carta de este paso: {label(cards[i]['carta'], cards[i]['invertida'])}; que tiña el tono "
                "y lo que ocurre, sin nombrarla.") if i < len(cards) else ""
        clock = self._climax_clock(setup, state)
        if clock is not None:
            progress = "sin avances" if clock == 0 else "a punto" if clock >= CLIMAX_CLOCK - 1 else "a medias"
            climax = plots.fill(plots.main(setup)["climax"], self._romance_name(setup)).rstrip(".")
            guide = (f"{climax} (va {progress}). Solo se resuelve cuando el "
                     "protagonista lo consiga arriesgándose; mientras, cada intento cambia la situación y sube la "
                     "tensión. No lo resuelvas por tu cuenta.")
        return (f"Paso de la aventura ({i + 1}/{len(steps)}), {title}: {guide}{card} "
                "Llévalo con naturalidad, sin anunciarlo; el jugador puede desviarse y el mundo reacciona.")

    @staticmethod
    def _summary_message(story: Story) -> Message | None:
        """Lo que pasó en los turnos que ya no se envían enteros."""
        summary = story.load_summary()[-SUMMARY_SENT:]
        # ponytail: solo los últimos SUMMARY_SENT trozos; resumir el resumen si las partidas son muy largas
        return Message("system", "Lo que ha pasado hasta ahora:\n" + "\n".join(summary)) if summary else None

    @staticmethod
    def _consequences_line(state: dict) -> str:
        marks = [conseq.label(e) for e in conseq.active(state.get("consecuencias"))]
        return ("Consecuencias del protagonista (que se noten en lo que hace): " + "; ".join(marks) + ".") if marks else ""

    def _pulse(self, setup: dict, state: dict) -> str:
        """«tension» o «respiro» para este turno, echado a suertes según el ritmo y con topes de racha; "" si el
        turno ya trae su propio pulso: el prólogo, el giro, el clímax, el final o una prueba que narrar."""
        kinds = self._kinds(setup)
        i = state.get("paso", 0)
        chance, max_tension, max_calm = RHYTHM.get(setup.get("ritmo"), RHYTHM["equilibrado"])
        last, streak = state.get("pulso") or ["", 0]
        if not kinds or i >= len(kinds) or kinds[i] in ("prologo", "suceso", "climax") or state.get("final"):
            return ""
        if "resultado" in state.get("prueba", {}):  # la prueba ya trae tensión; si ya hubo de sobra, sin más
            return "prueba_suave" if last == "tension" and streak >= max_tension else ""
        if last == "tension" and streak >= max_tension:
            return "respiro"
        if last == "respiro" and streak >= max_calm:
            return "tension"
        return "tension" if self.rng.random() < chance else "respiro"

    def _scene_message(self, story: Story, state: dict, text: str, pulse: str = "") -> Message | None:
        """Lo que cambia cada turno: el paso, el pulso, el lugar actual y las fichas (completas para los que están
        en escena, una línea para los vistos hace poco)."""
        setup = story.load_setup() or {}
        pulse_line = PULSE.get(pulse, "").replace("{tension}", plots.main(setup)["tension"])
        parts = [line for line in [self._step_line(setup, state), pulse_line,
                                   place_line(setup.get("mundo"), state.get("lugar", "")),
                                   self._consequences_line(state)] if line]
        characters = story.characters.all()
        present = self._in_scene(characters, state, text)[:MAX_PRESENT]
        seen = state.get("visto", {})
        absent = sorted((c for c in characters if all(c is not p for p in present)),
                        key=lambda c: seen.get(c.name, -1), reverse=True)[:MAX_ABSENT]
        if present:
            parts.append("Personajes en escena (respeta su carácter, lo que quieren y lo que recuerdan):\n\n"
                         + "\n\n".join(c.card(text, feel.narrator_line(c.feelings, self._hidden(setup)))
                                         for c in present))
        if absent:
            parts.append("Fuera de escena (pueden volver):\n" + "\n".join(c.line() for c in absent))
        lurking = [c.name for c in characters if c.name in state.get("obsesivos", [])
                   and all(c is not p for p in present)]
        if lurking and self.rng.random() < OBSESSION_SIGNS:  # el obsesivo secreto no desaparece de la historia
            parts.append(f"{lurking[0]} no está en escena, pero se nota su atención: aparece donde está el "
                         "protagonista, o deja una señal (sabe algo que no debería, un regalo, alguien le ha visto "
                         "rondando). Sin explicarlo.")
        spare = free_names(setup.get("mundo"), [c.name for c in characters]
                           + [p["nombre"] for p in state.get("pendientes", {}).values()])
        if spare:
            parts.append("Nombres libres: si aparece alguien nuevo, dale el primero que encaje: " + ", ".join(spare[:6]) + ".")
        return Message("system", "\n\n".join(parts)) if parts else None

    # --- paso 2: analizar y actualizar las fichas ---

    def analyze_last(self, conversation_id: int) -> dict | None:
        """Analiza el último turno y actualiza las fichas. Devuelve los mensajes nuevos para el jugador
        (pensamiento, personajes nuevos), o None si la partida no existe."""
        conversation = self.store.get(conversation_id)
        if conversation is None:
            return None
        turns = conversation.turns()
        story = self.story(conversation_id)
        with self._analysis_lock, self._gpu_lock:
            # si la narración falló no se guardó nada: no hay turno nuevo y no se vuelve a analizar el anterior
            if len(turns) < 2 or turns[-1].role != "assistant" or story.load_state().get("analizados") == len(turns):
                return {"messages": []}
            result = self._update_story(conversation_id, story, turns[-2].content, turns[-1].content, len(turns))
            self._summarize_old_turns(story, turns)
            return result

    def _summarize_old_turns(self, story: Story, turns: list[Message]) -> None:
        """Si hay más de RECENT_TURNS + SUMMARY_CHUNK turnos sin resumir, resume los SUMMARY_CHUNK más antiguos.
        Así el narrador recibe siempre entre 6 y 10 turnos enteros y el resto, en pocas frases."""
        state = story.load_state()
        done = state.get("resumidos", 0)  # mensajes (jugador + narrador) ya resumidos
        if len(turns) - done <= 2 * (RECENT_TURNS + SUMMARY_CHUNK):
            return
        chunk = turns[done:done + 2 * SUMMARY_CHUNK]
        try:
            story.add_summary(summarize(self.client, chunk, (story.load_setup() or {}).get("nombre", "")))
        except (OSError, ValueError):
            return  # se reintenta en el próximo turno; mientras, esos turnos siguen yendo enteros
        state["resumidos"] = done + len(chunk)
        story.save_state(state)

    def _update_story(self, conversation_id: int, story: Story, player_text: str, narration: str,
                      analyzed: int) -> dict:
        state = story.load_state()
        state["analizados"] = analyzed
        turn = state.get("turno", 0) + 1
        characters = story.characters.all()
        thought_turns = state.setdefault("pensado", {})  # turno en que pensó cada personaje por última vez
        # piensa, por turnos, el que más tiempo lleva sin pensar de los que estaban en escena.
        # Solo los que estaban: que se les nombre no basta (no pueden pensar sobre lo que no han presenciado)
        was_there = set(state.get("presentes", []))
        candidates = [c for c in characters if c.name in was_there]
        thinker = min(candidates, key=lambda c: thought_turns.get(c.name, -1), default=None)

        setup = story.load_setup() or {}
        places = [p.partition(":")[0].strip() for p in (setup.get("mundo") or {}).get("localizaciones", [])]
        steps = self._steps(setup, state)
        step = state.get("paso", 0)
        try:
            analysis = analyze(self.client, player_text, narration, thinker.name if thinker else None,
                               setup.get("nombre", ""), setup.get("pronombres", ""), places,
                               steps[step][1] if step < len(steps) - 1 else "",
                               relations(setup) + [name for name, _ in custom_feelings(setup.get("mundo"))],
                               self._goal(setup, state), self._pending_consequence(state))
        except (OSError, ValueError) as e:  # el turno ya está guardado: solo se pierde la actualización
            return {"messages": [], "error": f"No se pudieron actualizar los personajes: {e}"}

        messages, changed = [], set()
        pending = state.pop("consecuencia_pendiente", None)
        slots = state.get("consecuencias") or []
        if pending is not None and pending < len(slots) and slots[pending]:
            slots[pending]["texto"] = analysis.consequence
        if setup.get("nombre"):  # el protagonista nunca tiene ficha de personaje, aunque el analista lo nombre
            analysis.present = [p for p in analysis.present if not same_person(p["nombre"], setup["nombre"])]
        present = self._present_after(analysis, characters, state, turn, story.characters, messages)
        self.used_names.add(*(content.split("**")[1] for role, content in messages if role == "note" and "**" in content))

        if analysis.thought and thinker and any(thinker is c for c in present):  # si se ha ido, no lo vio entero
            tone, text = analysis.thought
            thinker.add_thought(tone, text)
            thought_turns[thinker.name] = turn
            changed.add(thinker.name)
            messages.append(("thought", f"**{thinker.name}** ({tone}) «{text}»"))

        emotions = self._move_feelings(analysis, present, state, setup, changed)

        if analysis.chronicle:
            story.add_chronicle(f"(Turno {turn}) {analysis.chronicle}")
            for c in present:  # todos los presentes lo vieron; quien pensó guarda además su punto de vista
                view = f" — «{analysis.thought[1]}»" if analysis.thought and c is thinker else ""
                c.add_memory(f"(Turno {turn}) {analysis.chronicle}{view}")
                changed.add(c.name)

        for c in characters:
            if c.name in changed:
                story.characters.save(c)
        state["presentes"] = [c.name for c in present]
        state.setdefault("visto", {}).update({c.name: turn for c in present})
        state["lugar"] = analysis.place or state.get("lugar", "")
        visited = state.setdefault("visitados", [])  # para el panel de lugares
        if analysis.place and analysis.place.lower() not in map(str.lower, visited):
            visited.append(analysis.place)
            del visited[:-30]  # ponytail: los 30 últimos bastan para el panel
        if step < len(steps) - 1:  # el último paso («Después») es juego libre: no avanza
            in_step = state.get("turnos_en_paso", 0) + 1
            kinds = self._kinds(setup)
            kind = kinds[step] if step < len(kinds) else ""
            least, most = ((1, 1) if step == 0 else EVENT_TURNS if kind == "suceso"  # el prólogo dura un turno
                           else (MIN_STEP_TURNS.get(setup.get("ritmo"), 3), MAX_STEP_TURNS))
            if self._climax_clock(setup, state) is not None:  # con reloj, el clímax acaba al llenarse
                done = bool(state.pop("climax_resuelto", False)) or in_step >= CLIMAX_TURN_LIMIT
            else:
                done = (analysis.step_done and in_step >= least) or in_step >= most
            if done:
                self._log_step(story, state, setup, steps, kinds, step, turn)
                state["paso"], in_step = step + 1, 0
                state["inicio_paso"] = turn + 1
                for healed in conseq.heal(state.get("consecuencias") or [], "leve", turn):  # cambia la escena
                    messages.append(("tarot", f"Se te pasa: {conseq.label(healed)}"))
                if step + 1 == len(steps) - 1 and not state.get("final"):  # fin de la aventura: elige qué sigue
                    state["fin_aventura"] = True
                if step + 1 < len(kinds) and kinds[step + 1] == "suceso":
                    setup = self._prepare_missions(story, setup, step + 1)
                    steps = self._steps(setup, state)
                cards = state.get("cartas_pasos", [])
                if step + 1 < len(cards):  # se revela la carta del paso al que se llega
                    c = cards[step + 1]
                    messages.append(("tarot", f"**{steps[step + 1][0]}** · {label(c['carta'], c['invertida'])}"))
            state["turnos_en_paso"] = in_step
        state["turno"] = turn
        state["objetivo"] = analysis.goal or self._goal(setup, state)
        # las leves se curan solas a los LIGHT_TURNS turnos, si antes no ha cambiado el paso
        # (recibida en el turno t, dura de t a t+LIGHT_TURNS-1 y se cura al terminar ese)
        for healed in conseq.heal(state.get("consecuencias") or [], "leve", turn - conseq.LIGHT_TURNS + 2):
            messages.append(("tarot", f"Se te pasa: {conseq.label(healed)}"))
        story.save_state(state)
        for role, content in messages:  # se guardan para verlos al volver a abrir la partida
            self.store.add_message(conversation_id, role, content)
        return {"messages": [{"role": role, "content": content} for role, content in messages],
                "objetivo": state["objetivo"], "consecuencias": self._consequences_view(state),
                "fin_aventura": bool(state.get("fin_aventura")), "reloj": self._clock_view(setup, state),
                "progreso": self._progress_view(setup, state), "emociones": emotions}

    @staticmethod
    def _act(kinds: list[str], step: int) -> str:
        """«Acto II · » para las mini-misiones de las 9Qs (según los sucesos que van antes); "" en lo demás."""
        if step >= len(kinds) or kinds[step] != "mision" or "climax" not in kinds or kinds.count("suceso") < 3:
            return ""
        before = kinds[:step].count("suceso")
        return ("Acto I · ", "Acto II · ", "Acto II · ", "Acto III · ")[min(before, 3)]

    def _log_step(self, story: Story, state: dict, setup: dict, steps: list, kinds: list[str], step: int,
                  turn: int) -> None:
        """Apunta en aventura.md cómo terminó el paso: lo que la crónica recogió mientras duraba (sin llamar a la IA)."""
        since = state.get("inicio_paso", 0)
        facts = [line.partition(") ")[2] for line in story.load_chronicle()
                 if line.startswith("(Turno ") and since <= int(line[7:].partition(")")[0] or 0) <= turn]
        result = " ".join(facts[-3:]) or "pasó sin nada destacado."
        story.add_log(state.get("aventura", 1), f"{self._act(kinds, step)}{steps[step][0]}: {result}")

    @staticmethod
    def _log_message(story: Story) -> Message | None:
        """Lo que va de esta aventura, por partes (los pasos ya terminados), para que el narrador lo tenga presente."""
        log = story.load_log()
        heads = [i for i, line in enumerate(log) if line.startswith("## Aventura")]
        lines = [line[2:] for line in log[heads[-1] + 1:] if line.startswith("- ")] if heads else []
        if not lines:
            return None
        return Message("system", "Lo que va de esta aventura, por partes (tenlo presente y no lo contradigas):\n"
                       + "\n".join(lines[-LOG_SENT:]))

    def _prepare_missions(self, story: Story, setup: dict, step: int) -> dict:
        """Al llegar a un paso que mueve el mundo, prepara los lugares de las mini-misiones que vienen detrás (hasta el
        siguiente suceso o el clímax), con lo que ya ha pasado. Si la IA falla, el narrador las improvisa."""
        kinds, world = self._kinds(setup), setup["mundo"]
        if setup.get("duracion") not in DURATIONS:
            return setup
        after = kinds[step + 1:]
        coming = next((i for i, k in enumerate(after) if k != "mision"), len(after))
        start = mission_index(kinds, step + 1)
        missing = start + coming - len(world.get("localizaciones", []))
        if coming == 0 or missing <= 0:
            return setup
        first = start + coming - missing
        moment = {0: "enlace", 1: "revelacion"}.get(kinds[:step].count("suceso"), "crisis")
        told = story.load_log()[-LOG_SENT:] + story.load_chronicle()[-6:]
        try:
            new = generate_missions(self.client, setup, "\n".join(told), first, missing, moment,
                                    self.used_names.recent())
        except (OSError, ValueError):
            return setup
        # si faltaban lugares de antes (una llamada fallida), se rellenan en orden
        world = world | {"localizaciones": world.get("localizaciones", [])[:first] + new}
        setup = setup | {"mundo": world}
        story.save_setup(setup)
        self.used_names.add(*(p.partition(":")[0] for p in new))
        return setup

    def _progress_view(self, setup: dict, state: dict) -> dict | None:
        """Por dónde va la aventura, sin spoilers (solo números): {"aventura", "paso", "total"} o, tras el clímax,
        {"aventura", "terminada": True}. None si la partida no tiene pasos."""
        steps = self._steps(setup)
        if not steps:
            return None
        i, n = min(state.get("paso", 0), len(steps) - 1), state.get("aventura", 1)
        return {"aventura": n, "terminada": True} if i == len(steps) - 1 else {"aventura": n, "paso": i + 1,
                                                                             "total": len(steps) - 1}

    def _clock_view(self, setup: dict, state: dict) -> dict | None:
        clock = self._climax_clock(setup, state)
        return {"valor": clock, "total": CLIMAX_CLOCK} if clock is not None else None

    # --- tras el clímax: terminar aquí u otra aventura en el mismo mundo ---

    def end_story(self, conversation_id: int) -> bool:
        """«Terminar aquí»: el próximo turno, el narrador cuenta el epílogo y la partida se cierra."""
        story = self.story(conversation_id)
        state = story.load_state()
        if not state.pop("fin_aventura", False) or self.store.get(conversation_id) is None:
            return False
        state["final"] = "epilogo"
        story.save_state(state)
        return True

    def next_adventure(self, conversation_id: int) -> dict | None:
        """«Otra aventura»: una carta decide qué cambia en el mundo y una tirada nueva trae amenazas, misión,
        lugares y pasos nuevos, con el mismo mundo y los mismos personajes. Devuelve {"mensajes"} o {"error"}."""
        story = self.story(conversation_id)
        setup, state = story.load_setup(), story.load_state()
        if not setup or not setup.get("mundo") or not state.get("fin_aventura") or self.store.get(conversation_id) is None:
            return None
        decks = state.get("mazos") or new_decks(self.rng)
        change = draw_vision(decks, self.rng)
        spread = [{"posicion": key} | draw_vision(decks, self.rng) for key in POSITIONS
                  if key not in (ROMANCE_ROLE[0], "situacion")]
        characters = story.characters.all()
        people = [f"{c.name} ({c.sections[ROLE]})" if c.sections.get(ROLE) else c.name for c in characters]
        told = story.load_summary()[-SUMMARY_SENT:] + story.load_log()[-LOG_SENT:] + story.load_chronicle()[-6:]
        try:
            world, faces, changed = generate_next(self.client, setup, "\n".join(told), people, change, spread,
                                                  self.used_names.recent())
        except (OSError, ValueError) as e:
            return {"error": f"No se pudo preparar la siguiente aventura: {e}"}
        self._cast_next(story, characters, faces, world, setup)
        steps = [draw_vision(decks, self.rng) for _ in self._steps(setup | {"mundo": world})[:-1]]
        healed = (conseq.heal(state.get("consecuencias") or [], "moderada")
                  + conseq.heal(state.get("consecuencias") or [], "leve"))
        for key in ("fin_aventura", "reloj", "climax_resuelto", "prueba", "turnos_en_paso"):
            state.pop(key, None)
        state |= {"mazos": decks, "tirada": spread, "cartas_pasos": steps, "paso": 0,
                  "inicio_paso": state.get("turno", 0) + 1,
                  "aventura": state.get("aventura", 1) + 1, "objetivo": world["objetivo"].rstrip(".")}
        story.save_setup(setup | {"mundo": world})
        story.save_state(state)
        self.used_names.add(*(f["nombre"] for f in faces), *(p.partition(":")[0] for p in world["localizaciones"]))
        messages = [f"**El mundo cambia** · {label(change['carta'], change['invertida'])}" + (f"\n\n{changed}" if changed else ""),
                    *(f"Se te cura: {conseq.label(h)}" for h in healed),
                    f"**Nueva aventura** · {world['resumen']}" if world.get("resumen") else "**Nueva aventura**"]
        for m in messages:
            self.store.add_message(conversation_id, "tarot", m)
        return {"mensajes": messages, "objetivo": state["objetivo"], "consecuencias": self._consequences_view(state),
                "progreso": self._progress_view(setup | {"mundo": world}, state)}

    @staticmethod
    def _cast_next(story: Story, characters: list[Character], faces: list[dict], world: dict, setup: dict) -> None:
        """Los rostros de la nueva aventura: los que ya existían cambian de papel (el interés romántico lo sigue
        siendo); los nuevos nacen con su ficha. Los que no tienen papel en esta aventura se quedan sin él."""
        romance = ROMANCE_ROLE[1]
        roles = {}
        for face in faces:
            known = CharacterBook.find(face["nombre"], characters)
            if known is None:
                known = Character(face["nombre"], face.get("quien", ""), {THOUGHTS: "", MEMORIES: ""}
                                  | ({PRONOUNS: face["pronombres"]} if face.get("pronombres") else {}))
                known.set_feelings({k: v for k, v in feel.START.items() if k in relations(setup)}
                                   | {name: feel.CUSTOM_START for name, _ in custom_feelings(world)})
                characters.append(known)
            roles[known.name] = face
        for c in characters:
            was_romantic = c.sections.get(ROLE, "").endswith(romance)
            face = roles.get(c.name)
            role = face["papel"] if face else ""
            if was_romantic:
                role = f"{role} y {romance}" if role else romance
            c.sections[ROLE] = role
            if face:
                for section, key in ((SEEMS, "aparenta"), (WANTS, "quiere"), (HIDES, "oculta")):
                    if face.get(key):
                        c.sections[section] = face[key]
            story.characters.save(c)
        world["rostros"] = [f"{c.name}: {c.sections[ROLE]}" for c in characters if c.sections.get(ROLE)]

    @staticmethod
    def _pending_consequence(state: dict) -> str:
        """«moderada y física» si el turno que se analiza dejó una consecuencia sin nombre; si no, ""."""
        slots, i = state.get("consecuencias") or [], state.get("consecuencia_pendiente")
        return f"{slots[i]['gravedad']} y {slots[i]['tipo']}" if i is not None and i < len(slots) and slots[i] else ""

    @staticmethod
    def _goal(setup: dict, state: dict) -> str:
        """Lo que el jugador intenta conseguir ahora: lo que anotó el analista o, al empezar, el objetivo del arranque."""
        return state.get("objetivo") or (setup.get("mundo") or {}).get("objetivo", "").rstrip(".")

    @staticmethod
    def _hidden(setup: dict) -> set[str]:
        """Sentimientos que los personajes esconden: la obsesión y los propios de la historia marcados como ocultos."""
        return feel.HIDDEN | {name for name, hidden in custom_feelings(setup.get("mundo")) if hidden}

    def _move_feelings(self, analysis, present: list[Character], state: dict, setup: dict,
                       changed: set) -> dict[str, list[dict]]:
        """Sube o baja los sentimientos de los presentes según el analista; el obsesivo secreto, siempre a más.
        Devuelve los que han cambiado de tramo («le caes bien» → «te aprecia de verdad»), para los bocadillos de la
        página: {nombre: [{"sentimiento", "sube", "oculto"}]}. Los pasitos dentro de un tramo no se avisan."""
        names = relations(setup) + [name for name, _ in custom_feelings(setup.get("mundo"))]
        hidden, emotions = self._hidden(setup), {}
        obsessive = set(state.get("obsesivos", []))
        for c in present:
            signals = next((p["hacia_ti"] for p in analysis.present
                            if CharacterBook.find(p["nombre"], [c]) is not None), {})
            current = c.feelings
            current = {name: current.get(name, feel.START.get(name, feel.CUSTOM_START)) for name in names}
            moved = feel.apply(current, signals, steady={"obsesión"} & set(names) if c.name in obsessive else set())
            if moved != c.feelings:
                c.set_feelings(moved)
                changed.add(c.name)
            crossed = [{"sentimiento": n, "sube": moved[n] > current[n], "oculto": n in hidden}
                       for n in names if feel.band(moved[n]) != feel.band(current[n])]
            if crossed:
                emotions[c.name] = crossed
        return emotions

    @staticmethod
    def _present_after(analysis, characters: list[Character], state: dict, turn: int,
                       book: CharacterBook, messages: list) -> list[Character]:
        """Quién queda en escena. Los nombres sin ficha esperan en "pendientes" hasta salir en
        APPEARANCES_TO_CREATE turnos distintos; entonces se crea su ficha."""
        pending = state.setdefault("pendientes", {})
        present = []
        for seen in analysis.present:
            name = seen["nombre"]
            character = book.find(name, characters)
            if character is None:
                entry = pending.setdefault(slug(name), {"nombre": name, "quien": "", "quiere": "", "turnos": []})
                entry["quien"] = seen["quien"] or entry["quien"]
                entry["aspecto"] = seen.get("aspecto") or entry.get("aspecto", "")
                entry["quiere"] = seen["quiere"] or entry["quiere"]
                entry["pronombres"] = seen.get("pronombres") or entry.get("pronombres", "")
                if turn not in entry["turnos"]:
                    entry["turnos"].append(turn)
                if len(entry["turnos"]) < APPEARANCES_TO_CREATE:
                    continue
                character = Character(entry["nombre"], entry["quien"])
                character.sections["Quiere"] = entry["quiere"]
                if entry.get("aspecto"):
                    character.sections[LOOKS] = entry["aspecto"]
                if entry.get("pronombres"):
                    character.sections[PRONOUNS] = entry["pronombres"]
                # los propios de la historia se añaden, y las relaciones que no se siguen se quitan, al moverse
                character.set_feelings(dict(feel.START))
                book.save(character)
                characters.append(character)
                del pending[slug(name)]
                messages.append(("note", f"Nueva ficha: **{character.name}**"
                                         + (f" — {character.description}" if character.description else "")))
            else:  # lo que aún no tenía su ficha (aspecto o pronombres) se apunta
                missing = {s: seen.get(k) for s, k in ((LOOKS, "aspecto"), (PRONOUNS, "pronombres"))
                           if seen.get(k) and not character.sections.get(s)}
                if missing:
                    character.sections.update(missing)
                    book.save(character)
            if character not in present:
                present.append(character)
        for key in [k for k, e in pending.items() if turn - e["turnos"][-1] > PENDING_FORGET]:
            del pending[key]  # nombres que salieron una vez y nunca más
        return present
