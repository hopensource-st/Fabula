"""Vista web: rutas HTTP finas que solo pasan datos entre el navegador y el Controlador."""
import base64
import json
import os
from pathlib import Path
from typing import Annotated, Literal

from fastapi import FastAPI, HTTPException
import re

from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from fabula import config
from fabula.controllers.chat import WORLD_CHARS, ChatController
from fabula.controllers.ai_model import AIModelController
from fabula.models.settings import Settings
from fabula.ollama_setup import gpu_memory_gb, ram_gb
from fabula import image_setup
from fabula.models.conversation_store import ConversationStore
from fabula.models.api_client import AIClient
from fabula.models.llm_client import OllamaClient
from fabula.models.model_catalog import build_options
from fabula.models.narrator_prompt import NARRATOR_PROMPT
from fabula.models.portraits import CloudPainter

STATIC = Path(__file__).parent / "static"

app = FastAPI(title="Fábula")
# no hay login: solo atiende peticiones dirigidas a este ordenador (evita ataques de "DNS rebinding")
app.add_middleware(TrustedHostMiddleware, allowed_hosts=config.ALLOWED_HOSTS)
app.mount("/static", StaticFiles(directory=STATIC), name="static")
ollama = OllamaClient(config.OLLAMA_URL, None, config.CONTEXT_TOKENS)  # el modelo lo pone AIModelController
client = AIClient(ollama)  # Ollama o, si se elige, una API en internet con la clave del usuario
settings = Settings(config.DATA_DIR / "settings.json")  # preferencias: modelo elegido, clave de la API y tema
ai_model_controller = AIModelController(ollama, settings, gpu_memory_gb(), config.MODEL_OVERRIDE,
                                        build_options(config.MODEL_LIGHT, config.MODEL_POWERFUL), ai=client,
                                        ram_gb=ram_gb())
controller = ChatController(
    client,
    ConversationStore(config.DATA_DIR / "fabula.db", NARRATOR_PROMPT),
    config.CONTEXT_TOKENS,
    config.DATA_DIR / "partidas",
)


def infomaniak_painter() -> CloudPainter | None:
    """Los retratos con Infomaniak, si hay una clave suya guardada (aunque el texto vaya ahora en local)."""
    api = settings.get("api") or {}
    if api.get("provider") == "infomaniak" and api.get("key") and api.get("url"):
        return CloudPainter(api["url"], api["key"], client)  # traduce el aspecto con la IA de texto que haya
    return None


def pick_painter():
    """Quién pinta los retratos. Lo que eligió el jugador («retratos»: local o infomaniak), si se puede; si no ha
    elegido: el motor local si está instalado (gratis y sin salir del ordenador) o Infomaniak si es la IA de texto."""
    local = image_setup.paint if image_setup.available() else None
    choice = settings.get("retratos")
    if choice == "local":
        return local
    if choice == "infomaniak":
        return infomaniak_painter()
    if local:
        return local
    return infomaniak_painter() if client.remote else None


controller.painter = pick_painter()


class ModelChoice(BaseModel):
    id: str = Field(min_length=1, max_length=100)
    remove_previous: bool = False


class ApiChoice(BaseModel):
    """Una IA en internet: proveedor, dirección (solo para «otro»), clave (vacía: la guardada) y modelo."""
    provider: str = Field(min_length=1, max_length=40)
    url: str = Field(default="", max_length=300)
    key: str = Field(default="", max_length=500)
    model: str = Field(default="", max_length=200)


class Question(BaseModel):
    text: str = Field(min_length=1, max_length=20_000)
    # tras una prueba: lo elegido en un éxito con complicación, y lo que cuenta el jugador en un éxito total
    eleccion: Literal["precio", "retirarse", ""] = ""
    relato: str = Field(default="", max_length=1000)


class TrialStart(BaseModel):
    palo: Literal["Espadas", "Bastos", "Copas", "Oros"]
    dificultad: Literal["fácil", "media", "difícil"]
    estorba: bool = False  # una consecuencia le estorba: una carta menos


class TrialChoice(BaseModel):
    eleccion: Literal["precio", "retirarse"]


class CardPlay(BaseModel):
    carta: str = Field(min_length=1, max_length=40)


