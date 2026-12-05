"""La baraja de tarot de Fábula: Python saca las cartas; la IA solo las interpreta.

Dos mazos (ver PLAN.md, apartado 1):
- Visiones: la baraja entera (78 cartas). Sirve para la historia y sus cartas salen del derecho o invertidas.
- Números: otra copia de las 40 numeradas, del As al 10 de los cuatro palos. Sirve para las pruebas y la Influencia (fase B).

Cada carta se guarda por su nombre («La Torre», «Reina de Copas», «Siete de Oros»), así estado.json se lee a simple vista.
Los significados son los tradicionales del tarot (dominio público), resumidos con palabras nuestras.
Las numeradas combinan la numerología de su valor (PIPS) con el ámbito de su palo.
"""
import random

SUITS = {  # palo → ámbito
    "Espadas": "la mente, la resolución y el conflicto",
    "Bastos": "el cuerpo, la fuerza y la acción",
    "Copas": "las emociones y los vínculos",
    "Oros": "lo material y el saber práctico",
}

# Semillas de conflicto para crear el mundo: situaciones concretas con personas, no categorías. Las numeradas solo
# decían su numerología y su ámbito («estabilidad…; lo material y el saber práctico»), demasiado abstracto, y gemma
# volvía a sus temas de siempre (comercio, escasez, deudas). Luego hubo una familia fija por palo, pero con seis
# opciones el modelo cogía siempre las mismas. Ahora Python sortea unas pocas de cada palo (ver seeds); los arcanos
# mayores, comodines, sortean de todos. Escritas para cualquier ambientación (sin objetos de una época) y para que el
# tono las vuelva amables u oscuras. Solo las recibe el creador del mundo; en el chat, la carta no cambia
SEEDS = {
    "Espadas": [  # la verdad, la mentira y la ley
        "un testigo que vio algo y ahora cambia su versión",
        "una carta anónima que acusa a alguien respetado",
        "un juicio cuyo veredicto todos saben comprado",
        "alguien que lleva años viviendo con un nombre falso",
        "un documento que demuestra que algo pertenece a otra persona",
        "un accidente que no fue un accidente",
        "un chantaje que dura ya demasiado",
        "un informante que trabaja para los dos bandos",
        "una confesión hecha a la persona equivocada",
        "un diario que alguien está desesperado por recuperar",
        "una desaparición que nadie ha denunciado",
        "una norma injusta que alguien rompe a la vista de todos",
        "un error de alguien de confianza que costó una vida",
        "un rumor que alguien difunde a propósito",
        "una promesa arrancada bajo amenaza",
        "una prueba o un examen amañado",
        "una investigación cerrada demasiado deprisa",
        "dos versiones incompatibles de lo que pasó aquella noche",
    ],
    "Bastos": [  # la ambición, la fuerza y la acción
        "una competición que alguien no puede permitirse perder",
        "alguien que huye y ha pedido refugio",
        "una venganza preparada durante años",
        "un puesto que solo puede ser para uno de los dos",
        "un incendio que alguien provocó",
        "una pelea que acabó mucho peor de lo que nadie quería",
        "una expedición de la que volvió uno menos",
        "alguien que reta en público a quien manda",
        "un perseguidor que va tras la persona equivocada",
        "un grupo que se toma la justicia por su mano",
        "una carrera contra el tiempo antes de que alguien llegue",
        "un antiguo campeón que no acepta retirarse",
        "una banda que recluta a los jóvenes del lugar",
        "una frontera que alguien tiene que cruzar esta noche",
        "una deuda de honor que solo se paga con un favor peligroso",
        "un rival que siempre llega un paso por delante",
        "alguien que ha jurado proteger a quien no se deja",
        "una obra que alguien quiere detener a toda costa",
    ],
    "Copas": [  # los vínculos y lo que se siente
        "alguien que vuelve después de años y nadie quiere decir por qué se fue",
        "una boda que una de las dos familias quiere impedir",
        "un hijo o una hija que no es de quien todos creen",
        "dos hermanos que no se hablan desde un entierro",
        "una carta de amor que llegó a la persona equivocada",
        "un amor prohibido por quien manda",
        "una amistad que se rompe por un secreto",
        "una criatura que alguien encontró y crió sin decir de dónde venía",
        "un duelo que alguien no consigue cerrar",
        "alguien obsesionado con una persona que no le corresponde",
        "una familia que conserva la habitación de alguien tal como la dejó",
        "una reconciliación que alguien quiere impedir",
        "celos entre hermanos por el favor de un padre o una madre",
        "una promesa de amor hecha antes de una partida",
        "alguien que finge querer a otra persona por interés",
        "un compromiso acordado por las familias",
        "una celebración que saca a la luz viejas heridas",
        "alguien que cuida a un enfermo y empieza a desear que acabe",
    ],
    "Oros": [  # lo que se tiene, se hereda y se pierde (alguna deuda o negocio, como una semilla más)
        "una herencia repartida de una forma que nadie entiende",
        "una casa que nadie de la familia quiere vender",
        "un objeto robado que pasa de mano en mano",
        "un oficio que se perderá con la última persona que lo sabe hacer",
        "una tierra que alguien reclama con papeles dudosos",
        "una enfermedad que alguien oculta",
        "algo valioso escondido del que solo se sabe la mitad",
        "una deuda que pasa de padres a hijos",
        "un negocio familiar que se hunde y alguien hace trampas para salvarlo",
        "una pieza única que resulta ser falsa",
        "un premio o un puesto que cambiaría una vida",
        "un edificio que se cae a pedazos y alguien que se niega a salir de él",
        "un encargo que alguien no puede rechazar",
        "un objeto heredado que todos quieren y nadie sabe por qué",
        "un cuerpo que no está donde debería estar",
        "un soborno que alguien aceptó una sola vez",
        "un regalo demasiado caro de alguien que no debería poder pagarlo",
        "una apuesta que se fue de las manos",
    ],
}


