"""Prepara un episodio para Remotion: voces (Kokoro), musica, efectos y timeline.

Uso: python scripts/build_episode.py stories/ep001-lost-star.json en|es|pt [--short]

Salida en public/ep/<id>/<lang>/: una pista .wav por frase, musica.wav y timeline.json
(escenas con sus fotogramas de inicio y fin, frases, movimientos, textos y efectos).
Con --short prepara el Short gancho del guion (clave "short", scripts/make_short.py): short_*.wav y short.json,
con la escena final en la que Zibu hace la pregunta y pide ver el cuento completo y suscribirse.
"""
import json
import os
import sys
import time
import wave
from pathlib import Path

import numpy as np
import requests
from kokoro_onnx import Kokoro

BASE = Path(__file__).resolve().parent.parent
FPS = 30
SR = 24000            # Kokoro genera a 24 kHz; la musica y los efectos tambien
GAP = 0.8             # silencio entre frases (s): ritmo pausado, para ninos pequenos
SCENE_LEAD = 0.9      # antes de la primera frase de cada escena
SCENE_TAIL = 0.7      # despues de la ultima
MIN_MOVE = 1.6        # un desplazamiento dura al menos esto aunque la frase sea corta
BPM = 112             # musica; la cancion va a compas
BEAT = 60 / BPM
BAR = 4 * BEAT        # en la cancion cada verso ocupa 2 compases (empieza siempre en un compas)

# Voz de cada personaje: (voz de Kokoro, velocidad, subida de tono en semitonos)
VOICES = {
    "en": {"narrator": ("af_bella", 0.92, 0), "zibu": ("am_puck", 1.0, 4),
           "lila": ("af_sky", 1.0, 3), "star": ("af_heart", 1.0, 6)},
    "es": {"narrator": ("ef_dora", 0.92, 0), "zibu": ("ef_dora", 1.0, 5),
           "lila": ("ef_dora", 1.06, 2), "star": ("ef_dora", 1.0, 8)},
    # portugues de Brasil: Kokoro solo tiene pf_dora, pm_alex y pm_santa
    "pt": {"narrator": ("pf_dora", 0.92, 0), "zibu": ("pf_dora", 1.0, 5),
           "lila": ("pf_dora", 1.06, 2), "star": ("pf_dora", 1.0, 8)},
}
# Voz del invitado segun su especie: {idioma: (voz, velocidad, semitonos)}
GUEST_VOICES = {
    "star": {"en": ("af_heart", 1.0, 6), "es": ("ef_dora", 1.0, 8)},
    "puppy": {"en": ("am_echo", 1.02, 4), "es": ("em_alex", 1.02, 5)},
    "kitten": {"en": ("af_nicole", 1.0, 5), "es": ("ef_dora", 1.04, 7)},
    "bear": {"en": ("am_michael", 0.95, 1), "es": ("em_alex", 0.95, 1)},
    "duckling": {"en": ("af_jessica", 1.05, 6), "es": ("ef_dora", 1.06, 9)},
    "frog": {"en": ("am_fenrir", 1.0, 3), "es": ("em_alex", 1.0, 4)},
    "piglet": {"en": ("af_kore", 1.0, 4), "es": ("ef_dora", 1.0, 6)},
    "owl": {"en": ("bm_george", 0.92, 0), "es": ("em_alex", 0.92, -1)},
    "mouse": {"en": ("af_sky", 1.08, 7), "es": ("ef_dora", 1.1, 10)},
    "elephant": {"en": ("am_michael", 0.97, 2), "es": ("em_alex", 0.97, 2)},
    "giraffe": {"en": ("af_nicole", 1.02, 5), "es": ("ef_dora", 1.02, 6)},
    "panda": {"en": ("am_michael", 1.0, 3), "es": ("em_alex", 1.0, 3)},
    "penguin": {"en": ("af_jessica", 1.06, 7), "es": ("ef_dora", 1.06, 8)},
    "lion": {"en": ("am_fenrir", 0.96, 1), "es": ("em_alex", 0.96, 1)},
    "fox": {"en": ("af_kore", 1.04, 5), "es": ("ef_dora", 1.04, 5)},
    "turtle": {"en": ("bm_george", 0.9, 2), "es": ("em_alex", 0.9, 2)},
    "hedgehog": {"en": ("af_sky", 1.06, 8), "es": ("ef_dora", 1.08, 9)},
    "unicorn": {"en": ("af_nicole", 1.04, 7), "es": ("ef_dora", 1.04, 8)},
    "hippo": {"en": ("am_michael", 0.94, 0), "es": ("em_alex", 0.94, 0)},
    "monkey": {"en": ("am_echo", 1.08, 6), "es": ("em_alex", 1.08, 6)},
    "dinosaur": {"en": ("am_fenrir", 1.02, 4), "es": ("em_alex", 1.02, 4)},
}
GUEST_PT = {"puppy": ("pm_alex", 1.02, 5), "bear": ("pm_santa", 0.95, 1), "frog": ("pm_alex", 1.0, 4),
            "owl": ("pm_santa", 0.92, 0), "star": ("pf_dora", 1.0, 8), "kitten": ("pf_dora", 1.04, 7),
            "duckling": ("pf_dora", 1.06, 9), "piglet": ("pf_dora", 1.0, 6), "mouse": ("pf_dora", 1.1, 10),
            "elephant": ("pm_santa", 0.97, 2), "giraffe": ("pf_dora", 1.02, 6),
            "panda": ("pm_alex", 1.0, 3), "penguin": ("pf_dora", 1.06, 8), "lion": ("pm_santa", 0.96, 1), "fox": ("pf_dora", 1.04, 5), "turtle": ("pm_santa", 0.9, 2), "hedgehog": ("pf_dora", 1.08, 9), "unicorn": ("pf_dora", 1.04, 8), "hippo": ("pm_santa", 0.94, 0), "monkey": ("pm_alex", 1.08, 6), "dinosaur": ("pm_alex", 1.02, 4)}
