"""Retratos de los personajes (PLAN.md, apartado 10). Python construye el prompt a partir de la ficha y de la
historia; el motor de imágenes (sd-server, ver image_setup.py) solo pinta.

- Un estilo para toda Fábula: retrato de fantasía romántica en pintura digital con textura de óleo impresionista
  (cara pulida y semirrealista, ropa y fondo de pinceladas empastadas), sobre un fondo de un solo color.
- El vestuario depende del tipo de historia (armaduras en fantasía, pastel en cozy…) y la intensidad decide cuánto
  puede insinuar; la paleta, del ambiente (oscuro, cozy, ciencia ficción o neutro).
- La figura sale del aspecto de la ficha; la expresión, de su carácter. Pose, luz y color propios de cada personaje.
- Semilla al azar cada vez que se pinta: «Otro retrato» cambia cara, pose, luz y color. (Antes era fija por
  personaje, para repetir la cara; en Fábula no hace falta y se repetían demasiado.)
- El género va explícito, al principio, según sus pronombres: si el aspecto no lo dejaba claro, una mujer podía
  salir pintada como un hombre.
- Sin el nombre del personaje ni palabras como «carta» o «libro»: el modelo las dibuja. El marco y el nombre los
  pone la página. Con este modelo (CFG 1) las indicaciones negativas no sirven: se describe solo lo que se quiere.
"""
import base64
import json
import random
import re
import sys
import urllib.request

from fabula.models.characters import LOOKS, PRONOUNS, ROLE, Character
from fabula.models.world import COZY_WORDS, DARK_WORDS, realistic, story_text

FRAMING = ("Retrato de medio cuerpo, de la cintura para arriba, en vertical, sobre un fondo liso de un solo color; "
           "mirada intensa y expresión contenida.")
# El estilo lo elige el jugador (todos los retratos salían con el mismo óleo, y hay quien los prefiere en manga o
# en dibujos animados). Cada estilo es solo la técnica; lo común (rasgos, expresión, manos, fondo liso, sin texto)
# va aparte, en COMMON, para todos. «{f}»: «de fantasía», salvo en las historias realistas
ART_STYLES = {
    "óleo": "Retrato{f} en pintura digital con textura de óleo impresionista: rostro semirrealista y muy cuidado "
            "(piel con detalle, pecas o marcas según su edad, ojos claros y luminosos, labios definidos), y el resto "
            "pintado suelto, con pinceladas cortas y empastadas de espátula. Tejidos con mucho detalle: terciopelo, "
            "bordados, lino, cuero, metal o joyas, según quién es. Luz suave y difusa.",
    "acuarela": "Retrato{f} en acuarela: manchas de color transparentes que se funden, bordes suaves, papel con "
                "textura visible y trazos finos de tinta en los rasgos. Luz clara.",
    "manga": "Retrato{f} en estilo manga y anime: líneas de tinta limpias, ojos grandes y expresivos, pelo en "
             "mechones bien definidos, color plano con sombras de corte limpio (cel shading).",
    # «serie de televisión, no anime»: sin esto salía casi igual que el manga
    "dibujos animados": "Retrato{f} en estilo de dibujos animados occidentales, como una serie de televisión (no "
                        "anime): cabeza grande, ojos sencillos, proporciones exageradas y divertidas, contorno grueso "
                        "y colores planos y vivos.",
    "cómic": "Retrato{f} en estilo de cómic: tinta negra contundente, sombras con tramado, colores planos y saturados, "
             "como una viñeta de novela gráfica.",
    "fotorrealista": "Retrato{f} fotorrealista, como una fotografía de estudio: piel con poros y detalle, ojos "
                     "nítidos, profundidad de campo corta y luz de estudio.",
    "libro infantil": "Retrato{f} como ilustración de libro infantil: lápices de colores y gouache, trazo suave, "
                      "colores cálidos y expresión tierna.",
}
DEFAULT_ART = "óleo"
COMMON = ("Rasgos muy característicos (nariz, mandíbula, cejas, peinado propios). Su personalidad se ve en la "
          "expresión, la mirada y el gesto de las manos, que están vacías o sujetan solo lo que menciona su aspecto. "
          "Fondo de un solo color, liso, sin lugar, sin paisaje, sin objetos. Solo la ilustración: sin marco, sin "
          "texto ni letras.")
