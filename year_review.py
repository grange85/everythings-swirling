#!/usr/bin/env python3
"""
year_review.py - build a "year in music" page from your scrobble database
-------------------------------------------------------------------------
Reads your SQLite scrobble DB and writes ONE self-contained HTML file (no
internet, no JavaScript, no libraries). Open it in a browser, email it, or
drop it on a website.

Usage:
    python year_review.py 2026
    python year_review.py 2026 --out review_2026.html
    python year_review.py 2026 --exclude "BBC" --exclude "Mixcloud"
    python year_review.py 2026 --tz Europe/London --db grange85_scrobbles.db

Notes:
  * Times are converted from UTC to --tz (default Europe/London), so days,
    months and the time-of-day chart match your actual listening.
  * --exclude hides any artist whose name contains the text (case-insensitive),
    from every figure on the page. Repeat it for several.
  * Hours are an ESTIMATE (plays x --minutes-per-play), because track lengths
    aren't stored in the database.
"""

import argparse
import glob
import html
import os
import re
import sqlite3
import sys
import unicodedata
from collections import Counter, defaultdict
from functools import lru_cache
from datetime import date, datetime, timedelta, timezone

try:
    from zoneinfo import ZoneInfo
except ImportError:          # very old Python
    ZoneInfo = None

MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
MONTH_FULL = ["January", "February", "March", "April", "May", "June", "July",
              "August", "September", "October", "November", "December"]
DOW = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
DOW_FULL = ["Mondays", "Tuesdays", "Wednesdays", "Thursdays", "Fridays", "Saturdays", "Sundays"]

esc = html.escape


# --- helpers -----------------------------------------------------------------

def find_db(arg):
    if arg:
        return arg
    if os.getenv("LASTFM_DB"):
        return os.environ["LASTFM_DB"]
    if os.getenv("LASTFM_USERNAME"):
        return f"{os.environ['LASTFM_USERNAME']}_scrobbles.db"
    found = glob.glob("*_scrobbles.db")
    if len(found) == 1:
        return found[0]
    sys.exit("Couldn't tell which database to use. Pass --db PATH.")


def get_tz(name):
    if ZoneInfo is None:
        print("Warning: zoneinfo unavailable, using UTC.")
        return timezone.utc
    try:
        return ZoneInfo(name)
    except Exception:
        print(f"Warning: time zone {name!r} not found, using UTC.")
        return timezone.utc


@lru_cache(maxsize=None)
def akey(name):
    """Match artists regardless of case, apostrophe style, accents, '&' vs 'and' and a leading 'The',
    so 'The Men They Couldn\u2019t Hang' and 'Men They Couldn't Hang' count as one artist."""
    s = unicodedata.normalize("NFKD", name.lower().replace("&", " and "))
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = re.sub(r"^\s*the\s+", "", s)
    s = re.sub(r"[\W_]+", "", s)
    return s or name.lower()


def fmt_day(d):
    return f"{d.day} {MON[d.month - 1]}"


def fmt_day_long(d):
    return f"{d.day} {MONTH_FULL[d.month - 1]}"


def plural(n, word, many=None):
    return f"{n:,} {word if n == 1 else (many or word + 's')}"


# --- data --------------------------------------------------------------------

def load_rows(path, exclude):
    if not os.path.exists(path):
        sys.exit(f"Database not found: {path}")
    con = sqlite3.connect(path)
    rows = con.execute(
        "SELECT timestamp_utc, artist, album, track FROM scrobbles ORDER BY timestamp_utc").fetchall()
    con.close()
    if exclude:
        ex = [e.lower() for e in exclude]
        rows = [r for r in rows if not any(e in r[1].lower() for e in ex)]
    return rows


