"""Escribe un episodio nuevo de Zibu con Gemini (plan gratuito), lo valida y lo revisa.

Uso: python scripts/generate_story.py            -> stories/epNNN-<slug>.json y lo anade a stories/ledger.json
Requiere GEMINI_API_KEY. Opcional: GEMINI_MODEL.

Para que no se repita: el invitado, la leccion y lo que se aprende se eligen entre los que no se han
usado en los ultimos episodios (stories/ledger.json), y Gemini recibe los titulos anteriores.
Un guion que no pasa la validacion se devuelve a Gemini con los errores; uno que no aprueba el
revisor se descarta y se escribe otro.
"""
import json
import os
import random
import re
import sys
import time
from datetime import date
from pathlib import Path

import requests

BASE = Path(__file__).resolve().parent.parent
STORIES = BASE / "stories"
LEDGER = STORIES / "ledger.json"
MODELS = [os.getenv("GEMINI_MODEL")] if os.getenv("GEMINI_MODEL") else [
    # 2.5 ya no esta disponible para proyectos nuevos; el "lite" tiene mas cupo gratis y es la ultima reserva
    # 3.5 primero: en las pruebas fue el mas fiable (15-50 s); 3.8 a veces tarda mas de 5 min
    "gemini-3.5-flash", "gemini-3.8-flash", "gemini-3.7-flash", "gemini-3.5-flash-lite"]

# Estilo nuevo (2026-11-25): solo lo que tiene dibujo hecho con IA en public/v2 (aprobado). Cada episodio lleva un
# invitado y un objeto que no han salido desde que empezo el estilo nuevo; cuando se gastan todos, al azar.
SPECIES = ["puppy", "kitten", "bear", "duckling", "frog", "piglet", "owl", "mouse", "elephant", "giraffe",
           "panda", "penguin", "lion", "fox", "turtle", "hedgehog", "unicorn", "hippo", "monkey", "dinosaur"]
OBJETOS = {   # nombre en ingles para Gemini
    "ball": "beach ball", "balloon": "balloon", "kite": "kite", "gift": "gift box", "apple": "apple",
    "cookie": "cookie", "cupcake": "cupcake", "flower": "flower", "butterfly": "butterfly", "umbrella": "umbrella",
    "shell": "seashell", "star": "shiny star", "teddy": "teddy bear", "drum": "toy drum", "toycar": "toy car",
    "bucket": "bucket and spade", "crayons": "crayons", "banana": "banana", "wateringcan": "watering can",
    "basket": "picnic basket",
}
# fondos dibujados: lugar -> momentos del dia que existen
FONDOS = {"garden": ["day", "sunset", "night"], "forest": ["day"], "river": ["day"], "beach": ["day"],
          "hill": ["day"], "room": ["day"]}
# Especial de Navidad (2026-12-23): ZIBU_TEMA=navidad. Sus fondos y objetos NO entran en la rotacion normal.
TEMA = os.getenv("ZIBU_TEMA", "").strip().lower()
OBJETOS_NAVIDAD = {"snowman": "snowman", "ornament": "shiny red Christmas ornament ball"}
LESSONS_NAVIDAD = ["sharing with friends", "including everyone in the game", "saying thank you", "teamwork",
                   "helping someone who is sad", "being kind to someone different"]
if TEMA == "navidad":
    FONDOS = {"snow": ["day", "sunset", "night"], "xmas": ["day"], **FONDOS}
    OBJETOS = {**OBJETOS, **OBJETOS_NAVIDAD}
BGS = list(FONDOS)
TIMES = ["day", "sunset", "night"]
PROPS = list(OBJETOS)
COMBOS = ", ".join(f"{b}+{t}" for b, ts in FONDOS.items() for t in ts)
PARES = "; ".join(f"bg {b} with time {' or '.join(ts)}" for b, ts in FONDOS.items())


def arreglar_fondo(sc: dict) -> dict:
    """Gemini a veces junta lugar y momento ("garden+day", o una clave "bg+time"): se separan y, si la pareja no
    existe, se usa la mas parecida que si tiene dibujo."""
    junto = next((v for k, v in sc.items() if "+" in k and isinstance(v, str)), None) or sc.get("bg", "")
    if isinstance(junto, str) and "+" in junto:
        sc["bg"], sc["time"] = (x.strip() for x in junto.split("+", 1))
    for k in [k for k in sc if "+" in k]:
        del sc[k]
    if sc.get("bg") not in FONDOS:
        sc["bg"] = "garden"
    if sc.get("time") not in FONDOS[sc["bg"]]:
        sc["time"] = "day" if "day" in FONDOS[sc["bg"]] else FONDOS[sc["bg"]][0]
    return sc