STYLE = ART_STYLES[DEFAULT_ART].format(f=" de fantasía") + " " + COMMON  # el de siempre
# Lo que distingue a cada personaje además de su ficha: el modelo rápido repite composición si no se le pide otra.
# Python elige una de cada lista con la semilla de esa pintada
POSES = ["mirando de frente", "girado de tres cuartos hacia la izquierda", "girado de tres cuartos hacia la derecha",
         "de perfil, mirando a un lado", "con la cabeza un poco inclinada", "visto ligeramente desde abajo"]
LIGHTS = ["luz cálida a un lado", "contraluz con el borde iluminado", "luz fría desde arriba",
          "luz dorada desde abajo", "luz gris y dura", "luz suave y difusa"]
COLORS = ["carmesí", "verde salvia", "azul cobalto", "ocre dorado", "violeta", "turquesa", "naranja óxido",
          "rosa ceniza", "azul pastel", "granate y oro"]
# la paleta según el ambiente de la historia (solo color: nada de escena)
TINTS = {
    "oscuro": "Paleta apagada y sombría de granates, verdes oscuros, negros y oro viejo, sombras profundas.",
    "cozy": "Paleta cálida y luminosa de tonos pastel, miel y verde suave.",
    "scifi": "Paleta fría de azules, turquesas y plata, con un brillo metálico sutil.",
    "neutro": "Paleta armónica de tierras, verdes y azules.",
}
SCIFI_WORDS = ("ciencia ficc", "cyberpunk", "espacial", "futur", "robot", "galax")
# el vestuario según el tipo de historia (el primero que encaje); el oficio y el aspecto del personaje mandan
WARDROBE = [
    (SCIFI_WORDS, "Ropa de ciencia ficción: tejidos técnicos, uniformes, capas modernas y detalles metálicos."),
    (("cozy", "slice of life", "acogedor", "costumbrista"),
     "Ropa cómoda de colores pastel: punto, lino, delantales, pañuelos y bordados sencillos."),
    (("histór",), "Ropa de la época de la historia, con tejidos y bordados de entonces."),
    (("fantas", "hadas", "cuento", "aventura", "medieval", "épic"),
     "Ropa de fantasía que encaje con su oficio: armadura o cota de malla solo si lucha o hace guardia; si no, cuero, "
     "lana, capas, túnicas bordadas, vestidos de corte o ropajes de mago."),
]
WARDROBE_DEFAULT = "Ropa propia de su oficio y de su mundo, con tejidos y detalles cuidados."
# cuánto puede insinuar la ropa, según la intensidad de la historia. Lo sensual, solo para el interés romántico:
# aplicado a todos, cada personaje de una historia intensa salía provocativo (y con ejemplos, los copiaba tal cual)
# el modelo pinta a los chicos jóvenes con el pecho al aire: «torso cubierto» no bastaba; nombrar las prendas, sí
COVERED = ("Viste varias capas: una camisa, blusa o túnica cerrada hasta el cuello y, encima, chaqueta, chaleco, capa "
           "o abrigo, todo bien abrochado.")
INTENSITY_LOOK = {"suave": f"Vestuario sin escotes ni transparencias. {COVERED}", "media": COVERED,
                  "intensa": COVERED}
# El interés romántico de una historia intensa: la misma ropa que los demás; lo atractivo, en la postura y la mirada.
# Antes se le pedía «el torso y el vientre cubiertos; como mucho, un pequeño escote; lo sensual, en la postura»: con
# CFG 1 no hay negaciones, y el modelo leía «torso», «vientre», «escote» y «sensual» y pintaba justo eso (salían
# todos con la chaqueta abierta sobre el pecho desnudo). Nada de palabras del cuerpo aquí
ROMANTIC_LOOK = COVERED + " Postura segura y mirada intensa."
GENDER = {"ella": "Es una mujer.", "él": "Es un hombre.", "elle": "Es una persona no binaria, de aspecto andrógino."}
GENDER_EN = {"ella": "A woman.", "él": "A man.", "elle": "An androgynous non-binary person."}
# lo que la IA escribe a veces en el aspecto y el motor pinta al pie de la letra (con CFG 1 no se puede negar)
BARE = re.compile(r",?\s*\b(sin camisa|con el (pecho|torso) (descubierto|desnudo|al aire)|(pecho|torso) "
                  r"(descubierto|desnudo|al aire)|semidesnud[oa]s?)\b", re.IGNORECASE)
