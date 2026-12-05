"""Genera el mundo inicial de una historia: una sola llamada al empezar, guardada en historia.md.

Estructura de «máquina de mundo», inspirada en la Máquina del Apocalipsis de Caucho y Cromo (Roberto Alhambra,
Devir) y adaptada a cualquier género: cómo está el mundo, una amenaza vigente y otra al acecho, tres rostros
(quién se aprovecha de la vigente, quién se beneficiaría de la que acecha, quién intenta cambiar las cosas),
el arranque, una misión y tres lugares con su objetivo. Con romance, también un interés romántico.

Para que no salga siempre lo mismo (los modelos pequeños tiran de tópicos):
- Python saca una carta de tarot para cada parte del mundo (la «tirada», ver POSITIONS y tarot.py) y la IA la interpreta;
- se prohíben los nombres y palabras más gastados por las IA (BANNED_NAMES, BANNED_WORDS).
"""
import inspect
import random
import re

from fabula.models.conversation import Message
from fabula.models.feelings import BASE as BASE_FEELINGS
from fabula.models import plots
from fabula.models.narrator_prompt import LANGUAGE
from fabula.models.tarot import label, seeds


BANNED_NAMES = ["Eldoria", "Elara", "Aelar", "Kael", "Lyra", "Seraphina", "Thorne", "Valoria", "Aetheria",
                "Elysia", "Mystara", "Shadowfell", "Vex", "Zephyr", "Luna", "Nyx", "Orion", "Aurora", "Draven",
                # los favoritos de Gemma, que salían en casi todos los mundos
                "Vultum", "Varkas", "Vark", "Vorgas", "Jurn", "Kest", "Grendel", "Orizel", "Valerius", "Malthi",
                # sus mundos empezaban casi siempre por V
                "Vesperia", "Vespera", "Velasca", "Veldar", "Vinea", "Vultis", "Vandris", "Vandina", "Vallis", "Vandri"]

# palabras que los modelos meten en todos los nombres («Bosque de los Susurros», «Torre de las Sombras»)
BANNED_WORDS = ["Sombra", "Sombras", "Susurros", "Oscuridad", "Estrellas", "Luz", "Eterno", "Olvido", "Olvidados",
                "Perdido", "Cristal", "Dragón", "Místico", "Antiguo"]

# Los tres rostros de la «máquina de mundo» (idea inspirada en la Máquina del Apocalipsis de Caucho y Cromo)
# más el interés romántico cuando la historia lleva romance: clave del JSON → su papel en la historia
ROLES = {
    "rostro_aprovecha": "se aprovecha de la amenaza vigente",
    "rostro_acecho": "se beneficiaría de la amenaza al acecho",
    "rostro_cambia": "intenta cambiar las cosas frente a la amenaza vigente",
}
ROMANCE_ROLE = ("interes_romantico", "interés romántico")

# Los tres Definidores del protagonista (PLAN.md, 3.2): clave → etiqueta. Frases cortas con dos caras.
DEFINERS = {"eres": "Lo que eres", "pesa": "Lo que te pesa", "buscas": "Lo que buscas"}
# Aptitudes: una por palo, con nombre fijo, y 4 puntos de reparto (0 a 3 en cada una). El jugador puede añadir
# una descripción a cada una (su especialidad: «sobre todo con las manos: forzar cerraduras»)
APTITUDE_POINTS, APTITUDE_MAX = 4, 3
APTITUDES = {"Espadas": "Ingenio", "Bastos": "Vigor", "Copas": "Empatía", "Oros": "Saber"}

# La tirada del mundo: clave del JSON → la pregunta de esa posición (PLAN.md, apartado 2)
POSITIONS = {
    "situacion": "Cómo está el mundo",
    "amenaza_vigente": "Amenaza vigente",
    "amenaza_acecho": "Amenaza al acecho",
    "rostro_aprovecha": "Tu adversario",
    "rostro_acecho": "Quien se beneficiaría de lo que acecha",
    "rostro_cambia": "Quien intenta cambiar las cosas",
    ROMANCE_ROLE[0]: "Interés romántico",
    "mision": "El objetivo de la misión",
    "arranque": "El primer paso",
}

# La aventura sigue las 9Qs (The 9Qs, motor de rol en solitario de John Fiore, CC BY-NC-SA; solo la estructura,
# con nuestras palabras): tres actos de mini-misiones separados por lo que mueve el mundo.
#   Acto I (Q1-Q2): chocas con la amenaza vigente; en la última misión pasa algo extraño.
#   Q3 «enlace»: lo extraño y la amenaza están unidos; asoma la que acecha.
#   Acto II (Q4): ganas terreno; a mitad, Q5 «revelación»: la verdadera cara del adversario.
#   Q6 «crisis»: estalla la amenaza al acecho (el giro de la trama).
#   Acto III (Q7): preparas el golpe final. Q8 clímax. Q9: «Después» y «El mundo cambia».
# Duración → mini-misiones de cada acto. Las partidas sin duración (anteriores a las 9Qs) siguen como antes.
DURATIONS = {"corta": (1, 1, 1), "media": (2, 2, 1), "larga": (3, 5, 2)}
# el rostro que protagoniza cada mini-misión, por turnos (la última, siempre el adversario)
FACE_ROTATION = ("rostro_cambia", "rostro_acecho", "rostro_aprovecha")


def mission_faces(duration: str) -> list[str]:
    """La clave del rostro de cada mini-misión de la aventura, en orden."""
    total = sum(DURATIONS.get(duration, ()))
    faces = [FACE_ROTATION[i % len(FACE_ROTATION)] for i in range(total)]
    return faces[:-1] + ["rostro_aprovecha"] if faces else []


def face_name(world: dict, roles: dict[str, str], key: str) -> str:
    """El nombre del rostro con esa clave («rostro_cambia»), según su papel en la trama; "" si no está."""
    role = roles.get(key, "")
    return next((r.partition(":")[0].strip() for r in world.get("rostros", []) if role and r.endswith(role)), "")


def places_rule(setup: dict, count: int, roles: dict[str, str], new: str = "", start: int = 0) -> str:
    """Qué lugares pedir: sin duración, 3 para la misión; con duración, uno por mini-misión, cada uno ligado a su rostro.
    Antes eran solo nombre, descripción y objetivo; ahora, con su tipo, quién lo controla y sus reglas (PLAN.md, 13)."""
    # «en una frase, con qué o a quién»: con el prompt de lugares más largo, gemma dejaba el objetivo en un verbo suelto
    goals = (f"objetivo (qué hay que conseguir allí, en una frase con qué o a quién: "
             f"{plots.main(setup)['objetivos']})")
    text = (f"{count} lugares{new} para la misión, en orden. De cada uno: nombre; descripcion (qué tipo de sitio es, "
            "propio de la ambientación y del marco, y un detalle concreto que lo haga memorable; menos de 20 "
            "palabras); quien (quién lo controla o lo frecuenta); reglas (quién puede entrar, o qué no se puede hacer "
            f"allí y qué pasa si lo haces); y {goals}. Variados: no todos interiores, ni todos ruinas o sótanos; si "
            "alguno tiene que ver con lo fantástico o con el secreto, que se note en su detalle o en sus reglas.")
    duration = setup.get("duracion")
    if duration not in DURATIONS:
        return text
    faces = mission_faces(duration)[start:start + count]
    return text + " Cada lugar es una mini-misión que gira en torno a un rostro: " + "; ".join(
        f"el {i + 1}.º, a quien {roles.get(k, k)}" for i, k in enumerate(faces)) + "."


_TEXT = {"type": "string"}
# los pronombres de cada personaje, aparte del aspecto: si el aspecto no lo dejaba claro, el retrato podía salir
# del otro género
PRONOUN_VALUES = ["ella", "él", "elle"]
_PERSON = {"type": "object", "properties": {**{k: _TEXT for k in ("nombre", "quien", "aspecto", "aparenta", "quiere",
                                                                  "oculta")},
                                            "pronombres": {"type": "string", "enum": PRONOUN_VALUES}},
           # el aspecto, obligatorio: gemma4:26b lo dejaba vacío, y sin él no hay retrato
           "required": ["nombre", "quien", "aspecto", "aparenta", "quiere", "oculta", "pronombres"]}
_FEELING = {"type": "object", "properties": {"nombre": _TEXT, "oculto": {"type": "boolean"}},
            "required": ["nombre", "oculto"]}


_PLACE = {"type": "object", "properties": {k: _TEXT for k in ("nombre", "descripcion", "quien", "reglas", "objetivo")},
          "required": ["nombre", "descripcion", "quien", "reglas", "objetivo"]}
# La ficha del mundo (PLAN.md, 13): cómo funciona, sus capas de verdad y, si lo hay, lo fantástico
RULES = {"manda": "Quién manda", "normas": "Normas", "prohibido": "Lo prohibido", "sustento": "De qué se vive",
         "medios": "Medios"}
LAYERS = {"todos_saben": "Lo que todos saben", "rumor": "Lo que se rumorea"}  # la tercera capa, la verdad, es el secreto
_FANTASTIC = {"type": "object", "properties": {
    **{k: _TEXT for k in ("que", "puede", "no_puede", "precio", "dia_a_dia", "amenazas")},
    "conocido": {"type": "boolean"}},
    "required": ["que", "conocido", "puede", "no_puede", "precio", "dia_a_dia", "amenazas"]}
# cuántas cosas imposibles caben según el nivel de fantasía (ninguna: el campo no se pide)
FANTASTIC_COUNT = {"contenida": "exactamente 1", "equilibrada": "2 o 3", "desbordante": "3"}
FRAME_KEYS = ["nombre", "situacion", "amenaza_vigente", "amenaza_acecho", "estilo_nombres", "reglas", "capas",
              "fantastico"]


def fantasy_level(setup: dict) -> str:
    return setup.get("fantasia") if setup.get("fantasia") in FANTASY else "contenida"