MOODS = ["happy", "laugh", "sad", "surprised", "scared"]
ACTIONS = ["jump", "bigjump", "wave", "shake", "spin", "glow"]
WHO = ["narrator", "zibu", "lila", "guest"]

LESSONS = [
    "sharing with friends", "saying sorry and making up", "being brave when something is new", "trying again after a mistake",
    "being patient and waiting your turn", "telling the truth", "helping someone who is sad", "teamwork",
    "being kind to someone different", "saying thank you", "taking care of nature", "listening to others",
    "it's okay to ask for help", "including everyone in the game", "taking care of your things", "calming down when angry",
    "being a good loser and a good winner", "keeping a promise", "helping at home", "being gentle with animals",
]
LEARN = [
    "counting from 1 to 5 (show the numbers)", "colors: red, blue, yellow, green (show the color words with their color)",
    "big and small, opposites (show the words)", "animal sounds (show the sound words, like 'Woof!')",
    "counting from 1 to 5 backwards, like a rocket countdown", "shapes: circle, square, triangle (show the words)",
    "emotions: happy, sad, surprised (show the words)", "up and down, in and out, opposites (show the words)",
]


# ---------------------------------------------------------------------------
# Gemini
# ---------------------------------------------------------------------------
AGOTADOS: set[str] = set()  # modelos con el cupo gratuito del dia agotado (se saltan el resto de la ejecucion)


def gemini(prompt: str, max_tokens: int = 16000, temperature: float = 0.9) -> dict:
    key = os.environ["GEMINI_API_KEY"]
    body = {"contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {"maxOutputTokens": max_tokens, "temperature": temperature,
                                 "responseMimeType": "application/json"}}
    # Si todos los modelos estan saturados (503) se espera y se vuelve a empezar: a ciertas horas Google va al limite
    # (unos 30 min en total: las caidas de Gemini por "high demand" suelen durar menos que eso)
    RONDAS = 9
    for ronda in range(RONDAS):
        if ronda:
            espera = min(60 * ronda, 300)
            print(f"   ! todos los modelos saturados u ocupados: espero {espera} s (ronda {ronda + 1}/{RONDAS})")
            time.sleep(espera)
        resultado = _gemini_ronda(key, body)
        if resultado is not None:
            return resultado
        if all(m in AGOTADOS for m in MODELS):
            break
    raise RuntimeError("Gemini: ningun modelo disponible")


def _gemini_ronda(key: str, body: dict) -> dict | None:
    for model in MODELS:
        if model in AGOTADOS:
            continue
        for intento in range(3):
            t0 = time.time()
            try:
                r = requests.post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                                  headers={"x-goog-api-key": key}, json=body, timeout=300)
            except requests.RequestException as ex:
                print(f"   ! Gemini {model}: {type(ex).__name__} tras {time.time() - t0:.0f} s")
                if isinstance(ex, requests.Timeout):
                    break  # un modelo que no responde en 5 min no suele hacerlo al reintentar: se pasa al siguiente
                continue
            print(f"   . Gemini {model}: HTTP {r.status_code} en {time.time() - t0:.0f} s")
            if r.status_code == 200:
                b = r.json()
                parts = b["candidates"][0].get("content", {}).get("parts", [])
                text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
                m = re.search(r"\{.*\}", text, re.S)
                if not m:
                    raise ValueError(f"Gemini ({model}) no devolvio JSON: {text[:200]}")
                print(f"   . Gemini ok ({model})")
                return json.loads(m.group(0))
            # Solo el cupo DIARIO descarta el modelo; el limite por minuto se espera y se reintenta
            if r.status_code == 429 and re.search(r"per ?day|PerDay|daily", r.text, re.I):
                AGOTADOS.add(model)
                break
            if r.status_code == 429:
                time.sleep(30 * (intento + 1))
                continue
            if r.status_code in (429, 500, 503):
                time.sleep(10 * (intento + 1))
                continue
            print(f"   ! Gemini {model}: {r.status_code} {r.text[:200]}")
            if r.status_code == 404:  # modelo retirado o no disponible para este proyecto
                AGOTADOS.add(model)
            break
    return None