OPEN = re.compile(r"\b(camisa|blusa|chaqueta|túnica|camisola)\s+(abierta|desabrochada|entreabierta)\b", re.IGNORECASE)


# «chaqueta de cuero y vaqueros», sin nada debajo: el modelo pintaba la chaqueta abierta sobre la piel. Si el aspecto
# nombra una prenda de encima y ninguna de debajo, se añade una camisa cerrada (probado con la misma semilla)
OUTER = ("chaqueta", "cazadora", "abrigo", "chaleco", "gabardina", "capa", "levita", "americana", "chupa", "mono ",
         "peto", "manto", "bata")
INNER = ("camisa", "camiseta", "blusa", "jersey", "sudadera", "suéter", "túnica", "jubón", "vestido", "corsé", "polo",
         "top", "armadura", "cota", "uniforme", "hábito", "toga", "body", "cuello alto", "jubón", "kimono", "sari")


def dressed(looks: str) -> str:
    """El aspecto sin lo que deja el torso al aire: «camisa abierta» → «camisa cerrada»; «sin camisa», fuera; y si
    solo dice una prenda de encima, con una camisa cerrada debajo."""
    looks = " ".join(OPEN.sub(r"\1 cerrada", BARE.sub("", looks)).split())
    low = looks.lower() + " "
    if any(w in low for w in OUTER) and not any(w in low for w in INNER):
        looks = looks.rstrip(". ") + ". Debajo, una camisa cerrada hasta el cuello."
    return looks


SIZE, STEPS = (704, 1056), 8  # 2:3 vertical. Z-Image Turbo: 8 pasos y CFG 1 bastan


def tint(setup: dict) -> str:
    """La paleta de los retratos de una partida, según su tipo de historia, su tono y su intensidad."""
    text = story_text(setup)
    if any(w in text for w in SCIFI_WORDS):
        return "scifi"
    if any(w in text for w in DARK_WORDS) or setup.get("intensidad") == "intensa":
        return "oscuro"
    return "cozy" if any(w in text for w in COZY_WORDS) else "neutro"


# si el aspecto ya dice cómo viste, manda él: la regla general del vestuario lo pisaba (al campanero de túnica de
# lana le ponía armadura). La intensidad solo matiza
CLOTHING_WORDS = ("viste", "lleva", "ropa", "túnica", "traje", "abrigo", "chaqueta", "capa", "vestido", "camisa",
                  "sudadera", "uniforme", "mono", "armadura", "cota", "toga", "hábito", "delantal", "chal", "manto",
                  "jubón", "corsé", "pantal", "falda", "botas", "capucha", "bata", "gabardina", "chaleco")


def wardrobe(setup: dict, looks: str = "", romantic: bool = False) -> str:
    """La regla del vestuario: según el tipo de historia (si el aspecto no dice cómo viste) y la intensidad."""
    intensity = INTENSITY_LOOK.get(setup.get("intensidad"), COVERED)
    if romantic and setup.get("intensidad") == "intensa":
        intensity = ROMANTIC_LOOK
    text = story_text(setup)
    clothes = next((rule for words, rule in WARDROBE if any(w in text for w in words)), WARDROBE_DEFAULT)
    if any(w in looks.lower() for w in CLOTHING_WORDS):  # lo que no diga el aspecto lo rellenaba con sus clichés
        return f"Viste como dice su aspecto; para lo que no diga: {clothes} {intensity}".strip()
    return f"{clothes} {intensity}".strip()


def variation(n: int) -> str:
    """«Composición: girado de tres cuartos…, luz cálida…, color dominante carmesí», según la semilla `n`."""
    return (f"Composición: {POSES[n % len(POSES)]}, {LIGHTS[n // 7 % len(LIGHTS)]}, color dominante de su ropa y "
            f"del fondo: {COLORS[n // 53 % len(COLORS)]}.")