def compute(rows, year, tz, minutes_per_play):
    ys = datetime(year, 1, 1, tzinfo=tz).timestamp()
    ye = datetime(year + 1, 1, 1, tzinfo=tz).timestamp()
    pys = datetime(year - 1, 1, 1, tzinfo=tz).timestamp()

    # most common spelling of each artist
    spell = defaultdict(Counter)
    for _, a, _, _ in rows:
        spell[akey(a)][a] += 1
    name = {k: c.most_common(1)[0][0] for k, c in spell.items()}

    # all-time facts per artist
    lifetime = Counter()
    first_ts = {}
    last_before = {}
    for ts, a, _, _ in rows:
        k = akey(a)
        lifetime[k] += 1
        first_ts.setdefault(k, ts)
        if ts < ys:
            last_before[k] = ts

    s = {"year": year, "tz": tz}
    s["prev_total"] = sum(1 for r in rows if pys <= r[0] < ys)

    artist_plays = Counter()
    album_plays = Counter()
    album_tracks = defaultdict(set)
    album_label = {}
    track_plays = Counter()
    track_label = {}
    month_plays = [0] * 12
    month_artist = [Counter() for _ in range(12)]
    day_plays = Counter()
    dow = [0] * 7
    hour = [0] * 24
    artist_months = defaultdict(set)
    day_artist = Counter()
    first_play = last_play = None
    total = 0

    for ts, a, al, t in rows:
        if not (ys <= ts < ye):
            continue
        total += 1
        ld = datetime.fromtimestamp(ts, tz)
        k = akey(a)
        artist_plays[k] += 1
        d = ld.date()
        day_plays[d] += 1
        month_plays[ld.month - 1] += 1
        month_artist[ld.month - 1][k] += 1
        dow[ld.weekday()] += 1
        hour[ld.hour] += 1
        artist_months[k].add(ld.month)
        day_artist[(d, k)] += 1
        tk = (k, t.lower())
        track_plays[tk] += 1
        track_label.setdefault(tk, (name[k], t))
        if al:
            ak = (k, al.lower())
            album_plays[ak] += 1
            album_tracks[ak].add(t.lower())
            album_label.setdefault(ak, (name[k], al))
        if first_play is None:
            first_play = (ld, name[k], t)
        last_play = (ld, name[k], t)

    s["total"] = total
    if total == 0:
        return s

    s["name"] = name
    s["artist_plays"] = artist_plays
    s["n_artists"] = len(artist_plays)
    s["n_albums"] = len(album_plays)
    s["n_tracks"] = len(track_plays)
    s["month_plays"] = month_plays
    s["month_artist"] = month_artist
    s["day_plays"] = day_plays
    s["dow"] = dow
    s["hour"] = hour
    s["first_play"] = first_play
    s["last_play"] = last_play
    s["hours"] = total * minutes_per_play / 60.0

    # top lists
    s["top_artists"] = [(name[k], "", n) for k, n in artist_plays.most_common(10)]
    s["top_tracks"] = [(track_label[k][1], track_label[k][0], n) for k, n in track_plays.most_common(10)]

    def album_rows(min_tracks):
        out = []
        for ak, plays in album_plays.items():
            nt = len(album_tracks[ak])
            if nt >= min_tracks:
                out.append((plays / nt, plays, ak))
        out.sort(key=lambda x: (-x[0], -x[1]))
        return out

    albums = album_rows(4)
    if len(albums) < 5:
        albums = album_rows(2)
    if len(albums) < 5:
        albums = album_rows(1)
    s["top_albums"] = [(album_label[ak][1], f"{album_label[ak][0]}, {plays:,} plays", spins)
                       for spins, plays, ak in albums[:10]]

    # activity
    days = sorted(day_plays)
    best = (0, None, None)
    prev = run_start = None
    run = 0
    for d in days:
        if prev is not None and (d - prev).days == 1:
            run += 1
        else:
            run, run_start = 1, d
        if run > best[0]:
            best = (run, run_start, d)
        prev = d
    s["streak"] = best
    s["active_days"] = len(days)
    busiest = max(day_plays, key=day_plays.get)
    s["busiest"] = (busiest, day_plays[busiest])
    (bd, bk), bn = day_artist.most_common(1)[0]
    s["binge"] = (bd, name[bk], bn)

    today = datetime.now(tz).date()
    s["days_so_far"] = (min(today, date(year, 12, 31)) - date(year, 1, 1)).days + 1
    s["months_so_far"] = today.month if today.year == year else 12
    s["today"] = today

    # artist of each month
    s["artist_of_month"] = [
        (m, name[c.most_common(1)[0][0]], c.most_common(1)[0][1]) if c else (m, None, 0)
        for m, c in enumerate(month_artist)]

    # discoveries / returns / regulars
    new = sorted(((k, n) for k, n in artist_plays.items() if first_ts[k] >= ys), key=lambda x: -x[1])
    s["new_count"] = len(new)
    s["new_artists"] = [(name[k], f"first heard {fmt_day(datetime.fromtimestamp(first_ts[k], tz).date())}", n)
                        for k, n in new[:10]]

    gap = 3 * 365 * 86400
    back = sorted(((k, n) for k, n in artist_plays.items()
                   if k in last_before and ys - last_before[k] >= gap), key=lambda x: -x[1])
    s["back_count"] = len(back)
    s["back_artists"] = [(name[k], f"last heard {datetime.fromtimestamp(last_before[k], tz).year}", n)
                         for k, n in back[:8]]

    need = max(2, s["months_so_far"] - 2)
    regulars = sorted(((k, len(m), artist_plays[k]) for k, m in artist_months.items() if len(m) >= need),
                      key=lambda x: (-x[1], -x[2]))
    s["regulars"] = [(name[k], f"played in {months} of {s['months_so_far']} months", n)
                     for k, months, n in regulars[:8]]

    # lifetime favourites
    order = [k for k, _ in artist_plays.most_common()]
    s["lifetime"] = []
    for k, life in lifetime.most_common(10):
        rank = order.index(k) + 1 if k in artist_plays else None
        s["lifetime"].append((name[k], life, artist_plays.get(k, 0), rank))
    return s