# ---------------------------------------------------------------------------
# Validacion
# ---------------------------------------------------------------------------
def validar(s: dict) -> list[str]:
    e = []
    for k in ("slug", "title", "lesson", "guest", "thumb", "youtube", "scenes"):
        if k not in s:
            e.append(f"falta '{k}'")
    if e:
        return e
    if s["guest"].get("species") not in SPECIES or s.get("object") not in OBJETOS:
        e.append("guest.species no valido")
    for lang in ("en", "es"):
        if not s["guest"].get("name", {}).get(lang):
            e.append(f"guest.name.{lang} vacio")
        yt = s["youtube"].get(lang, {})
        if not yt.get("title") or len(yt["title"]) > 100:
            e.append(f"youtube.{lang}.title vacio o de mas de 100 caracteres")
        if not yt.get("description") or not isinstance(yt.get("tags"), list):
            e.append(f"youtube.{lang} sin description o tags")
        if not isinstance(s["thumb"].get(lang), list) or len(s["thumb"][lang]) != 2:
            e.append(f"thumb.{lang} debe ser una lista de 2 textos cortos")
    sc = s["scenes"]
    tipos = [x.get("type", "story") for x in sc]
    inicio = tipos[1:2] if tipos[:1] == ["hook"] else tipos[:1]
    if inicio != ["title"] or tipos[-1:] != ["dance"] or tipos.count("song") != 1 or tipos.count("recap") != 1:
        e.append("estructura: (gancho opcional y) 'title' al principio, 'dance' al final, 1 'song' y 1 'recap'")
    if not 6 <= tipos.count("story") <= 10:
        e.append(f"debe haber entre 6 y 10 escenas de historia (hay {tipos.count('story')})")
    total = 0
    for i, x in enumerate(sc):
        where = f"escena {i} ({x.get('id')})"
        if x.get("bg") not in FONDOS or x.get("time") not in FONDOS[x["bg"]]:
            e.append(f"{where}: bg/time no validos (solo {COMBOS})")
        cast = {c.get("who") for c in x.get("cast", [])}
        if not cast <= {"zibu", "lila", "guest"} or not cast:
            e.append(f"{where}: cast solo puede tener zibu, lila y guest")
        lines = x.get("lines", [])
        total += len(lines)
        for p in x.get("props", []):
            if p.get("what") != s.get("object"):
                e.append(f"{where}: prop '{p.get('what')}' no vale: el unico objeto de este episodio es '{s.get('object')}'")
            if not isinstance(p.get("at", 0), int) or not 0 <= p.get("at", 0) < len(lines):
                e.append(f"{where}: prop.at fuera de rango")
            if "until" in p and not (isinstance(p["until"], int) and p.get("at", 0) < p["until"] < len(lines)):
                e.append(f"{where}: prop.until fuera de rango")
        for j, ln in enumerate(lines):
            lw = f"{where} frase {j}"
            if ln.get("who") not in WHO or (ln["who"] != "narrator" and ln["who"] not in cast):
                e.append(f"{lw}: 'who' debe ser narrator o alguien del cast de la escena")
            for lang in ("en", "es"):
                t = ln.get(lang)
                if not isinstance(t, str) or not t.strip() or len(t) > 170:
                    e.append(f"{lw}: texto {lang} vacio o demasiado largo")
            if ln.get("mood") and ln["mood"] not in MOODS:
                e.append(f"{lw}: mood no valido")
            if ln.get("action") and ln["action"] not in ACTIONS:
                e.append(f"{lw}: action no valida")
            for m in ln.get("moves", []):
                if m.get("who") not in cast or not isinstance(m.get("to"), (int, float)) or not -0.7 <= m["to"] <= 1.7:
                    e.append(f"{lw}: move no valido")
            if "show" in ln and not (isinstance(ln["show"], dict) and ln["show"].get("en") and ln["show"].get("es")):
                e.append(f"{lw}: show debe tener en y es")
    # 2026-12-30: el primer minuto decide si YouTube sigue ensenando el video. Tras el gancho se entra directamente
    # en la historia (ya no hay cartel de titulo): la primera escena no puede empezar describiendo el dia.
    primera = next((x for x in sc if x.get("type", "story") == "story"), None)
    if primera and primera.get("lines"):
        ini = primera["lines"][:3]
        lento = re.compile(r"\b(once upon|one (sunny|bright|beautiful|lovely|fine) (day|morning)|it was a|beautiful (day|morning)|"
                           r"sunny (day|morning)|lovely (day|morning)|era un|habia una vez|había una vez|un dia|un día)\b", re.I)
        if lento.search(ini[0].get("en", "") + " " + ini[0].get("es", "")):
            e.append(f"escena {sc.index(primera)} ({primera.get('id')}): la primera frase describe el dia o la escena; "
                     "tiene que empezar EN MEDIO DE LA ACCION (algo pasa ya o alguien grita/pregunta algo)")
        if all(ln.get("who") == "narrator" for ln in ini):
            e.append(f"escena {sc.index(primera)} ({primera.get('id')}): en las 3 primeras frases tiene que hablar un "
                     "personaje (zibu, lila o el invitado), no solo la narradora")
    if total < 115:
        e.append(f"demasiado corto: {total} frases (minimo 115) para llegar a 8 minutos")
    return e[:25]


