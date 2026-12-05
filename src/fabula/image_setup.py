"""El motor de imágenes: sd-server (stable-diffusion.cpp) con Z-Image Turbo, instalado en <datos>/imagenes/.

Como Ollama, va aparte del .exe: el jugador lo descarga desde el formulario cuando quiere retratos (install) y lo
puede borrar (remove). Gemma y el modelo de imagen no caben a la vez en 12 GB de tarjeta: el motor solo se
arranca para pintar una tanda de retratos y se para al terminar.
"""
import os
import re
import shutil
import subprocess
import threading
import time
import urllib.request
import zipfile
from collections.abc import Iterator
from pathlib import Path

from fabula import config

ENGINE_DIR = config.DATA_DIR / "imagenes"
SERVER = ENGINE_DIR / "sd" / "sd-server.exe"
MODELS = {"--diffusion-model": "z_image_turbo-Q4_K.gguf", "--llm": "Qwen3-4B-Instruct-2507-Q4_K_M.gguf",
          "--vae": "ae.safetensors"}
PORT = 7861
START_TIMEOUT = 120  # segundos para que el servidor diga que escucha

# Lo que se descarga: (dónde, de dónde, bytes exactos). Versiones fijas, probadas con Fábula; el tamaño sirve para
# la barra de progreso y para comprobar que la descarga está entera. El motor viene en un .zip que se descomprime.
_HF = "https://huggingface.co"
DOWNLOADS = [
    ("sd/sd.zip", "https://github.com/leejet/stable-diffusion.cpp/releases/download/master-1158-b3319c0/"
                  "sd-master-b3319c0-bin-win-vulkan-x64.zip", 31_162_099),                       # MIT
    (f"modelos/{MODELS['--diffusion-model']}",
     f"{_HF}/leejet/Z-Image-Turbo-GGUF/resolve/main/z_image_turbo-Q4_K.gguf", 3_864_250_304),       # Apache 2.0
    (f"modelos/{MODELS['--llm']}",
     f"{_HF}/unsloth/Qwen3-4B-Instruct-2507-GGUF/resolve/main/Qwen3-4B-Instruct-2507-Q4_K_M.gguf", 2_497_281_120),
    (f"modelos/{MODELS['--vae']}", f"{_HF}/Comfy-Org/z_image_turbo/resolve/main/split_files/vae/ae.safetensors",
     335_304_388),
]
DOWNLOAD_GB = round(sum(size for _, _, size in DOWNLOADS) / 1e9, 1)
CHUNK = 1 << 20
_installing = threading.Lock()  # una sola descarga a la vez


def available(engine_dir: Path = ENGINE_DIR) -> bool:
    return ((engine_dir / "sd" / SERVER.name).exists()
            and all((engine_dir / "modelos" / name).exists() for name in MODELS.values()))


def install(engine_dir: Path = ENGINE_DIR, downloads: list = DOWNLOADS) -> Iterator[dict]:
    """Descarga y prepara el motor. Va informando: {"status", "percent"} y, al final, {"done": True}; si algo falla,
    {"error"}. Lo ya descargado no se repite y una descarga cortada sigue donde se quedó (archivo .part)."""
    if not _installing.acquire(blocking=False):
        yield {"error": "Ya se está descargando el motor de imágenes."}
        return
    try:
        total = sum(size for _, _, size in downloads)
        engine_dir.mkdir(parents=True, exist_ok=True)
        pending = [d for d in downloads if not _done(engine_dir, d)]
        need = sum(size - _part_size(engine_dir / rel) for rel, _, size in pending)
        free = shutil.disk_usage(engine_dir).free
        if need > free - 1e9:  # con 1 GB de margen
            yield {"error": f"No hay espacio: hacen falta {need / 1e9:.1f} GB y quedan {free / 1e9:.1f} GB libres."}
            return
        got, shown = total - sum(size for _, _, size in pending), -1
        for rel, url, size in pending:
            dest = engine_dir / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            for done_bytes in _download(url, dest, size):
                percent = int((got + done_bytes) * 100 / total)
                if percent != shown:  # solo cuando cambia: si no, miles de avisos
                    shown = percent
                    yield {"status": f"Descargando {dest.name}…", "percent": percent}
            got += size
            if dest.suffix == ".zip":  # el motor: se descomprime en su carpeta y el .zip sobra
                yield {"status": "Descomprimiendo el motor…"}
                with zipfile.ZipFile(dest) as z:
                    z.extractall(dest.parent)
                dest.unlink()
        yield {"done": True}
    except (OSError, zipfile.BadZipFile) as e:
        yield {"error": f"No se pudo descargar el motor de imágenes: {e}. Puedes volver a intentarlo: seguirá donde se quedó."}
    finally:
        _installing.release()