def check_artist(rows, text, year, tz):
    """Show every spelling of artists containing TEXT and how they are being grouped."""
    ys = datetime(year, 1, 1, tzinfo=tz).timestamp()
    ye = datetime(year + 1, 1, 1, tzinfo=tz).timestamp()
    t = text.lower()
    stats = {}
    for ts, a, _, _ in rows:
        if t in a.lower():
            r = stats.setdefault(a, [0, ts, ts, 0])
            r[0] += 1
            r[1] = min(r[1], ts)
            r[2] = max(r[2], ts)
            r[3] += 1 if ys <= ts < ye else 0
    if not stats:
        print(f"No artists contain {text!r}.")
        return
    day = lambda ts: datetime.fromtimestamp(ts, tz).strftime("%Y-%m-%d")
    print(f"\nArtists containing {text!r}:\n")
    print(f"  {'plays':>6}  {'first':10}  {'last':10}  {year:>5}  spelling  [grouped as]")
    for a, (n, first, last, yr) in sorted(stats.items(), key=lambda x: -x[1][0]):
        print(f"  {n:>6,}  {day(first)}  {day(last)}  {yr:>5,}  {a!r}  [{akey(a)}]")
    keys = {akey(a) for a in stats}
    print(f"\n{len(stats)} spelling(s) in the database; the page treats them as {len(keys)} artist(s).\n")


# --- HTML pieces -------------------------------------------------------------

def ranked(items, number_fmt=None):
    if not items:
        return '<p class="note">Nothing to show yet.</p>'
    top = max(v for _, _, v in items) or 1
    out = ['<ol class="rank">']
    for i, (label, sub, v) in enumerate(items, 1):
        shown = number_fmt(v) if number_fmt else f"{v:,}"
        subhtml = f'<span class="sub">{esc(sub)}</span>' if sub else ""
        out.append(
            f'<li><span class="n">{i}</span>'
            f'<span class="name">{esc(label)}{subhtml}</span>'
            f'<span class="c">{shown}</span>'
            f'<span class="bar"><i style="--w:{v / top * 100:.1f}%"></i></span></li>')
    out.append("</ol>")
    return "".join(out)


def columns(values, labels, hot=None, show_values=True, label_every=1):
    mx = max(values) or 1
    out = [f'<div class="cols" style="--n:{len(values)}">']
    for i, (v, lab) in enumerate(zip(values, labels)):
        cls = ' class="hot"' if hot == i else ""
        vtxt = f'<span class="v">{v:,}</span>' if show_values else ""
        ltxt = lab if i % label_every == 0 else ""
        out.append(
            f'<div class="col" title="{esc(str(lab))}: {v:,}">{vtxt}'
            f'<div class="track"><i{cls} style="height:{v / mx * 100:.1f}%"></i></div>'
            f'<span class="l">{esc(str(ltxt))}</span></div>')
    out.append("</div>")
    return "".join(out)


