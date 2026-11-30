from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import os
import signal
import socket
import threading
import time
import uuid
from flask import Flask, jsonify, render_template, request
import yt_dlp

app = Flask(__name__)

# Guarda directo en la carpeta Descargas del celular si existe, o en ./descargas
RUTA_ANDROID = Path("/storage/emulated/0/Download/MediaGlass")
CARPETA_DESCARGAS = RUTA_ANDROID if Path("/storage/emulated/0/Download").exists() else Path("descargas")

executor = ThreadPoolExecutor(max_workers=5)
tareas: dict[str, dict] = {}
cancelados: set[str] = set()
tareas_lock = threading.Lock()


class DescargaCanceladaError(Exception):
    pass


OPCIONES_FORMATO = {
    "mp4_1080": {
        "etiqueta": "MP4 1080p",
        "formato": "bestvideo[height<=1080][ext=mp4]+bestaudio[ext=m4a]/bestvideo[height<=1080]+bestaudio/best[height<=1080]/best",
        "merge": "mp4",
        "postprocessors": [],
    },
    "mp4_720": {
        "etiqueta": "MP4 720p",
        "formato": "bestvideo[height<=720][ext=mp4]+bestaudio[ext=m4a]/bestvideo[height<=720]+bestaudio/best[height<=720]/best",
        "merge": "mp4",
        "postprocessors": [],
    },
    "mp4_480": {
        "etiqueta": "MP4 480p",
        "formato": "bestvideo[height<=480][ext=mp4]+bestaudio[ext=m4a]/bestvideo[height<=480]+bestaudio/best[height<=480]/best",
        "merge": "mp4",
        "postprocessors": [],
    },
    "mp4_360": {
        "etiqueta": "MP4 360p",
        "formato": "bestvideo[height<=360][ext=mp4]+bestaudio[ext=m4a]/bestvideo[height<=360]+bestaudio/best[height<=360]/best",
        "merge": "mp4",
        "postprocessors": [],
    },
    "webm_best": {
        "etiqueta": "WEBM HD",
        "formato": "bestvideo[ext=webm]+bestaudio[ext=webm]/bestvideo+bestaudio/best",
        "merge": "webm",
        "postprocessors": [],
    },
    "audio_mp3": {
        "etiqueta": "Audio MP3",
        "formato": "bestaudio/best",
        "merge": None,
        "postprocessors": [
            {
                "key": "FFmpegExtractAudio",
                "preferredcodec": "mp3",
                "preferredquality": "192",
            }
        ],
    },
}


def formatear_duracion(segundos: int | float | None) -> str:
    if not segundos:
        return ""
    total = int(segundos)
    horas = total // 3600
    minutos = (total % 3600) // 60
    segs = total % 60
    if horas > 0:
        return f"{horas}:{minutos:02d}:{segs:02d}"
    return f"{minutos}:{segs:02d}"


def esta_cancelada(task_id: str) -> bool:
    with tareas_lock:
        return task_id in cancelados


def actualizar_tarea(task_id: str, **campos) -> None:
    with tareas_lock:
        if task_id in tareas:
            tareas[task_id].update(campos)