# ---------------------------------------------------------------------------
# Prompts
# ---------------------------------------------------------------------------
SERIE = """You write episodes for "Zibu and Friends", an animated YouTube series for children aged 2 to 6.
Everything is written in ENGLISH ("en") and natural neutral LATIN AMERICAN SPANISH ("es": use "ustedes", never "vosotros").
CHARACTERS (only these): zibu (a cheerful, curious round blue monster with an antenna, the main character),
lila (a kind, gentle pink bunny, Zibu's best friend, sometimes a bit shy), guest (this episode's guest) and the
narrator (a warm storyteller, voice only).
SAFETY: nothing scary, violent, sad for long, or dangerous to imitate (no fire, no going into water alone, no
strangers, no climbing dangerous places). No brands, no real people, no other cartoon characters."""


XMAS_BGS = ("; snow = a snowy garden with a big decorated Christmas tree; xmas = a cozy living room with a Christmas "
            "tree, presents and a fireplace") if TEMA == "navidad" else ""
NAVIDAD = """CHRISTMAS SPECIAL: this episode is the Zibu and Friends CHRISTMAS story, published for Christmas Eve.
The friends get ready for Christmas together (decorating, the Christmas tree, snow, presents, Christmas Eve night,
Santa Claus is coming but never appears on screen). Warm, magical and cozy. Most scenes happen in the snow or in
the Christmas living room (bg "snow" and "xmas"); end on Christmas Eve night (bg snow, time night) with everyone
wishing the children a Merry Christmas ("¡Feliz Navidad!" in Spanish). The YouTube titles MUST contain "Christmas"
(en) / "Navidad" (es) near the start, plus a Christmas emoji 🎄, and the tags include Christmas for kids /
Navidad para niños / cuento de Navidad. The thumbnail text is about Christmas too."""


def formato(objeto: str = "") -> str:
    props = f'"{objeto}" (the ONLY object of this episode; several of them are fine)' if objeto else "|".join(PROPS)
    return f"""SCENE FORMAT (JSON). Allowed values:
- "bg" (place) and "time" (moment), two separate fields, ONLY these pairs: {PARES} (room = a cozy bedroom{XMAS_BGS}).
- "cast": [{{"who": "zibu"|"lila"|"guest", "x": 0..1 (horizontal position; -0.2 or 1.3 = off screen),
  "y": 0..1 only for a guest that floats or flies}}]
- "lines": [{{"who": "narrator"|someone in the cast, "en", "es", optional "mood": {"|".join(MOODS)},
  optional "action": {"|".join(ACTIONS)}, optional "moves": [{{"who", "to": x, optional "toY": y}}] to walk, enter or
  leave, optional "show": {{"en", "es", optional "color": "#hex"}} to show a big word or number, optional "pause": seconds}}]
- "props": [{{"what": {props}, "x", "y" (0..1, center of the object), "at": index of the line where it
  appears, optional "until": index of the line where it disappears, optional "anim": "bounce"|"float", optional "color"}}]
Lines are SHORT (most under 12 words), simple, warm, with exclamations and "..." pauses so the voices sound
expressive. The narrator describes what happens; the characters talk a lot. Characters move: use "moves" to make
them enter, walk and leave, "action" to jump, wave or spin, and "mood" so their faces show emotions."""


