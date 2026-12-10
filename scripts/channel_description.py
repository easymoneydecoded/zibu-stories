"""Descripcion de los canales (lo lanza descripcion.yml: los tokens solo estan en GitHub).

  python scripts/channel_description.py leer es,pt,en    imprime la descripcion actual de cada canal
  python scripts/channel_description.py poner es,en      pone public/branding/descripcion-<lang>.txt

Solo cambia brandingSettings.channel.description; el resto (banner, palabras clave, pais) se reenvia tal cual.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from upload import CHANNEL, youtube  # noqa: E402

BASE = Path(__file__).resolve().parent.parent
accion, langs = sys.argv[1], sys.argv[2].split(",")

for lang in langs:
    yt = youtube(lang)
    ch = yt.channels().list(part="brandingSettings", mine=True).execute()["items"][0]
    bs = ch["brandingSettings"]
    if accion == "poner":
        texto = (BASE / "public" / "branding" / f"descripcion-{lang}.txt").read_text(encoding="utf-8").strip()
        bs.setdefault("channel", {})["description"] = texto
        yt.channels().update(part="brandingSettings", body={"id": ch["id"], "brandingSettings": bs}).execute()
        ch = yt.channels().list(part="brandingSettings", mine=True).execute()["items"][0]
    print(f"===== {CHANNEL[lang]} ({lang})")
    print(ch["brandingSettings"].get("channel", {}).get("description", "(sin descripcion)"))
    print()
