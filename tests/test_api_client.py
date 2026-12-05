import pytest

from fabula.controllers.ai_model import AIModelController
from fabula.models.api_client import AIClient, parse_json
from fabula.models.settings import Settings
from test_ai_model import FakeOllama


class FakeApi:
    """Sustituye a ApiClient: no sale a internet."""
    instances = []

    def __init__(self, base_url, key, model, context_tokens=8192, fail=False):
        self.base_url, self.key, self.model = base_url, key, model
        self.fail = key == "mala"
        FakeApi.instances.append(self)

    def models(self):
        if self.fail:
            raise OSError("La clave no es válida")
        return ["llama-x", "qwen-y"]

    def chat_json(self, messages, schema, temperature=0, max_tokens=500):
        if self.fail:
            raise OSError("La clave no es válida")
        return {"ok": True}


def make(tmp_path, ollama=None):
    ollama = ollama or FakeOllama()
    ai = AIClient(ollama)
    return AIModelController(ollama, Settings(tmp_path / "settings.json"), None, ai=ai, make_api=FakeApi), ai


def test_lee_el_json_aunque_venga_adornado():
    assert parse_json('{"a": 1}') == {"a": 1}
    assert parse_json('```json\n{"a": 1}\n```') == {"a": 1}
    assert parse_json('<think>{"no": 0} pienso</think>Aquí va: {"a": [1, 2]}') == {"a": [1, 2]}
    with pytest.raises(ValueError):
        parse_json("No sé responder a eso")


def test_usar_api_se_guarda_y_se_recuerda(tmp_path):
    controller, ai = make(tmp_path)
    result = controller.use_api("groq", "", "clave-secreta-1234", "llama-x")
    assert result == {"done": True, "model": "llama-x"}
    assert ai.model == "llama-x" and ai.remote.base_url == "https://api.groq.com/openai/v1"
    status = controller.status()
    assert status["ready"] and status["usar_api"]
    assert status["api"]["key_hint"] == "…1234" and "clave-secreta" not in str(status)  # la clave no sale

    _, again = make(tmp_path)  # al volver a abrir Fábula
    assert again.remote.key == "clave-secreta-1234" and again.model == "llama-x"


def test_sin_clave_usa_la_guardada_solo_si_es_la_misma_api(tmp_path):
    controller, _ = make(tmp_path)
    controller.use_api("groq", "", "clave-secreta-1234", "llama-x")
    assert controller.use_api("groq", "", "", "qwen-y") == {"done": True, "model": "qwen-y"}
    assert FakeApi.instances[-1].key == "clave-secreta-1234"
    assert "clave" in controller.use_api("openai", "", "", "gpt-x")["error"]  # a otra API no se le manda


def test_una_clave_mala_no_cambia_nada(tmp_path):
    controller, ai = make(tmp_path, FakeOllama(installed=["gemma4:e4b"]))
    assert "no es válida" in controller.use_api("groq", "", "mala", "llama-x")["error"]
    assert "no es válida" in controller.api_models("groq", "", "mala")["error"]
    assert ai.remote is None and not controller.status()["usar_api"]


def test_otro_proveedor_necesita_direccion(tmp_path):
    controller, _ = make(tmp_path)
    assert "dirección" in controller.use_api("otro", "", "k", "m")["error"]
    assert controller.use_api("otro", "http://localhost:1234/v1", "k", "m")["done"]


def test_elegir_un_modelo_local_deja_la_api(tmp_path):
    controller, ai = make(tmp_path, FakeOllama(installed=["gemma4:e4b"]))
    controller.use_api("groq", "", "clave-secreta-1234", "llama-x")
    list(controller.choose("gemma4:e4b"))
    assert ai.remote is None and ai.model == "gemma4:e4b" and not controller.status()["usar_api"]
    assert controller.status()["api"]["model"] == "llama-x"  # la clave se queda para volver a ella


