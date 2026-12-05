import base64
import io
import json

from fabula.models import portraits
from fabula.models.characters import LOOKS, ROLE, Character
from fabula.models.portraits import API_PROMPT_MAX, CloudPainter, short_prompt

DARK = {"generos": ["Fantasía oscura"], "intensidad": "media"}
LONG = "mujer joven de mirada afilada, " * 30  # un aspecto larguísimo


def test_el_prompt_corto_cabe_y_conserva_el_estilo():
    nela = Character("Nela", "cazadora orgullosa", {LOOKS: LONG})
    p = short_prompt(nela, DARK, translate=lambda looks, who, clothes, room: "young woman, " * 100)
    assert len(p) <= API_PROMPT_MAX and "oil painting" in p and "clean plain" in p and "high neckline" in p
    assert "Nela" not in p and not p.endswith(",")


def test_la_composicion_es_la_misma_que_con_el_motor_local():
    assert len(portraits.POSES_EN) == len(portraits.POSES) and len(portraits.LIGHTS_EN) == len(portraits.LIGHTS)
    assert len(portraits.COLORS_EN) == len(portraits.COLORS) and portraits.TINTS_EN.keys() == portraits.TINTS.keys()
    ilo = Character("Ilo", "herrero", {LOOKS: "calvo"})
    assert short_prompt(ilo, DARK) == short_prompt(Character("Ilo", "herrero", {LOOKS: "calvo"}), DARK)
    assert short_prompt(ilo, DARK, seed_value=1) != short_prompt(ilo, DARK)  # otra semilla, otra composición


def test_si_la_traduccion_falla_va_el_aspecto_en_castellano():
    def broken(*args):
        raise OSError("sin conexión")

    p = short_prompt(Character("Ilo", "herrero", {LOOKS: "hombre calvo, barba pelirroja"}), DARK, translate=broken)
    assert p.endswith("hombre calvo, barba pelirroja")


def test_el_interes_romantico_va_tan_vestido_como_los_demas():
    """Con «small neckline» (y en local, «torso», «escote», «sensual») el modelo pintaba justo eso."""
    lia = Character("Lía", "bardo", {LOOKS: "mujer", ROLE: "interés romántico"})
    intense = short_prompt(lia, DARK | {"intensidad": "intensa"})
    assert "high neckline" in intense and "Confident pose" in intense and "small neckline" not in intense
    assert "high neckline" in short_prompt(lia, DARK)


def test_pinta_con_la_api_de_imagenes_de_infomaniak(tmp_path, monkeypatch):
    class FakeAI:
        def chat_json(self, messages, schema, temperature=0, max_tokens=500):
            assert "calvo" in messages[-1].content
            return {"en": "bald man, red beard"}

    painter = CloudPainter("https://api.infomaniak.com/2/ai/42/openai/v1", "k", FakeAI())
    assert painter.api.base_url == "https://api.infomaniak.com/1/ai/42/openai"
    sent = []

    def request(path, body=None, timeout=120):
        sent.append((path, body))
        return io.BytesIO(json.dumps({"data": [{"b64_json": base64.b64encode(b"JPEG").decode()}]}).encode())

    monkeypatch.setattr(painter.api, "_request", request)
    text = painter.prompt(Character("Ilo", "herrero", {LOOKS: "hombre calvo"}), DARK)
    assert text.endswith("bald man, red beard")
    out = tmp_path / "imagenes" / "ilo.png"
    assert painter([(out, text, 1)]) == [out] and out.read_bytes() == b"JPEG"
    assert sent[0][0] == "/images/generations" and sent[0][1]["model"] == "flux"
    assert sent[0][1]["size"] == "1024x1792" and len(sent[0][1]["prompt"]) <= API_PROMPT_MAX


def test_el_retrato_dice_el_genero_y_tapa_el_torso():
    from fabula.models.characters import PRONOUNS
    from fabula.models.portraits import dressed, prompt
    assert dressed("joven delgado, sin camisa, pelo largo") == "joven delgado, pelo largo"
    assert dressed("camisa abierta y botas, con el pecho descubierto") == "camisa cerrada y botas"
    ari = Character("Ari", "arquera", {LOOKS: "treinta años, pelo corto, camisa abierta", PRONOUNS: "ella"})
    local = prompt(ari, DARK)
    assert "Personaje: Es una mujer. treinta años" in local and "camisa cerrada" in local
    assert "todo bien abrochado" in local and "vientre" not in local
    assert dressed("chaqueta de cuero y vaqueros").endswith("Debajo, una camisa cerrada hasta el cuello.")
    assert "A woman." in short_prompt(ari, DARK) and "A man." not in short_prompt(ari, DARK)
    assert "Es un" not in prompt(Character("Ilo", "herrero", {LOOKS: "calvo"}), DARK)  # sin pronombres, como antes


def test_un_retrato_que_falla_no_deja_sin_retrato_a_los_demas(tmp_path):
    import pytest
    from fabula.models.portraits import paint_each
    calls = []

    def generate(text, seed):
        calls.append(text)
        if text == "tuvia":
            raise OSError("se ha cerrado la conexión")
        return b"png"

    jobs = [(tmp_path / f"{n}.png", n, 1) for n in ("miruna", "tuvia", "zalvador")]
    with pytest.raises(OSError, match="no se pudo pintar tuvia"):
        paint_each(generate, jobs)
    assert (tmp_path / "zalvador.png").exists() and not (tmp_path / "tuvia.png").exists()  # sigue con los demás
    assert calls.count("tuvia") == 2  # un reintento


def test_un_fallo_puntual_se_arregla_con_el_reintento(tmp_path):
    from fabula.models.portraits import paint_each
    tries = []

    def generate(text, seed):
        tries.append(text)
        if len(tries) == 1:
            raise ValueError("el motor de imágenes no ha devuelto ninguna imagen")
        return b"png"

    assert paint_each(generate, [(tmp_path / "a.png", "a", 1)]) == [tmp_path / "a.png"]


def test_el_jugador_elige_el_estilo_de_los_retratos():
    from fabula.models.characters import LOOKS, Character
    from fabula.models.portraits import STYLE, prompt, short_prompt
    nela = Character("Nela", "cazadora", {LOOKS: "mujer joven, trenza negra"})
    fantasy = {"generos": ["Fantasía"], "ambientacion": ["Fantasía"]}
    assert STYLE.split(" Rasgos")[0] in prompt(nela, fantasy)  # sin elegir: el óleo de siempre
    manga = prompt(nela, fantasy | {"estilo_retratos": "manga"})
    assert "manga y anime" in manga and "óleo" not in manga and "Fondo de un solo color" in manga  # lo común, igual
    assert "anime manga style" in short_prompt(nela, fantasy | {"estilo_retratos": "manga"})
    own = prompt(nela, fantasy | {"estilo_retratos": "grabado en blanco y negro"})
    assert "con este estilo: grabado en blanco y negro." in own
    assert "in this style: grabado en blanco y negro" in short_prompt(nela, fantasy | {"estilo_retratos": "grabado en blanco y negro"})
    city = {"generos": ["Terror"], "ambientacion": ["Contemporánea urbana"], "estilo_retratos": "cómic"}
    assert "Retrato en estilo de cómic" in prompt(nela, city)  # realista: sin «de fantasía»
    assert "Waist-up portrait, comic book style" in short_prompt(nela, city)