def prompt_esquema(species: str, objeto: str, lesson: str, learn: str, anteriores: list[str]) -> str:
    return f"""{SERIE}
{NAVIDAD if TEMA == "navidad" else ""}
Plan a NEW episode. The guest is a {species}. The story is built around ONE object: a {OBJETOS[objeto]}
("{objeto}"). Lesson: {lesson}. Learning moment: {learn}.
It must be different from these previous episodes: {"; ".join(anteriores) or "none yet"}.
The story: a beginning, a small problem, two or three tries to solve it, a happy solution and the lesson said
clearly near the end. The FIRST story scene must get going fast: the guest appears or something happens within
its first 2-3 lines (no slow openings like "It was a beautiful sunny day in the garden").
Include the learning moment in one scene (big words/numbers on screen).
IMPORTANT: the ONLY object that can be drawn on screen is the {OBJETOS[objeto]} (one or several of them). Build
the story around it and around these places: {COMBOS}. Do NOT make the story depend on any other object (no
slides, swings, other toys, books, other food...), because the children would not see them.

Return ONLY JSON:
{{"slug": "kebab-case, 2-4 words", "title": {{"en", "es"}}, "lesson": {{"en", "es"}},
 "guest": {{"species": "{species}", "name": {{"en", "es"}}}},
 "thumb": {{"en": [2 very short lines for the thumbnail, max 20 characters each, complete and grammatical], "es": [2 very short lines, max 20 characters each], "scene": index of the most exciting story scene, where something HAPPENS to the object (1-based position in the full episode, the title scene is 0)}},
   The thumbnail text tells the ACTION or the problem with emotion, NEVER just the name of the object or of the
   lesson: good "MILO IS" + "SO SAD!", "WHO ATE" + "THE COOKIE?", "BRUNO IS" + "ANGRY!", "CATCH THE" + "BALL!",
   "WHERE IS" + "THE GIFT?"; bad "THE WATERING CAN!", "SHAPES GIFT". Do NOT start with "OH NO" (almost every
   episode already did): name the feeling, ask the question or shout the action of THIS story.
 "youtube": {{"en": {{"title": "max 90 chars, with an emoji, says what kids learn", "description": "5-8 lines with emojis: what happens and what kids learn, ages 2-6, ends with 3-5 hashtags", "tags": [10-14 tags]}}, "es": {{same in Spanish}}}},
 "hook": {{"en": [2 or 3 very short lines], "es": [same in Spanish], "scene": index (0-based) in "story" of the most exciting scene}}:
   the first seconds of the video, before the title. They decide if children keep watching (most leave in the
   first 25 seconds), so ACTION FROM THE FIRST WORD: line 1 is something happening RIGHT NOW, with surprise
   (e.g. "Oh no! The red balloon is flying away!", "Whoa! Barnaby's ball rolled into the river!"), never a
   greeting first. Then Zibu talks DIRECTLY to the child watching and asks for help (e.g. "Friend, can you
   help us catch it? Let's go!"). Max 8 words per line.
 "story": [7 story scenes: {{"id": "kebab-case", "bg": place, "time": moment (two separate fields, only these pairs: {PARES}), "cast": ["zibu", "lila", "guest" as needed], "summary": "2-3 sentences of what happens"}}],
 "song": {{"en": "song title", "es": "song title"}}}}
Use at least 3 different bg values."""


PRIMERA = """IMPORTANT for story scene 1: the video goes straight from the short hook into this scene (there is no
title card), and most children leave in the first 30 seconds. So scene 1 starts IN THE MIDDLE OF THE ACTION: the
first line is something happening right now or a character shouting/asking something (never "It was a beautiful
day...", "Once upon a time" or a description of the place), and a character (not the narrator) speaks within the
first 2 lines. Keep the narrator's lines in this scene very short."""


def prompt_escenas(plan: dict, idx: list[int], previas: list[dict], ejemplo: str) -> str:
    resumen = [{"n": i + 1, **{k: s[k] for k in ("id", "bg", "time", "cast", "summary")}} for i, s in enumerate(plan["story"])]
    final = previas[-1]["lines"][-3:] if previas else []
    return f"""{SERIE}

EPISODE PLAN: {json.dumps({k: plan[k] for k in ("title", "lesson", "guest")}, ensure_ascii=False)}
STORY SCENES: {json.dumps(resumen, ensure_ascii=False)}
The previous scene ended with: {json.dumps(final, ensure_ascii=False)}

Write story scenes number {", ".join(str(i + 1) for i in idx)} in full, 12 to 16 lines each.
{PRIMERA if 0 in idx else ""}
{formato(plan["object"])}

EXAMPLE scene from a previous episode: {ejemplo}

Return ONLY JSON: {{"scenes": [one object per scene with "id", "bg", "time", "cast", optional "props", "lines"]}}"""


