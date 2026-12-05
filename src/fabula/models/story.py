"""La carpeta de una partida:

    partidas/<id>/
        historia.md       tipo de historia, protagonista y mundo (se pueden editar a mano)
        personajes/*.md   una ficha por personaje (ver characters.py)
        cronica.md        lo importante que ha pasado, una línea por momento
        resumen.md        resumen de los turnos antiguos (lo que el narrador ya no recibe entero)
        aventura.md       registro por actos y misiones: qué pasó en cada paso de cada aventura
        estado.json       lo que Python necesita recordar entre turnos (no hace falta tocarlo)
        trama.json        las tramas libres que inventó la IA (ver plots.py), si las hay

historia.md se lee por secciones, porque «Nombre:» aparece en el protagonista y en el mundo:

    # Historia
    Géneros: Venganza, Romance
    Ambientación: Pueblo o vida rural
    Tono general: melancolico
    Trama: venganza, romance
    Tono: ...
    ## Protagonista (el jugador)
    Nombre: Aria
    ## Mundo
    Nombre: Velmora
    ### Lugares de la misión
    - Puerto Ceniza: muelles donde ... | Objetivo: ...
"""
import json
import shutil
from pathlib import Path

from fabula.models.characters import CharacterBook

STORY, PLAYER, WORLD = "Historia", "Protagonista (el jugador)", "Mundo"
# (sección, etiqueta en el .md) de cada dato
SETUP_FIELDS = {
    "generos": (STORY, "Géneros"), "ambientacion": (STORY, "Ambientación"), "registro": (STORY, "Tono general"),
    "tono": (STORY, "Tono"), "intensidad": (STORY, "Intensidad"), "fantasia": (STORY, "Fantasía"),
    "ritmo": (STORY, "Ritmo"), "duracion": (STORY, "Duración de la aventura"),
    "evitar": (STORY, "Evitar"), "mecanicas": (STORY, "Mecánicas de juego"),
    "relaciones": (STORY, "Relaciones que se siguen"),  # vacío: todas (partidas de antes)
    "obsesion": (STORY, "Obsesión secreta"), "muerte": (STORY, "El protagonista puede morir"),
    "imagenes": (STORY, "Retratos"), "estilo_retratos": (STORY, "Estilo de los retratos"),
    "trama": (STORY, "Trama"),  # la decide Python al crear el mundo (ver plots.py); sin ella, Aventura
    # ideas del jugador para el mundo (opcionales; la IA las respeta y completa el resto)
    "situacion": (STORY, "Tu idea del mundo"), "amenaza_vigente": (STORY, "Tu amenaza vigente"),
    "amenaza_acecho": (STORY, "Tu amenaza al acecho"), "interes": (STORY, "Interés romántico deseado"),
    "interes_pronombres": (STORY, "Pronombres del interés romántico"),
    "interes_edad": (STORY, "Edad del interés romántico"),
    "interes_quien": (STORY, "Quién es el interés romántico"),
    "nombre": (PLAYER, "Nombre"), "pronombres": (PLAYER, "Pronombres"), "edad": (PLAYER, "Edad"),
    "eres": (PLAYER, "Lo que eres"), "pesa": (PLAYER, "Lo que te pesa"), "buscas": (PLAYER, "Lo que buscas"),
    "aspecto": (PLAYER, "Aspecto"),
    "quien": (PLAYER, "Quién es"),  # partidas de antes de los Definidores
    # el reparto de aptitudes que eligió el jugador, si cambió el propuesto: sobrevive a «Otro mundo» y «Cambiar datos»
    "aptitudes": (PLAYER, "Aptitudes elegidas"),
}
LINE_LISTS = {"aptitudes": " | "}  # listas de una línea con otro separador (las aptitudes llevan comas)
WORLD_FIELDS = {"nombre": "Nombre", "situacion": "Situación", "amenaza_vigente": "Amenaza vigente",
                "amenaza_acecho": "Amenaza al acecho", "estilo_nombres": "Estilo de nombres",
                # la ficha del mundo (PLAN.md, 13): cómo funciona y sus capas de verdad (la última es el secreto)
                "manda": "Quién manda", "normas": "Normas", "prohibido": "Lo prohibido",
                "sustento": "De qué se vive", "medios": "Medios",
                "todos_saben": "Lo que todos saben", "rumor": "Lo que se rumorea",
                "objetivo": "Objetivo inicial", "motivo": "Motivo", "ubicacion": "Ubicación inicial",
                "mision": "Misión", "rostro_mision": "Rostro de la misión",
                "secreto": "Secreto (solo lo sabe el narrador)", "resumen": "Resumen",
                "def_eres": "Lo que eres (propuesto)", "def_pesa": "Lo que te pesa (propuesto)",
                "def_buscas": "Lo que buscas (propuesto)"}
WORLD_LISTS = {"rostros": "Rostros", "fantastico": "Lo fantástico", "localizaciones": "Lugares de la misión", "sentimientos": "Sentimientos propios",
               "tirada": "Tirada del mundo", "aptitudes": "Aptitudes del protagonista",
               "aptitudes_ia": "Aptitudes propuestas por Fábula",
               "nombres_libres": "Nombres libres (para la gente nueva)"}


def _one_line(value) -> str:
    return " ".join(str(value).split())


def _parse_sections(text: str) -> dict[str, dict]:
    """{título de sección: {"fields": {etiqueta en minúsculas: valor}, "items": [líneas con guion]}}"""
    sections, current = {}, ""
    for line in text.splitlines():
        if line.startswith("#"):
            current = line.lstrip("#").strip()
        elif line.startswith("- "):
            sections.setdefault(current, {"fields": {}, "items": []})["items"].append(line[2:].strip())
        elif ":" in line:
            label, _, value = line.partition(":")
            sections.setdefault(current, {"fields": {}, "items": []})["fields"][label.strip().lower()] = value.strip()
    return sections


