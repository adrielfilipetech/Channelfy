"""Deterministic fictional data, in memory only. No database access."""
from datetime import datetime, timedelta
from .db import TZ

VIDEOS = [
    ("Figma do zero ao avançado | Guia completo", "figma", 31, 184230, 12480, 843),
    ("Como criei um site incrível com o Framer", "framer", 23, 128450, 9274, 612),
    ("7 ferramentas de IA para designers", "ai", 18, 96720, 8153, 504),
    ("Design System na prática: do início ao fim", "system", 12, 85340, 5172, 387),
    ("Tipografia: como combinar fontes no design", "type", 9, 62394, 4247, 330),
    ("Meu processo de criação de interfaces", "ui", 5, 34917, 3157, 196),
]
TRAFFIC = [16200, 18100, 14400, 17600, 22800, 18500, 24800, 21500, 19900, 26400,
           27300, 24200, 21900, 28200, 32500, 29900, 27400, 31400, 36500, 26000,
           28500, 25200, 33900, 31200, 39800, 34200, 31700, 36700,
           18600, 23800, 22100, 28900, 25700, 24100, 31800, 35400, 28300, 26500,
           30600, 29600, 38000, 41700, 36400, 31800, 35100, 33700, 39700, 45200,
           41100, 36200, 38300, 34800, 41900, 46300, 42100, 48700]
CHANNEL_ID = "exemplo"


def data(now):
    end = now.astimezone(TZ).replace(second=0, microsecond=0) - timedelta(minutes=5)
    channel = dict(id=CHANNEL_ID, title="Design Lab", handle="@designlab", image="/static/art/avatar.svg",
                   hours=1, launch_days=7, last_at=end, next_at=end + timedelta(hours=1))
    videos = [dict(id=slug, title=title, image=f"/static/art/{slug}.svg", pinned=False,
                   published=end - timedelta(days=age), seen=end)
              for title, slug, age, *_ in VIDEOS]
    runs = [dict(at=end-timedelta(hours=h), count=len(videos), error=None, origin="Automática") for h in range(24)]
    return [channel], videos, runs


def observations(now, start, stop):
    end = data(now)[0][0]["last_at"]
    rows = []
    for i in range(56):
        age = 55-i
        day = end.date()-timedelta(days=age)
        if not start.date() <= day < stop.date():
            continue
        base = datetime.combine(day, end.time(), tzinfo=TZ).replace(hour=0)
        for h in range(end.hour+1 if age == 0 else 24):
            at = base + timedelta(hours=h)
            fraction = (h+1)/(end.hour+1 if age == 0 else 24)
            # The example includes daily increments for comparison (unavailable from public counters).
            daily = TRAFFIC[i]
            subs = int(0.009*daily + (i*137)%180)
            uploads = int(age in (5, 9, 12, 18, 23, 31, 40, 45, 50))
            rows.append(dict(at=at, video="", views=6248350-sum(TRAFFIC[i+1:])-round(daily*(1-fraction)),
                             subscribers=128400-sum(int(0.009*x+(k*137)%180) for k, x in enumerate(TRAFFIC) if k>i)
                             -round(subs*(1-fraction)),
                             uploads=186-sum(age>n for n in (5, 9, 12, 18, 23, 31, 40, 45, 50)),
                             daily=dict(views=round(daily*fraction), subscribers=round(subs*fraction), uploads=uploads)))
            for v, (_, slug, days, views, likes, comments) in enumerate(VIDEOS):
                if at < end - timedelta(days=days):
                    continue
                # Vary the daily traffic of each fictional video.
                elapsed = (days-age+fraction)/(days+1)
                factor = elapsed**(0.52+v*.11)
                rows.append(dict(at=at, video=slug, views=round(views*factor),
                                 likes=round(likes*factor), comments=round(comments*factor)))
    return rows