def frame_schema(setup: dict, positions: list[str] = ()) -> dict:
    """El JSON de la primera llamada: el marco del mundo."""
    props = {
        "nombre": _TEXT, "situacion": _TEXT, "amenaza_vigente": _TEXT, "amenaza_acecho": _TEXT,
        "estilo_nombres": _TEXT,
        "reglas": {"type": "object", "properties": {k: _TEXT for k in RULES}, "required": list(RULES)},
        "capas": {"type": "object", "properties": {k: _TEXT for k in (*LAYERS, "verdad")},
                  "required": [*LAYERS, "verdad"]},
    }
    if fantasy_level(setup) in FANTASTIC_COUNT:
        props["fantastico"] = {"type": "array", "items": _FANTASTIC}
    if positions:
        props["lecturas"] = {"type": "object", "properties": {k: _TEXT for k in positions}, "required": list(positions)}
    return {"type": "object", "properties": props, "required": list(props)}


def schema(romance: bool, positions: list[str] = ()) -> dict:
    """El JSON de la segunda llamada: personas, misión y lugares sobre el marco. Con romance, se pide además el
    interés romántico; con tirada, una lectura por carta."""
    props = {
        **{key: _PERSON for key in ROLES},
        "arranque": {"type": "object", "properties": {k: _TEXT for k in ("objetivo", "motivo", "ubicacion")},
                     "required": ["objetivo", "motivo", "ubicacion"]},
        "mision": {"type": "object", "properties": {"descripcion": _TEXT, "rostro": _TEXT},
                   "required": ["descripcion", "rostro"]},
        "localizaciones": {"type": "array", "items": _PLACE},
        "resumen": _TEXT,
        "aptitudes": {"type": "object", "properties": {n.lower(): {"type": "integer"} for n in APTITUDES.values()},
                      "required": [n.lower() for n in APTITUDES.values()]},
        "definidores": {"type": "object", "properties": {k: _TEXT for k in DEFINERS}, "required": list(DEFINERS)},
        "sentimientos_propios": {"type": "array", "items": _FEELING},
        "nombres_libres": {"type": "array", "items": _TEXT},
    }
    if romance:
        # ponytail: sin «choque» (por qué choca contigo): el protagonista se define después del mundo y la IA
        # no puede saber con quién chocaría. Las fichas antiguas que lo tienen lo conservan
        props[ROMANCE_ROLE[0]] = _PERSON
    if positions:
        props["lecturas"] = {"type": "object", "properties": {k: _TEXT for k in positions}, "required": list(positions)}
    return {"type": "object", "properties": props, "required": list(props)}


# Lo que manda cuando algo choca, escrito una sola vez (PLAN.md, 13): antes varias partes decían «por encima de todo»
PRIORITY = ("Si algo choca, manda este orden: 1) lo que pide el jugador y lo que hay que evitar; 2) dónde ocurre y "
            "cuánto de lo imposible hay; 3) el tono y la escala; 4) la trama; 5) las cartas, que dentro de todo eso "
            "eligen de qué va cada conflicto.")
# lo que reciben las dos llamadas del mundo, en el orden de PRIORITY
BRIEF = """\
Tipo de historia: {genres}.
{priority}
1. Lo que pide el jugador. Protagonista: {player}.
{minor}{answers}{avoid}2. Dónde y cuánto de lo imposible. {where} {fantasy}
3. Tono y escala. {tone} {scale}
4. {plot}
Concreto y sin grandilocuencia: ni metáforas hechas realidad (lágrimas, esperanza, almas o recuerdos convertidos \
en cosas), ni profecías, ni elegidos. Las amenazas y los rostros tienen motivos humanos, a la escala de la historia.
{cards}"""

# Primera llamada: el marco. Dónde, cómo funciona, qué se esconde y lo fantástico, antes que nadie se mueva en él
FRAME_PROMPT = """\
Diseñas el marco de una historia interactiva: dónde ocurre, cómo funciona ese mundo y qué se esconde en él. Después, \
sobre este marco, se crearán los personajes, la misión y los lugares. Original, concreto y con algo en juego.
{brief}
Devuelve solo JSON:
- nombre: {world_name}
- situacion: cómo está el mundo ahora y por qué (2 frases). No menciones géneros, tono ni al protagonista. Nada de comercio, rutas, escasez, suministros ni deudas, salvo que lo pidan el jugador, la trama o una carta.{seed_situacion}
- amenaza_vigente: {vigente}, a la escala de la historia (1 frase).{seed_amenaza_vigente}
- amenaza_acecho: {acecho} (1 frase).{seed_amenaza_acecho}
- estilo_nombres: {names_style}
- reglas: cómo funciona este mundo, una frase concreta para cada cosa: manda (quién manda de verdad y cómo), \
normas (lo que todos hacen o respetan, escrito o no), prohibido (lo que está prohibido o mal visto, y qué le pasa \
a quien lo hace), sustento (de qué vive la gente), medios (qué tecnología, transporte y comunicaciones hay).
- capas: tres capas de verdad, una frase cada una: todos_saben (lo que sabe todo el mundo), rumor (lo que se \
rumorea, medio cierto), verdad (lo que de verdad pasa: el secreto que el protagonista descubrirá poco a poco).
{fantastic}{names_rule} Nunca uses: {banned}.{used} En los nombres de lugares evita palabras gastadas: {banned_words}.
{language}
"""
FANTASTIC_FIELD = ("- fantastico: {count} cosa(s) imposible(s) de este mundo, y ninguna más. De cada una: que (qué es, "
                   "concreto), conocido (true si la gente sabe que existe; false si es secreto o casi nadie lo cree), "
                   "puede (lo que puede hacer), no_puede (sus límites), precio (lo que cuesta usarlo o convivir con "
                   "ello), dia_a_dia (cómo se nota en la vida diaria) y amenazas (qué tiene que ver con las "
                   "amenazas).\n")

# Segunda llamada: sobre el marco ya decidido, las personas, la misión y los lugares
PROMPT = """\
Diseñas el mundo inicial de una historia interactiva sobre un marco que ya está decidido: respétalo (sus reglas, \
lo que se sabe y lo que se esconde, y lo fantástico, si lo hay). Ahora toca quién se mueve en él: tres rostros \
alrededor de las dos tensiones, la misión y los lugares.
{brief}
El marco:
{frame}
Devuelve solo JSON:
- rostro_aprovecha (su papel): {rostro_aprovecha}.
- rostro_acecho (su papel): {rostro_acecho}.
- rostro_cambia (su papel): {rostro_cambia}.
{romance}- De cada rostro: nombre de pila con el estilo de nombres; quien (quién es y su carácter de verdad: cómo es, \
cómo habla, una manía; menos de 20 palabras); aspecto (edad aproximada, género, complexión, pelo y rostro, ropa completa (qué lleva en el torso y encima) y un rasgo reconocible, menos de 35 palabras); \
aparenta (lo que muestra a los demás, su fachada, que no tiene por qué coincidir con lo que siente); \
quiere; oculta (un secreto suyo o una intención que no confiesa); pronombres (solo «ella», «él» o «elle»).
- arranque: objetivo, motivo y ubicacion con los que empieza el protagonista.
- mision: descripcion de {mision}, y rostro (su nombre).
- localizaciones: {places}
- resumen: dos frases con esta forma: {resumen}
- aptitudes: puntos de 0 a 3 del protagonista en cada aptitud, que entre las cuatro suman 4, según quién es: ingenio (resolución, inteligencia), vigor (fuerza, agilidad, habilidad manual), empatía (carisma, persuasión, entender a la gente) y saber (conocimientos prácticos, oficio).
- definidores: tres frases cortas en primera persona, cada una con dos caras (lo que le ayuda también le complica), sin describir su aspecto: eres (su oficio o su don), pesa (su pasado o su herida), buscas (su deseo). Si el protagonista ya los tiene, cópialos.
- nombres_libres: {spare} nombres de pila de repuesto para la gente que aparezca después (mitad de mujer, mitad de \
hombre), con el estilo de nombres y distintos de todos los demás de este mundo.
- sentimientos_propios: 1 o 2 sentimientos hacia el protagonista propios de esta historia, además de afinidad, \
confianza, atracción y obsesión (por ejemplo miedo, rencor, lealtad, deuda, envidia): nombre (una palabra en \
minúscula) y oculto (true si es algo que los personajes esconderían).
Los rostros muy distintos entre sí: mezcla edades, géneros, complexiones y orígenes, \
y que sus nombres no se parezcan (ni la misma inicial ni el mismo sonido). Cada rostro encaja en las reglas del \
marco: dónde está en quién manda, qué normas sigue o rompe, qué sabe de las capas de verdad.
{names_rule} Usa el estilo de nombres del marco. Nunca uses: {banned}.{used} \
En los nombres de lugares evita palabras gastadas: {banned_words}.
{language}
"""
# La escala de los conflictos según el tipo de historia: sin esto, los mundos salían siempre de supervivencia y
# drama social, aunque se pidiera algo acogedor (ver scale_rule)
COZY_WORDS = ("cozy", "acogedor", "slice of life", "cuento", "hadas", "infantil", "comedia", "humor", "amable",
              "tierno", "costumbrista")
# si hay alguno de estos, manda lo oscuro (aunque también haya un cuento de hadas: entonces, un cuento oscuro)
DARK_WORDS = ("oscur", "terror", "dark", "thriller", "postapocal", "gótic", "horror", "crimen", "noir", "macabr",
              "cruel", "violent", "sangr", "tortur")