def prompt(character: Character, setup: dict, seed_value: int = 0) -> str:
    looks = dressed(character.sections.get(LOOKS, "") or character.description)
    who = character.description
    gender = GENDER.get(character.sections.get(PRONOUNS, ""), "")
    custom = (setup.get("estilo_retratos") or "").strip() not in ("", *ART_STYLES)  # su estilo, sin paleta nuestra
    return " ".join(filter(None, [FRAMING, art_style(setup), COMMON, "" if custom else TINTS[tint(setup)],
                                  variation(seed_value),
                                  f"Personaje: {gender} {looks}".rstrip(". ") + ".",
                                  f"Carácter: {who}." if who and who != looks else "",
                                  wardrobe(setup, looks, "interés romántico" in character.sections.get(ROLE, ""))]))


def _fantasy(setup: dict, es: bool) -> str:
    """«de fantasía» / «fantasy », salvo en las historias realistas (Madrid no es Eldoria)."""
    return "" if realistic(setup) else (" de fantasía" if es else "fantasy ")


def art_style(setup: dict) -> str:
    """La técnica del retrato: la elegida en el formulario, la escrita por el jugador o el óleo de siempre."""
    chosen = (setup.get("estilo_retratos") or "").strip()
    if not chosen or chosen in ART_STYLES:
        return ART_STYLES[chosen or DEFAULT_ART].format(f=_fantasy(setup, True))
    # «manda sobre los colores»: con «grabado en blanco y negro», la paleta de la historia lo pintaba en color
    return (f"Retrato{_fantasy(setup, True)} con este estilo: {chosen.rstrip('.')}. El estilo manda sobre los "
            "colores y la paleta.")


def new_seed(rng=random) -> int:
    """Una semilla al azar para una pintada: de ella salen la cara y la composición."""
    return rng.randrange(2 ** 31)