def proceso_descarga(task_id: str, url: str, opcion_key: str, meta_previa: dict | None = None) -> None:
    if esta_cancelada(task_id):
        actualizar_tarea(task_id, estado="cancelado", detalle="Descarga cancelada")
        return

    destino = CARPETA_DESCARGAS
    destino.mkdir(parents=True, exist_ok=True)
    cfg = OPCIONES_FORMATO.get(opcion_key, OPCIONES_FORMATO["mp4_720"])

    def hook_progreso(d: dict) -> None:
        if esta_cancelada(task_id):
            raise DescargaCanceladaError("Cancelado por el usuario")

        estado = d.get("status")
        if estado == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            descargado = d.get("downloaded_bytes") or 0
            pct = round((descargado / total) * 100, 1) if total > 0 else 0.0
            velocidad = d.get("speed")
            vel_txt = f" · {velocidad / (1024 * 1024):.1f} MB/s" if velocidad else ""
            actualizar_tarea(
                task_id,
                estado="descargando",
                porcentaje=min(pct, 99.9),
                detalle=f"{cfg['etiqueta']}{vel_txt}",
            )
        elif estado == "finished":
            actualizar_tarea(
                task_id,
                estado="procesando",
                porcentaje=99.5,
                detalle=f"Procesando ({cfg['etiqueta']})...",
            )

    opciones = {
        "format": cfg["formato"],
        "outtmpl": str(destino / "%(title).120s-%(id)s.%(ext)s"),
        "noplaylist": True,
        "retries": 3,
        "quiet": True,
        "no_warnings": True,
        "progress_hooks": [hook_progreso],
        "http_headers": {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/131.0.0.0 Safari/537.36"
            ),
        },
    }

    if cfg["merge"]:
        opciones["merge_output_format"] = cfg["merge"]
    if cfg["postprocessors"]:
        opciones["postprocessors"] = cfg["postprocessors"]

    try:
        titulo = (meta_previa or {}).get("titulo") or url
        miniatura = (meta_previa or {}).get("miniatura") or ""
        duracion = (meta_previa or {}).get("duracion") or ""

        if not meta_previa or not meta_previa.get("titulo"):
            actualizar_tarea(task_id, estado="analizando", detalle="Leyendo video...")
            with yt_dlp.YoutubeDL({"quiet": True, "no_warnings": True, "noplaylist": True}) as ydl_info:
                info = ydl_info.extract_info(url, download=False)
                if esta_cancelada(task_id):
                    raise DescargaCanceladaError("Cancelado por el usuario")
                titulo = (info.get("title") or "Video sin título") if info else "Video"
                miniatura = (info.get("thumbnail") or "") if info else ""
                if not miniatura and info and info.get("thumbnails"):
                    miniatura = info["thumbnails"][-1].get("url", "")
                duracion = formatear_duracion(info.get("duration") if info else None)

        if esta_cancelada(task_id):
            raise DescargaCanceladaError("Cancelado por el usuario")

        actualizar_tarea(
            task_id,
            titulo=titulo,
            miniatura=miniatura,
            duracion=duracion,
            estado="descargando",
            detalle=f"Iniciando {cfg['etiqueta']}...",
        )

        with yt_dlp.YoutubeDL(opciones) as ydl:
            ydl.download([url])

        if esta_cancelada(task_id):
            raise DescargaCanceladaError("Cancelado por el usuario")

        actualizar_tarea(
            task_id,
            estado="completado",
            porcentaje=100,
            detalle=f"Guardado ({cfg['etiqueta']})",
        )
    except DescargaCanceladaError:
        actualizar_tarea(
            task_id,
            estado="cancelado",
            detalle="Descarga cancelada",
        )
    except yt_dlp.utils.DownloadError as e:
        if esta_cancelada(task_id):
            actualizar_tarea(task_id, estado="cancelado", detalle="Descarga cancelada")
        else:
            actualizar_tarea(task_id, estado="error", detalle=f"Error: {str(e)[:110]}")
    except Exception as e:
        if esta_cancelada(task_id):
            actualizar_tarea(task_id, estado="cancelado", detalle="Descarga cancelada")
        else:
            actualizar_tarea(task_id, estado="error", detalle=f"Error inesperado: {str(e)[:110]}")


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/analizar", methods=["POST"])
def api_analizar():
    data = request.get_json(silent=True) or {}
    url = (data.get("url") or "").strip()
    if not url:
        return jsonify({"ok": False, "error": "Ingresa un enlace válido."}), 400

    try:
        with yt_dlp.YoutubeDL({"quiet": True, "no_warnings": True, "noplaylist": True}) as ydl:
            info = ydl.extract_info(url, download=False)
            if not info:
                return jsonify({"ok": False, "error": "No se pudo leer el enlace."}), 400

            titulo = info.get("title") or "Video sin título"
            miniatura = info.get("thumbnail") or ""
            if not miniatura and info.get("thumbnails"):
                miniatura = info["thumbnails"][-1].get("url", "")
            duracion = formatear_duracion(info.get("duration"))
            canal = info.get("uploader") or info.get("channel") or "Enlace directo"

            formatos_raw = info.get("formats") or []
            alturas = sorted(
                {
                    f.get("height")
                    for f in formatos_raw
                    if f.get("height") and f.get("vcodec") != "none"
                },
                reverse=True,
            )

            opciones_disponibles = [
                {"key": "mp4_1080", "label": "MP4 1080p", "badge": "Full HD"},
                {"key": "mp4_720", "label": "MP4 720p", "badge": "HD"},
                {"key": "mp4_480", "label": "MP4 480p", "badge": "SD"},
                {"key": "mp4_360", "label": "MP4 360p", "badge": "Ligero"},
                {"key": "webm_best", "label": "WEBM HD", "badge": "Video"},
                {"key": "audio_mp3", "label": "Audio MP3", "badge": "192 kbps"},
            ]

            if alturas:
                max_h = alturas[0]
                opciones_disponibles = [
                    op
                    for op in opciones_disponibles
                    if op["key"] in {"audio_mp3", "webm_best"}
                    or int(op["key"].split("_")[1]) <= max(max_h, 480)
                ]

            return jsonify(
                {
                    "ok": True,
                    "meta": {
                        "url": url,
                        "titulo": titulo,
                        "miniatura": miniatura,
                        "duracion": duracion,
                        "canal": canal,
                        "opciones": opciones_disponibles,
                    },
                }
            )
    except yt_dlp.utils.DownloadError as e:
        return jsonify({"ok": False, "error": f"No se pudo analizar el video: {str(e)[:120]}"}), 400
    except Exception as e:
        return jsonify({"ok": False, "error": f"Error al analizar: {str(e)[:120]}"}), 500


