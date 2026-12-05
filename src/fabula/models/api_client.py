"""IA en internet con la clave del usuario: cualquier API compatible con la de OpenAI (Groq, OpenRouter, Gemini…).

Para ordenadores sin tarjeta gráfica, donde Ollama tarda demasiado. Solo usa la librería estándar (urllib).
"""
import json
import re
import urllib.error
import urllib.request
from collections.abc import Iterator
from dataclasses import asdict

from fabula.models.conversation import Message

# Infomaniak (Suiza): la dirección lleva el número de producto, que Fábula averigua con la clave
INFOMANIAK = "https://api.infomaniak.com"

# id: (nombre, dirección de la API, dónde se consigue la clave)
PROVIDERS = {
    "infomaniak": ("Infomaniak (Suiza, energía renovable)", INFOMANIAK,
                   "https://manager.infomaniak.com/v3/ng/profile/user/token/list"),
    "groq": ("Groq (gratis)", "https://api.groq.com/openai/v1", "https://console.groq.com/keys"),
    "gemini": ("Google Gemini (gratis)", "https://generativelanguage.googleapis.com/v1beta/openai",
               "https://aistudio.google.com/apikey"),
    "openrouter": ("OpenRouter", "https://openrouter.ai/api/v1", "https://openrouter.ai/keys"),
    "deepseek": ("DeepSeek", "https://api.deepseek.com/v1", "https://platform.deepseek.com/api_keys"),
    "openai": ("OpenAI", "https://api.openai.com/v1", "https://platform.openai.com/api-keys"),
    "mistral": ("Mistral", "https://api.mistral.ai/v1", "https://console.mistral.ai/api-keys"),
    "otro": ("Otro (compatible con OpenAI)", "", ""),
}
# modelos que no sirven para conversar (voz, imágenes, embeddings, filtros)
NOT_CHAT = re.compile(r"whisper|tts|embed|bge|mini_?lm|guard|moderation|image|dall-e|audio|transcribe|vision-only|rerank", re.I)
JSON_MODES = ("json_schema", "json_object", None)  # cómo pedir la respuesta en JSON, del más estricto al más suelto
THINK = re.compile(r"<think>.*?</think>", re.S)  # modelos que "piensan" en voz alta antes de responder


class ApiClient:
    """Mismos métodos que OllamaClient para narrar y analizar (chat_json y stream_chat)."""

    def __init__(self, base_url: str, key: str, model: str | None, context_tokens: int = 8192):
        self.base_url = base_url.rstrip("/")
        self.key = key
        self.model = model
        self.context_tokens = context_tokens  # no se envía: lo usa el controlador para recortar el historial
        self.last_usage = None
        self.json_mode = 0  # el primero de JSON_MODES que acepta esta API (se aprende al primer error 400)

    def _request(self, path: str, body: dict | None = None, timeout: int = 120):
        """Abre la petición. Lanza OSError con el mensaje de la API si falla."""
        headers = {"Authorization": f"Bearer {self.key}", "Content-Type": "application/json",
                   "User-Agent": "Fabula/1.0"}  # algunas APIs (Groq) rechazan el User-Agent de urllib
        data = json.dumps(body).encode() if body is not None else None
        try:
            return urllib.request.urlopen(urllib.request.Request(self.base_url + path, data, headers), timeout=timeout)
        except urllib.error.HTTPError as e:
            raise OSError(_api_error(e)) from None

    def models(self) -> list[str]:
        """Los modelos de chat que ofrece la API con esta clave. Lanza OSError si la clave no vale."""
        with self._request("/models", timeout=20) as resp:
            data = json.load(resp)
        ids = [m["id"].removeprefix("models/") for m in data.get("data", []) if isinstance(m, dict) and m.get("id")]
        return sorted(i for i in ids if not NOT_CHAT.search(i))

    def chat_json(self, messages: list[Message], schema: dict, temperature: float = 0, max_tokens: int = 500,
                  on_progress=None):  # las APIs responden en segundos: el avance no hace falta
        """Como OllamaClient.chat_json. Las APIs no siempre obligan a seguir un esquema, así que se le pide en el
        mensaje de sistema y se comprueba al leer. Lanza OSError si la API falla y ValueError si no es JSON."""
        rule = ("Responde solo con un objeto JSON válido, sin texto alrededor, que siga este esquema JSON:\n"
                + json.dumps(schema, ensure_ascii=False))
        messages = _plain(messages)
        if messages and messages[0]["role"] == "system":
            messages[0] = messages[0] | {"content": messages[0]["content"] + "\n\n" + rule}
        else:
            messages.insert(0, {"role": "system", "content": rule})
        body = {"model": self.model, "messages": messages, "temperature": temperature,
                # más margen que en Ollama: algunos modelos (Gemini 2.5) gastan parte del tope pensando
                "max_tokens": max_tokens * 3}
        # se prueba del modo más estricto al más suelto: hay APIs que ya no admiten json_object (Infomaniak) y otras
        # que no admiten ninguno (o Groq rechaza la respuesta al validarla): entonces se pide solo con palabras
        for i in range(self.json_mode, len(JSON_MODES)):
            body.pop("response_format", None)
            if JSON_MODES[i] == "json_schema":
                body["response_format"] = {"type": "json_schema", "json_schema": {"name": "respuesta", "schema": schema}}
            elif JSON_MODES[i]:
                body["response_format"] = {"type": JSON_MODES[i]}
            try:
                resp = self._request("/chat/completions", body)
                break
            except OSError as e:
                if not str(e).startswith("Error 400") or i == len(JSON_MODES) - 1:
                    raise
                self.json_mode = i + 1
        with resp:
            data = json.load(resp)
        choice = data["choices"][0]
        if choice.get("finish_reason") == "length":
            # los modelos que razonan antes de responder (deepseek-v4-pro) gastan el tope pensando: otra vez, sin tope
            body.pop("max_tokens")
            with self._request("/chat/completions", body, timeout=300) as resp:
                choice = json.load(resp)["choices"][0]
            if choice.get("finish_reason") == "length":
                raise ValueError("la respuesta se cortó a medias")
        return parse_json(choice["message"].get("content") or "")

    def stream_chat(self, messages: list[Message]) -> Iterator[str]:
        """Devuelve la respuesta trozo a trozo (eventos «data: …» del servidor). Lanza OSError si la API falla."""
        body = {"model": self.model, "messages": _plain(messages), "stream": True}
        self.last_usage = None
        with self._request("/chat/completions", body) as resp:
            for raw in resp:
                line = raw.decode("utf-8").strip()
                if not line.startswith("data:"):
                    continue
                payload = line[5:].strip()
                if payload == "[DONE]":
                    break
                part = json.loads(payload)
                if "error" in part:
                    raise OSError(part["error"].get("message", str(part["error"])))
                for choice in part.get("choices", []):
                    if choice.get("delta", {}).get("content"):
                        yield choice["delta"]["content"]