class StorySetup(BaseModel):
    """Lo que se elige al empezar una historia."""
    generos: list[Annotated[str, Field(min_length=1, max_length=40)]] = Field(default=[], max_length=4)  # tramas
    ambientacion: list[Annotated[str, Field(min_length=1, max_length=60)]] = Field(default=[], max_length=3)
    registro: Literal["", "amable", "drama", "melancolico", "oscuro"] = ""  # el tono (world.REGISTERS); vacío: se deduce
    tono: str = Field(default="", max_length=300)  # detalles y estilo, con sus palabras
    intensidad: Literal["suave", "media", "intensa"] = "media"
    fantasia: Literal["ninguna", "contenida", "equilibrada", "desbordante"] = "contenida"
    ritmo: Literal["tranquilo", "equilibrado", "trepidante"] = "equilibrado"  # cuánta tensión y cuánto respiro
    duracion: Literal["corta", "media", "larga"] = "media"  # mini-misiones de la aventura (world.DURATIONS)
    evitar: str = Field(default="", max_length=300)  # temas que no deben aparecer
    mecanicas: Literal["sí", "no"] = "sí"  # «no»: solo narración, sin pruebas
    # las relaciones de base que se siguen (feelings.BASE); vacío: todas
    relaciones: list[Literal["afinidad", "confianza", "atracción", "obsesión"]] = Field(default=[], max_length=4)
    obsesion: Literal["nunca", "a veces", "siempre"] = "a veces"  # que alguien se obsesione contigo en secreto
    muerte: Literal["sí", "no"] = "no"  # «sí»: llenar la sexta consecuencia es el final
    imagenes: Literal["sí", "no", "propias"] = "no"  # retratos: «sí», los pinta la IA; «propias», los pone el jugador
    estilo_retratos: str = Field(default="", max_length=120)  # uno de portraits.ART_STYLES o uno escrito; vacío: óleo
    # ideas del jugador para el mundo (opcionales): la IA las respeta y completa lo demás
    situacion: str = Field(default="", max_length=300)
    amenaza_vigente: str = Field(default="", max_length=300)
    amenaza_acecho: str = Field(default="", max_length=300)
    interes: str = Field(default="", max_length=200)  # interés romántico deseado
    interes_pronombres: Literal["", "ella", "él", "elle"] = ""  # vacío: da igual
    interes_edad: str = Field(default="", max_length=40)  # aproximada; si fuera menor, no se tiene en cuenta
    interes_quien: Literal["al azar", "alguien nuevo", "uno de los rostros"] = "al azar"
    nombre: str = Field(min_length=1, max_length=60)
    pronombres: Literal["ella", "él", "elle"]
    edad: str = Field(default="", max_length=40)  # aproximada, con sus palabras; menor: para todos los públicos
    # los tres Definidores y el aspecto (opcionales): los Definidores vacíos los propone la IA; el aspecto, no
    eres: str = Field(default="", max_length=200)
    pesa: str = Field(default="", max_length=200)
    buscas: str = Field(default="", max_length=200)
    aspecto: str = Field(default="", max_length=200)
    quien: str = Field(default="", max_length=200)  # cómo es, con sus palabras: aspecto, carácter o papel en la trama


class PlayerSheet(BaseModel):
    """Lo que el jugador cambia de su ficha en la vista previa del mundo."""
    puntos: list[Annotated[int, Field(ge=0, le=3)]] = Field(min_length=4, max_length=4)
    # la especialidad de cada aptitud (opcional), en el orden Ingenio, Vigor, Empatía, Saber
    descripciones: list[Annotated[str, Field(max_length=100)]] = Field(min_length=4, max_length=4)
    eres: str = Field(default="", max_length=200)
    pesa: str = Field(default="", max_length=200)
    buscas: str = Field(default="", max_length=200)
    aspecto: str = Field(default="", max_length=200)


@app.put("/conversations/{conversation_id}/story")
def start_story(conversation_id: int, setup: StorySetup):
    if not controller.start_story(conversation_id, setup.model_dump()):
        raise HTTPException(404, "Partida no encontrada")
    return {"ok": True}


@app.put("/conversations/{conversation_id}/player")
def save_player(conversation_id: int, sheet: PlayerSheet):
    """Guarda los cambios a la ficha del protagonista (aptitudes y Definidores) antes de empezar."""
    if sum(sheet.puntos) != 4:
        raise HTTPException(422, "Las aptitudes deben sumar 4 puntos")
    if not controller.save_player(conversation_id, sheet.puntos, sheet.descripciones,
                                  {k: getattr(sheet, k) for k in ("eres", "pesa", "buscas", "aspecto")}):
        raise HTTPException(404, "Partida no encontrada o sin mundo")
    return {"ok": True}