@app.route("/api/descargar", methods=["POST"])
def api_descargar():
    data = request.get_json(silent=True) or {}
    url = (data.get("url") or "").strip()
    opcion = (data.get("opcion") or "mp4_720").strip()
    meta = data.get("meta") if isinstance(data.get("meta"), dict) else {}

    if not url:
        return jsonify({"ok": False, "error": "Falta el enlace."}), 400

    task_id = uuid.uuid4().hex[:10]
    cfg = OPCIONES_FORMATO.get(opcion, OPCIONES_FORMATO["mp4_720"])

    tarea = {
        "id": task_id,
        "url": url,
        "titulo": meta.get("titulo") or url,
        "miniatura": meta.get("miniatura") or "",
        "duracion": meta.get("duracion") or "",
        "opcion": opcion,
        "estado": "en_cola",
        "porcentaje": 0,
        "detalle": f"En cola ({cfg['etiqueta']})...",
    }

    with tareas_lock:
        tareas[task_id] = tarea

    executor.submit(proceso_descarga, task_id, url, opcion, meta)
    return jsonify({"ok": True, "id": task_id})


@app.route("/api/cancelar/<task_id>", methods=["POST"])
def api_cancelar(task_id: str):
    with tareas_lock:
        cancelados.add(task_id)
        if task_id in tareas and tareas[task_id]["estado"] not in {"completado", "error"}:
            tareas[task_id]["estado"] = "cancelado"
            tareas[task_id]["detalle"] = "Cancelando descarga..."
    return jsonify({"ok": True})


@app.route("/api/estado", methods=["GET"])
def api_estado():
    with tareas_lock:
        lista = list(reversed(list(tareas.values())))
    return jsonify({"ok": True, "tareas": lista})


@app.route("/api/limpiar", methods=["POST"])
def api_limpiar():
    with tareas_lock:
        activas = {
            k: v
            for k, v in tareas.items()
            if v["estado"] not in {"completado", "error", "cancelado"}
        }
        tareas.clear()
        tareas.update(activas)
    return jsonify({"ok": True})


@app.route("/api/apagar", methods=["POST"])
def api_apagar():
    def _matar_proceso():
        time.sleep(0.4)
        os.kill(os.getpid(), signal.SIGTERM)

    threading.Thread(target=_matar_proceso, daemon=True).start()
    return jsonify({"ok": True})


def obtener_ip_local() -> str:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"


if __name__ == "__main__":
    puerto = 5000
    print(f"Local celular: http://127.0.0.1:{puerto}")
    print(f"Red Wi-Fi:     http://{obtener_ip_local()}:{puerto}")
    app.run(host="0.0.0.0", port=puerto, debug=False)