# qué significa cada intensidad (la reciben el creador del mundo y el narrador)
INTENSITY = {
    "suave": "insinúa lo oscuro y lo íntimo sin detalles explícitos",
    "media": "muestra la tensión y la oscuridad, con detalles cuando aportan",
    "intensa": "no suavices la oscuridad, el miedo ni la tensión; detalles vívidos, siempre con calidad literaria",
}
SCALE = {
    "cozy": "Es una historia amable: calidez, humor y asombro. Los problemas son pequeños y cercanos (un festival "
            "que peligra, una tienda que no remonta, un vecino que se marcha, un hechizo travieso, una rivalidad, un "
            "malentendido) y los motivos también (orgullo, celos, timidez, miedo al cambio, un deseo). Nada de guerras, "
            "plagas, hambre, escasez ni miseria; nadie muere. Los «rostros» no son villanos: tienen sus razones.",
    "drama": "La tensión y el peligro son reales, con motivos como poder, miedo, amor, deseo, culpa, venganza o "
             "supervivencia. Varía los conflictos: secretos de familia, crímenes, pasiones, traiciones, misterios "
             "(y lo sobrenatural, solo si la fantasía lo permite). Evita lo de siempre: escasez, deudas, cosechas, suministros, mercados, "
             "contratos, burocracia, crisis económica, plagas o enfermedades.",
    "cuento oscuro": "Es un cuento oscuro, como los cuentos antiguos: hay maravilla (tanta como permita la fantasía), pero el "
                     "peligro es real. "
                     "Lobos que muerden, brujas que cobran, pactos con un precio terrible, niños que se pierden en el "
                     "bosque. Las amenazas y los rostros salen de los cuentos, contados en serio: brujas, hadas que "
                     "engañan, bosques vivos, maldiciones, criaturas, reyes crueles, madrastras, deseos concedidos "
                     "con trampa. Nada de festivales, gremios ni problemas pequeños, y evita escasez, cosechas, "
                     "suministros, burocracia, plagas o enfermedades.",
    "melancolico": "Es una historia melancólica: pérdida, nostalgia y belleza triste. El peligro existe, pero pesa más "
                   "lo que ya se perdió o se está perdiendo: ritmo pausado, silencios, recuerdos y pequeños consuelos, "
                   "sin llegar al horror. Evita escasez, deudas, cosechas, burocracia, plagas o enfermedades.",
    "oscuro": "Es una historia oscura: el peligro y la crueldad son reales y tienen consecuencias. Miedo, pérdida y "
              "decisiones con un precio terrible, contadas con calidad y sin regodearse. Varía los conflictos "
              "(secretos, crímenes, pasiones, traiciones, obsesiones) y evita escasez, deudas, cosechas, suministros, "
              "burocracia, plagas o enfermedades.",
}
# el tono que elige el jugador (selector del formulario) → su escala; las partidas de antes lo deducen de los géneros
REGISTERS = {"amable": "cozy", "drama": "drama", "melancolico": "melancolico", "oscuro": "oscuro"}
# cuánta fantasía cabe en el mundo (selector del formulario); «contenida» por defecto
FANTASY = {
    # el terror se iba a los monstruos aunque se eligiera «ninguna»: sin una alternativa concreta, el modelo rellenaba
    # «lo que acecha» con criaturas. Por eso se le da de qué tirar
    "ninguna": "Sin fantasía: un mundo realista, sin magia, monstruos, criaturas, "
               "fantasmas ni nada sobrenatural. Lo extraordinario sale de las personas, de sus secretos y de lo que "
               "hacen. Si es de terror, el miedo es humano: alguien que acecha o vigila, un asesino, una secta, una "
               "familia que oculta algo, el aislamiento, la locura o la duda; lo que parezca sobrenatural acaba "
               "teniendo una explicación humana.",
    # «contenida» decía «si el tipo de historia es de fantasía, terror…», y con «Ambientación: Fantasía» pedía a la vez
    # un mundo de fantasía y un solo elemento: ahora cada nivel dice qué existe, sea cual sea la ambientación
    "contenida": "Lo imposible, contenido: el mundo es normal (el propio de su ambientación), pero hay UNA sola cosa "
                 "imposible: una magia, una criatura, una maldición, una tecnología… Es secreta, rara o casi nadie "
                 "cree en ella, tiene reglas claras y un precio, y está en el centro de las amenazas. Nada más es "
                 "fantástico.",
    "equilibrada": "Lo fantástico forma parte de la vida: dos o tres cosas imposibles que la gente conoce (una magia "
                   "de oficio, unas criaturas, un pueblo distinto…), cada una con límites claros y un precio. La vida "
                   "diaria sigue siendo creíble.",
    "desbordante": "Un mundo extraño donde casi todo es posible, pero coherente: varias cosas imposibles, cada una con "
                   "reglas y consecuencias concretas.",
}

# Quién es el interés romántico lo sortea Python: si lo decidía el modelo, casi siempre lo fundía con el rival o el
# adversario («Rival amable», «Rival cercano»), aunque el jugador pidiera un amigo de la infancia protector
ROMANCE_FACES = ("rostro_cambia", "rostro_acecho", "rostro_aprovecha")
# Quién es, según el formulario. «al azar»: casi siempre alguien nuevo y a veces un rostro (antes salía rostro 3 de
# cada 4 veces y las jugadoras echaban de menos a alguien de fuera de la trama)
ROMANCE_WHO = ("al azar", "alguien nuevo", "uno de los rostros")
ROMANCE_NEW_CHANCE = 0.7


def romance_slot(setup: dict, rng=random) -> str:
    """«nuevo» o el rostro que también es el interés romántico."""
    who = setup.get("interes_quien") or "al azar"
    if who == "alguien nuevo" or (who == "al azar" and rng.random() < ROMANCE_NEW_CHANCE):
        return "nuevo"
    return rng.choice(ROMANCE_FACES)
ROMANCE_RULE = ("- interes_romantico: un personaje romanceable diseñado para el protagonista{pref}: atractivo y complejo, "
                "no perfecto, y siempre adulto. Si el jugador ha descrito cómo es o qué dinámica quiere, eso manda: su carácter y su "
                "relación con el protagonista salen de ahí, y su papel en la trama se adapta a ello. Si no se dice otra "
                "cosa, de una edad parecida a la del protagonista (adulto joven si no se sabe). {slot}\n")
ROMANCE_SLOT = {"nuevo": "Es alguien nuevo, distinto de los tres rostros.",
                "rostro": "Es el {key}: usa exactamente su mismo nombre y diséñalo como una sola persona con los dos "
                          "papeles a la vez (que su quien, quiere y oculta encajen con ambos)."}


def romance_rule(pref: str, slot: str) -> str:
    """La línea del interés romántico, con quién es según el sorteo (ver romance_slot)."""
    return ROMANCE_RULE.format(pref=pref, slot=ROMANCE_SLOT["nuevo"] if slot == "nuevo"
                               else ROMANCE_SLOT["rostro"].format(key=slot))


def kinds(setup: dict) -> str:
    """El tipo de historia para los prompts: las tramas y la ambientación elegidas («Venganza, Pueblo o vida rural»)."""
    return ", ".join([*(setup.get("generos") or []), *(setup.get("ambientacion") or [])]) or "libre"


def story_text(setup: dict) -> str:
    """Todo lo elegido sobre el tipo y el tono, en minúsculas, para buscar palabras (escala y retratos)."""
    return " ".join([*(setup.get("generos") or []), *(setup.get("ambientacion") or []), setup.get("tono", ""),
                     setup.get("registro", "")]).lower()


# Edad del protagonista (opcional, con sus palabras: «12», «unos 30», «niña»). Menor: historia para todos los públicos
MINOR_WORDS = ("niñ", "adolescen", "crío", "cría", "chaval", "pequeñ", "infan")
MINOR_RULE = ("El protagonista es menor de edad: historia apta para todos los públicos, sin romance, sensualidad ni "
              "violencia explícita. Su mundo es el de su edad: al menos dos rostros son de una edad parecida (amigos, "
              "hermanos, rivales del colegio o del barrio) y los adultos tienen un papel secundario.")


def relations(setup: dict) -> list[str]:
    """Las relaciones de base que se siguen en esta partida (afinidad, confianza, atracción, obsesión), en su orden.
    Las elige el jugador; sin elegir (partidas de antes), todas. Con un protagonista menor, ni atracción ni obsesión."""
    chosen = [r for r in BASE_FEELINGS if r in (setup.get("relaciones") or BASE_FEELINGS)]
    return [r for r in chosen if not (is_minor(setup) and r in ("atracción", "obsesión"))]


# Los nombres. Antes se pedían siempre «inventados, raros y con personalidad», y una historia de terror en una ciudad
# de hoy salía con Caelum, Belenus e Ivoris en un mundo llamado Hespera. Ahora, con una ambientación realista, nombres
# reales del lugar y la época; con fantasía, ciencia ficción o un cuento, inventados como antes
REAL_WORDS = ("contemporáne", "urban", "histór", "rural", "pueblo", "instituto", "universidad", "guerra", "actual",
              "años ", "western", "noir")
UNREAL_WORDS = ("fantas", "ciencia ficci", "sci-fi", "cuento", "hadas", "postapocal", "cyberpunk", "steampunk",
                "espacial", "futur", "mitolog")
NAMES = {
    "real": {
        "world_name": "el lugar donde ocurre: una ciudad, un barrio, un pueblo o una zona, real o inventado pero "
                      "verosímil para el lugar y la época (de una a tres palabras).",
        "names_style": "de dónde y de cuándo son los nombres de esta historia (si no se dice, España actual), con 4 "
                       "ejemplos.",
        "names_rule": "Nombres de personas reales y corrientes para el lugar y la época, como los de cualquier vecino "
                      "(nada de nombres de fantasía), variados en origen y generación; los lugares, con nombres "
                      "creíbles (calles, locales, edificios).",
        "places_names": "Lugares con nombres creíbles para el lugar y la época",
    },
    "inventado": {
        "world_name": "nombre propio inventado del mundo o la región (una o dos palabras; que no empiece por V).",
        "names_style": "cómo suenan los nombres de este mundo, con 4 ejemplos.",
        "names_rule": "Nombres inventados, raros y con personalidad.",
        "places_names": "Nombres de lugar inventados",
    },
}


def realistic(setup: dict) -> bool:
    """Si la historia ocurre en un mundo como el nuestro: sin fantasía, o con una ambientación realista y ninguna
    fantástica (una ambientación escrita por el jugador, como «Madrid, 1990», cuenta como realista si lo dice)."""
    settings = " ".join(setup.get("ambientacion") or []).lower()
    if any(w in settings for w in UNREAL_WORDS):
        return False
    return setup.get("fantasia") == "ninguna" or any(w in settings for w in REAL_WORDS)


def names_fields(setup: dict) -> dict[str, str]:
    return NAMES["real" if realistic(setup) else "inventado"]


def is_minor(setup: dict) -> bool:
    age = str(setup.get("edad", "")).lower()
    if m := re.search(r"\d+", age):
        return int(m[0]) < 18
    return any(w in age for w in MINOR_WORDS)