class Reroll(BaseModel):
    campo: Literal["eres", "pesa", "buscas", "aspecto"]
    actual: str = Field(default="", max_length=200)


@app.post("/conversations/{conversation_id}/player/reroll")
def reroll_player(conversation_id: int, r: Reroll):
    """Otra propuesta de la IA para un campo de «Tu personaje»."""
    try:
        text = controller.reroll_player(conversation_id, r.campo, r.actual)
    except (OSError, ValueError) as e:
        raise HTTPException(502, f"La IA no respondió: {e}")
    if text is None:
        raise HTTPException(404, "Partida no encontrada o sin mundo")
    return {"texto": text}


@app.get("/conversations/{conversation_id}/world")
def world_preview(conversation_id: int):
    """El mundo ya creado de una partida sin empezar (o si se está creando, o lo elegido si aún no hay mundo)."""
    result = controller.world_preview(conversation_id)
    if result is None:
        raise HTTPException(404, "Partida no encontrada")
    return result


@app.post("/conversations/{conversation_id}/world")
def create_world(conversation_id: int):
    """Genera (o vuelve a generar, con «Otro mundo») el mundo de la historia."""
    result = controller.create_world(conversation_id)
    if result is None:
        raise HTTPException(404, "Partida no encontrada o sin historia elegida")
    return result


@app.get("/conversations/{conversation_id}/world/progress")
def world_progress(conversation_id: int):
    """Cuánto lleva escrito el mundo que se está creando: {"caracteres", "esperados"} (caracteres null si no se crea)
    y, antes del mundo, la trama libre que la IA está inventando: {"trama"} (null si no hay)."""
    return {"caracteres": controller.world_status(conversation_id), "esperados": WORLD_CHARS,
            "trama": controller.plot_status(conversation_id)}


@app.get("/")
def index():
    # tema y tamaño de texto elegidos se ponen ya en la página que se sirve: así no hay parpadeo al arrancar
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    attrs = ""
    theme = {"claro": "light", "oscuro": "dark"}.get(settings.get("tema"))
    if theme:
        attrs += f' data-theme="{theme}"'
    size = settings.get("texto")
    if isinstance(size, (int, float)) and TEXT_MIN <= size <= TEXT_MAX:
        attrs += f' style="--fs: {size}"'
    if settings.get("lateral") == "oculta":
        attrs += ' data-side="hidden"'
    return HTMLResponse(html.replace('<html lang="es">', f'<html lang="es"{attrs}>', 1))


TEXT_MIN, TEXT_MAX = 0.85, 3.0  # tamaño del texto: del 85 % al triple


class Preferences(BaseModel):
    """Preferencias de la página. Se guardan en Fábula porque la ventana de escritorio no conserva
    lo que guarda la página entre arranques."""
    tema: Literal["claro", "oscuro"] | None = None
    texto: float | None = Field(default=None, ge=TEXT_MIN, le=TEXT_MAX)
    lateral: Literal["visible", "oculta"] | None = None  # la barra lateral de partidas


@app.put("/preferences")
def save_preferences(prefs: Preferences):
    for key, value in prefs.model_dump(exclude_none=True).items():
        settings.set(key, value)
    return {"ok": True}


@app.get("/model")
def model_status():
    return ai_model_controller.status()


@app.post("/model")
def choose_model(choice: ModelChoice):
    def lines():
        for event in ai_model_controller.choose(choice.id, choice.remove_previous):
            yield json.dumps(event, ensure_ascii=False) + "\n"
        controller.painter = pick_painter()  # con un modelo local, los retratos ya no van a Infomaniak
    return StreamingResponse(lines(), media_type="application/x-ndjson")  # un JSON por línea: el progreso


@app.post("/model/api/models")
def api_models(choice: ApiChoice):
    return ai_model_controller.api_models(choice.provider, choice.url, choice.key)


@app.post("/model/api")
def use_api(choice: ApiChoice):
    result = ai_model_controller.use_api(choice.provider, choice.url, choice.key, choice.model)
    controller.painter = pick_painter()
    return result


@app.get("/conversations")
def list_conversations():
    return controller.list_conversations()


@app.post("/conversations")
def create_conversation():
    conversation = controller.create()
    return {"id": conversation.id, "title": conversation.title}


