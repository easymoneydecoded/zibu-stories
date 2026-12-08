"""Escribe con Gemini el Short "gancho" de un episodio y lo guarda en el guion (clave "short").

Uso: python scripts/make_short.py stories/<episodio>.json [--force]      (requiere GEMINI_API_KEY)

El Short (vertical, ~30-45 s) es un avance hecho a proposito, no un recorte: los personajes cuentan a camara el
problema del episodio ("¡Oh no! ¡Se ha perdido la cometa!"), su plan y un primer intento que sale mal, y terminan con
la pregunta que se resuelve en el video completo. NUNCA cuenta el final. Al renderizarlo (build_episode.py --short) se
le anade la escena final: Zibu hace la pregunta y pide ver el cuento completo y suscribirse (boton animado).
Motivo (2026-12-08): atraer gente del feed de Shorts al canal y a los episodios largos.

El portugues lo anade translate_pt.py en el job de render (traduce todo lo que tenga "en" y "es", tambien el Short).
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from generate_story import ACTIONS, FONDOS, MOODS, gemini  # noqa: E402

MAX_PALABRAS = 14


def resumen(story: dict) -> list[dict]:
    """El episodio sin lo que no hace falta para escribir el avance (escenas de cancion, baile y repaso)."""
    out = []
    for sc in story["scenes"]:
        if sc.get("type") in ("song", "recap", "dance", "title"):
            continue
        out.append({"id": sc.get("id"), "bg": sc["bg"], "time": sc["time"], "cast": [c["who"] for c in sc["cast"]],
                    "lines": [{"who": ln["who"], "en": ln["en"], "es": ln["es"]} for ln in sc.get("lines", [])]})
    return out


def prompt(story: dict) -> str:
    fondos = sorted({f"{sc['bg']}+{sc['time']}" for sc in story["scenes"] if sc.get("type") != "title"})
    return f"""You write a YouTube SHORT (vertical phone video, 30-40 seconds) that is a TEASER for one episode of
"Zibu and Friends", a cartoon for children aged 2 to 6. Characters: Zibu (a round blue monster), Lila (a pink bunny)
and the guest "{story['guest']['name']['en']}" (a {story['guest'].get('species')}).

GOAL: a child or parent scrolling Shorts stops, watches to the end, and wants to see the full episode.
- Line 1 is spoken by a character (NOT the narrator) straight TO THE VIEWER and states the problem with an exclamation,
  e.g. "Oh no! Milo's kite fell down!". The problem must be clear in the first 2 seconds.
- Then, talking to the viewer ("Look!", "Can you help us?"): what happened (1-2 lines), their plan, and a FIRST TRY
  that goes wrong in a funny way (a small payoff so the Short is fun on its own).
- NEVER reveal how the problem is finally solved or how the episode ends. Keep the big question open.
- Do NOT say "subscribe" or "watch the full video": that final scene is added automatically.
- "question": the last thing Zibu says, a short exciting question to the viewer that the full episode answers,
  e.g. "Will Milo's kite fly again?" (max 9 words). It is added after your scenes automatically: do NOT repeat it
  as a line.
- "title": the Short's title, max 60 characters, intriguing, with 1 emoji, no hashtags (e.g. "Oh no! Milo's kite
  won't fly! 🪁").

FORMAT RULES
- 2 or 3 scenes, 7 to 10 lines in total, each line max {MAX_PALABRAS} words: simple words for small kids, lots of "!".
- The narrator may speak at most 1 line. Use the same names as the episode. "es": neutral Latin American Spanish,
  like the episode.
- Each line: "who" (zibu, lila, guest or narrator; not narrator -> must be in that scene's cast), "mood" (one of
  {", ".join(MOODS)}), optional "action" (one of {", ".join(ACTIONS)}), "en", "es".
- Vertical screen: each scene has 2 or 3 characters in "cast", each {{"who": ..., "x": ...}} with x between 0.18 and
  0.82 and at least 0.3 apart (with 3: 0.18, 0.5, 0.82). Characters do not walk around (no "moves").
- "bg" and "time": only these pairs, taken from the episode: {", ".join(fondos)}.
- "props" (optional): only the episode's object "{story.get('object')}", as {{"what": "{story.get('object')}",
  "x": 0.2-0.8, "y": 0.15-0.5, "at": index of the line where it appears (0 = from the start)}}; optional "color"
  (hex) and "anim": "float" or "bounce". Show the object in every scene where the characters use it.

Answer ONLY JSON:
{{"title": {{"en": "...", "es": "..."}}, "question": {{"en": "...", "es": "..."}},
  "scenes": [{{"id": "...", "bg": "...", "time": "...", "cast": [...], "props": [...],
              "lines": [{{"who": "zibu", "mood": "surprised", "action": "bigjump", "en": "...", "es": "..."}}]}}]}}