class Story:
    def __init__(self, folder: Path):
        self.folder = folder
        self.characters = CharacterBook(folder / "personajes")
        self.state_path = folder / "estado.json"
        self.chronicle_path = folder / "cronica.md"
        self.setup_path = folder / "historia.md"
        self.summary_path = folder / "resumen.md"
        self.log_path = folder / "aventura.md"
        self.plots_path = folder / "trama.json"

    # --- historia.md ---

    def save_setup(self, setup: dict) -> None:
        """Guarda tipo de historia, protagonista y (si lo hay) el mundo: setup["mundo"]."""
        self.folder.mkdir(parents=True, exist_ok=True)
        value = lambda key: _one_line(LINE_LISTS.get(key, ", ").join(setup[key]) if isinstance(setup.get(key), list)
                                      else setup.get(key, ""))
        lines = [f"# {STORY}", ""]
        for section in (STORY, PLAYER):
            if section == PLAYER:
                lines += ["", f"## {PLAYER}", ""]
            lines += [f"{label}: {value(key)}" for key, (sec, label) in SETUP_FIELDS.items() if sec == section]
        world = setup.get("mundo")
        if world:
            lines += ["", f"## {WORLD}", ""] + [f"{label}: {_one_line(world.get(k, ''))}" for k, label in WORLD_FIELDS.items()]
            for key, label in WORLD_LISTS.items():
                lines += ["", f"### {label}"] + [f"- {_one_line(item)}" for item in world.get(key, [])]
        self.setup_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    def load_setup(self) -> dict | None:
        """Lo elegido al empezar, con "mundo" (dict o None). None en partidas sin historia.md."""
        try:
            sections = _parse_sections(self.setup_path.read_text(encoding="utf-8"))
        except OSError:
            return None
        empty = {"fields": {}, "items": []}
        setup = {key: sections.get(sec, empty)["fields"].get(label.lower(), "")
                 for key, (sec, label) in SETUP_FIELDS.items()}
        for key in ("generos", "ambientacion", "trama", "relaciones"):
            setup[key] = [g.strip() for g in setup[key].split(",") if g.strip()]
        for key, sep in LINE_LISTS.items():
            setup[key] = [g.strip() for g in setup[key].split(sep) if g.strip()]
        world = None
        if WORLD in sections:
            fields = sections[WORLD]["fields"]
            world = {key: fields.get(label.lower(), "") for key, label in WORLD_FIELDS.items()}
            world |= {key: sections.get(label, empty)["items"] for key, label in WORLD_LISTS.items()}
        setup["mundo"] = world
        try:
            plots = json.loads(self.plots_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            plots = {}
        setup["tramas_libres"] = plots if isinstance(plots, dict) else {}
        return setup

    def save_plots(self, plots: dict) -> None:
        """Las tramas libres de la partida ({clave: plantilla}); sin ninguna, se borra el archivo."""
        if not plots:
            self.plots_path.unlink(missing_ok=True)
            return
        self.folder.mkdir(parents=True, exist_ok=True)
        self.plots_path.write_text(json.dumps(plots, indent=2, ensure_ascii=False), encoding="utf-8")

    # --- estado y crónica ---

    def load_state(self) -> dict:
        try:
            return json.loads(self.state_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):  # partida nueva o archivo dañado: empezar de cero
            return {}

    def save_state(self, state: dict) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        self.state_path.write_text(json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8")

    def load_summary(self) -> list[str]:
        """Resumen de los turnos antiguos, un párrafo corto por cada tramo resumido."""
        try:
            text = self.summary_path.read_text(encoding="utf-8")
        except OSError:
            return []
        return [line[2:].strip() for line in text.splitlines() if line.startswith("- ")]

    def add_summary(self, text: str) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        new = not self.summary_path.exists()
        with self.summary_path.open("a", encoding="utf-8") as f:
            f.write(("# Lo que ha pasado\n\n" if new else "") + f"- {' '.join(text.split())}\n")

    def load_log(self) -> list[str]:
        """El registro de la aventura: «## Aventura N» y, debajo, una línea por paso terminado."""
        try:
            return [line for line in self.log_path.read_text(encoding="utf-8").splitlines() if line.strip()]
        except OSError:
            return []

    def add_log(self, adventure: int, line: str) -> None:
        """Apunta un paso terminado; abre la sección de la aventura si es la primera línea de esa aventura."""
        self.folder.mkdir(parents=True, exist_ok=True)
        header = f"## Aventura {adventure}"
        lines = self.load_log()
        start = "" if header in lines else (("\n" if lines else "# Registro de la aventura\n\n") + header + "\n")
        with self.log_path.open("a", encoding="utf-8") as f:
            f.write(start + f"- {' '.join(line.split())}\n")

    def load_chronicle(self) -> list[str]:
        try:
            text = self.chronicle_path.read_text(encoding="utf-8")
        except OSError:
            return []
        return [line[2:].strip() for line in text.splitlines() if line.startswith("- ")]

    def add_chronicle(self, line: str) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        new = not self.chronicle_path.exists()
        with self.chronicle_path.open("a", encoding="utf-8") as f:
            f.write(("# Crónica\n\n" if new else "") + f"- {line}\n")

    def delete(self) -> None:
        shutil.rmtree(self.folder, ignore_errors=True)