def heatmap(day_plays, year, today):
    jan1 = date(year, 1, 1)
    offset = jan1.weekday()
    ndays = (date(year + 1, 1, 1) - jan1).days
    cols = (offset + ndays + 6) // 7
    vals = sorted(v for v in day_plays.values() if v > 0)
    if vals:
        q = [vals[min(len(vals) - 1, int(len(vals) * p))] for p in (0.25, 0.5, 0.75)]
    else:
        q = [1, 2, 3]
    peak = max(day_plays, key=day_plays.get) if day_plays else None

    def level(n):
        return 0 if n == 0 else 1 + (n > q[0]) + (n > q[1]) + (n > q[2])

    cells = ['<i class="e"></i>'] * offset
    for i in range(ndays):
        d = jan1 + timedelta(days=i)
        n = day_plays.get(d, 0)
        if d > today:
            cls = "f"
        elif d == peak:
            cls = "peak"
        else:
            cls = f"l{level(n)}"
        cells.append(f'<i class="{cls}" title="{fmt_day(d)}: {plural(n, "play")}"></i>')

    labels = []
    for m in range(1, 13):
        col = (offset + (date(year, m, 1) - jan1).days) // 7
        labels.append(f'<span style="grid-column:{col + 1}">{MON[m - 1]}</span>')

    return (
        f'<div class="heatwrap" role="img" aria-label="Calendar heatmap of plays per day in {year}">'
        f'<div class="months" style="--cols:{cols}">{"".join(labels)}</div>'
        f'<div class="heat" style="--cols:{cols}">{"".join(cells)}</div>'
        '<div class="legend"><span>Fewer</span><i class="l0"></i><i class="l1"></i><i class="l2"></i>'
        '<i class="l3"></i><i class="l4"></i><span>More</span><i class="peak"></i><span>Your biggest day</span></div>'
        '</div>')


def section(title, note, body):
    note_html = f'<p class="note">{note}</p>' if note else ""
    return (f'<section><div class="side"><h2>{esc(title)}</h2>{note_html}</div>'
            f'<div class="body">{body}</div></section>')