def prompt_final(plan: dict, historia: list[dict]) -> str:
    texto = [ln["en"] for s in historia for ln in s["lines"]]
    return f"""{SERIE}

EPISODE: {json.dumps({k: plan[k] for k in ("title", "lesson", "guest", "song")}, ensure_ascii=False)}
THE STORY (English lines): {json.dumps(texto, ensure_ascii=False)}

Write the last three scenes. {formato(plan["object"])}
1. "song" scene ({{"id": "song", "type": "song", "bg": "garden", "time": "day", "cast" with zibu, lila,
   guest}}): an ORIGINAL simple song about this story. 4-line chorus + 4-line verse (sung by zibu and lila in turns) +
   chorus, then zibu says "One more time! Sing with us!", then the whole song again, then one happy line by the
   guest. Lines rhyme in each language. Chorus lines are sung by the narrator. About 26 lines.
2. "recap" scene ({{"id": "recap", "type": "recap", "bg", "time": "day", "cast" with zibu and lila}}): the narrator
   says "Did you like the story? Let's remember it together!", then asks 5 questions about the story, each one with
   "pause": 2.5 followed by the answer (use "show" for numbers or words). Also one moment where zibu or lila invites
   the kids to do something with them (jump, clap, count) in 4-5 short lines. Last: the lesson.
3. "dance" scene ({{"id": "dance", "type": "dance", "bg": "garden", "time": "sunset", "cast" with zibu, lila, guest}}):
   zibu "Dance party! Dance with us, friends!" with "pause": 14; lila or the guest one fun line with "pause": 10;
   zibu says goodbye ("See you next time, friends!") with "action": "wave"; lila "Bye-bye!" with "pause": 3.

Return ONLY JSON: {{"scenes": [song, recap, dance]}}"""


def prompt_revisar(s: dict) -> str:
    return f"""You are a strict reviewer for a YouTube channel for children aged 2 to 6. Review this episode script.
Reject it ONLY for serious problems in the story itself: anything inappropriate, scary, violent or dangerous to
imitate; an incoherent story with no clear problem and solution; a missing lesson; counting/colors/words shown that
do not match what is said; dialogue in Spanish that is not natural Latin American Spanish or does not match the
English; a song that does not rhyme or is boring; a low-effort, repetitive template.
Small issues (a typo in a tag or in the description, a slightly awkward word) do NOT make it rejected: list them in
"minor" and approve.
Answer ONLY JSON: {{"approved": true|false, "issues": ["each serious problem"], "minor": ["each small issue"]}}

SCRIPT:
{json.dumps(s, ensure_ascii=False)}"""


def ejemplo_corto() -> str:
    """Una escena del episodio 1 como ejemplo de formato (el invitado ahi se llama "star"; ahora es "guest")."""
    ep = json.loads((STORIES / "ep001-lost-star.json").read_text(encoding="utf-8"))
    return json.dumps(ep["scenes"][2], ensure_ascii=False).replace('"star"', '"guest"')


def gancho(plan: dict, historia: list[dict]) -> dict:
    """Primeros segundos del video, antes del titulo: Zibu habla al nino en el escenario mas llamativo."""
    h = plan["hook"]
    sc = historia[min(max(0, int(h.get("scene", 0))), len(historia) - 1)]
    # La primera frase es algo que pasa ya: Zibu salta sorprendido desde el primer fotograma
    acciones = [("bigjump", "surprised"), ("wave", "happy"), ("jump", "laugh")]
    lineas = [{"who": "zibu", "en": en, "es": es, "action": acciones[i % 3][0], "mood": acciones[i % 3][1]}
              for i, (en, es) in enumerate(zip(h["en"], h["es"]))]
    # El objeto de la historia (globo, pelota, estrella...) ya se ve en pantalla desde el segundo 0
    props = [{k: v for k, v in p.items() if k not in ("at", "until")} for p in sc.get("props", []) if isinstance(p, dict)]
    return {"id": "hook", "type": "hook", "bg": sc["bg"], "time": sc["time"],
            "cast": [{"who": "zibu", "x": 0.42}, {"who": "lila", "x": 0.66}, {"who": "guest", "x": 0.85}],
            "lines": lineas} | ({"props": props[:3]} if props else {})