for _esp, _voz in GUEST_PT.items():
    GUEST_VOICES[_esp]["pt"] = _voz
LANG_CODE = {"en": "en-us", "es": "es", "pt": "pt-br"}
LANGS = ("en", "es", "pt")
# Arranque (2026-11-23): en YouTube Analytics la mitad de los ninos se iba entre los segundos 6 y 24, justo mientras
# sonaba la sintonia de 15 s tras el gancho. Ahora el titulo dura TITLE_SECS con un destello y la historia empieza ya.
# ZIBU_INTRO=full vuelve a la sintonia completa.
FULL_INTRO = os.getenv("ZIBU_INTRO", "").lower() == "full"
TITLE_SECS = 3.2
# 2026-12-30: SIN cartel de titulo por defecto. La mitad del publico se iba hacia el segundo 30; del gancho se pasa
# directamente a la historia, sin corte. ZIBU_TITULO=1 lo recupera (los recopilatorios lo usan para separar cuentos).
CON_TITULO = os.getenv("ZIBU_TITULO", "") == "1" or FULL_INTRO
MIN_TOTAL = 8 * 60 + 5   # YouTube permite anuncios a mitad del video desde 8 min
MAX_PAD = 75             # lo que se puede alargar la fiesta final para llegar al minimo


def cancion(nombre: str, lang: str) -> dict | None:
    """Cancion fija de Zibu (public/songs, scripts/make_songs.py): {src, dur} o None si no existe."""
    ruta = BASE / "public" / "songs" / f"{nombre}-{lang}.mp3"
    if not ruta.exists():
        return None
    from mutagen.mp3 import MP3
    return {"src": f"songs/{ruta.name}", "dur": MP3(ruta).info.length}


def subir_tono(x: np.ndarray, semitonos: float) -> np.ndarray:
    if not semitonos:
        return x
    idx = np.arange(0, len(x) - 1, 2 ** (semitonos / 12))
    return np.interp(idx, np.arange(len(x)), x).astype(np.float32)


def recortar(x: np.ndarray, umbral: float = 0.01) -> np.ndarray:
    """Quita el silencio del principio y del final (deja 50 ms)."""
    voz = np.where(np.abs(x) > umbral)[0]
    if not len(voz):
        return x
    pad = int(SR * 0.05)
    return x[max(0, voz[0] - pad):voz[-1] + pad]