CSS = """
:root{
  color-scheme: light dark;
  --paper:#eceff0; --ink:#17202b; --mute:#566370; --rule:#c8d0d5; --track:#d6dde1;
  --l0:#dde4e7; --l1:#b4cbd2; --l2:#7fa7b5; --l3:#3f7a8e; --l4:#17475a;
  --hot:#c98f0a; --faint:#e5eaec;
  --serif: "Iowan Old Style","Palatino Linotype",Palatino,"Book Antiqua",Georgia,serif;
  --sans: "Helvetica Neue",Helvetica,Arial,"Liberation Sans",sans-serif;
}
@media (prefers-color-scheme: dark){
  :root{
    --paper:#10161d; --ink:#e7ebee; --mute:#93a0ab; --rule:#2a3540; --track:#222d37;
    --l0:#1b252e; --l1:#27414d; --l2:#37687c; --l3:#5499b3; --l4:#a4d4e4;
    --hot:#e3a826; --faint:#151d25;
  }
}
*{box-sizing:border-box}
html{-webkit-text-size-adjust:100%}
body{margin:0;background:var(--paper);color:var(--ink);font:1.0625rem/1.6 var(--serif)}
.wrap{max-width:68rem;margin:0 auto;padding:0 clamp(1rem,4vw,2.5rem)}
header.hero{padding:clamp(2rem,6vw,4.5rem) 0 1.5rem}
.year{font:800 clamp(5.5rem,24vw,16rem)/.8 var(--sans);letter-spacing:-.055em;margin:0 0 1.4rem -.04em}
.lede{font-size:clamp(1.3rem,2.8vw,1.85rem);line-height:1.35;max-width:36rem;margin:0 0 .6rem}
.sublede{color:var(--mute);margin:0 0 2rem;max-width:40rem}
.heatwrap{overflow-x:auto;padding-bottom:.4rem}
.months,.heat{display:grid;grid-template-columns:repeat(var(--cols),1fr);min-width:44rem}
.months{font:.78rem var(--sans);color:var(--mute);margin-bottom:.3rem}
.months span{white-space:nowrap}
.heat{grid-template-rows:repeat(7,auto);grid-auto-flow:column;gap:3px}
.heat i{display:block;aspect-ratio:1;border-radius:2px}
.l0{background:var(--l0)} .l1{background:var(--l1)} .l2{background:var(--l2)}
.l3{background:var(--l3)} .l4{background:var(--l4)} .peak{background:var(--hot)}
.f{background:var(--faint)} .e{background:transparent}
.legend{display:flex;align-items:center;gap:.3rem;font:.78rem var(--sans);color:var(--mute);margin-top:.7rem;min-width:44rem}
.legend i{display:block;width:.8rem;height:.8rem;border-radius:2px}
.legend span:nth-of-type(2){margin-left:1rem}
section{border-top:1px solid var(--rule);padding:2rem 0 2.6rem;display:grid;gap:1.1rem 2.5rem}
@media (min-width:56rem){section{grid-template-columns:13rem minmax(0,1fr)}}
h2{font:400 1.6rem/1.2 var(--serif);margin:0 0 .4rem}
.note{color:var(--mute);font-size:.92rem;line-height:1.5;margin:0}
.facts{display:grid;grid-template-columns:repeat(auto-fit,minmax(13rem,1fr));gap:1.6rem 2rem;margin:0}
.facts dt{color:var(--mute);font-size:.92rem;margin:0 0 .15rem}
.facts dd{margin:0}
.facts .big{display:block;font:700 2.3rem/1.05 var(--sans);letter-spacing:-.03em;font-variant-numeric:tabular-nums}
.facts .small{display:block;color:var(--mute);font-size:.92rem;line-height:1.4;margin-top:.15rem}
ol.rank{list-style:none;margin:0;padding:0}
.rank li{display:grid;grid-template-columns:2.2rem minmax(0,1fr) auto;column-gap:.8rem;align-items:baseline;padding:.55rem 0 .6rem;border-bottom:1px solid var(--rule)}
.rank .n{font:600 .88rem var(--sans);color:var(--mute);font-variant-numeric:tabular-nums}
.rank .name{overflow-wrap:anywhere}
.rank .sub{display:block;color:var(--mute);font-size:.9rem;line-height:1.35}
.rank .c{font:600 1rem var(--sans);font-variant-numeric:tabular-nums}
.rank .bar{grid-column:2 / 4;height:4px;background:var(--track);border-radius:2px;overflow:hidden;margin-top:.45rem}
.rank .bar i{display:block;height:100%;width:var(--w);background:var(--l3)}
.rank li:first-child .bar i{background:var(--hot)}
.cols{display:grid;grid-template-columns:repeat(var(--n),minmax(0,1fr));gap:clamp(.15rem,1vw,.5rem)}
.col{display:flex;flex-direction:column;align-items:stretch;gap:.3rem;min-width:0}
.col .v{font:600 .72rem var(--sans);color:var(--mute);text-align:center;font-variant-numeric:tabular-nums;white-space:nowrap}
.col .track{height:9.5rem;display:flex;align-items:flex-end}
.col .track i{display:block;width:100%;background:var(--l3);border-radius:2px 2px 0 0;min-height:2px}
.col .track i.hot{background:var(--hot)}
.col .l{font:.76rem var(--sans);color:var(--mute);text-align:center;white-space:nowrap}
.pair{display:grid;gap:2.4rem}
@media (min-width:44rem){.pair.two{grid-template-columns:1fr 1fr}}
h3{font:600 1rem var(--sans);margin:0 0 .9rem}
.plain{list-style:none;margin:0;padding:0}
.plain li{display:grid;grid-template-columns:3.2rem minmax(0,1fr) auto;gap:.8rem;padding:.4rem 0;border-bottom:1px solid var(--rule);align-items:baseline}
.plain .m{font:600 .88rem var(--sans);color:var(--mute)}
.plain .c{font:600 .95rem var(--sans);font-variant-numeric:tabular-nums}
table{border-collapse:collapse;width:100%}
th,td{text-align:right;padding:.5rem 0;border-bottom:1px solid var(--rule);font-variant-numeric:tabular-nums}
th{font:600 .85rem var(--sans);color:var(--mute);vertical-align:bottom}
th:first-child,td:first-child{text-align:left;padding-right:1rem}
td{font-family:var(--sans);font-size:.95rem}
td:first-child{font-family:var(--serif);font-size:1.0625rem}
footer{border-top:1px solid var(--rule);padding:1.6rem 0 3rem;color:var(--mute);font-size:.9rem}
footer p{margin:.2rem 0;max-width:44rem}
@media print{body{background:#fff;color:#000}.heatwrap{overflow:visible}}
"""