def escribir(species: str, objeto: str, lesson: str, learn: str, anteriores: list[str]) -> dict:
    """Esquema -> escenas de la historia de dos en dos -> cancion, repaso y baile."""
    plan = gemini(prompt_esquema(species, objeto, lesson, learn, anteriores), max_tokens=8000)
    plan["object"] = objeto
    plan["story"] = [arreglar_fondo(sc) for sc in plan["story"]]
    ejemplo = ejemplo_corto()
    historia: list[dict] = []
    n = len(plan["story"])
    for a in range(0, n, 2):
        idx = list(range(a, min(a + 2, n)))
        historia += [arreglar_fondo(sc) for sc in gemini(prompt_escenas(plan, idx, historia, ejemplo))["scenes"][:len(idx)]]
    final = [arreglar_fondo(sc) for sc in gemini(prompt_final(plan, historia))["scenes"]]
    titulo = {"id": "title", "type": "title", "bg": historia[0]["bg"], "time": historia[0]["time"],
              "cast": [{"who": "zibu", "x": 0.5}],
              "lines": [{"who": "narrator", "en": plan["title"]["en"] + "!", "es": "¡" + plan["title"]["es"].strip("¡!") + "!", "pause": 0.3}]}
    story = {k: plan[k] for k in ("slug", "title", "lesson", "guest", "thumb", "youtube")} | {"object": objeto, "style": "v2"}
    story["scenes"] = [gancho(plan, historia), titulo] + historia + final
    story["thumb"]["scene"] = int(story["thumb"].get("scene", 1)) + 1  # el gancho va antes del titulo
    for sc in story["scenes"]:  # el cast puede venir como lista de nombres
        sc["cast"] = [c if isinstance(c, dict) else {"who": c, "x": 0.3 + 0.2 * i} for i, c in enumerate(sc["cast"])]
    return story