def seeds(card: str, rng: random.Random, count: int = 3) -> list[str]:
    """`count` semillas al azar del palo de la carta; los arcanos mayores, de todos los palos."""
    pool = SEEDS.get(card.partition(" de ")[2]) or [s for suit in SEEDS.values() for s in suit]
    return rng.sample(pool, count)


# nombre → (del derecho, invertida)
MAJORS = {
    "El Loco": ("un comienzo, un salto al vacío, libertad", "imprudencia, un riesgo absurdo, ir sin rumbo"),
    "El Mago": ("ingenio, recursos, voluntad que actúa", "engaño, manipulación, talento malgastado"),
    "La Sacerdotisa": ("un saber oculto, intuición, silencio", "secretos que se tuercen, apariencias, desconexión"),
    "La Emperatriz": ("abundancia, cuidado, lo que crece", "dependencia, asfixia, descuido"),
    "El Emperador": ("autoridad, orden, control", "tiranía, rigidez, un poder que se resquebraja"),
    "El Sumo Sacerdote": ("tradición, instituciones, una enseñanza", "dogma, hipocresía, romper las normas"),
    "Los Enamorados": ("un vínculo, una elección decisiva, deseo", "desacuerdo, una tentación, una mala elección"),
    "El Carro": ("avance, determinación, una victoria", "descontrol, obstáculos, fuerzas que tiran en contra"),
    "La Fuerza": ("coraje, paciencia, dominar lo salvaje", "miedo, debilidad, la ira que se desata"),
    "El Ermitaño": ("búsqueda, soledad, prudencia", "aislamiento, huida, cerrarse a los demás"),
    "La Rueda de la Fortuna": ("un cambio de suerte, un ciclo, el destino", "mala racha, resistirse al cambio"),
    "La Justicia": ("la verdad, una ley, causa y efecto", "injusticia, un juicio amañado, eludir las consecuencias"),
    "El Colgado": ("una pausa, un sacrificio, mirar desde otro lado", "estancamiento, un sacrificio inútil"),
    "La Muerte": ("un final, una transformación, dejar atrás", "aferrarse a lo que acabó, un cambio que se pudre"),
    "La Templanza": ("equilibrio, paciencia, mezclar lo opuesto", "excesos, desequilibrio, prisas"),
    "El Diablo": ("ataduras, tentación, deseo que domina", "liberarse, romper cadenas, ver la trampa"),
    "La Torre": ("un derrumbe, una verdad que estalla, caos", "un desastre evitado por poco, temer al cambio"),
    "La Estrella": ("esperanza, sanar, un rumbo", "desánimo, fe perdida"),
    "La Luna": ("ilusión, miedo, lo que no se ve claro", "un engaño que se disipa, la confusión que pasa"),
    "El Sol": ("éxito, claridad, alegría", "un triunfo a medias, el entusiasmo que ciega"),
    "El Juicio": ("un despertar, rendir cuentas, una segunda oportunidad", "dudas, culpa, negarse a cambiar"),
    "El Mundo": ("algo que se completa, logro, unión", "un asunto sin terminar, un cierre que se retrasa"),
}
COURT = {  # figura → (del derecho, invertida); el palo añade su ámbito
    "Sota": ("una noticia, alguien joven, curiosidad", "inmadurez, un rumor, malas noticias"),
    "Caballo": ("acción, un viaje, alguien impetuoso", "precipitación, irse sin acabar"),
    "Reina": ("madurez, influencia, alguien que entiende", "frialdad, celos, influencia que manipula"),
    "Rey": ("dominio, liderazgo, alguien con poder", "abuso de poder, inflexibilidad"),
}
VALUES = {1: "As", 2: "Dos", 3: "Tres", 4: "Cuatro", 5: "Cinco", 6: "Seis", 7: "Siete", 8: "Ocho", 9: "Nueve", 10: "Diez"}
PIPS = {  # numerología de las cartas numeradas: valor → (del derecho, invertida); el palo añade su ámbito
    "As": ("un comienzo, una oportunidad, la semilla de algo", "una oportunidad perdida, un comienzo que se bloquea"),
    "Dos": ("una elección, un equilibrio, una alianza", "indecisión, una balanza rota, una ruptura"),
    "Tres": ("crecimiento, colaboración, un primer fruto", "retrasos, desacuerdo, esfuerzo disperso"),
    "Cuatro": ("estabilidad, cimientos, una tregua", "estancamiento, rigidez, inseguridad"),
    "Cinco": ("conflicto, una pérdida, un cambio brusco", "recuperarse, aprender de la pérdida, una reconciliación"),
    "Seis": ("armonía, ayuda, generosidad", "deudas, favores con precio, nostalgia que ata"),
    "Siete": ("una prueba, dudas, estrategia", "engaño, desconfianza, rendirse"),
    "Ocho": ("movimiento, esfuerzo, avance rápido", "atasco, restricciones, prisas"),
    "Nueve": ("casi lo logras, resistencia, soledad", "agotamiento, angustia, tozudez"),
    "Diez": ("algo que culmina, una carga, el final de un ciclo", "exceso, derrumbe, por fin soltar"),
}

