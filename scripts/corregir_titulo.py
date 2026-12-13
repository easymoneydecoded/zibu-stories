"""Cambia una palabra en el titulo de un video ya publicado (lo lanza titulo.yml: los tokens solo estan en GitHub).

  python scripts/corregir_titulo.py <lang> <videoId> <buscar> <poner> [--aplicar]

Sin --aplicar solo ensena como quedaria. La descripcion, las etiquetas y la categoria se reenvian tal cual.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from upload import youtube  # noqa: E402

lang, vid, buscar, poner = sys.argv[1:5]
yt = youtube(lang)
leer = lambda: yt.videos().list(part="snippet", id=vid).execute()["items"][0]["snippet"]  # noqa: E731
sn = leer()
print("ANTES:  ", sn["title"])
print("Sale tambien en la descripcion:", sn.get("description", "").count(buscar), "| en etiquetas:",
      sum(buscar.lower() in t.lower() for t in sn.get("tags", [])))
if sn["title"].count(buscar) != 1:
    raise SystemExit(f"'{buscar}' sale {sn['title'].count(buscar)} veces en el titulo: no se cambia nada")
nuevo = sn["title"].replace(buscar, poner)
if len(nuevo) > 100:
    raise SystemExit(f"el titulo nuevo tiene {len(nuevo)} caracteres (maximo 100)")
print("DESPUES:", nuevo)
if "--aplicar" in sys.argv:
    cuerpo = {k: sn[k] for k in ("description", "tags", "categoryId", "defaultLanguage", "defaultAudioLanguage") if k in sn}
    yt.videos().update(part="snippet", body={"id": vid, "snippet": cuerpo | {"title": nuevo}}).execute()
    f = leer()
    print("EN YOUTUBE:", f["title"], "| descripcion intacta:", f.get("description") == sn.get("description"),
          "| etiquetas intactas:", f.get("tags") == sn.get("tags"))