def guardar_wav(ruta: Path, x: np.ndarray) -> None:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(ruta), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes((np.clip(x, -1, 1) * 32767).astype("<i2").tobytes())


# ---------------------------------------------------------------------------
# Musica y efectos (sintetizados: sin derechos de terceros)
# ---------------------------------------------------------------------------
def nota(freq: float, dur: float, vol: float, forma: str = "tri") -> np.ndarray:
    t = np.arange(int(SR * dur)) / SR
    w = 2 * np.abs(2 * ((t * freq) % 1) - 1) - 1 if forma == "tri" else np.sin(2 * np.pi * freq * t)
    return w * np.minimum(1, t / 0.01) * np.exp(-3.2 * t / dur) * vol


def hz(n: int) -> float:
    return 440 * 2 ** ((n - 69) / 12)


CALMA = [72, -1, 76, -1, 79, -1, 76, -1, 74, -1, 77, -1, 76, -1, 72, -1,
         69, -1, 72, -1, 76, -1, 74, -1, 72, -1, 71, -1, 72, -1, -1, -1]
ALEGRE = [72, 76, 79, 76, 74, 76, 72, -1, 74, 77, 81, 79, 76, 74, 72, -1,
          72, 76, 79, 84, 81, 79, 76, -1, 74, 76, 74, 72, 67, 69, 72, -1]
BAJO = [48, 48, 53, 53, 55, 55, 48, 48]