# ---------------------------------------------------------------------------
def arreglar_global(story: dict, errores: list[str], objeto: str) -> None:
    """Arregla lo que no es de una escena: metadatos de YouTube incompletos y guion algo corto."""
    if any(err.startswith("youtube.") for err in errores):
        try:
            yt = gemini("Write the YouTube metadata for this kids' cartoon episode (ages 2-6). Return ONLY JSON: "
                        '{"en": {"title": "max 90 chars, with an emoji, says what kids learn", "description": "5-8 lines '
                        'with emojis: what happens and what kids learn, ends with 3-5 hashtags", "tags": [10-14 tags]}, '
                        '"es": {same in Spanish}}\n\nEPISODE: ' + json.dumps({k: story.get(k) for k in ("title", "lesson", "guest")},
                                                                              ensure_ascii=False), max_tokens=3000)
            if all(isinstance(yt.get(l), dict) for l in ("en", "es")):
                story["youtube"] = yt
                print("   . metadatos de YouTube rehechos")
        except (RuntimeError, ValueError) as ex:
            print(f"   ! no se pudieron rehacer los metadatos: {ex}")
    corto = next((re.search(r"(\d+) frases", err) for err in errores if err.startswith("demasiado corto")), None)
    if not corto:
        return
    faltan = 115 - int(corto.group(1)) + 4
    historias = sorted((i for i, x in enumerate(story["scenes"]) if x.get("type", "story") == "story"),
                       key=lambda i: len(story["scenes"][i].get("lines", [])))[:3]
    por = -(-faltan // max(len(historias), 1))
    for i in historias:
        sc = story["scenes"][i]
        try:
            nueva = gemini(f"{formato(objeto)}\n\nThis scene is a bit short. Add {por} more lines AT THE END of its "
                           "\"lines\" list (same characters from its cast or the narrator, same style, they must continue the "
                           "action naturally). Do not change or remove the existing lines. Return ONLY the full scene JSON."
                           "\n\nSCENE:\n" + json.dumps(sc, ensure_ascii=False))
            if len(nueva.get("lines", [])) > len(sc.get("lines", [])):
                story["scenes"][i] = nueva
        except (RuntimeError, ValueError) as ex:
            print(f"   ! no se pudo alargar la escena {i}: {ex}")
    total = sum(len(x.get("lines", [])) for x in story["scenes"])
    print(f"   . guion alargado a {total} frases")


def elegir(opciones: list[str], usados: list[str], ventana: int) -> str:
    libres = [o for o in opciones if o not in usados[-ventana:]] or opciones
    return random.choice(libres)


def ronda(opciones: list[str], usados: list[str]) -> str:
    """Sin repetir hasta haber usado todas; despues al azar (sin repetir las 3 ultimas)."""
    pendientes = [o for o in opciones if o not in usados]
    return random.choice(pendientes) if pendientes else elegir(opciones, usados, 3)


def main() -> None:
    ledger = json.loads(LEDGER.read_text(encoding="utf-8")) if LEDGER.exists() else []
    nuevos = [x for x in ledger if x.get("style") == "v2"]   # desde que empezo el estilo nuevo
    species = ronda(SPECIES, [x["guest"] for x in nuevos])
    objeto = ronda(PROPS, [x["object"] for x in nuevos])
    lesson = elegir(LESSONS, [x["lesson"] for x in ledger], 14)
    if TEMA == "navidad":
        objeto = os.getenv("ZIBU_OBJETO") or random.choice(list(OBJETOS_NAVIDAD))
        lesson = random.choice(LESSONS_NAVIDAD)
    learn = elegir(LEARN, [x["learn"] for x in ledger], 3)
    anteriores = [x["title"] for x in ledger[-40:]]
    print(f"Episodio nuevo: invitado {species} · objeto {objeto} · leccion '{lesson}' · aprende '{learn}'")

    for intento in range(1, 4):
        try:
            story = escribir(species, objeto, lesson, learn, anteriores)
        except (KeyError, TypeError, ValueError, IndexError, RuntimeError) as ex:
            print(f"   ! no se pudo escribir ({type(ex).__name__}: {ex}), se repite")
            continue
        errores = validar(story)
        if errores:  # se corrige solo cada escena con errores (pedir el guion entero tarda demasiado)
            print(f"   ! validacion ({len(errores)} errores), se pide corregir: {errores[:3]}")
            por_escena: dict[int, list[str]] = {}
            for err in errores:
                m = re.match(r"escena (\d+)", err)
                if m:
                    por_escena.setdefault(int(m.group(1)), []).append(err)
            for i, errs in por_escena.items():
                try:
                    story["scenes"][i] = gemini(f"{formato(objeto)}\n\nFix these problems in this scene and return ONLY the "
                                                "corrected scene JSON:\n- " + "\n- ".join(errs) + "\n\nSCENE:\n"
                                                + json.dumps(story["scenes"][i], ensure_ascii=False))
                except (RuntimeError, ValueError) as ex:
                    print(f"   ! no se pudo corregir la escena {i}: {ex}")
            arreglar_global(story, errores, objeto)
            errores = validar(story)
        if errores:
            print(f"   ! sigue sin pasar la validacion: {errores[:5]}")
            continue
        try:
            review = gemini(prompt_revisar(story), max_tokens=4000, temperature=0.2)
        except (RuntimeError, ValueError) as ex:  # sin revision no se publica
            print(f"   ! no se pudo revisar ({ex}), se repite")
            continue
        if not review.get("approved"):
            print(f"   ! rechazado por el revisor: {review.get('issues')}")
            continue
        if review.get("minor"):
            print(f"   . detalles menores: {review['minor']}")
        n = len(ledger) + 2  # ep001 se hizo a mano y no esta en el registro
        story["id"] = f"ep{n:03d}-{re.sub(r'[^a-z0-9-]', '', story['slug'].lower())[:40]}"
        path = STORIES / f"{story['id']}.json"
        path.write_text(json.dumps(story, ensure_ascii=False, indent=1), encoding="utf-8")
        ledger.append({"id": story["id"], "date": date.today().isoformat(), "title": story["title"]["en"],
                       "guest": species, "object": objeto, "style": "v2", "lesson": lesson, "learn": learn,
                       **({"theme": TEMA} if TEMA else {})})
        LEDGER.write_text(json.dumps(ledger, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"Guion listo: {path.name} · {story['title']['en']} / {story['title']['es']}")
        if os.getenv("GITHUB_OUTPUT"):
            with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as f:
                f.write(f"episode={story['id']}\n")
        return
    sys.exit("No se pudo escribir un guion valido en 3 intentos")


if __name__ == "__main__":
    main()
