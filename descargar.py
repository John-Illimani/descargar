from pathlib import Path
import yt_dlp


def descargar_video(url: str, carpeta_salida: str = "descargas") -> None:
    destino = Path(carpeta_salida)
    destino.mkdir(parents=True, exist_ok=True)

    opciones = {
        "format": "bestvideo+bestaudio/best",
        "outtmpl": str(destino / "%(title)s-%(id)s.%(ext)s"),
        "merge_output_format": "mp4",
        "noplaylist": True,
        "retries": 3,
        "http_headers": {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/131.0.0.0 Safari/537.36"
            ),
            "Referer": "https://es.pornhub.com/",
        },
        # Descomenta la siguiente línea si necesitas usar la sesión de Chrome
        # "cookiesfrombrowser": ("chrome",),
    }

    try:
        with yt_dlp.YoutubeDL(opciones) as ydl:
            info = ydl.extract_info(url, download=False)
            titulo = info.get("title", "video") if info else "video"
            print(f"Iniciando descarga: {titulo}")
            ydl.download([url])
        print(f"Listo. Guardado en: {destino.resolve()}")
    except yt_dlp.utils.DownloadError as e:
        print(f"Error de descarga: {e}")
    except Exception as e:
        print(f"Ocurrió un error inesperado: {e}")


if __name__ == "__main__":
    URL_OBJETIVO = "https://es.pornhub.com/view_video.php?viewkey=68b8811c75349"
    descargar_video(URL_OBJETIVO)