def build_html(s, excluded, minutes_per_play, owner="Andy"):
    y = s["year"]
    total = s["total"]
    top_name, _, top_plays = s["top_artists"][0]
    poss = f"{owner}’" if owner.lower().endswith("s") else f"{owner}’s"
    page_title = f"{poss} {y} in music"

    # hero copy
    lede = (f"{total:,} plays from {plural(s['n_artists'], 'artist')}. "
            f"{esc(top_name)} was the most played, with {top_plays:,}.")
    delta = ""
    prev = s["prev_total"]
    if prev:
        diff = total - prev
        pct = abs(diff) / prev * 100
        word = "more" if diff >= 0 else "fewer"
        delta = f"That's {pct:.0f}% {word} than {y - 1}, which had {prev:,} plays."
        if y == s["today"].year and s["today"] < date(y, 12, 31):
            delta += f" ({y} isn't finished yet.)"
    elif y == s["today"].year and s["today"] < date(y, 12, 31):
        delta = f"{y} isn't finished yet."

    # highlights
    streak_n, streak_a, streak_b = s["streak"]
    busy_d, busy_n = s["busiest"]
    bd, bartist, bn = s["binge"]
    fp, lp = s["first_play"], s["last_play"]
    hrs = s["hours"]
    time_big = f"about {hrs:,.0f} hours" if hrs < 48 else f"about {hrs / 24:,.1f} days"
    facts = f"""<dl class="facts">
<div><dt>Plays</dt><dd><span class="big">{total:,}</span><span class="small">{s['n_tracks']:,} different tracks from {s['n_albums']:,} albums</span></dd></div>
<div><dt>Listening time</dt><dd><span class="big">{time_big}</span><span class="small">An estimate, at {minutes_per_play:g} minutes a play</span></dd></div>
<div><dt>Active days</dt><dd><span class="big">{s['active_days']}</span><span class="small">out of {s['days_so_far']} days</span></dd></div>
<div><dt>Longest streak</dt><dd><span class="big">{plural(streak_n, 'day')}</span><span class="small">{fmt_day(streak_a)} to {fmt_day(streak_b)}</span></dd></div>
<div><dt>Busiest day</dt><dd><span class="big">{busy_n:,}</span><span class="small">{plural(busy_n, 'play')} on {fmt_day_long(busy_d)}</span></dd></div>
<div><dt>Biggest binge</dt><dd><span class="big">{bn}</span><span class="small">plays of {esc(bartist)} on {fmt_day_long(bd)}</span></dd></div>
<div><dt>First play of the year</dt><dd>{esc(fp[2])}<span class="small">{esc(fp[1])}, {fp[0].hour:02d}:{fp[0].minute:02d} on {fmt_day(fp[0].date())}</span></dd></div>
<div><dt>Latest play</dt><dd>{esc(lp[2])}<span class="small">{esc(lp[1])}, {lp[0].hour:02d}:{lp[0].minute:02d} on {fmt_day(lp[0].date())}</span></dd></div>
</dl>"""

    # months
    mp = s["month_plays"]
    hot_m = mp.index(max(mp))
    month_chart = columns(mp, MON, hot=hot_m)
    aom = ['<ul class="plain">']
    for m, artist, n in s["artist_of_month"]:
        if artist:
            aom.append(f'<li><span class="m">{MON[m]}</span><span>{esc(artist)}</span>'
                       f'<span class="c">{n:,}</span></li>')
    aom.append("</ul>")
    month_body = month_chart + '<h3 style="margin-top:2.2rem">Most played artist each month</h3>' + "".join(aom)

    # rhythms
    dow, hour = s["dow"], s["hour"]
    rhythm_body = (
        '<div class="pair">'
        f'<div><h3>By day of the week</h3>{columns(dow, DOW, hot=dow.index(max(dow)))}</div>'
        f'<div><h3>By time of day</h3>{columns(hour, [f"{h:02d}" for h in range(24)], hot=hour.index(max(hour)), show_values=False, label_every=3)}</div>'
        '</div>')
    busiest_dow = DOW_FULL[dow.index(max(dow))]
    busiest_hour = hour.index(max(hour))
    rhythm_note = (f"{busiest_dow} were the busiest days, and {busiest_hour:02d}:00 to "
                   f"{(busiest_hour + 1) % 24:02d}:00 the busiest hour. Local time.")

    # lifetime table
    rows = ['<table><thead><tr><th>Artist</th><th>All time</th><th>' + str(y) + '</th><th>Rank in ' + str(y) + '</th></tr></thead><tbody>']
    for artist, life, yr, rank in s["lifetime"]:
        rows.append(f"<tr><td>{esc(artist)}</td><td>{life:,}</td><td>{yr:,}</td><td>{'#' + str(rank) if rank else '-'}</td></tr>")
    rows.append("</tbody></table>")

    new_note = f"{s['new_count']:,} artists were heard for the first time this year. These played the most."
    back_note = (f"{s['back_count']:,} artists came back after at least three years away."
                 if s["back_count"] else "Nobody came back after three years or more.")

    parts = [
        section("Artists", "Plays this year.", ranked(s["top_artists"])),
        section("Albums",
                "Ranked by estimated full listens: plays divided by the number of different tracks played. "
                "Albums with very few tracks are left out when there are enough others.",
                ranked(s["top_albums"], number_fmt=lambda v: f"{v:.1f}")),
        section("Tracks", "Plays this year.", ranked(s["top_tracks"])),
        section("Month by month", "Plays per month.", month_body),
        section("Listening habits", rhythm_note, rhythm_body),
        section("First-time artists", new_note, ranked(s["new_artists"])),
        section("Back after years", back_note, ranked(s["back_artists"]) if s["back_artists"] else ""),
        section("Always there", "Artists played in nearly every month.", ranked(s["regulars"])),
        section("All-time favourites", f"The ten most played artists overall, and how they did in {y}.", "".join(rows)),
    ]

    foot = [f"Built from {esc(poss)} scrobble database on {datetime.now().strftime('%d %B %Y')}.",
            f"Times are shown in {getattr(s['tz'], 'key', 'UTC')}."]
    if excluded:
        foot.append("Left out: artists matching " + ", ".join(f"“{esc(e)}”" for e in excluded) + ".")

    return f"""<!doctype html>
<html lang="en-GB">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(page_title)}</title>
<style>{CSS}</style>
</head>
<body>
<div class="wrap">
<header class="hero">
<p class="kicker">{esc(poss)} year in music</p>
<h1 class="year">{y}</h1>
<p class="lede">{lede}</p>
<p class="sublede">{esc(delta)}</p>
{heatmap(s['day_plays'], y, s['today'])}
</header>
{section("The year in numbers", "", facts)}
{''.join(parts)}
<footer>{''.join(f'<p>{line}</p>' for line in foot)}</footer>
</div>
</body>
</html>
"""