@app.get("/conversations/{conversation_id}")
def get_conversation(conversation_id: int):
    conversation = controller.get(conversation_id)
    if conversation is None:
        raise HTTPException(404, "Partida no encontrada")
    return {"id": conversation.id, "title": conversation.title, "mecanicas": controller.has_mechanics(conversation_id),
            "influencia": controller.story(conversation_id).load_state().get("influencia", []),
            "objetivo": (controller.sheets(conversation_id) or {}).get("objetivo", ""),
            "consecuencias": ((controller.sheets(conversation_id) or {}).get("protagonista") or {}).get("consecuencias", []),
            "terminada": bool(controller.story(conversation_id).load_state().get("terminada")),
            "fin_aventura": bool((controller.sheets(conversation_id) or {}).get("fin_aventura")),
            "reloj": (controller.sheets(conversation_id) or {}).get("reloj"),
            "progreso": (controller.sheets(conversation_id) or {}).get("progreso"),
            "imagenes": controller.wants_portraits(conversation_id),
            "messages": [{"role": m.role, "content": m.content} for m in conversation.messages]}


@app.delete("/conversations/{conversation_id}")
def delete_conversation(conversation_id: int):
    if not controller.delete(conversation_id):
        raise HTTPException(404, "Partida no encontrada")
    return {"ok": True}


@app.delete("/conversations")
def delete_all_conversations():
    controller.delete_all()
    return {"ok": True}


@app.delete("/conversations/{conversation_id}/messages")
def clear_conversation(conversation_id: int):
    if not controller.clear(conversation_id):
        raise HTTPException(404, "Partida no encontrada")
    return {"ok": True}


@app.post("/conversations/{conversation_id}/chat")
def chat(conversation_id: int, q: Question):
    stream = controller.send(conversation_id, q.text, q.eleccion, q.relato)
    if stream is None:
        raise HTTPException(404, "Partida no encontrada")
    return StreamingResponse(stream, media_type="text/plain; charset=utf-8")


@app.post("/conversations/{conversation_id}/judge")
def judge(conversation_id: int, q: Question):
    """El árbitro: ¿tiene riesgo lo que intenta el jugador? Con qué aptitud y cómo de difícil."""
    result = controller.judge(conversation_id, q.text)
    if result is None:
        raise HTTPException(404, "Partida no encontrada")
    return result


@app.post("/conversations/{conversation_id}/trial")
def start_trial(conversation_id: int, t: TrialStart):
    result = controller.start_trial(conversation_id, t.palo, t.dificultad, t.estorba)
    if result is None:
        raise HTTPException(404, "Partida no encontrada")
    return result


@app.post("/conversations/{conversation_id}/trial/play")
def play_card(conversation_id: int, play: CardPlay):
    result = controller.play_card(conversation_id, play.carta)
    if result is None:
        raise HTTPException(409, "No hay ninguna prueba pendiente con esa carta")
    return result


@app.post("/conversations/{conversation_id}/trial/choice")
def choose(conversation_id: int, c: TrialChoice):
    """Tras un éxito con complicación: conseguirlo a un precio (deja una consecuencia leve) o retirarse."""
    result = controller.choose(conversation_id, c.eleccion)
    if result is None:
        raise HTTPException(409, "No hay ninguna prueba que esté esperando esa elección")
    return result


@app.post("/conversations/{conversation_id}/ending")
def end_story(conversation_id: int):
    """Tras el clímax, «Terminar aquí»: el siguiente turno es el epílogo."""
    if not controller.end_story(conversation_id):
        raise HTTPException(409, "La aventura aún no ha terminado")
    return {"ok": True}


@app.post("/conversations/{conversation_id}/next")
def next_adventure(conversation_id: int):
    """Tras el clímax, «Otra aventura» en el mismo mundo y con los mismos personajes."""
    result = controller.next_adventure(conversation_id)
    if result is None:
        raise HTTPException(409, "La aventura aún no ha terminado")
    return result


@app.get("/imagenes")
def images_status():
    """Si se pueden pintar retratos, con qué (motor local o Infomaniak) y cuánto ocupa descargar el motor."""
    return {"disponible": controller.painter is not None, "tamano_gb": image_setup.DOWNLOAD_GB,
            "nube": isinstance(controller.painter, CloudPainter),  # ahora pinta Infomaniak
            "infomaniak": infomaniak_painter() is not None}        # se puede elegir Infomaniak


class PortraitEngine(BaseModel):
    motor: Literal["local", "infomaniak"]