NUMBERS = [f"{name} de {suit}" for suit in SUITS for name in VALUES.values()]
VISIONS = list(MAJORS) + [f"{figure} de {suit}" for suit in SUITS for figure in COURT] + NUMBERS  # la baraja entera


def meaning(card: str, reversed_: bool) -> str:
    """Sentido de una carta según la orientación. Figuras y numeradas: su rango o numerología más el ámbito del palo."""
    if card in MAJORS:
        return MAJORS[card][reversed_]
    rank, _, suit = card.partition(" de ")
    return f"{(COURT.get(rank) or PIPS[rank])[reversed_]}; {SUITS[suit]}"


def label(card: str, reversed_: bool) -> str:
    """«La Luna, invertida — un engaño que se disipa…», como se ve en el chat y le llega a la IA."""
    return f"{card}{', invertida' if reversed_ else ''} — {meaning(card, reversed_)}"


def new_decks(rng: random.Random) -> dict:
    """Los dos mazos barajados, con sus descartes vacíos (se guardan en estado.json)."""
    decks = {"visiones": rng.sample(VISIONS, len(VISIONS)), "numeros": rng.sample(NUMBERS, len(NUMBERS))}
    return decks | {"descarte_visiones": [], "descarte_numeros": []}


def draw(decks: dict, kind: str, rng: random.Random, keep: bool = False) -> str:
    """Saca una carta del mazo `kind` («visiones» o «numeros») y la deja en su descarte.
    keep=True: se queda en juego (una mano de cartas) y va al descarte solo al jugarse (ver discard);
    así, al volver a barajar, no salen repetidas las que alguien tiene en la mano.
    Si el mazo se agota, se baraja el descarte y se sigue: una carta no se repite hasta entonces."""
    if not decks[kind]:
        decks[kind] = rng.sample(decks["descarte_" + kind], len(decks["descarte_" + kind]))
        decks["descarte_" + kind] = []
    card = decks[kind].pop()
    if not keep:
        decks["descarte_" + kind].append(card)
    return card


def discard(decks: dict, kind: str, cards: list[str]) -> None:
    decks["descarte_" + kind] += cards


def draw_vision(decks: dict, rng: random.Random) -> dict:
    """Una carta de Visión con su orientación: {"carta": nombre, "invertida": bool}."""
    return {"carta": draw(decks, "visiones", rng), "invertida": rng.random() < 0.5}


if __name__ == "__main__":  # comprobación rápida: python -m fabula.models.tarot
    assert len(VISIONS) == len(set(VISIONS)) == 78 and len(NUMBERS) == 40 and set(NUMBERS) < set(VISIONS)
    rng, decks = random.Random(1), new_decks(random.Random(1))
    drawn = [draw(decks, "visiones", rng) for _ in range(78)]
    assert sorted(drawn) == sorted(VISIONS) and decks["visiones"] == []  # ninguna se repite hasta agotar el mazo
    assert draw(decks, "visiones", rng) in VISIONS and len(decks["visiones"]) == 77  # se baraja el descarte
    hand = [draw(decks, "numeros", rng, keep=True) for _ in range(40)]
    assert decks["descarte_numeros"] == [] and decks["numeros"] == []  # en la mano, no en el descarte
    discard(decks, "numeros", hand[:3])
    assert draw(decks, "numeros", rng) in hand[:3]  # al barajar solo vuelven las ya jugadas
    assert "Copas" not in meaning("Reina de Copas", False) and "emociones" in meaning("Reina de Copas", False)
    assert all(meaning(c, r) for c in NUMBERS for r in (False, True))  # las numeradas también tienen sentido
    assert meaning("Cinco de Espadas", True).startswith("recuperarse") and "conflicto" in meaning("Cinco de Espadas", True)
    print("ok")