def wants_romance(setup: dict) -> bool:
    if is_minor(setup):
        return False
    text = " ".join(setup.get("generos") or []) + " " + setup.get("tono", "") + " " + setup.get("interes", "")
    return ("romance" in text.lower() or "romántic" in text.lower() or bool(setup.get("interes"))
            or bool(setup.get("interes_pronombres")))


def plot_fields(setup: dict) -> dict[str, str]:
    """Los huecos del prompt del mundo que rellena la trama (ver plots.py): la línea de la trama y sus hilos,
    qué son las dos tensiones, los papeles de los rostros, la misión, los objetivos de los lugares y el resumen."""
    keys, (main, *threads) = plots.of(setup), plots.resolve(setup)
    line = (f"TRAMA: {keys[0]}, {main['motor']}. La trama decide de qué tratan las tensiones, los rostros y la "
            f"misión. {main['regla']}")
    if len(keys) > 1:
        line += " Con un hilo de " + " y otro de ".join(f"{k} ({p['motor']})" for k, p in zip(keys[1:], threads)) + "."
        line += (f" La misión es de {keys[0]}: los hilos solo dan ambientación y algún obstáculo, no la convierten en "
                 "otra cosa.")
    return {"plot": line.strip(), **{k: main[k] for k in ("vigente", "acecho", "mision", "objetivos", "resumen")},
            **main["roles"]}


def titles(setup: dict) -> dict[str, str]:
    """Cómo se llama cada parte del mundo para el jugador, según la trama («Lo que os separa» en un romance)."""
    return POSITIONS | plots.main(setup)["titulos"]


def definers(setup: dict) -> dict[str, str]:
    """Los Definidores del protagonista: los que escribió el jugador y, si dejó alguno vacío, el que propuso la IA."""
    world = setup.get("mundo") or {}
    return {k: setup.get(k) or world.get(f"def_{k}", "") for k in DEFINERS}


def player_line(setup: dict) -> str:
    """«Aria. Lo que eres: …. Aspecto: …» con lo que haya (para el creador de mundos y el narrador)."""
    parts = [setup.get("nombre", "")]
    if setup.get("edad"):
        parts.append(f"Edad: {setup['edad']}")
    if setup.get("quien"):  # cómo es, con las palabras del jugador (en el formulario; antes, en vez de los Definidores)
        parts.append(setup["quien"])
    parts += [f"{DEFINERS[k]}: {v}" for k, v in definers(setup).items() if v]
    if setup.get("aspecto"):
        parts.append(f"Aspecto: {setup['aspecto']}")
    return ". ".join(p.rstrip(". ") for p in parts if p)


def scale_rule(setup: dict) -> str:
    """El tono y la escala de los conflictos. Manda el tono elegido en el formulario (un cuento oscuro si además es un
    cuento). Las partidas de antes del selector lo deducen del tipo de historia, el tono escrito y la intensidad:
    lo oscuro manda; amable solo si no hay nada oscuro y la intensidad no es «intensa»; si se mezcla, cuento oscuro."""
    text = story_text(setup)
    if setup.get("registro") in REGISTERS:
        tale = setup["registro"] == "oscuro" and any(w in text for w in ("cuento", "hadas"))
        return SCALE["cuento oscuro" if tale else REGISTERS[setup["registro"]]]
    cozy, dark = any(w in text for w in COZY_WORDS), any(w in text for w in DARK_WORDS)
    if cozy and (dark or setup.get("intensidad") == "intensa"):
        return SCALE["cuento oscuro"]
    return SCALE["cozy" if cozy else "drama"]


def spread_positions(setup: dict) -> list[str]:
    """Las posiciones que sacan carta: las que el jugador ya respondió no la sacan, y sin romance no hay interés romántico."""
    return [key for key in POSITIONS
            if not setup.get(key) and (key != ROMANCE_ROLE[0] or wants_romance(setup))]


CARDS_RULE = ("Cartas del tarot que inspiran cada parte. Interpreta su sentido de forma concreta y humana, "
              "con el tono y la escala del tipo de historia, nunca mística ni literal, y no menciones las cartas en el "
              "mundo. En lecturas, para cada parte, una frase (menos de 20 palabras) que cuente cómo has leído su "
              "carta en esta historia, sin repetir sus palabras clave:\n")


# las posiciones cuya carta decide de qué tipo es el conflicto (las dos tensiones y cómo está el mundo)
CONFLICT_POSITIONS = ("situacion", "amenaza_vigente", "amenaza_acecho")
# «contada como … del tipo de historia»: sin esto, la semilla mandaba más que el género, y en un terror la amenaza
# acababa siendo «un puesto directivo que queda libre»
SEED_FIELD = (" Sale de una de estas semillas de su carta, no de lo típico del género: elige la que mejor case y "
              "cuéntala como lo contaría el tipo de historia (en un terror, que dé miedo; en una comedia, que haga "
              "gracia), adaptada al mundo y sin copiar sus palabras: {seeds}.")


def conflict_hint(card: dict, rng=random) -> str:
    """« → semillas: …» para las cartas de las tensiones: tres situaciones sorteadas de su palo (tarot.SEEDS)."""
    if card.get("posicion") not in CONFLICT_POSITIONS:
        return ""
    # «sin copiarla»: gemma escribía la amenaza con las mismas palabras de la pista
    return (" → parte de una de estas semillas (elige una, adáptala al mundo y al sentido de la carta, sin copiarla): "
            + "; ".join(seeds(card["carta"], rng)))


def card_name(card: dict) -> str:
    return card["carta"] + (", invertida" if card["invertida"] else "")


def spread_lines(spread: list[dict], names: dict[str, str] = POSITIONS) -> list[str]:
    """«Amenaza vigente: La Torre, invertida — cómo la leyó la IA», una línea por carta (para historia.md)."""
    return [f"{names.get(c['posicion'], c['posicion'])}: {card_name(c)} — "
            f"{c.get('lectura') or label(c['carta'], c['invertida']).partition(' — ')[2]}" for c in spread]


def _text(value, words: int) -> str:
    """Recorta a `words` palabras, terminando en el último punto si lo hay (sin frases a medias)."""
    parts = str(value).split()
    if len(parts) <= words:
        return " ".join(parts)
    cut = " ".join(parts[:words])
    end = max(cut.rfind(". "), cut.rfind("; "))
    return cut[:end + 1].rstrip(";") if end > len(cut) // 2 else cut + "…"


def _person(data, role: str) -> dict | None:
    if not isinstance(data, dict) or not (name := _text(data.get("nombre", ""), 4)):
        return None
    person = {"nombre": name, "papel": role}
    if data.get("pronombres") in PRONOUN_VALUES:
        person["pronombres"] = data["pronombres"]
    for key, words in (("quien", 35), ("aspecto", 40), ("aparenta", 25), ("quiere", 25), ("oculta", 30), ("choque", 40)):
        if data.get(key):
            person[key] = _text(data[key], words)
    if person.get("quien"):  # «él; un comerciante…»: los pronombres colados al principio, fuera
        person["quien"] = re.sub(r"^(ella|él|elle)\s*[;:,.]\s*", "", person["quien"], flags=re.IGNORECASE)
    return person


def _places(items, limit: int = 3) -> list[str]:
    """«Nombre: descripción | Quién: … | Reglas: … | Objetivo: …», sin nombres repetidos (el objetivo, siempre al
    final: los pasos de la aventura lo buscan ahí)."""
    out, seen = [], set()
    for item in items or []:
        if not isinstance(item, dict) or not (name := _text(item.get("nombre", ""), 6)) or name.lower() in seen:
            continue
        seen.add(name.lower())
        line = f"{name}: {_text(item.get('descripcion', ''), 25)}".rstrip(": .")
        for key, title in (("quien", "Quién"), ("reglas", "Reglas")):
            if item.get(key):
                line += f" | {title}: {_text(item[key], 20)}"
        if item.get("objetivo"):
            line += f" | Objetivo: {_text(item['objetivo'], 15)}"
        out.append(line)
        if len(out) == limit:
            break
    return out


def fix_points(points: list[int]) -> list[int]:
    """Deja el reparto válido: cada palo entre 0 y 3, y entre todos, 4 puntos."""
    points = [min(max(int(p), 0), APTITUDE_MAX) for p in points]
    while sum(points) > APTITUDE_POINTS:
        points[points.index(max(points))] -= 1
    while sum(points) < APTITUDE_POINTS:
        points[points.index(min(points))] += 1
    return points


def aptitude_lines(points: list[int], notes: list[str] = ("", "", "", "")) -> list[str]:
    """«Bastos: Vigor (2) — forzar cerraduras», una por línea en el orden de APTITUDES (así se guardan en historia.md)."""
    return [f"{suit}: {name} ({p})" + (f" — {' '.join(note.split())}" if note.strip() else "")
            for (suit, name), p, note in zip(APTITUDES.items(), fix_points(points), notes)]


def aptitudes(world: dict | None) -> list[dict]:
    """[{"palo", "nombre", "puntos", "descripcion"}] a partir de las líneas guardadas; vacío si el mundo no las tiene."""
    out = []
    for line in (world or {}).get("aptitudes", []):
        if m := re.match(r"^(\w+):\s*(.*?)\s*\((\d)\)(?:\s*—\s*(.*))?$", line):
            out.append({"palo": m[1], "nombre": m[2], "puntos": int(m[3]), "descripcion": m[4] or ""})
    return out


def _aptitudes(data) -> list[str]:
    data = data if isinstance(data, dict) else {}
    return aptitude_lines([data.get(n.lower()) if isinstance(data.get(n.lower()), int) else 1
                           for n in APTITUDES.values()])


def _custom_feelings(items) -> list[str]:
    """Los sentimientos propios de la historia: «miedo» o «rencor (oculto)». Una palabra, como mucho 2."""
    out = []
    for item in items or []:
        if not isinstance(item, dict):
            continue
        name = str(item.get("nombre", "")).strip().lower().split(" ")[0].strip(".,;:")
        if name and name not in BASE_FEELINGS and name not in [o.split(" ")[0] for o in out]:
            out.append(name + (" (oculto)" if item.get("oculto") is True else ""))
        if len(out) == 2:
            break
    return out