THE EPISODE ({story['title']['en']} / {story['title']['es']}):
{json.dumps(resumen(story), ensure_ascii=False)}"""


def validar(sh: dict, story: dict) -> list[str]:
    e = []
    for k in ("title", "question"):
        for lang in ("en", "es"):
            if not isinstance(sh.get(k, {}).get(lang), str) or not sh[k][lang].strip():
                e.append(f"falta {k}.{lang}")
    if any(len(sh.get("title", {}).get(lang, "")) > 70 for lang in ("en", "es")):
        e.append("title de mas de 70 caracteres")
    scenes = sh.get("scenes")
    if not isinstance(scenes, list) or not 2 <= len(scenes) <= 3:
        return e + ["hacen falta 2 o 3 escenas"]
    fondos = {(sc["bg"], sc["time"]) for sc in story["scenes"]}
    ultima = scenes[-1].get("lines") or [{}]
    if ultima[-1].get("en", "").strip().lower() == sh.get("question", {}).get("en", "").strip().lower():
        ultima.pop()   # la pregunta ya la anade build_episode al final
    total = 0
    for i, sc in enumerate(scenes):
        w = f"escena {i}"
        if (sc.get("bg"), sc.get("time")) not in fondos or sc.get("time") not in FONDOS.get(sc.get("bg"), []):
            e.append(f"{w}: bg/time no salen en el episodio")
        cast = sc.get("cast", [])
        quien = [c.get("who") for c in cast]
        if not 1 <= len(cast) <= 3 or not set(quien) <= {"zibu", "lila", "guest"} or len(set(quien)) != len(quien):
            e.append(f"{w}: cast de 1 a 3 personajes distintos (zibu, lila, guest)")
        xs = sorted(float(c.get("x", -1)) for c in cast)
        if any(not 0.15 <= x <= 0.85 for x in xs) or any(b - a < 0.28 for a, b in zip(xs, xs[1:])):
            e.append(f"{w}: x entre 0.18 y 0.82 y separados al menos 0.3")
        lines = sc.get("lines", [])
        total += len(lines)
        for j, ln in enumerate(lines):
            lw = f"{w} frase {j}"
            if ln.get("who") not in ("narrator", *quien):
                e.append(f"{lw}: who debe ser narrator o alguien del cast")
            if ln.get("mood", "happy") not in MOODS or ln.get("action", "jump") not in ACTIONS:
                e.append(f"{lw}: mood/action no validos")
            for lang in ("en", "es"):
                t = ln.get(lang)
                if not isinstance(t, str) or not t.strip() or len(t.split()) > MAX_PALABRAS + 2:
                    e.append(f"{lw}: '{lang}' vacio o demasiado largo")
            ln.pop("moves", None)
        for p in sc.get("props", []) or []:
            if p.get("what") != story.get("object"):
                e.append(f"{w}: el unico objeto posible es '{story.get('object')}'")
            if not isinstance(p.get("at", 0), int) or not 0 <= p.get("at", 0) < max(1, len(lines)):
                e.append(f"{w}: prop.at fuera de rango")
            p.pop("until", None)
    if not 6 <= total <= 11:
        e.append(f"hacen falta de 7 a 10 frases en total (hay {total})")
    primera = scenes[0].get("lines", [{}])[0] if scenes[0].get("lines") else {}
    if primera.get("who") == "narrator":
        e.append("la primera frase la dice un personaje, no la narradora")
    if sum(ln.get("who") == "narrator" for sc in scenes for ln in sc.get("lines", [])) > 1:
        e.append("la narradora como mucho 1 frase")
    return e


def main(path: str, force: bool = False) -> None:
    p = Path(path)
    story = json.loads(p.read_text(encoding="utf-8"))
    if story.get("short") and not force:
        print(f"{p.name}: ya tiene Short")
        return
    errores: list[str] = []
    for intento in range(1, 4):
        try:
            sh = gemini(prompt(story) + ("\n\nYOUR PREVIOUS ANSWER HAD THESE PROBLEMS, avoid them:\n- " + "\n- ".join(errores)
                                         if errores else ""), max_tokens=8000, temperature=0.8)
        except (RuntimeError, ValueError) as ex:
            print(f"   ! Gemini no respondio ({ex})")
            continue
        errores = validar(sh, story)
        if not errores:
            story["short"] = {"title": sh["title"], "question": sh["question"], "scenes": [
                {k: v for k, v in sc.items() if k in ("id", "bg", "time", "cast", "props", "lines")} for sc in sh["scenes"]]}
            for i, sc in enumerate(story["short"]["scenes"]):
                sc["id"] = f"short-{i}"
            p.write_text(json.dumps(story, ensure_ascii=False, indent=1), encoding="utf-8")
            n = sum(len(sc["lines"]) for sc in story["short"]["scenes"])
            print(f"Short listo: {story['short']['title']['es']} ({n} frases)")
            return
        print(f"   ! intento {intento}: {errores[:4]}")
    sys.exit("No se pudo escribir un Short valido en 3 intentos")


if __name__ == "__main__":
    main(sys.argv[1], "--force" in sys.argv)