@app.post("/imagenes/motor")
def choose_portrait_engine(choice: PortraitEngine):
    """El jugador elige quién pinta los retratos; Fábula lo recuerda."""
    settings.set("retratos", choice.motor)
    controller.painter = pick_painter()
    return images_status()


@app.post("/imagenes")
def install_images():
    """Descarga el motor de imágenes (lo pide el jugador desde el formulario). Un JSON por línea: el progreso."""
    def events():
        for event in image_setup.install():
            if event.get("done"):
                controller.painter = pick_painter()  # desde ya, sin reiniciar Fábula
            yield json.dumps(event, ensure_ascii=False) + "\n"
    return StreamingResponse(events(), media_type="application/x-ndjson")


@app.delete("/imagenes")
def remove_images():
    """Borra el motor de imágenes y sus modelos. Los retratos ya pintados se quedan en cada partida."""
    controller.painter = None
    try:
        image_setup.remove()
    except OSError as e:  # p. ej. si está pintando: Windows no deja borrar lo que está en uso
        raise HTTPException(409, f"No se pudo borrar el motor de imágenes: {e}")
    finally:
        controller.painter = pick_painter()  # si la IA es Infomaniak, los retratos siguen con ella
    return {"ok": True}


@app.post("/conversations/{conversation_id}/retratos")
def paint_portraits(conversation_id: int):
    """Pinta los retratos que falten. Tarda: unos 30 s en arrancar el motor y unos 8 s por retrato."""
    result = controller.paint_portraits(conversation_id)
    if result is None:
        raise HTTPException(404, "Partida no encontrada")
    return result


class RepaintRequest(BaseModel):
    nombre: str = Field(min_length=1, max_length=80)


class OwnPortrait(BaseModel):
    nombre: str = Field(min_length=1, max_length=80)
    imagen: str = Field(min_length=10, max_length=12_000_000)  # en base64 (con o sin «data:image/…;base64,»)


@app.post("/conversations/{conversation_id}/retratos/propio")
def own_portrait(conversation_id: int, r: OwnPortrait):
    """Pone como retrato una imagen del jugador (de internet o dibujada por él)."""
    try:
        image = base64.b64decode(r.imagen.partition("base64,")[2] or r.imagen, validate=True)
    except ValueError:
        raise HTTPException(422, "La imagen no llegó bien")
    result = controller.set_portrait(conversation_id, r.nombre, image)
    if result is None:
        raise HTTPException(404, "Personaje no encontrado")
    return result


@app.post("/conversations/{conversation_id}/retratos/repintar")
def repaint_portrait(conversation_id: int, r: RepaintRequest):
    """Vuelve a pintar el retrato de un personaje con otra semilla."""
    result = controller.repaint_portrait(conversation_id, r.nombre)
    if result is None:
        raise HTTPException(404, "Personaje no encontrado o partida sin retratos")
    return result


@app.get("/conversations/{conversation_id}/retratos/{filename}")
def portrait(conversation_id: int, filename: str):
    path = controller.portrait_file(conversation_id, filename) if re.fullmatch(r"[a-z0-9-]+\.png", filename) else None
    if path is None:
        raise HTTPException(404, "Retrato no encontrado")
    return FileResponse(path, media_type="image/png")


@app.post("/conversations/{conversation_id}/analyze")
def analyze_turn(conversation_id: int):
    """Paso 2 del turno: el analista lee lo narrado y se actualizan las fichas."""
    result = controller.analyze_last(conversation_id)
    if result is None:
        raise HTTPException(404, "Partida no encontrada")
    return result


@app.get("/conversations/{conversation_id}/sheets")
def get_sheets(conversation_id: int, spoilers: bool = False):
    """Fichas de la partida para el panel lateral (personajes, mundo, historia)."""
    result = controller.sheets(conversation_id, spoilers)
    if result is None:
        raise HTTPException(404, "Partida no encontrada")
    return result


@app.post("/conversations/{conversation_id}/folder")
def open_story_folder(conversation_id: int):
    """Abre en el Explorador la carpeta con las fichas de la partida, para leerlas o editarlas."""
    if not hasattr(os, "startfile"):  # ponytail: solo Windows (app de escritorio); en Docker no hay Explorador
        raise HTTPException(501, "Solo disponible en la aplicación de Windows")
    folder = controller.story(conversation_id).folder
    folder.mkdir(parents=True, exist_ok=True)
    os.startfile(folder)
    return {"ok": True}