def _plain(messages: list[Message]) -> list[dict]:
    """Los mensajes para la API, con los de sistema seguidos juntos en uno: Fábula manda varios (narrador, mundo,
    fichas…) y algunos modelos (Apertus) solo admiten uno; la API respondía «Bad Request»."""
    out = []
    for m in messages:
        if out and m.role == "system" and out[-1]["role"] == "system":
            out[-1]["content"] += "\n\n" + m.content
        else:
            out.append(asdict(m))
    return out


def parse_json(text: str):
    """El JSON de una respuesta, aunque venga entre ``` o con un <think> delante. Lanza ValueError si no lo hay."""
    text = THINK.sub("", text)
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < start:
        raise ValueError("la respuesta no es JSON")
    return json.loads(text[start:end + 1])  # json.JSONDecodeError es un ValueError


def _api_error(e: urllib.error.HTTPError) -> str:
    """Un mensaje que se entienda a partir del error de la API."""
    try:
        detail = json.loads(e.read())
        detail = detail[0] if isinstance(detail, list) else detail  # Gemini a veces lo manda en una lista
        error = detail.get("error")
        if isinstance(error, dict):  # Infomaniak: {"error": {"description": …, "errors": [{"description": …}]}}
            message = error.get("message") or "; ".join(
                filter(None, [error.get("description")] + [x.get("description") for x in error.get("errors") or []]))
        else:
            message = str(error)
        message = message or e.reason
    except (ValueError, KeyError, TypeError, AttributeError, OSError):
        message = e.reason
    if e.code in (401, 403):
        return f"La clave no es válida o no tiene permiso ({message})"
    if e.code == 429:
        return f"Has llegado al límite de uso de tu cuenta; espera un poco o cambia de modelo ({message})"
    return f"Error {e.code} de la API: {message}"


def infomaniak_url(key: str) -> str:
    """La dirección compatible con OpenAI de Infomaniak, con el número de producto de AI Services de esa clave.
    Lanza OSError si la clave no vale o la cuenta no tiene AI Services."""
    try:
        with ApiClient(INFOMANIAK, key, None)._request("/1/ai", timeout=20) as resp:
            products = json.load(resp).get("data") or []
    except ValueError:
        raise OSError("Infomaniak respondió algo inesperado") from None
    if not products:
        raise OSError("Tu cuenta de Infomaniak no tiene AI Services: actívalo en el Manager.")
    return f"{INFOMANIAK}/2/ai/{products[0]['product_id']}/openai/v1"


class AIClient:
    """El cliente que usa Fábula: Ollama (en este ordenador) o, si se ha elegido, una API en internet."""

    def __init__(self, local, remote: ApiClient | None = None):
        self.local = local
        self.remote = remote

    @property
    def active(self):
        return self.remote or self.local

    @property
    def model(self):
        return self.active.model

    @property
    def last_usage(self):
        return getattr(self.active, "last_usage", None)

    def chat_json(self, *args, **kwargs):
        return self.active.chat_json(*args, **kwargs)

    def stream_chat(self, messages: list[Message]) -> Iterator[str]:
        return self.active.stream_chat(messages)

    def unload(self) -> None:
        """Deja sitio en la tarjeta gráfica (para los retratos). Con una API no hay nada que sacar."""
        if self.remote is None:
            self.local.unload()