def remove(engine_dir: Path = ENGINE_DIR) -> None:
    """Borra el motor y sus modelos (libera unos DOWNLOAD_GB GB). Los retratos ya pintados de cada partida se quedan."""
    shutil.rmtree(engine_dir)


def _done(engine_dir: Path, item: tuple) -> bool:
    rel, _, size = item
    if rel.endswith(".zip"):
        return (engine_dir / rel).parent.joinpath(SERVER.name).exists()
    path = engine_dir / rel
    return path.exists() and path.stat().st_size == size


def _part_size(dest: Path) -> int:
    part = dest.with_name(dest.name + ".part")
    return part.stat().st_size if part.exists() else 0


def _download(url: str, dest: Path, size: int) -> Iterator[int]:
    """Descarga `url` en `dest` pasando por un .part (que se reanuda con Range). Va dando los bytes que lleva.
    Lanza OSError si no llega entero."""
    part = dest.with_name(dest.name + ".part")
    have = _part_size(dest)
    request = urllib.request.Request(url, headers={"User-Agent": "Fabula", **({"Range": f"bytes={have}-"} if have else {})})
    with urllib.request.urlopen(request, timeout=60) as response:
        if have and response.status != 206:  # el servidor no reanuda: se empieza de cero
            have = 0
        with part.open("ab" if have else "wb") as f:
            while chunk := response.read(CHUNK):
                f.write(chunk)
                have += len(chunk)
                yield have
    if have != size:
        raise OSError(f"{dest.name} ha llegado incompleto ({have} de {size} bytes)")
    part.replace(dest)


class ImageEngine:
    """`with ImageEngine() as url:` arranca sd-server y lo para al salir. En equipos con una tarjeta integrada y otra
    dedicada (Vulkan las ve las dos), se queda con la dedicada: con la integrada, cada retrato tardaría minutos."""

    def __init__(self):
        self.process: subprocess.Popen | None = None
        self.lines: list[str] = []

    def __enter__(self) -> str:
        devices = self._start(None)
        integrated_first = devices and "uma: 1" in devices[0][1]
        dedicated = next((index for index, info in devices if "uma: 0" in info), None)
        if integrated_first and dedicated is not None:  # se reinicia viendo solo la dedicada
            self.__exit__()
            self._start(dedicated)
        return f"http://127.0.0.1:{PORT}"

    def __exit__(self, *exc) -> None:
        if self.process and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(10)
            except subprocess.TimeoutExpired:
                self.process.kill()
        self.process = None

    def _start(self, device: str | None) -> list[tuple[str, str]]:
        """Arranca el servidor y espera a que escuche. Devuelve las tarjetas que ve: [(índice, descripción)]."""
        args = [str(SERVER), "--listen-port", str(PORT), "--cfg-scale", "1.0"]
        for flag, name in MODELS.items():
            args += [flag, str(ENGINE_DIR / "modelos" / name)]
        env = dict(os.environ) | ({"GGML_VK_VISIBLE_DEVICES": device} if device is not None else {})
        self.lines = []
        self.process = subprocess.Popen(args, cwd=SERVER.parent, env=env, stdout=subprocess.PIPE,
                                        stderr=subprocess.STDOUT, text=True, errors="replace",
                                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        ready = threading.Event()
        threading.Thread(target=self._read, args=(ready,), daemon=True).start()  # vaciar la salida: si no, se bloquea
        if not ready.wait(START_TIMEOUT):
            self.__exit__()
            raise OSError("el motor de imágenes no ha arrancado:\n" + "\n".join(self.lines[-5:]))
        self._wait_http()
        return [(m[1], m[2]) for line in self.lines if (m := re.search(r"ggml_vulkan: (\d+) = (.*)", line))]

    def _read(self, ready: threading.Event) -> None:
        for line in self.process.stdout:
            self.lines.append(line.rstrip())
            del self.lines[:-200]
            if "listening on" in line:
                ready.set()
        ready.set()  # se ha cerrado: que no espere en balde

    def _wait_http(self) -> None:
        for _ in range(50):
            if self.process.poll() is not None:
                raise OSError("el motor de imágenes se ha cerrado:\n" + "\n".join(self.lines[-5:]))
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{PORT}/sdapi/v1/sd-models", timeout=2)
                return
            except OSError:
                time.sleep(0.2)
        raise OSError("el motor de imágenes no responde")


def paint(jobs: list[tuple[Path, str, int]]) -> list[Path]:
    """Pinta una tanda de retratos: [(dónde guardarlo, prompt, semilla)]. Devuelve los que ha pintado."""
    from fabula.models.portraits import ImageClient, paint_each  # aquí: así importar este módulo no carga nada más
    with ImageEngine() as url:
        return paint_each(ImageClient(url).generate, jobs)