def tramo_musical(segundos: float, melodia: list[int], vol: float) -> np.ndarray:
    pista = np.zeros(int(SR * (segundos + 2)))
    paso = BEAT / 2
    i = 0
    while i * paso < segundos:
        ini = int(i * paso * SR)
        n = melodia[i % len(melodia)]
        if n > 0:
            s = nota(hz(n), paso * 2.2, 0.10 * vol)
            pista[ini:ini + len(s)] += s[:len(pista) - ini]
        if i % 4 == 0:
            b = nota(hz(BAJO[(i // 4) % len(BAJO)]), BEAT * 2, 0.11 * vol, "sin")
            pista[ini:ini + len(b)] += b[:len(pista) - ini]
        if melodia is ALEGRE and i % 2 == 0:  # palmada suave en la cancion
            t = np.arange(int(SR * 0.05)) / SR
            c = np.random.default_rng(i).uniform(-1, 1, len(t)) * np.exp(-60 * t) * 0.05
            pista[ini:ini + len(c)] += c[:len(pista) - ini]
        i += 1
    return pista[:int(SR * segundos)]


def efectos() -> dict[str, np.ndarray]:
    t = np.arange(int(SR * 0.16)) / SR
    pop = np.sin(2 * np.pi * np.cumsum(500 + 1400 * t / t[-1]) / SR) * np.exp(-22 * t) * 0.5
    brillo = np.concatenate([nota(hz(n), 0.12, 0.2, "sin") for n in (84, 88, 91)] + [nota(hz(96), 0.6, 0.2, "sin")])
    t2 = np.arange(int(SR * 0.7)) / SR
    fiu = np.sin(2 * np.pi * np.cumsum(1800 - 1500 * t2 / t2[-1]) / SR) * np.exp(-3 * t2) * 0.25
    return {"pop": pop, "brillo": brillo, "fiu": fiu}


# ---------------------------------------------------------------------------
# Episodio
# ---------------------------------------------------------------------------
# ---------------------------------------------------------------------------
# ElevenLabs (solo espanol, mientras queden creditos): voces predeterminadas, una por personaje
# ---------------------------------------------------------------------------
ELEVEN_MODEL = "eleven_multilingual_v2"
# (voice_id, subida de tono en semitonos); voces predeterminadas de ElevenLabs, disponibles en todas las cuentas
ELEVEN_VOICES = {
    "narrator": ("XrExE9yKIg1WjnnlVkGX", 0),   # Matilda: calida, cuentacuentos
    "zibu": ("TX3LPaxmHKxFdv7VOQHJ", 3),       # Liam, mas agudo: monstruito alegre
    "lila": ("cgSgspJ2msm6clMCkdW9", 2),       # Jessica: conejita dulce
}
ELEVEN_GUEST = {"owl": ("JBFqnCBsd6RMkjVDRZzb", 0), "bear": ("JBFqnCBsd6RMkjVDRZzb", 2),
                "elephant": ("JBFqnCBsd6RMkjVDRZzb", 3)}  # George: voz mayor
ELEVEN_GUEST_DEFAULT = ("FGY2WhTYpPnrIDTdsKH5", 4)                                      # Laura, aguda


class ElevenAgotado(Exception):
    """ElevenLabs sin creditos (o caido): el episodio se rehace entero con Kokoro, sin mezclar voces."""


def eleven_key() -> str | None:
    key = os.getenv("ELEVENLABS_API_KEY")
    env = BASE / ".env"
    if not key and env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            if line.startswith("ELEVENLABS_API_KEY="):
                key = line.split("=", 1)[1].strip().strip('"')
    return key or None


def tts_eleven(key: str, voice_id: str, texto: str) -> np.ndarray:
    for intento in range(3):
        try:
            r = requests.post(f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id}?output_format=pcm_24000",
                              headers={"xi-api-key": key}, timeout=120,
                              json={"text": texto, "model_id": ELEVEN_MODEL,
                                    "voice_settings": {"stability": 0.4, "similarity_boost": 0.75, "style": 0.45}})
        except requests.RequestException:
            continue
        if r.status_code == 200:
            return np.frombuffer(r.content, dtype="<i2").astype(np.float32) / 32768
        if r.status_code in (401, 402, 403) or "quota" in r.text.lower():
            raise ElevenAgotado(f"HTTP {r.status_code}: {r.text[:200]}")
        if r.status_code == 429 or r.status_code >= 500:
            time.sleep(5 * (intento + 1))
            continue
        raise ElevenAgotado(f"HTTP {r.status_code}: {r.text[:200]}")
    raise ElevenAgotado("ElevenLabs no responde")


# Antes de la despedida, Zibu pide a los padres que se suscriban y una mano pulsa el boton (Subscribe.tsx).
# Motivo (2026-12-06): ~1 suscriptor por cada 10 h vistas; muchos ninos lo ven en la tele y nadie pulsa nada.
SUSCRIBIR = os.getenv("ZIBU_SUSCRIBIR", "1") != "0"


def suscribir(ultima: dict) -> dict:
    return {"id": "subscribe", "type": "subscribe", "bg": ultima["bg"], "time": ultima["time"], "cast": ultima["cast"],
            "props": [], "lines": [{
                "who": "zibu", "mood": "happy", "action": "jump",
                "en": "Do you love Zibu's stories? Ask a grown-up to subscribe! There's a new story every day!",
                "es": "¿Te gustan los cuentos de Zibu? ¡Pídele a papá o a mamá que se suscriban! ¡Hay un cuento nuevo cada día!",
                "pt": "Você gosta das histórias do Zibu? Peça para o papai ou a mamãe se inscrever! Tem história nova todo dia!"}]}


# Short gancho: ritmo mas rapido que el episodio (en el feed se pasa de video en un segundo) y cierre fijo
SHORT_GAP, SHORT_LEAD, SHORT_TAIL = 0.4, 0.35, 0.5
SHORT_CTA = {"en": "Watch the full story on our channel! And subscribe!",
             "es": "¡Mira el cuento completo en nuestro canal! ¡Y suscríbete!",
             "pt": "Assista à história completa no nosso canal! E se inscreva!"}


def cierre_short(story: dict) -> dict:
    """Escena final del Short: Zibu lanza la pregunta que responde el episodio y pide verlo y suscribirse (boton)."""
    ultima = story["short"]["scenes"][-1]
    cast = ultima["cast"] if any(c["who"] == "zibu" for c in ultima["cast"]) else [{"who": "zibu", "x": 0.5}]
    return {"id": "short-cta", "type": "subscribe", "bg": ultima["bg"], "time": ultima["time"], "cast": cast,
            "props": [], "lines": [
                {"who": "zibu", "mood": "surprised", "action": "jump"} | story["short"]["question"],
                {"who": "zibu", "mood": "happy", "action": "bigjump"} | SHORT_CTA]}


def main(story_path: str, lang: str, motor: str = "kokoro", short: bool = False) -> None:
    story = json.loads(Path(story_path).read_text(encoding="utf-8"))
    out = BASE / "public" / "ep" / story["id"] / lang
    pre = "short_" if short else ""
    gap, lead, tail = (SHORT_GAP, SHORT_LEAD, SHORT_TAIL) if short else (GAP, SCENE_LEAD, SCENE_TAIL)
    k = Kokoro(str(BASE / "models" / "kokoro-v1.0.onnx"), str(BASE / "models" / "voices-v1.0.bin"))
    guest = story["guest"].get("species") or story["guest"]["id"]
    voces = dict(VOICES[lang], guest=GUEST_VOICES[guest][lang], star=GUEST_VOICES[guest][lang])
    eleven = dict(ELEVEN_VOICES, guest=ELEVEN_GUEST.get(guest, ELEVEN_GUEST_DEFAULT),
                  star=ELEVEN_GUEST.get(guest, ELEVEN_GUEST_DEFAULT))
    key = eleven_key() if motor == "eleven" else None
    print(f"   . voces: {'ElevenLabs' if key else 'Kokoro'} ({lang})")

    def tts(who: str, texto: str) -> np.ndarray:
        if key:
            voice_id, tono = eleven[who]
            return recortar(subir_tono(tts_eleven(key, voice_id, texto), tono))
        voz, speed, tono = voces[who]
        audio, _ = k.create(texto, voice=voz, speed=speed / 2 ** (tono / 12), lang=LANG_CODE[lang])
        return recortar(subir_tono(audio, tono))

    t = 0.0
    scenes, sfx, musica_tramos = [], [], []
    amigos = cancion("friends", lang)
    escenas = list(story["short"]["scenes"]) + [cierre_short(story)] if short else list(story["scenes"])
    if SUSCRIBIR and not short:   # justo antes de la fiesta final (que ya acaba con "Bye-bye!"); si no hay fiesta, al final
        i = next((j for j, x in enumerate(escenas) if x.get("type") == "dance"), len(escenas))
        escenas.insert(i, suscribir(escenas[min(i, len(escenas) - 1)]))
    if not CON_TITULO and not short:
        escenas = [x for x in escenas if x.get("type") != "title"]
    for si, sc in enumerate(escenas):
        start = t
        if sc.get("type") == "song" and amigos:
            # La letra que escribe Gemini solo se podria leer, no cantar: en su lugar Zibu presenta la cancion fija
            # (cantada de verdad, scripts/make_songs.py) y todos bailan mientras suena. Tipo "sing": sin letra en pantalla.
            sc = {k2: v for k2, v in sc.items() if k2 not in ("lines", "props")} | {"type": "sing", "lines": [
                {"who": "zibu", "mood": "happy", "action": "jump",
                 "en": "Let's sing our friendship song! Sing with us!",
                 "es": "¡Vamos a cantar nuestra canción de amigos! ¡Canta con nosotros!",
                 "pt": "Vamos cantar a nossa música da amizade! Cante com a gente!"}]}
        song = sc.get("type") == "song"
        # el gancho y el titulo entran rapido: los primeros segundos deciden si el nino se queda
        rapido = si == 0 or sc.get("type") == "title" or (si == 1 and escenas[0].get("type") == "hook")
        t += 2 * BAR if song else (0.3 if rapido else lead)
        lines = []
        tema = None  # cancion fija que suena en esta escena
        intro, baile = cancion("intro", lang), cancion("dance", lang)
        if sc.get("type") == "title" and not FULL_INTRO:
            # Titulo corto: se ve el nombre del episodio con un destello y musica alegre, sin la sintonia larga
            sfx.append({"name": "brillo", "at": round(t * FPS)})
            t += TITLE_SECS
            scenes.append({k2: v for k2, v in sc.items() if k2 != "lines"} |
                          {"start": round(start * FPS), "end": round(t * FPS), "lines": []})
            musica_tramos.append((start, t, True))
            continue
        if sc.get("type") == "title" and intro:
            # La sintonia canta "Hello, it's Zibu time": el titulo solo se ve, no lo lee la narradora
            tema = {"src": intro["src"], "start": round(t * FPS), "dur": round(intro["dur"] * FPS)}
            t += intro["dur"]
            scenes.append({k2: v for k2, v in sc.items() if k2 != "lines"} |
                          {"start": round(start * FPS), "end": round((t + 0.3) * FPS), "lines": [], "song": tema})
            musica_tramos.append((start, t + 0.3, None))
            t += 0.3
            continue
        for li, ln in enumerate(sc["lines"]):
            if sc.get("type") == "dance" and baile and li == 1 and tema is None:
                # La cancion de baile entra despues de "Dance party!" y las demas frases van detras
                tema = {"src": baile["src"], "start": round(t * FPS), "dur": round(baile["dur"] * FPS)}
                t += baile["dur"] + 0.6
            audio = tts(ln["who"], ln[lang])
            dur = len(audio) / SR
            src = f"ep/{story['id']}/{lang}/{pre}s{si:02d}_l{li:02d}.wav"
            guardar_wav(BASE / "public" / src, audio)
            moves = ln.get("moves", [])
            entry = {k2: v for k2, v in ln.items() if k2 not in LANGS}
            entry.update({"text": ln[lang], "src": src, "start": round(t * FPS), "dur": max(1, round(dur * FPS)),
                          "moveDur": round(max(dur, MIN_MOVE) * FPS)})
            if "show" in ln:
                entry["show"] = {"text": ln["show"][lang], "color": ln["show"].get("color")}
                sfx.append({"name": "pop", "at": entry["start"]})
            if ln.get("balloons") or ln.get("action") == "glow":
                sfx.append({"name": "brillo", "at": entry["start"]})
            lines.append(entry)
            if song:
                t += max(2, int(np.ceil(dur / BAR))) * BAR
            else:
                # con la cancion de baile, las pausas largas de la fiesta (para bailar) ya no hacen falta
                pausa = min(ln.get("pause", 0), 1.0) if sc.get("type") == "dance" and baile else ln.get("pause", 0)
                t += dur + gap + pausa
                if moves:  # que el desplazamiento termine antes de la siguiente frase
                    t = max(t, (entry["start"] + entry["moveDur"]) / FPS + 0.3)
        for p in sc.get("props", []):
            if p.get("at", 0) > 0:
                sfx.append({"name": "pop", "at": lines[p["at"]]["start"]})
        if sc.get("type") == "sing":
            tema = {"src": amigos["src"], "start": round(t * FPS), "dur": round(amigos["dur"] * FPS)}
            t += amigos["dur"] + 0.3
        t += 2 * BAR if song else tail
        scenes.append({k2: v for k2, v in sc.items() if k2 != "lines"} |
                      {"start": round(start * FPS), "end": round(t * FPS), "lines": lines} | ({"song": tema} if tema else {}))
        if tema:  # sin musiquilla mientras suena la cancion de baile
            a0, a1 = tema["start"] / FPS, (tema["start"] + tema["dur"]) / FPS
            musica_tramos += [(start, a0, True), (a0, a1, None), (a1, t, True)]
        else:
            musica_tramos.append((start, t, song or short or sc.get("type") in ("dance", "hook")))

    # Despedida con su cancion al final: Zibu y Lila dicen adios con la mano
    adios = None if short else cancion("bye", lang)
    if adios:
        ultima = scenes[-1]
        start = t
        tema = {"src": adios["src"], "start": round(t * FPS), "dur": round(adios["dur"] * FPS)}
        t += adios["dur"] + 0.8
        scenes.append({"id": "bye", "type": "bye", "bg": ultima["bg"], "time": ultima["time"], "cast": ultima["cast"],
                       "start": round(start * FPS), "end": round(t * FPS), "lines": [], "song": tema})
        musica_tramos.append((start, t, None))

    # Duracion minima: se alarga la ultima escena (fiesta o despedida) con musica alegre
    total = t + (0.6 if short else 1.0)
    falta = 0 if short else MIN_TOTAL - total
    if falta > 0:
        if falta > MAX_PAD or scenes[-1].get("type") not in ("dance", "bye"):
            raise SystemExit(f"Episodio demasiado corto: {total:.0f} s (minimo {MIN_TOTAL} s)")
        scenes[-1]["end"] += round(falta * FPS)
        musica_tramos.append((t, t + falta, True))
        total += falta

    # Musica: tranquila en la historia, alegre en la cancion (mas alta), nada donde suena una cancion fija
    musica = np.zeros(int(SR * total))
    for a, b, song in musica_tramos:
        if song is None or b - a < 0.5:
            continue
        # en el Short la musica alegre va mas baja: suena todo el rato bajo las voces
        tramo = tramo_musical(b - a, ALEGRE if song else CALMA, (1.3 if short else 2.4) if song else 1.0)
        i = int(a * SR)
        fade = min(int(SR * 0.4), len(tramo) // 4)
        tramo[:fade] *= np.linspace(0, 1, fade)
        tramo[-fade:] *= np.linspace(1, 0, fade)
        musica[i:i + len(tramo)] += tramo[:len(musica) - i]
    guardar_wav(out / f"{pre}musica.wav", musica)
    for nombre, x in efectos().items():
        guardar_wav(BASE / "public" / "sfx" / f"{nombre}.wav", x)
    for sc in scenes:  # el invitado que cae desde fuera del cuadro suena con un "fiuuu"
        inicio = {c["who"]: c.get("y", 0) for c in sc["cast"]}
        for ln in sc["lines"]:
            if any(m["who"] in ("star", "guest") and inicio.get(m["who"], 0) < 0 and m.get("toY", 0) > 0.5
                   for m in ln.get("moves", [])):
                sfx.append({"name": "fiu", "at": ln["start"]})

    timeline = {"id": story["id"], "lang": lang, "title": story["title"][lang], "fps": FPS,
                "durationInFrames": round(total * FPS), "music": f"ep/{story['id']}/{lang}/{pre}musica.wav",
                "names": {"guest": story["guest"]["name"][lang]}, "guest": guest, "sfx": sfx, "scenes": scenes}
    if short:
        timeline["title"] = story["short"]["title"][lang]
    if "thumb" in story and not short:
        key = story["scenes"][min(max(1, int(story["thumb"].get("scene", 1))), len(story["scenes"]) - 1)]
        timeline["thumb"] = {"text": story["thumb"][lang], "bg": key["bg"], "time": key["time"]}
        # solo objetos que se reconocen en pequeno (una piedra o una luciernaga parecen una mancha)
        claro = ("balloon", "kite", "ball", "bigstar", "brightstar", "gift", "apple", "flower", "butterfly", "cupcake",
                 "cookie", "umbrella")
        props = [p for sc in [key] + story["scenes"] for p in sc.get("props", [])
                 if isinstance(p, dict) and p.get("what") in claro]
        if props:  # el objeto de la historia, para la miniatura en primer plano
            timeline["thumb"]["prop"] = props[0]
    (out / ("short.json" if short else "timeline.json")).write_text(json.dumps(timeline, ensure_ascii=False, indent=1), encoding="utf-8")
    n = sum(len(s["lines"]) for s in scenes)
    print(f"{story['id']} [{lang}]{' Short' if short else ''}: {len(scenes)} escenas, {n} frases, {int(total // 60)}:{int(total % 60):02d} min")


if __name__ == "__main__":
    story_path, lang = sys.argv[1], sys.argv[2]
    corto = "--short" in sys.argv
    # 2026-12-19: ElevenLabs APAGADO por defecto: sus creditos se reservan para los videos virales
    # (proyecto Virales). ZIBU_ELEVEN=1 lo vuelve a usar en espanol (si se acaban a mitad, todo con Kokoro).
    if lang == "es" and os.getenv("ZIBU_ELEVEN") == "1" and eleven_key():
        try:
            main(story_path, lang, "eleven", corto)
        except ElevenAgotado as e:
            print(f"   ! ElevenLabs no disponible ({e}): rehago el episodio entero con Kokoro")
            main(story_path, lang, "kokoro", corto)
    else:
        main(story_path, lang, short=corto)