class ImageClient:
    """Habla con sd-server por HTTP (su API compatible con la de Stable Diffusion WebUI)."""

    def __init__(self, base_url: str):
        self.base_url = base_url.rstrip("/")

    def generate(self, text: str, seed_value: int) -> bytes:
        """PNG del retrato. Lanza OSError si el motor no responde y ValueError si no devuelve una imagen."""
        body = {"prompt": text, "width": SIZE[0], "height": SIZE[1], "steps": STEPS, "cfg_scale": 1.0,
                "seed": seed_value}
        req = urllib.request.Request(self.base_url + "/sdapi/v1/txt2img", json.dumps(body).encode(),
                                     {"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=600) as r:
            images = json.loads(r.read()).get("images") or []
        if not images:
            raise ValueError("el motor de imágenes no ha devuelto ninguna imagen")
        return base64.b64decode(images[0])


# --- Retratos en internet (Infomaniak, FLUX) ---
# Su API solo admite 400 caracteres y FLUX entiende mejor el inglés: el mismo estilo, condensado y en inglés, y el
# aspecto del personaje lo traduce la IA de texto. Las listas van en el mismo orden que POSES, LIGHTS y COLORS:
# así cada personaje tiene la misma composición que tendría con el motor local.
API_PROMPT_MAX = 400
# sin «no text»: con FLUX, nombrar las letras las hacía salir; un fondo «limpio y vacío» funciona mejor
ART_STYLES_EN = {  # los mismos estilos, cortos y en inglés para FLUX ({f}: «fantasy », salvo en las realistas)
    "óleo": "Waist-up {f}portrait, impressionist oil painting with visible brushstrokes, detailed semi-realistic face",
    "acuarela": "Waist-up {f}portrait, soft watercolor painting with fine ink lines on textured paper",
    "manga": "Waist-up {f}portrait, anime manga style, clean ink lines, cel shading, big expressive eyes",
    "dibujos animados": "Waist-up {f}portrait, western TV cartoon style (not anime), big head, simple eyes, "
                        "exaggerated proportions, bold outlines, flat bright colors",
    "cómic": "Waist-up {f}portrait, comic book style, bold black ink, hatching, flat saturated colors",
    "fotorrealista": "Waist-up {f}portrait, photorealistic studio photograph, detailed skin, shallow depth of field",
    "libro infantil": "Waist-up {f}portrait, children's book illustration, colored pencil and gouache, warm colors",
}
BACKGROUND_EN = ", clean plain single-color background, empty and smooth."
STYLE_EN = ART_STYLES_EN[DEFAULT_ART].format(f="fantasy ") + BACKGROUND_EN  # el de siempre


def art_style_en(setup: dict) -> str:
    chosen = (setup.get("estilo_retratos") or "").strip()
    if not chosen or chosen in ART_STYLES_EN:
        return ART_STYLES_EN[chosen or DEFAULT_ART].format(f=_fantasy(setup, False)) + BACKGROUND_EN
    # escrito por el jugador: va tal cual (FLUX entiende algo de castellano), recortado para no comerse el aspecto
    return f"Waist-up {_fantasy(setup, False)}portrait in this style: {_cut(chosen, 80)}" + BACKGROUND_EN
TINTS_EN = {"oscuro": "Muted dark palette.", "cozy": "Warm pastel palette.", "scifi": "Cool blue and silver palette.",
            "neutro": "Earthy harmonious palette."}
POSES_EN = ["facing front", "three-quarter view to the left", "three-quarter view to the right", "in profile",
            "head slightly tilted", "seen slightly from below"]
LIGHTS_EN = ["warm side light", "rim backlight", "cold light from above", "golden light from below",
             "hard grey light", "soft diffuse light"]
COLORS_EN = ["crimson", "sage green", "cobalt blue", "golden ochre", "violet", "turquoise", "rust orange",
             "ash pink", "pastel blue", "garnet and gold"]
# como con el motor local: FLUX, sin esto, ponía escotes a cualquier personaje femenino
CLOTHES_EN = "Fully clothed in layers: buttoned shirt, high neckline, jacket or coat; chest covered."
ROMANTIC_EN = CLOTHES_EN + " Confident pose."  # como en el local: sin «neckline», que lo pintaba


def short_prompt(character: Character, setup: dict, seed_value: int = 0, translate=None) -> str:
    """El prompt para la API (como mucho API_PROMPT_MAX caracteres). `translate(looks, who, ropa, sitio)` devuelve
    el aspecto en inglés; si no hay o falla, va el aspecto tal cual (en castellano, recortado)."""
    n = seed_value
    romantic = "interés romántico" in character.sections.get(ROLE, "") and setup.get("intensidad") == "intensa"
    head = " ".join([art_style_en(setup), TINTS_EN[tint(setup)],
                     f"{POSES_EN[n % len(POSES_EN)]}, {LIGHTS_EN[n // 7 % len(LIGHTS_EN)]}, "
                     f"{COLORS_EN[n // 53 % len(COLORS_EN)]} tones.", ROMANTIC_EN if romantic else CLOTHES_EN,
                     GENDER_EN.get(character.sections.get(PRONOUNS, ""), "")]).strip()
    room = API_PROMPT_MAX - len(head) - 1
    looks = dressed(character.sections.get(LOOKS, "") or character.description)
    who = character.description if character.description != looks else ""
    text = looks
    if translate:
        try:
            text = translate(looks, who, wardrobe(setup, looks), room)
        except (OSError, ValueError, KeyError, TypeError):
            pass  # mejor un retrato con el aspecto en castellano que ninguno
    return f"{head} {_cut(text, room)}".strip()


def _cut(text: str, room: int) -> str:
    """El texto en `room` caracteres como mucho, sin cortar palabras."""
    text = " ".join(text.split())
    return text if len(text) <= room else text[:room + 1].rsplit(" ", 1)[0].rstrip(",;:")


ENGLISH_SCHEMA = {"type": "object", "properties": {"en": {"type": "string"}}, "required": ["en"]}


def english_looks(ai):
    """Un `translate` para short_prompt que usa la IA de texto (la de la partida)."""
    from fabula.models.conversation import Message  # aquí: este módulo no necesita nada más de la conversación

    def translate(looks: str, who: str, clothes: str, room: int) -> str:
        return ai.chat_json([
            Message("system", "Conviertes la ficha de un personaje en una descripción breve en inglés para un retrato."),
            Message("user", f"Aspecto: {looks}\nCarácter: {who}\nRopa, si el aspecto no la dice: {clothes}\n\n"
                            f"Escribe en inglés, en menos de {room} caracteres, solo su físico, su ropa y su expresión. "
                            "Sin nombres, sin lugar ni escenario, y sin objetos salvo los que diga el aspecto.")],
            ENGLISH_SCHEMA, max_tokens=150)["en"]
    return translate


class CloudPainter:
    """Pinta retratos con la API de imágenes de Infomaniak (FLUX): no hay que descargar nada, pero cada retrato gasta
    créditos y la descripción del personaje sale a internet. Se usa como `painter` de ChatController."""
    MODEL, SIZE = "flux", "1024x1792"  # su tamaño vertical más parecido al 2:3 de la carta

    def __init__(self, text_url: str, key: str, ai):
        from fabula.models.api_client import ApiClient
        # la de texto es …/2/ai/<producto>/openai/v1; la de imágenes, …/1/ai/<producto>/openai
        self.api = ApiClient(text_url.replace("/2/ai/", "/1/ai/").removesuffix("/v1"), key, self.MODEL)
        self.translate = english_looks(ai)

    def prompt(self, character: Character, setup: dict, seed_value: int = 0) -> str:
        return short_prompt(character, setup, seed_value, self.translate)

    def generate(self, text: str, seed_value: int = 0) -> bytes:
        """La imagen (JPEG). La API no admite semilla: al repintar sale otra cara. Lanza OSError o ValueError."""
        body = {"model": self.MODEL, "prompt": text[:API_PROMPT_MAX], "n": 1, "size": self.SIZE,
                "response_format": "b64_json"}
        with self.api._request("/images/generations", body, timeout=120) as resp:
            images = json.load(resp).get("data") or []
        if not images or not images[0].get("b64_json"):
            raise ValueError("Infomaniak no ha devuelto ninguna imagen")
        return base64.b64decode(images[0]["b64_json"])

    def __call__(self, jobs: list) -> list:
        """Como image_setup.paint: [(dónde guardarlo, prompt, semilla)] → los que ha pintado."""
        return paint_each(self.generate, jobs)


def paint_each(generate, jobs: list) -> list:
    """Pinta los retratos de una tanda uno a uno, con un reintento cada uno. Si alguno falla, sigue con los demás
    (antes, un fallo dejaba sin retrato a todos los que venían detrás) y al final avisa de cuáles no se pintaron.
    El error queda en fabula.log: sin él no había forma de saber qué había pasado."""
    done, failed = [], []
    for path, text, seed_value in jobs:
        path.parent.mkdir(parents=True, exist_ok=True)
        for attempt in (1, 2):
            try:
                path.write_bytes(generate(text, seed_value))
                done.append(path)
                break
            except (OSError, ValueError) as e:
                print(f"Retrato {path.stem}, intento {attempt}: {e}", file=sys.stderr)
                if attempt == 2:
                    failed.append((path.stem, e))
    if failed:
        names = ", ".join(name for name, _ in failed)
        raise OSError(f"no se pudo pintar {names} ({failed[0][1]}); prueba con «Pintar con IA» en su ficha")
    return done


if __name__ == "__main__":  # comprobación rápida: python -m fabula.models.portraits
    nela = Character("Nela", "cazadora de ecos orgullosa", {LOOKS: "mujer joven, trenza negra, capa verde"})
    dark = {"generos": ["Fantasía oscura"], "intensidad": "intensa"}
    p = prompt(nela, dark)
    assert "Nela" not in p and "trenza negra" in p and "orgullosa" in p and "sombría" in p
    assert "Viste como dice su aspecto" in p and "sensual" not in p and "recatada" not in p
    nela.sections[ROLE] = "interés romántico"
    assert "Postura segura" in prompt(nela, dark) and "Postura segura" not in prompt(nela, dark | {"intensidad": "media"})
    for word in ("torso", "vientre", "escote", "sensual"):  # el modelo pinta lo que se nombra
        assert word not in prompt(nela, dark)
    assert dressed("chaqueta de cuero y vaqueros").endswith("Debajo, una camisa cerrada hasta el cuello.")
    assert dressed("chaleco táctico sobre una sudadera gris") == "chaleco táctico sobre una sudadera gris"
    assert "solo si lucha" in prompt(Character("Ilo", "herrero", {LOOKS: "hombre de 40 años, calvo"}), dark)
    assert "pastel" in wardrobe({"generos": ["Cozy / slice of life"], "intensidad": "suave"})
    assert "sin escotes" in wardrobe({"generos": ["Cozy / slice of life"], "intensidad": "suave"})
    assert tint({"generos": ["Cuento de hadas"]}) == "cozy" and tint({"generos": ["Ciencia ficción"]}) == "scifi"
    assert "Composición:" in p and variation(1) != variation(53) and 0 <= new_seed() < 2 ** 31
    print("ok")