# nombres de repuesto que el narrador usa para la gente nueva: inventar nombres lo hace mal (recicla los que ve,
# y un guardia acababa llamándose como la viuda de una ficha)
SPARE_NAMES = 12


def _spare_names(items, faces: list[dict]) -> list[str]:
    """Los nombres libres: una palabra cada uno, sin repetir y sin coincidir con un rostro."""
    taken = {f["nombre"].split()[0].lower() for f in faces}
    out = []
    for item in items if isinstance(items, list) else []:
        name = (str(item).split() or [""])[0].strip(".,;:«»\"'")
        if name and name.lower() not in taken and name.lower() not in map(str.lower, out):
            out.append(name)
    return out[:SPARE_NAMES]


def free_names(world: dict | None, used: list[str]) -> list[str]:
    """Los nombres libres que nadie lleva todavía (`used`: los de los personajes y los pendientes de ficha)."""
    taken = {u.split()[0].lower() for u in used if u.strip()}
    return [n for n in (world or {}).get("nombres_libres", []) if n.lower() not in taken]


def custom_feelings(world: dict | None) -> list[tuple[str, bool]]:
    """[(nombre, oculto)] de los sentimientos propios de la historia."""
    return [(f.split(" ")[0], f.endswith("(oculto)")) for f in (world or {}).get("sentimientos", [])]


def _merge_same_person(faces: list[dict]) -> list[dict]:
    """Si un mismo nombre tiene dos papeles (p. ej. un rostro que además es el interés romántico),
    es una sola persona: una ficha con los dos papeles y sin repetir lo que quiere u oculta."""
    merged: dict[str, dict] = {}
    for face in faces:
        same = merged.get(face["nombre"].lower())
        if same is None:
            merged[face["nombre"].lower()] = dict(face)
            continue
        same["papel"] += " y " + face["papel"]  # el romántico va siempre el último (orden de ROLES + ROMANCE_ROLE)
        if len(face.get("quien", "")) > len(same.get("quien", "")):  # descripción: la más completa, sin pegar dos
            same["quien"] = face["quien"]
        for key in ("aparenta", "quiere", "oculta", "choque"):  # se suman, salvo que digan casi lo mismo
            if face.get(key) and not _similar(face[key], same.get(key, "")):
                same[key] = (same[key] + " " + face[key]) if same.get(key) else face[key]
    return list(merged.values())


def role_tags(role: str) -> list[str]:
    """Los papeles de un personaje por separado, para enseñarlos como etiquetas: «rival amable: … y interés
    romántico» → ["rival amable: …", "interés romántico"]. Se guardan juntos porque el código reconoce al
    interés romántico por ese final."""
    tail = " y " + ROMANCE_ROLE[1]
    return [role.removesuffix(tail), ROMANCE_ROLE[1]] if role.endswith(tail) else [role] if role else []


def _similar(a: str, b: str) -> bool:
    words_a, words_b = set(re.findall(r"\w{4,}", a.lower())), set(re.findall(r"\w{4,}", b.lower()))
    return bool(words_a and words_b) and len(words_a & words_b) >= 0.6 * min(len(words_a), len(words_b))


def _fantastic(items) -> list[str]:
    """«Qué es (conocido) | Puede: … | No puede: … | Precio: … | Día a día: … | Amenazas: …», una por cosa imposible."""
    out = []
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict) or not (what := _text(item.get("que", ""), 20)):
            continue
        line = f"{what} ({'conocido' if item.get('conocido') is True else 'oculto'})"
        for key, title in (("puede", "Puede"), ("no_puede", "No puede"), ("precio", "Precio"),
                           ("dia_a_dia", "Día a día"), ("amenazas", "Amenazas")):
            if item.get(key):
                line += f" | {title}: {_text(item[key], 20)}"
        out.append(line)
    return out[:3]


def parse_frame(data: dict) -> dict:
    """El marco del mundo: cómo funciona, sus capas de verdad (la última es el secreto) y lo fantástico. Vacío lo que
    no venga (los mundos de antes no tienen nada de esto, salvo el secreto)."""
    rules = data.get("reglas") if isinstance(data.get("reglas"), dict) else {}
    layers = data.get("capas") if isinstance(data.get("capas"), dict) else {}
    frame = {k: _text(rules.get(k, ""), 25) for k in RULES} | {k: _text(layers.get(k, ""), 30) for k in LAYERS}
    frame["secreto"] = _text(layers.get("verdad") or data.get("secreto", ""), 30)
    frame["fantastico"] = _fantastic(data.get("fantastico"))
    for key in ("nombre", "situacion", "amenaza_vigente", "amenaza_acecho", "estilo_nombres"):
        frame.setdefault(key, _text(data.get(key, ""), 50 if key == "situacion" else 30))
    return frame


def where_line(setup: dict) -> str:
    """Dónde ocurre: nuestro mundo o uno inventado (PLAN.md, 13)."""
    settings = ", ".join(setup.get("ambientacion") or []) or "la que encaje con la historia"
    if realistic(setup):
        return (f"Ocurre en nuestro mundo ({settings}): lugares, época, costumbres y nombres reales o "
                "verosímiles.")
    return f"Ocurre en un mundo inventado ({settings}), con su propia geografía, costumbres y nombres."


def frame_view(world: dict) -> str:
    """El marco ya decidido, para la segunda llamada: nombre, situación, tensiones, reglas, capas y lo fantástico."""
    return "\n".join(filter(None, [
        f"Lugar: {world.get('nombre', '')}. {world.get('situacion', '')}",
        f"Amenaza vigente: {world.get('amenaza_vigente', '')}",
        f"Amenaza al acecho: {world.get('amenaza_acecho', '')}",
        f"Estilo de nombres: {world.get('estilo_nombres', '')}",
        rules_line(world), layers_line(world, secret=True), fantastic_line(world),
    ]))


def rules_line(world: dict) -> str:
    parts = [f"{title}: {world[k].rstrip('. ')}" for k, title in RULES.items() if world.get(k)]
    return ("Cómo funciona: " + ". ".join(parts) + ".") if parts else ""


def layers_line(world: dict, secret: bool = False) -> str:
    parts = [f"{title}: {world[k].rstrip('. ')}" for k, title in LAYERS.items() if world.get(k)]
    if secret and world.get("secreto"):
        parts.append(f"La verdad (secreta): {world['secreto'].rstrip('. ')}")
    return ". ".join(parts) + "." if parts else ""


def fantastic_line(world: dict) -> str:
    items = world.get("fantastico") or []
    return ("Lo fantástico (solo esto; no inventes nada más imposible): " + " / ".join(items)) if items else ""


def parse(data: dict, roles: dict[str, str] = ROLES) -> tuple[dict, list[dict]]:
    """Respuesta del modelo → (mundo, rostros). Los rostros se guardan como fichas de personaje.
    `roles`: el papel de cada rostro, que depende de la trama."""
    faces = _merge_same_person([p for key, role in [*roles.items(), ROMANCE_ROLE]
                                if (p := _person(data.get(key), role))])
    start = data.get("arranque") if isinstance(data.get("arranque"), dict) else {}
    mission = data.get("mision") if isinstance(data.get("mision"), dict) else {}
    world = {
        "nombre": _text(data.get("nombre", ""), 6) or "Tierra sin nombre",
        "situacion": _text(data.get("situacion", ""), 50),
        "amenaza_vigente": _text(data.get("amenaza_vigente", ""), 30),
        "amenaza_acecho": _text(data.get("amenaza_acecho", ""), 30),
        "estilo_nombres": _text(data.get("estilo_nombres", ""), 30),
        "objetivo": _text(start.get("objetivo", ""), 25),
        "motivo": _text(start.get("motivo", ""), 25),
        "ubicacion": _text(start.get("ubicacion", ""), 25),
        "mision": _text(mission.get("descripcion", ""), 35),
        "rostro_mision": _text(mission.get("rostro", ""), 4),
        **parse_frame(data),
        "resumen": _text(data.get("resumen", ""), 50),
        "rostros": [f"{p['nombre']}: {p['papel']}" for p in faces],
        "localizaciones": _places(data.get("localizaciones")),
        "sentimientos": _custom_feelings(data.get("sentimientos_propios")),
        "nombres_libres": _spare_names(data.get("nombres_libres"), faces),
        "tirada": [],  # la pone quien sacó las cartas (ver generate)
        "aptitudes": _aptitudes(data.get("aptitudes")),
        "aptitudes_ia": [],  # el reparto que propuso Fábula, para saber si el jugador lo cambia (ver generate)
        # Definidores que propone la IA: solo cuentan los que el jugador dejó vacíos (ver definers)
        **{f"def_{k}": _text((data.get("definidores") or {}).get(k, "") if isinstance(data.get("definidores"), dict)
                             else "", 30) for k in DEFINERS},
    }
    return world, faces


def _progress(client, on_progress) -> dict:
    """{"on_progress": …} si el cliente sabe avisar del avance (Ollama, o el conmutador Ollama/API); si no, nada."""
    if on_progress is None:
        return {}
    params = inspect.signature(client.chat_json).parameters
    accepts = "on_progress" in params or any(p.kind is p.VAR_KEYWORD for p in params.values())
    return {"on_progress": on_progress} if accepts else {}