def test_con_api_no_se_saca_nada_de_la_tarjeta_grafica():
    class Local:
        model, unloaded = "gemma4:e4b", False

        def unload(self):
            self.unloaded = True

    local = Local()
    AIClient(local, FakeApi("u", "k", "m")).unload()
    assert not local.unloaded
    AIClient(local).unload()
    assert local.unloaded


def test_infomaniak_averigua_la_direccion_con_la_clave(tmp_path):
    asked = []

    def find(key):
        asked.append(key)
        if key == "mala":
            raise OSError("La clave no es válida")
        return "https://api.infomaniak.com/2/ai/42/openai/v1"

    ollama = FakeOllama()
    ai = AIClient(ollama)
    controller = AIModelController(ollama, Settings(tmp_path / "settings.json"), None, ai=ai, make_api=FakeApi,
                                 find_infomaniak=find)
    assert controller.use_api("infomaniak", "", "clave-1", "mistral")["done"]
    assert ai.remote.base_url == "https://api.infomaniak.com/2/ai/42/openai/v1"
    assert controller.use_api("infomaniak", "", "", "apertus")["done"]  # la clave y la dirección guardadas
    assert asked == ["clave-1"]  # no se vuelve a preguntar a Infomaniak
    assert "no es válida" in controller.use_api("infomaniak", "", "mala", "m")["error"]
    assert ai.model == "apertus"


def test_json_prueba_modos_y_recuerda_el_que_vale(monkeypatch):
    import io
    import json
    from fabula.models.api_client import ApiClient
    from fabula.models.conversation import Message

    sent = []

    def request(path, body=None, timeout=120):
        sent.append((body.get("response_format") or {}).get("type"))
        if sent[-1] == "json_schema":  # como Groq con algunos modelos
            raise OSError("Error 400 de la API: no admitido")
        return io.BytesIO(json.dumps({"choices": [{"message": {"content": '{"ok": true}'}}]}).encode())

    api = ApiClient("u", "k", "m")
    monkeypatch.setattr(api, "_request", request)
    assert api.chat_json([Message("user", "hola")], {"type": "object"}) == {"ok": True}
    assert api.chat_json([Message("user", "hola")], {"type": "object"}) == {"ok": True}
    assert sent == ["json_schema", "json_object", "json_object"]  # la segunda vez va directo al que vale


def test_si_se_corta_pensando_reintenta_sin_tope(monkeypatch):
    """deepseek-v4-pro razona antes de responder y gastaba el tope: «la respuesta se cortó a medias»."""
    import io
    import json
    from fabula.models.api_client import ApiClient
    from fabula.models.conversation import Message

    caps = []

    def request(path, body=None, timeout=120):
        caps.append(body.get("max_tokens"))
        choice = ({"finish_reason": "length", "message": {"content": '{"ok"'}} if len(caps) == 1
                  else {"finish_reason": "stop", "message": {"content": '{"ok": true}'}})
        return io.BytesIO(json.dumps({"choices": [choice]}).encode())

    api = ApiClient("u", "k", "m")
    monkeypatch.setattr(api, "_request", request)
    assert api.chat_json([Message("user", "hola")], {"type": "object"}, max_tokens=100) == {"ok": True}
    assert caps == [300, None]


def test_los_mensajes_de_sistema_seguidos_van_juntos():
    from fabula.models.api_client import _plain
    from fabula.models.conversation import Message
    plain = _plain([Message("system", "narrador"), Message("system", "mundo"), Message("user", "hola"),
                    Message("assistant", "escena"), Message("system", "nota"), Message("user", "sigo")])
    assert [m["role"] for m in plain] == ["system", "user", "assistant", "system", "user"]
    assert plain[0]["content"] == "narrador\n\nmundo"


def test_entiende_los_errores_de_infomaniak():
    import io
    import json
    import urllib.error
    from fabula.models.api_client import _api_error
    body = {"result": "error", "error": {"code": "validation_failed", "description": "Validation failed",
                                         "errors": [{"description": "The prompt must not be greater than 400 characters."}]}}
    e = urllib.error.HTTPError("u", 422, "Unprocessable", {}, io.BytesIO(json.dumps(body).encode()))
    assert "400 characters" in _api_error(e)
