"""Sube un episodio renderizado a su canal de YouTube y avisa por Telegram.

Uso: python scripts/upload.py <episode-id> en|es|pt   (out/<id>-<lang>.mp4 y out/<id>-<lang>.png)

Cada canal tiene su refresh token (el canal se elige al autorizar con scripts/autorizar_youtube.py): YT_REFRESH_EN y YT_REFRESH_ES,
con YT_CLIENT_ID y YT_CLIENT_SECRET del proyecto de Google Cloud del canal de finanzas.
Avisos (opcional): TELEGRAM_BOT_TOKEN y TELEGRAM_CHAT_ID.

Si existe out/<id>-<lang>-short.mp4 (el Short gancho, ShortV2), se sube despues del episodio como video privado
programado para publicarse ZIBU_SHORT_HORAS horas mas tarde (3 por defecto), con el enlace al episodio completo.
Un fallo del Short no afecta al episodio, que ya esta publicado: solo se avisa por Telegram.
"""
import json
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import requests
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaFileUpload

BASE = Path(__file__).resolve().parent.parent
YT_LANG = {"pt": "pt-BR"}
CHANNEL = {"en": "Zibu and Friends", "es": "Zibu y sus amigos", "pt": "Zibu e seus amigos"}
# Short gancho (ShortV2): se programa SHORT_HORAS despues del episodio, con el enlace al cuento completo
HASHTAG = {"en": "#ZibuAndFriends", "es": "#ZibuYSusAmigos", "pt": "#ZibuESeusAmigos"}
COMPLETO = {"en": "▶ Watch the full story", "es": "▶ Mira el cuento completo", "pt": "▶ Assista à história completa"}
SHORT_HORAS = float(os.getenv("ZIBU_SHORT_HORAS", "3"))


def limpiar_tags(tags: list[str], limite: int = 450) -> list[str]:
    """YouTube rechaza la subida entera si las etiquetas pasan de 500 caracteres en total (contando comas y las
    comillas de las que tienen espacios) o llevan < >: se quitan esos signos y se suman hasta ~450."""
    out, total = [], 0
    for tg in dict.fromkeys(tags):
        tg = str(tg).replace("<", "").replace(">", "").strip()
        coste = len(tg) + 1 + (2 if " " in tg else 0)
        if tg and len(tg) <= 30 and total + coste <= limite:
            out.append(tg)
            total += coste
    return out


def telegram(text: str) -> None:
    token, chat = os.getenv("TELEGRAM_BOT_TOKEN"), os.getenv("TELEGRAM_CHAT_ID")
    if token and chat:
        try:  # un fallo de red del aviso no debe tumbar la subida (9-dic: el Short EN no se subio por esto)
            requests.post(f"https://api.telegram.org/bot{token}/sendMessage", timeout=30,
                          data={"chat_id": chat, "text": text, "disable_web_page_preview": "true"})
        except requests.RequestException as e:
            print(f"   ! aviso de Telegram no enviado: {e}")


def youtube(lang: str):
    creds = Credentials(None, refresh_token=os.environ[f"YT_REFRESH_{lang.upper()}"],
                        client_id=os.environ["YT_CLIENT_ID"], client_secret=os.environ["YT_CLIENT_SECRET"],
                        token_uri="https://oauth2.googleapis.com/token",
                        scopes=["https://www.googleapis.com/auth/youtube.upload", "https://www.googleapis.com/auth/youtube"])
    return build("youtube", "v3", credentials=creds, cache_discovery=False)


def main(episode: str, lang: str) -> None:
    if not os.getenv(f"YT_REFRESH_{lang.upper()}"):  # canal aun sin autorizar: el video queda en los artefactos
        print(f"Sin YT_REFRESH_{lang.upper()}: no se sube a {CHANNEL[lang]} (autoriza con scripts/autorizar_youtube.py {lang})")
        return
    story = json.loads((BASE / "stories" / f"{episode}.json").read_text(encoding="utf-8"))
    meta = story["youtube"][lang]
    video, thumb = BASE / "out" / f"{episode}-{lang}.mp4", BASE / "out" / f"{episode}-{lang}.png"
    yt = youtube(lang)
    body = {
        "snippet": {"title": meta["title"][:100], "description": meta["description"][:4900],
                    "tags": limpiar_tags(meta.get("tags", [])), "categoryId": "1",  # Cine y animacion
                    "defaultLanguage": YT_LANG.get(lang, lang), "defaultAudioLanguage": YT_LANG.get(lang, lang)},
        # Contenido para ninos: obligatorio por COPPA (sin comentarios ni anuncios personalizados)
        "status": {"privacyStatus": "public", "selfDeclaredMadeForKids": True, "embeddable": True},
    }
    vid = subir(yt, body, video)
    try:
        yt.thumbnails().set(videoId=vid, media_body=MediaFileUpload(str(thumb), mimetype="image/png")).execute()
    except HttpError as e:  # sin verificar el canal por telefono YouTube no deja poner miniaturas
        print(f"   ! miniatura no subida: {e}")
    url = f"https://www.youtube.com/watch?v={vid}"
    print(f"Publicado en {CHANNEL[lang]}: {url}")
    telegram(f"🧸 Nuevo episodio en {CHANNEL[lang]}:\n{meta['title']}\n{url}")
    corto = BASE / "out" / f"{episode}-{lang}-short.mp4"
    if corto.exists() and story.get("short", {}).get("title", {}).get(lang):
        try:
            subir_short(yt, story, lang, corto, url)
        except Exception as e:  # el episodio ya esta publicado: el Short no debe tumbar el job
            print(f"   ! Short no subido: {e}")
            telegram(f"⚠️ Zibu: el Short de {episode} ({lang}) no se ha subido: {type(e).__name__}: {e}"[:3500])