def generate(client, setup: dict, spread: list[dict] = (), used: list[str] = (),
             on_progress=None, rng=random) -> tuple[dict, list[dict]]:
    """Crea un mundo nuevo para la historia. `spread`: la tirada, [{"posicion", "carta", "invertida"}];
    `used`: nombres de otras partidas que no debe repetir.
    Lanza OSError si Ollama falla y ValueError si no responde JSON."""
    tone = tone_line(setup)
    answers = [f"{label}: {setup[key]}" for key, label in (
        ("situacion", "Cómo está el mundo"), ("amenaza_vigente", "Amenaza vigente"),
        ("amenaza_acecho", "Amenaza al acecho")) if setup.get(key)]
    romance = wants_romance(setup)
    pref = f" ({setup['interes']})" if setup.get("interes") else ""
    if setup.get("interes_edad") and not is_minor({"edad": setup["interes_edad"]}):  # siempre adulto
        pref += f"; edad aproximada: {setup['interes_edad']}"
    if setup.get("interes_pronombres"):  # como el protagonista: el género lo elige el jugador
        pref += (f"; sus pronombres son «{setup['interes_pronombres']}»: concuerda el género gramatical en todo "
                 "lo que escribas de este personaje")
    player = player_line(setup | {"mundo": None})  # sin las propuestas del mundo anterior («Otro mundo»)
    if setup.get("quien"):  # lo describió el jugador: todo lo demás se crea alrededor
        player += (". El jugador lo ha descrito así; el mundo, los rostros, la misión y los definidores que propongas "
                   "deben encajar con ello, sea su aspecto, su carácter o el papel que tiene en la historia")
    fields = plot_fields(setup)
    used_line = (" Tampoco repitas, ni con variantes parecidas, nombres de otras historias: " + ", ".join(used) + "."
                 if used else "")

    def brief(cards: list[dict], seeded: bool = False) -> str:
        return BRIEF.format(
            genres=kinds(setup), priority=PRIORITY, player=player,
            minor=MINOR_RULE + "\n" if is_minor(setup) else "",
            answers=("Sus ideas para el mundo (respétalas y complétalas):\n" + "\n".join(answers) + "\n")
            if answers else "",
            avoid=f"Evita por completo: {setup['evitar']}.\n" if setup.get("evitar") else "",
            where=where_line(setup), fantasy=FANTASY[fantasy_level(setup)],
            tone=tone.replace(f"Evita por completo: {setup.get('evitar')}.", "").strip(),  # el «evitar», en el punto 1
            scale=scale_rule(setup), plot=fields["plot"],
            cards=(CARDS_RULE + "\n".join(f"- {c['posicion']}: {label(c['carta'], c['invertida'])}"
                                           + ("" if seeded else conflict_hint(c, rng)) for c in cards)
                   + "\n") if cards else "")

    # 1) el marco, con las cartas de cómo está el mundo y de sus amenazas
    frame_cards = [c for c in spread if c["posicion"] in FRAME_KEYS]
    level = fantasy_level(setup)
    # las semillas de cada tensión, junto a su campo: en la lista de cartas quedaban lejos y gemma tiraba de los
    # ejemplos de la plantilla («desapariciones, ruidos…»), que con semilla se quitan
    cards_at = {c["posicion"]: c for c in frame_cards}
    seeded = {k: SEED_FIELD.format(seeds="; ".join(seeds(cards_at[k]["carta"], rng)))
              if k in cards_at else "" for k in CONFLICT_POSITIONS}
    plain = {k: re.sub(r"\s*\([^)]*\)", "", fields[k]) if seeded[f"amenaza_{k}"] else fields[k]
             for k in ("vigente", "acecho")}
    frame_prompt = FRAME_PROMPT.format(
        brief=brief(frame_cards, seeded=True), vigente=plain["vigente"], acecho=plain["acecho"],
        **{f"seed_{k}": v for k, v in seeded.items()},
        fantastic=FANTASTIC_FIELD.format(count=FANTASTIC_COUNT[level]) if level in FANTASTIC_COUNT else "",
        banned=", ".join(BANNED_NAMES), banned_words=", ".join(BANNED_WORDS), used=used_line, language=LANGUAGE,
        **names_fields(setup))
    written = [0]  # lo que lleva escrito el marco, para que el avance siga contando en la segunda llamada

    def frame_progress(n: int) -> None:
        written[0] = n
        on_progress(n)

    # temperatura alta: aquí sí se busca creatividad, y que «Otro mundo» dé algo distinto
    frame = client.chat_json([Message("user", frame_prompt)],
                             frame_schema(setup, [c["posicion"] for c in frame_cards]), temperature=0.8,
                             max_tokens=1200, **_progress(client, frame_progress if on_progress else None))
    if not isinstance(frame, dict):
        raise ValueError("la respuesta no es un objeto JSON")
    frame_world = parse_frame(frame)

    # 2) sobre el marco, las personas, la misión y los lugares
    rest_cards = [c for c in spread if c["posicion"] not in FRAME_KEYS]
    prompt = PROMPT.format(
        brief=brief(rest_cards), frame=frame_view(frame_world),
        romance=romance_rule(pref, romance_slot(setup, rng)) if romance else "",
        banned=", ".join(BANNED_NAMES), banned_words=", ".join(BANNED_WORDS), language=LANGUAGE,
        **names_fields(setup), used=used_line, spare=SPARE_NAMES,
        places=places_rule(setup, first_places(setup), plots.main(setup)["roles"]), **fields)
    data = client.chat_json([Message("user", prompt)], schema(romance, [c["posicion"] for c in rest_cards]),
                            temperature=0.8, max_tokens=2000,
                            **_progress(client, (lambda n: on_progress(written[0] + n)) if on_progress else None))
    if not isinstance(data, dict):
        raise ValueError("la respuesta no es un objeto JSON")
    readings = {**(frame.get("lecturas") if isinstance(frame.get("lecturas"), dict) else {}),
                **(data.get("lecturas") if isinstance(data.get("lecturas"), dict) else {})}
    data = data | {k: frame[k] for k in FRAME_KEYS if k in frame} | {"lecturas": readings}
    world, faces = parse(data, plots.main(setup)["roles"])
    world["aptitudes_ia"] = world["aptitudes"]
    world["localizaciones"] = world["localizaciones"][:first_places(setup)]
    readings = data.get("lecturas") if isinstance(data.get("lecturas"), dict) else {}
    world["lecturas"] = {c["posicion"]: _text(readings.get(c["posicion"], ""), 30) for c in spread}
    world, faces = rename_repeated(client, world, faces, [*BANNED_NAMES, *used])  # renombra también las lecturas
    world["nombres_libres"] = [n for n in world["nombres_libres"] if not _clashes(n, [*BANNED_NAMES, *used])]
    for c in spread:
        c["lectura"] = world["lecturas"].get(c["posicion"], "")
    del world["lecturas"]
    world["tirada"] = spread_lines(spread, titles(setup))  # después de renombrar: «La Luna» es una carta, no un nombre prohibido
    return world, faces


def tone_line(setup: dict) -> str:
    return " ".join(filter(None, [
        f"Tono: {setup['tono']}." if setup.get("tono") else "",
        f"Intensidad {setup['intensidad']}: {INTENSITY[setup['intensidad']]}."
        if setup.get("intensidad") in INTENSITY else "",
        f"Evita por completo: {setup['evitar']}." if setup.get("evitar") else "",
    ]))


# --- otra propuesta para un campo de «Tu personaje» (botón ↻ de la vista previa del mundo) ---

REROLL_HINTS = {
    "eres": "lo que eres: su oficio o su don, en una frase corta en primera persona con dos caras (lo que le ayuda "
            "también le complica)",
    "pesa": "lo que te pesa: su pasado o su herida, en una frase corta en primera persona con dos caras",
    "buscas": "lo que buscas: su deseo, en una frase corta en primera persona con dos caras",
    "aspecto": "su aspecto: complexión, pelo y rostro, ropa completa y un rasgo reconocible, en menos de 30 palabras",
}
REROLL_PROMPT = """Ayudas a crear el protagonista de una historia interactiva.
Tipo de historia: {genres}. {tone}
{world}
Protagonista: {player}.
Propón {hint}. Que encaje con el mundo y con lo demás del protagonista, y que sea claramente distinto de esto: \
{current}. Devuelve solo JSON con texto.
{language}
"""


def reroll_player(client, setup: dict, key: str, current: str = "") -> str:
    """Otra propuesta para un Definidor o el aspecto. Lanza OSError si la IA falla y ValueError si no es JSON."""
    prompt = REROLL_PROMPT.format(genres=kinds(setup), tone=tone_line(setup),
                                  world=narrator_view(setup["mundo"]) if setup.get("mundo") else "",
                                  player=player_line(setup), hint=REROLL_HINTS[key],
                                  current=current or "(nada)", language=LANGUAGE)
    data = client.chat_json([Message("user", prompt)], {"type": "object", "properties": {"texto": _TEXT},
                                                        "required": ["texto"]}, temperature=1.0, max_tokens=150)
    text = _text(data.get("texto", "") if isinstance(data, dict) else "", 40)
    if not text:
        raise ValueError("la respuesta llegó vacía")
    return text


# --- la siguiente aventura: mismo mundo y mismos personajes, con lo que ha cambiado ---

NEXT_PROMPT = """Continúas una historia interactiva con una aventura nueva en el mismo mundo: la anterior acaba de terminar.
Tipo de historia: {genres}. {tone}
{priority} {scale}
{plot}
{fantasy}
El mundo hasta ahora:
{world}
Lo que ha pasado en la historia:
{story}
Personajes que ya existen: {people}.
Protagonista: {player}.
Lo ocurrido cambia el mundo, inspirado por esta carta del tarot (interprétala de forma concreta, sin nombrarla): {change}
{cards}Devuelve solo JSON, coherente con lo que ha pasado. La misión, el arranque y los lugares son nuevos:
- cambio: qué ha cambiado en el mundo por lo que pasó en la aventura anterior (1 o 2 frases).
- situacion: cómo está el mundo ahora (2 frases).
- amenaza_vigente ({vigente}) y amenaza_acecho ({acecho}), 1 frase cada una, a la escala de la historia: cada amenaza anterior \
continúa si la aventura no la resolvió, evoluciona si la cambió (más fuerte, más débil, en otras manos) o se sustituye \
por otra si quedó resuelta. Si continúa o evoluciona, que se note lo que ha cambiado.
- rostro_aprovecha ({rostro_aprovecha}), rostro_acecho ({rostro_acecho}) y rostro_cambia \
({rostro_cambia}). Pueden ser personajes que ya existen (con su mismo nombre) o \
nuevos (nombre con este estilo: {names}). De cada uno: nombre, quien (quién es y su carácter, menos de 20 palabras; \
si ya existe, cópialo), aspecto (edad aproximada, género, complexión, pelo y rostro, ropa completa (qué lleva en el torso y encima) y un rasgo reconocible, menos de 35 palabras; si ya existe, cópialo), aparenta, quiere, oculta \
y pronombres (solo «ella», «él» o «elle»; si ya existe, los suyos).
- arranque: objetivo, motivo y ubicacion con los que empieza el protagonista esta aventura.
- mision: descripcion de {mision}, y rostro (su nombre).
- localizaciones: {places}
- capas: las tres capas de verdad, actualizadas con lo que ha pasado (1 frase cada una): todos_saben (lo que ahora \
sabe todo el mundo), rumor (lo que se rumorea ahora) y verdad (el mismo secreto si el protagonista aún no lo ha \
descubierto, cópialo; si ya se reveló, una verdad oculta nueva que descubrirá poco a poco).
- resumen: {resumen}
{names_rule} Nunca uses: {banned}.
{language}
"""
# lo que se renueva en cada aventura; el nombre del mundo, su estilo, las aptitudes y demás se conservan
NEXT_FIELDS = ["situacion", "amenaza_vigente", "amenaza_acecho", "objetivo", "motivo", "ubicacion", "mision",
               "rostro_mision", "resumen", "localizaciones"]  # las capas de verdad, aparte (generate_next)