# --- main --------------------------------------------------------------------

def main():
    p = argparse.ArgumentParser(description="Generate a year-in-music HTML page from your scrobble DB")
    p.add_argument("year", type=int, nargs="?", help="year to review (default: this year)")
    p.add_argument("--db", help="path to the SQLite DB (default: auto-detect)")
    p.add_argument("--out", help="output file (default: review_YEAR.html)")
    p.add_argument("--tz", default="Europe/London", help="time zone for days/hours (default Europe/London)")
    p.add_argument("--exclude", action="append", default=[], metavar="TEXT",
                   help="leave out artists whose name contains TEXT (repeatable)")
    p.add_argument("--check", metavar="TEXT", help="show how artists containing TEXT are spelled and grouped, then exit")
    p.add_argument("--minutes-per-play", type=float, default=3.5, help="used for the listening-time estimate")
    p.add_argument("--name", default="Andy", help="whose stats these are (default: Andy)")
    args = p.parse_args()

    tz = get_tz(args.tz)
    year = args.year or datetime.now(tz).year
    out = args.out or f"review_{year}.html"

    rows = load_rows(find_db(args.db), args.exclude)
    if args.check:
        check_artist(rows, args.check, year, tz)
        return
    s = compute(rows, year, tz, args.minutes_per_play)
    if s["total"] == 0:
        sys.exit(f"No scrobbles found for {year}.")

    with open(out, "w", encoding="utf-8") as f:
        f.write(build_html(s, args.exclude, args.minutes_per_play, args.name))

    print(f"Wrote {out}: {s['total']:,} plays in {year}.")


if __name__ == "__main__":
    main()