def subir(yt, body: dict, video: Path) -> str:
    req = yt.videos().insert(part="snippet,status", body=body,
                             media_body=MediaFileUpload(str(video), mimetype="video/mp4", resumable=True,
                                                        chunksize=8 * 1024 * 1024))
    resp, intentos = None, 0
    while resp is None:
        try:
            status, resp = req.next_chunk()
            if status:
                print(f"   subiendo {video.name}: {int(status.progress() * 100)}%")
        except HttpError as e:
            if e.resp.status not in (500, 502, 503, 504) or intentos >= 5:
                raise
            intentos += 1
            time.sleep(2 ** intentos)
    return resp["id"]


def subir_short(yt, story: dict, lang: str, video: Path, url_completo: str, horas: float = SHORT_HORAS) -> None:
    """Short gancho: privado y programado (publishAt) unas horas despues del episodio, con el enlace al completo.
    Con horas=0 se publica en el momento."""
    sh, meta = story["short"], story["youtube"][lang]
    cuando = datetime.now(timezone.utc).replace(microsecond=0) + timedelta(hours=horas)
    titulo = sh["title"][lang][:100]
    body = {
        "snippet": {"title": titulo,
                    "description": f"{titulo}\n\n{COMPLETO[lang]}: {url_completo}\n\n#Shorts {HASHTAG[lang]}"[:4900],
                    "tags": limpiar_tags(["shorts"] + meta.get("tags", [])), "categoryId": "1",
                    "defaultLanguage": YT_LANG.get(lang, lang), "defaultAudioLanguage": YT_LANG.get(lang, lang)},
        "status": {"privacyStatus": "private", "publishAt": cuando.isoformat().replace("+00:00", "Z"),
                   "selfDeclaredMadeForKids": True, "embeddable": True} if horas > 0 else
                  {"privacyStatus": "public", "selfDeclaredMadeForKids": True, "embeddable": True},
    }
    vid = subir(yt, body, video)
    if horas <= 0:
        print(f"Short publicado en {CHANNEL[lang]}: https://youtube.com/shorts/{vid}")
        telegram(f"🎬 Short publicado en {CHANNEL[lang]}:\n{titulo}\nhttps://youtube.com/shorts/{vid}")
        return
    hora = cuando.astimezone(ZoneInfo("Europe/Madrid")).strftime("%H:%M")
    print(f"Short programado en {CHANNEL[lang]} para las {hora} (Espana): https://youtube.com/shorts/{vid}")
    telegram(f"🎬 Short programado en {CHANNEL[lang]} para las {hora}:\n{titulo}\nhttps://youtube.com/shorts/{vid}")


def solo_short(episode: str, lang: str) -> None:
    """Sube ya (publico) el Short de un episodio que ya esta publicado (short.yml): el enlace al completo es el video
    del canal con el mismo titulo; si no aparece (en pt el titulo se traduce de nuevo), el ultimo subido."""
    story = json.loads((BASE / "stories" / f"{episode}.json").read_text(encoding="utf-8"))
    video = BASE / "out" / f"{episode}-{lang}-short.mp4"
    yt = youtube(lang)
    uploads = yt.channels().list(part="contentDetails", mine=True).execute()["items"][0]["contentDetails"][
        "relatedPlaylists"]["uploads"]
    items = yt.playlistItems().list(part="snippet", playlistId=uploads, maxResults=15).execute()["items"]
    titulo = story["youtube"][lang]["title"][:100]
    largo = next((i for i in items if i["snippet"]["title"] == titulo), None) or next(
        i for i in items if "#Shorts" not in i["snippet"].get("description", ""))
    url = f"https://www.youtube.com/watch?v={largo['snippet']['resourceId']['videoId']}"
    print(f"Episodio completo: {largo['snippet']['title']} -> {url}")
    subir_short(yt, story, lang, video, url, horas=0)


if __name__ == "__main__":
    try:
        if "--solo-short" in sys.argv:
            solo_short(sys.argv[1], sys.argv[2])
            sys.exit(0)
        main(sys.argv[1], sys.argv[2])
    except Exception as e:
        telegram(f"⚠️ Zibu: fallo subiendo {sys.argv[1]} ({sys.argv[2]}): {type(e).__name__}: {e}"[:3500])
        raise