def generate_next(client, setup: dict, story: str, people: list[str], change: dict, spread: list[dict] = (),
                  used: list[str] = (), rng=random) -> tuple[dict, list[dict], str]:
    """La siguiente aventura en el mismo mundo: (mundo actualizado, rostros, qué ha cambiado). `story`: lo que ha
    pasado; `people`: «Nombre (papel)» de los personajes que ya existen; `change`: la carta de «El mundo cambia».
    Lanza OSError si Ollama falla y ValueError si no responde JSON."""
    old = setup["mundo"]
    # la situación y las amenazas, del esquema del marco; el resto de la ficha del mundo (reglas, capas, lo fantástico)
    # se conserva, y el secreto sí se renueva
    props = schema(False, [c["posicion"] for c in spread])["properties"] | frame_schema(setup)["properties"]
    keep = [*ROLES, "arranque", "mision", "localizaciones", "capas", "resumen", "situacion", "amenaza_vigente",
            "amenaza_acecho", *(["lecturas"] if spread else [])]
    props = {k: props[k] for k in keep} | {"cambio": _TEXT}
    prompt = NEXT_PROMPT.format(
        genres=kinds(setup), tone=tone_line(setup), scale=scale_rule(setup), priority=PRIORITY,
        fantasy=FANTASY[fantasy_level(setup)], world=narrator_view(old),
        story=story or "(sin resumen)", people=", ".join(people) or "ninguno", player=player_line(setup),
        change=label(change["carta"], change["invertida"]), names=old.get("estilo_nombres", ""),
        cards=(CARDS_RULE + "\n".join(f"- {c['posicion']}: {label(c['carta'], c['invertida'])}" + conflict_hint(c, rng)
                                       for c in spread)
               + "\n") if spread else "",
        banned=", ".join([*BANNED_NAMES, *used]), language=LANGUAGE, **names_fields(setup),
        places=places_rule(setup, first_places(setup), plots.main(setup)["roles"], " nuevos"), **plot_fields(setup))
    data = client.chat_json([Message("user", prompt)], {"type": "object", "properties": props, "required": list(props)},
                            temperature=0.8, max_tokens=2000)
    if not isinstance(data, dict):
        raise ValueError("la respuesta no es un objeto JSON")
    fresh, faces = parse(data, plots.main(setup)["roles"])
    fresh["localizaciones"] = fresh["localizaciones"][:first_places(setup)]
    readings = data.get("lecturas") if isinstance(data.get("lecturas"), dict) else {}
    for c in spread:
        c["lectura"] = _text(readings.get(c["posicion"], ""), 30)
    world = dict(old) | {k: fresh[k] for k in NEXT_FIELDS} | {"tirada": spread_lines(spread, titles(setup))}
    world |= {k: fresh[k] for k in (*LAYERS, "secreto") if fresh[k]}  # las capas, si llegan; si no, las de antes
    return world, faces, _text(data.get("cambio", ""), 45)


# --- nombres prohibidos o ya usados: Gemma a veces ignora la lista, así que se revisa después ---

RENAME_SCHEMA = {"type": "object", "properties": {"nombres": {"type": "array", "items": {
    "type": "object", "properties": {"viejo": _TEXT, "nuevo": _TEXT}, "required": ["viejo", "nuevo"]}}},
    "required": ["nombres"]}


def _clashes(name: str, forbidden: list[str]) -> bool:
    """Igual a uno prohibido, o una variante («Vark» / «Varkas»): uno empieza por el otro (4 letras o más)."""
    n = name.strip().lower()
    for f in (f.strip().lower() for f in forbidden):
        if n == f or (min(len(n), len(f)) >= 4 and (n.startswith(f) or f.startswith(n))):
            return True
    return False


def _replace_names(value, mapping: dict[str, str]):
    """Sustituye cada nombre viejo por el nuevo en todos los textos (palabras completas)."""
    if isinstance(value, str):
        for old, new in mapping.items():
            value = re.sub(rf"\b{re.escape(old)}\b", new, value)
        return value
    if isinstance(value, list):
        return [_replace_names(v, mapping) for v in value]
    if isinstance(value, dict):
        return {k: _replace_names(v, mapping) for k, v in value.items()}
    return value


def rename_repeated(client, world: dict, faces: list[dict], forbidden: list[str]) -> tuple[dict, list[dict]]:
    """Si el mundo trae nombres prohibidos o ya usados, pide otros nuevos en una llamada corta y los sustituye.
    Si esa llamada falla, se queda como estaba (mejor un nombre repetido que no poder empezar)."""
    names = [world["nombre"], *(f["nombre"] for f in faces), *(p.partition(":")[0].strip() for p in world["localizaciones"])]
    repeated = [n for n in dict.fromkeys(names) if n and _clashes(n, forbidden)]
    if not repeated:
        return world, faces
    prompt = (f"Estos nombres de una historia ya están usados o prohibidos: {', '.join(repeated)}. Para cada uno, "
              f"inventa otro nuevo del mismo tipo (persona, lugar o mundo), con este estilo: {world['estilo_nombres']}. "
              f"No uses ninguno de estos, ni variantes parecidas: {', '.join([*forbidden, *names])}. Devuelve solo JSON.")
    try:
        data = client.chat_json([Message("user", prompt)], RENAME_SCHEMA, temperature=0.9, max_tokens=300)
        pairs = data.get("nombres", []) if isinstance(data, dict) else []
    except (OSError, ValueError):
        return world, faces
    mapping = {}
    for pair in pairs:
        if not isinstance(pair, dict):
            continue
        old, new = str(pair.get("viejo", "")).strip(), _text(pair.get("nuevo", ""), 5)
        if old in repeated and new and not _clashes(new, [*forbidden, *names]):
            mapping[old] = new
    return _replace_names(world, mapping), _replace_names(faces, mapping)


# --- lo que ve cada uno ---

def place_parts(entry: str) -> dict[str, str]:
    """Un lugar guardado → {"nombre", "descripcion", "quien", "reglas", "objetivo"} (los de antes, sin quién ni reglas)."""
    name, _, rest = entry.partition(":")
    parts = [p.strip() for p in rest.split(" | ")]
    out = {"nombre": name.strip(), "descripcion": parts[0] if parts else "", "quien": "", "reglas": "", "objetivo": ""}
    for part in parts[1:]:
        title, _, value = part.partition(":")
        key = {"Quién": "quien", "Reglas": "reglas", "Objetivo": "objetivo"}.get(title.strip())
        if key:
            out[key] = value.strip()
    return out


def _place_names(world: dict) -> list[str]:
    return [p.partition(":")[0].strip() for p in world.get("localizaciones", [])]


def public_view(world: dict, faces: list[dict], names: dict[str, str] = POSITIONS) -> str:
    """El mundo en Markdown para enseñarlo al jugador: sin el secreto ni lo que ocultan los rostros.
    `names`: cómo se llama cada parte según la trama (ver titles)."""
    known = [f.partition(" (conocido)")[0] + " — " + (f.partition("Día a día: ")[2].partition(" |")[0] or "")
             for f in world.get("fantastico") or [] if " (conocido)" in f]  # lo oculto no se enseña
    lines = [f"### {world['nombre']}", *([f"*{world['resumen']}*", ""] if world.get("resumen") else []),
             world["situacion"], "",
             *([f"**Cómo funciona.** {rules_line(world).removeprefix('Cómo funciona: ')}", ""]
               if rules_line(world) else []),
             *([f"**{LAYERS['todos_saben']}:** {world['todos_saben']}", ""] if world.get("todos_saben") else []),
             *([f"**{LAYERS['rumor']}:** {world['rumor']}", ""] if world.get("rumor") else []),
             *(["**Lo fantástico:** " + "; ".join(k.rstrip(" —") for k in known), ""] if known else []),
             f"**{names['amenaza_vigente']}:** {world['amenaza_vigente']}", "",
             f"**{names['amenaza_acecho']}:** {world['amenaza_acecho']}", "", "**Rostros**"]
    for p in faces:
        extra = f" *{p['choque']}*" if p.get("choque") else ""
        tags = " · ".join(f"*{t}*" for t in role_tags(p["papel"]))
        lines.append(f"- **{p['nombre']}** ({tags}): {p.get('quien', '')}{extra}")
    lines += ["", f"**Empiezas en** {world['ubicacion'].rstrip('. ')}: {world['objetivo']}", "",
              f"**Misión:** {world['mision']}", "",
              "**Lugares de la misión:** " + ", ".join(_place_names(world)), "",
              "*El narrador guarda un secreto sobre este mundo.*"]
    return "\n".join(lines)


