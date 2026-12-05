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

# Qué tipo de conflicto da cada palo al crear el mundo. Las numeradas solo decían su numerología y su ámbito
# («estabilidad…; lo material y el saber práctico»): demasiado abstracto, y gemma volvía a sus temas de siempre
# (comercio, escasez, deudas), sobre todo con Oros. Ahora esos temas solo los trae una carta de Oros, y como una opción
# más: alguna vez está bien, el problema era que salían siempre. Solo lo recibe el creador del mundo; en el chat, la
# carta no cambia
CONFLICTS = {
    "Espadas": "un crimen, una mentira, una traición, un juicio, una conspiración o un secreto que alguien quiere enterrar",
    "Bastos": "una ambición, una rivalidad, una venganza, una persecución, una huida o un desafío violento",
    "Copas": "un amor, una familia rota, unos celos, un duelo, una lealtad puesta a prueba o una obsesión",
    "Oros": "una herencia, una casa o una tierra, un objeto codiciado, un oficio, la salud, una deuda o un negocio "
            "que se hunde (con esta carta, estos dos sí valen, aunque en general se eviten)",
}


def conflict(card: str) -> str:
    """La familia de conflictos de una carta (las del palo); los arcanos mayores ya son concretos: nada."""
    return CONFLICTS.get(card.partition(" de ")[2], "")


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
