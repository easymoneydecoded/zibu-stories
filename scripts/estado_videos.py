"""Diagnostico (solo lectura): estado y numeros de los ultimos videos de cada canal (lo lanza estado.yml).

  python scripts/estado_videos.py pt,es 12
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from upload import CHANNEL, youtube  # noqa: E402

langs, n = sys.argv[1].split(","), int(sys.argv[2]) if len(sys.argv) > 2 else 12
for lang in langs:
    yt = youtube(lang)
    ch = yt.channels().list(part="contentDetails,statistics,status", mine=True).execute()["items"][0]
    print(f"===== {CHANNEL[lang]} ({lang}) subs={ch['statistics'].get('subscriberCount')} "
          f"status={ch.get('status')}")
    up = ch["contentDetails"]["relatedPlaylists"]["uploads"]
    ids = [i["contentDetails"]["videoId"] for i in
           yt.playlistItems().list(part="contentDetails", playlistId=up, maxResults=n).execute()["items"]]
    for v in yt.videos().list(part="snippet,status,statistics,contentDetails", id=",".join(ids)).execute()["items"]:
        s, st, sn = v["status"], v["statistics"], v["snippet"]
        print(f"{sn['publishedAt'][:16]} {v['id']} views={st.get('viewCount')} likes={st.get('likeCount')} "
              f"dur={v['contentDetails']['duration']} priv={s.get('privacyStatus')} up={s.get('uploadStatus')} "
              f"kids={s.get('madeForKids')} lic={s.get('license')} emb={s.get('embeddable')} "
              f"reject={s.get('rejectionReason')} fail={s.get('failureReason')} "
              f"rating={v['contentDetails'].get('contentRating')} region={v['contentDetails'].get('regionRestriction')} "
              f"lang={sn.get('defaultAudioLanguage')}/{sn.get('defaultLanguage')} | {sn['title'][:70]}")
    print()