def narrator_view(world: dict, names: dict[str, str] = POSITIONS) -> str:
    """La parte fija del mundo para el narrador: no cambia de un turno a otro, así Ollama la reutiliza (caché).
    Los rostros le llegan como fichas de personaje; el lugar actual y el paso de la aventura, aparte."""
    return "\n".join([
        f"Mundo: {world['nombre']}. {world['situacion']}",
        f"{names['amenaza_vigente']}: {world['amenaza_vigente']}",
        f"{names['amenaza_acecho']} (aún no ha estallado; anúncialo con señales): {world['amenaza_acecho']}",
        f"Estilo de nombres (úsalo para cualquier personaje nuevo): {world['estilo_nombres']}",
        *filter(None, [rules_line(world), layers_line(world), fantastic_line(world)]),
        f"Misión: {world['mision']}",
        "Lugares de la misión: " + ", ".join(_place_names(world)),
        f"Secreto (solo lo sabes tú; desvélalo con pistas, poco a poco): {world['secreto']}",
    ])


def place_line(world: dict | None, place: str) -> str:
    """«Lugar actual: …», con descripción y objetivo si es uno de los lugares de la misión."""
    if not place:
        return ""
    for entry in (world or {}).get("localizaciones", []):
        if entry.partition(":")[0].strip().lower() == place.strip().lower():
            return f"Lugar actual: {entry}"
    return f"Lugar actual: {place}"


# --- la aventura, paso a paso ---

def first_places(setup: dict) -> int:
    """Lugares que se piden al crear la aventura: los de la misión (3) o, con duración, los del acto I."""
    return DURATIONS[setup["duracion"]][0] if setup.get("duracion") in DURATIONS else 3


def adventure_steps(world: dict, player: str, romance_name: str = "", plot_keys: list = (),
                    cards: list[dict] = (), duration: str = "") -> list[tuple[str, str]]:
    """Los pasos de la aventura: (título, guía para el narrador). Python lleva la cuenta de por cuál va.
    Con duración, las 9Qs (ver DURATIONS); sin ella (partidas de antes), la aventura clásica:
    Prólogo → rostro y misión → una escena por lugar → el giro → clímax → después.
    La trama principal pone los títulos y los giros; la segunda, un hilo en cada escena; la tercera, en el giro y el
    clímax (ver plots.py). `cards`: las cartas de los pasos; la de cada lugar decide qué pasa por el camino."""
    return [(title, guide) for title, guide, _ in _steps(world, player, romance_name, plot_keys, cards, duration)]


def adventure_kinds(world: dict, duration: str = "") -> list[str]:
    """El tipo de cada paso: prologo, mision, suceso (lo mueve el mundo: Q3, Q5, Q6 o el giro), climax o despues."""
    return [kind for *_, kind in _steps(world, "", "", (), (), duration)]


def mission_index(kinds: list[str], step: int) -> int:
    """Qué mini-misión es el paso `step` (0 la primera), contando solo los pasos de misión anteriores."""
    return kinds[:step].count("mision")


def _steps(world, player, romance_name, plot_keys, cards, duration) -> list[tuple[str, str, str]]:
    # las tramas llegan como plantillas (plots.resolve) o, en las comprobaciones, como claves de plots.PLOTS
    chosen = [p if isinstance(p, dict) else plots.PLOTS.get(p) for p in plot_keys]
    main, *threads = [p for p in chosen if p] or [plots.PLOTS[plots.DEFAULT]]
    adversary = face_name(world, main["roles"], "rostro_aprovecha")
    fill = lambda text: plots.fill(text, romance_name, world["amenaza_acecho"], adversary)
    scene_thread = f" Además, {fill(threads[0]['hilo'])}." if threads else ""
    end_thread = f" Que también asome {fill(threads[1]['hilo'])}." if len(threads) > 1 else ""
    if not romance_name:
        meet = ""
    elif romance_name.lower() == world.get("rostro_mision", "").lower():  # el rostro de la misión es el romántico
        meet = f" Que este primer encuentro con {romance_name} deje huella: es también el interés romántico del protagonista."
    else:
        meet = f" Presenta también a {romance_name} en un primer encuentro que deje huella."
    steps = [("Prólogo", f"Este turno, 120-160 palabras: presenta la vida diaria de {player or 'el protagonista'} en "
                         f"{world['ubicacion']} y cómo le afecta esto: {world['amenaza_vigente']} Termina con el "
                         f"arranque: {world['objetivo']} ({world['motivo']}).", "prologo")]
    propose = (f"Haz que {world['rostro_mision'] or 'un rostro'} entre en escena y proponga o provoque la misión: "
               f"{world['mision']}.{meet}")
    climax = (main["pasos"][2], fill(main["climax"]) + end_thread + " Cuando se resuelva, cierra la historia con sus "
                                                                    "consecuencias.", "climax")
    after = ("Después", "La aventura principal ha terminado. La historia sigue libre: consecuencias, relaciones, "
                        "nuevos rumbos.", "despues")
    places = world.get("localizaciones", [])

    def road(card_index: int) -> str:
        card = cards[card_index] if card_index < len(cards) else None
        return fill(plots.road(main, card))

    if duration not in DURATIONS:  # la aventura clásica
        steps.append((main["pasos"][0], propose, "mision"))
        for entry in places:
            name, _, rest = entry.partition(":")
            goal = rest.partition("| Objetivo:")[2].strip()
            steps.append((name.strip(), f"Viaje hasta {name.strip()}; por el camino, {road(len(steps))}. Luego, escena "
                                        "allí." + (f" Objetivo: {goal}." if goal else "") + scene_thread, "mision"))
        return steps + [(main["pasos"][1], fill(main["giro"]) + end_thread, "suceso"), climax, after]

    act1, act2, act3 = DURATIONS[duration]
    faces = mission_faces(duration)
    count = 0  # mini-misiones ya puestas

    def missions(n: int, extra_last: str = "") -> None:
        nonlocal count
        for k in range(n):
            i, key = count, faces[count]
            face = face_name(world, main["roles"], key) or "un rostro"
            focus = f" En esta parte cobra protagonismo {face} ({main['roles'][key]})."
            if i < len(places):
                name, _, rest = places[i].partition(":")
                title, goal = name.strip(), rest.partition("| Objetivo:")[2].strip()
                guide = (f"Viaje hasta {title}; por el camino, {road(len(steps))}. Luego, escena allí."
                         + (f" Objetivo: {goal}." if goal else ""))
            else:  # aún no preparada (se prepara al llegar a su acto): el narrador improvisa
                title = f"Misión {i + 1}"
                guide = (f"Una nueva parte de la misión, en un lugar nuevo y con un objetivo que acerque al final; por "
                         f"el camino, {road(len(steps))}.")
            guide = (propose + " Después: " if i == 0 else "") + guide + focus + scene_thread
            if k == n - 1 and extra_last:
                guide += " " + extra_last
            steps.append((title, guide, "mision"))
            count += 1

    missions(act1, f"Además, ocurre {fill(main['extraño'])}, sin explicarlo todavía.")
    steps.append((main["enlace"][0], fill(main["enlace"][1]), "suceso"))
    missions((act2 + 1) // 2)
    steps.append((main["revelacion"][0], fill(main["revelacion"][1]), "suceso"))
    missions(act2 // 2)
    steps.append((main["pasos"][1], fill(main["giro"]) + end_thread, "suceso"))
    missions(act3, f"Es la preparación del golpe final: que el protagonista elija cómo y dónde enfrentarse a "
                   f"{adversary or 'su adversario'}.")
    return steps + [climax, after]


# --- las mini-misiones de los actos II y III: se preparan al llegar, con lo que ya ha pasado ---

MISSIONS_PROMPT = """Continúas una historia interactiva. Prepara las siguientes partes de la misión.
Tipo de historia: {genres}. {tone}
{priority} {scale}
{plot}
El mundo:
{world}
Lugares que ya han salido: {old_places}.
Personajes que existen: {people}. No inventes personajes con nombre: si hace falta alguien nuevo, sin nombre.
Lo que ha pasado en la historia:
{story}
Momento de la aventura: {moment}
Devuelve solo JSON con localizaciones: {places} Lugares nuevos, distintos de los anteriores, coherentes con lo que \
ha pasado. {places_names}, sin repetir ninguno ya usado ni estos: {banned}. En los nombres evita palabras gastadas: {banned_words}.
{language}
"""
MOMENTS = {"enlace": "acaban de descubrir que lo extraño y la amenaza están unidos; ahora toca llevar la lucha al "
                     "adversario y ganar terreno.",
           "revelacion": "se acaba de descubrir la verdadera cara del adversario y lo ganado se tambalea; toca "
                         "recuperarse y seguir avanzando.",
           "crisis": "acaba de estallar lo que acechaba y todo está en juego; toca preparar el golpe final."}


def generate_missions(client, setup: dict, story: str, start: int, count: int, moment: str,
                      used: list[str] = ()) -> list[str]:
    """Los lugares de las mini-misiones `start`..`start+count-1` («Nombre: descripción | Objetivo: …»).
    Lanza OSError si la IA falla y ValueError si no responde JSON."""
    world, main = setup["mundo"], plots.main(setup)
    prompt = MISSIONS_PROMPT.format(
        genres=kinds(setup), tone=tone_line(setup), scale=scale_rule(setup), priority=PRIORITY,
        plot=plot_fields(setup)["plot"], world=narrator_view(world, titles(setup)),
        old_places=", ".join(_place_names(world)) or "ninguno", story=story or "(sin resumen)",
        moment=MOMENTS.get(moment, ""), places=places_rule(setup, count, main["roles"], start=start),
        people=", ".join(r.partition(":")[0].strip() for r in world.get("rostros", [])) or "ninguno",
        banned=", ".join([*BANNED_NAMES, *used]), banned_words=", ".join(BANNED_WORDS), language=LANGUAGE,
        **names_fields(setup))
    data = client.chat_json([Message("user", prompt)], {"type": "object", "properties": {
        "localizaciones": {"type": "array", "items": _PLACE}}, "required": ["localizaciones"]},
        temperature=0.8, max_tokens=800)
    if not isinstance(data, dict):
        raise ValueError("la respuesta no es un objeto JSON")
    known = {n.lower() for n in _place_names(world)}
    return [p for p in _places(data.get("localizaciones"), count) if p.partition(":")[0].strip().lower() not in known
            and not any(_clashes(word, [*BANNED_NAMES, *used]) for word in p.partition(":")[0].split()
                        if word[:1].isupper())]  # «Torre Vark»: cuenta cada nombre propio
