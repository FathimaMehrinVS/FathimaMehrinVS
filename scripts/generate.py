#!/usr/bin/env python3
"""Generates the SVG panels used by README.md.

Data sources (nothing is hardcoded or invented):
  * GitHub GraphQL API  -> stars, commits, PRs, issues, repos, contribution calendar
                           (token: PROFILE_TOKEN secret, falls back to GITHUB_TOKEN)
  * github.com contribution page -> calendar fallback when no token is available
  * WakaTime API        -> coding time, daily average, best day, languages
                           (secret: WAKATIME_API_KEY)

Usage:  python scripts/generate.py [--out assets] [--sample]
  --sample renders clearly-marked placeholder numbers for layout previews only.
Only the Python standard library is used.
"""
import argparse, base64, datetime as dt, html, json, math, os, re, sys
import urllib.error, urllib.request

USER = "FathimaMehrinVS"
NAME = "Fathima Mehrin V S"
W = 760
UA = {"User-Agent": "profile-dashboard"}

C = dict(bg="#090c13", panel="#0d111a", tile="#0b0f17", line="#1b2433", track="#18202d",
         cyan="#22e5ff", purple="#a78bfa", green="#4ade80", yellow="#fbbf24",
         text="#e6edf3", mute="#7d8590", dim="#4b5563")
MONO = "ui-monospace, SFMono-Regular, Menlo, Consolas, 'Liberation Mono', 'DejaVu Sans Mono', monospace"
HEAT = ["#141a25", "#0e4a57", "#13859a", "#1bc0d8", "#22e5ff"]
LANG_COLORS = ["#4ade80", "#22e5ff", "#a78bfa", "#fbbf24", "#f472b6", "#fb923c"]
MILESTONES = [5, 10, 25, 50, 100, 250, 500, 1000, 2500, 5000, 10000, 25000, 50000, 100000]
e = html.escape

# ------------------------------------------------------------------ http
def http(url, headers=None, data=None, timeout=30):
    req = urllib.request.Request(url, data=data, headers={**UA, **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")

def gql(query, variables, token):
    body = json.dumps({"query": query, "variables": variables}).encode()
    out = json.loads(http("https://api.github.com/graphql",
                          {"Authorization": f"bearer {token}", "Content-Type": "application/json"}, body))
    if out.get("errors") and not out.get("data"):
        raise RuntimeError(out["errors"])
    return out["data"]

# ------------------------------------------------------------------ github data
LEVELS = {"NONE": 0, "FIRST_QUARTILE": 1, "SECOND_QUARTILE": 2, "THIRD_QUARTILE": 3, "FOURTH_QUARTILE": 4}

def scrape_calendar(user, frm=None, to=None):
    url = f"https://github.com/users/{user}/contributions"
    if frm: url += f"?from={frm}&to={to}"
    t = http(url)
    days = {}
    for m in re.finditer(r'<td[^>]*data-date="([^"]+)"[^>]*id="([^"]+)"[^>]*data-level="(\d)"', t):
        days[m.group(2)] = [m.group(1), 0, int(m.group(3))]
    for m in re.finditer(r'for="(contribution-day-[^"]+)"[^>]*>\s*([^<]*?)\s*</tool-tip>', t):
        n = re.match(r"(\d+) contribution", m.group(2))
        if m.group(1) in days: days[m.group(1)][1] = int(n.group(1)) if n else 0
    return sorted((dt.date.fromisoformat(d), c, l) for d, c, l in days.values())

def github_data(token):
    stats, days, joined, total_all = None, None, None, None
    if token:
        try:
            q = """query($l:String!){user(login:$l){createdAt
              pullRequests{totalCount} issues{totalCount}
              contributionsCollection{totalCommitContributions
                commitContributionsByRepository(maxRepositories:100){repository{nameWithOwner}}
                issueContributionsByRepository(maxRepositories:100){repository{nameWithOwner}}
                pullRequestContributionsByRepository(maxRepositories:100){repository{nameWithOwner}}
                contributionCalendar{totalContributions weeks{contributionDays{date contributionCount contributionLevel}}}}}}"""
            u = gql(q, {"l": USER}, token)["user"]
            cc = u["contributionsCollection"]
            repos = set()
            for k in ("commitContributionsByRepository", "issueContributionsByRepository",
                      "pullRequestContributionsByRepository"):
                repos |= {x["repository"]["nameWithOwner"] for x in cc[k]}
            stars, after = 0, None
            while True:
                r = gql("""query($l:String!,$a:String){user(login:$l){repositories(ownerAffiliations:OWNER,
                  isFork:false,first:100,after:$a){nodes{stargazerCount} pageInfo{hasNextPage endCursor}}}}""",
                        {"l": USER, "a": after}, token)["user"]["repositories"]
                stars += sum(n["stargazerCount"] for n in r["nodes"])
                if not r["pageInfo"]["hasNextPage"]: break
                after = r["pageInfo"]["endCursor"]
            stats = dict(stars=stars, commits=cc["totalCommitContributions"], prs=u["pullRequests"]["totalCount"],
                         issues=u["issues"]["totalCount"], repos=len(repos))
            days = sorted((dt.date.fromisoformat(d["date"]), d["contributionCount"], LEVELS[d["contributionLevel"]])
                          for w in cc["contributionCalendar"]["weeks"] for d in w["contributionDays"])
            joined = dt.datetime.fromisoformat(u["createdAt"].replace("Z", "+00:00")).date()
            ys = range(joined.year, dt.date.today().year + 1)
            alias = " ".join(f'y{y}:contributionsCollection(from:"{y}-01-01T00:00:00Z",to:"{y}-12-31T23:59:59Z")'
                             "{contributionCalendar{totalContributions}}" for y in ys)
            r = gql("query($l:String!){user(login:$l){%s}}" % alias, {"l": USER}, token)["user"]
            total_all = sum(v["contributionCalendar"]["totalContributions"] for v in r.values())
        except Exception as ex:
            print("GraphQL failed:", ex, file=sys.stderr)
    if days is None:
        try: days = scrape_calendar(USER)
        except Exception as ex: print("calendar scrape failed:", ex, file=sys.stderr)
    return stats, days, joined, total_all

def streaks(days):
    if not days: return 0, None, 0, None
    cur, i = 0, len(days) - 1
    if days[i][1] == 0: i -= 1          # today may not have contributions yet
    end = days[i][0] if i >= 0 else None
    while i >= 0 and days[i][1] > 0: cur += 1; i -= 1
    cur_start = days[i + 1][0] if cur else None
    best, best_rng, run, s = 0, None, 0, None
    for d, c, _ in days:
        if c > 0:
            if run == 0: s = d
            run += 1
            if run > best: best, best_rng = run, (s, d)
        else: run = 0
    return cur, cur_start, best, best_rng

# ------------------------------------------------------------------ wakatime
def wakatime(key):
    if not key: return None
    auth = {"Authorization": "Basic " + base64.b64encode(key.encode()).decode()}
    for rng in ("all_time", "last_year", "last_6_months", "last_30_days", "last_7_days"):
        try:
            d = json.loads(http(f"https://wakatime.com/api/v1/users/current/stats/{rng}", auth))["data"]
        except urllib.error.HTTPError as ex:
            print(f"wakatime {rng}: HTTP {ex.code}", file=sys.stderr); continue
        except Exception as ex:
            print(f"wakatime {rng}: {ex}", file=sys.stderr); continue
        if d.get("is_up_to_date") is False or not d.get("total_seconds"): continue
        best = d.get("best_day") or {}
        return dict(total=d["total_seconds"], avg=d.get("daily_average") or 0,
                    best_date=best.get("date"), best_secs=best.get("total_seconds", 0),
                    start=(d.get("start") or "")[:10], range=rng,
                    langs=[dict(name=l["name"], secs=l["total_seconds"], pct=l["percent"])
                           for l in d.get("languages", [])][:5])
    return None

# ------------------------------------------------------------------ svg helpers
def hm(s):
    s = int(s); return f"{s // 3600}h {s % 3600 // 60}m"
def fmt(n): return "—" if n is None else f"{n:,}"
def dshort(d): return d.strftime("%b ") + str(d.day)

def base(h, body, extra_css=""):
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{h}" viewBox="0 0 {W} {h}" fill="none" role="img">
<style>
text{{font-family:{MONO};}}
.k{{fill:{C['mute']};font-size:12px;letter-spacing:.14em}}
.s{{fill:{C['mute']};font-size:12.5px}}
.b{{font-weight:700}}
.in{{animation:in .7s ease-out backwards}}
@keyframes in{{from{{opacity:0;transform:translateY(6px)}}}}
.arc{{animation:sweep 1.3s cubic-bezier(.2,.7,.2,1) backwards}}
@keyframes sweep{{from{{stroke-dashoffset:var(--c)}}}}
.bar{{transform-box:fill-box;transform-origin:left;animation:grow 1.1s cubic-bezier(.2,.7,.2,1) backwards}}
@keyframes grow{{from{{transform:scaleX(0)}}}}
.blink{{animation:bl 1.1s steps(1) infinite}}
@keyframes bl{{50%{{opacity:0}}}}
.pulse{{animation:pl 2.4s ease-in-out infinite}}
@keyframes pl{{50%{{opacity:.45}}}}
{extra_css}
</style>
<defs>
<filter id="glow" x="-40%" y="-40%" width="180%" height="180%"><feGaussianBlur stdDeviation="3" result="b"/><feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge></filter>
<filter id="soft" x="-20%" y="-20%" width="140%" height="140%"><feGaussianBlur stdDeviation="1.6" result="b"/><feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge></filter>
<linearGradient id="hair" x1="0" x2="1"><stop offset="0" stop-color="{C['cyan']}" stop-opacity="0"/><stop offset=".25" stop-color="{C['cyan']}"/><stop offset=".75" stop-color="{C['purple']}"/><stop offset="1" stop-color="{C['purple']}" stop-opacity="0"/></linearGradient>
<linearGradient id="gbar" x1="0" x2="1"><stop offset="0" stop-color="#1bc0d8"/><stop offset="1" stop-color="{C['cyan']}"/></linearGradient>
<pattern id="dots" width="18" height="18" patternUnits="userSpaceOnUse"><circle cx="1" cy="1" r=".8" fill="#161d2a"/></pattern>
</defs>
<rect x=".5" y=".5" width="{W-1}" height="{h-1}" rx="16" fill="{C['bg']}" stroke="{C['line']}"/>
<rect x="1" y="1" width="{W-2}" height="{h-2}" rx="15" fill="url(#dots)" opacity=".7"/>
<rect x="60" y=".5" width="{W-120}" height="1.5" fill="url(#hair)" opacity=".9"/>
{body}
</svg>"""

def label(n, text, x=30, y=38):
    return (f'<text x="{x}" y="{y}" class="k"><tspan fill="{C["cyan"]}">{n}</tspan>'
            f'<tspan fill="{C["dim"]}"> / </tspan>{e(text)}</text>')

def ring(cx, cy, r, frac, color, sw=5, delay=0):
    c = 2 * math.pi * r
    out = f'<circle cx="{cx}" cy="{cy}" r="{r}" stroke="{C["track"]}" stroke-width="{sw}"/>'
    frac = max(0, min(1, frac))
    if frac > 0:
        out += (f'<circle class="arc" cx="{cx}" cy="{cy}" r="{r}" stroke="{color}" stroke-width="{sw}" '
                f'stroke-linecap="round" stroke-dasharray="{c:.2f} {c:.2f}" '
                f'style="--c:{c:.2f};stroke-dashoffset:{c * (1 - frac):.2f};animation-delay:{delay}s" '
                f'transform="rotate(-90 {cx} {cy})" filter="url(#soft)"/>')
    return out

def milestone(v):
    if v is None: return None, 0
    nxt = next((m for m in MILESTONES if m > v), MILESTONES[-1])
    return nxt, v / nxt

def sample_mark(on):
    return (f'<text x="{W-30}" y="38" text-anchor="end" class="k" fill="{C["yellow"]}" '
            f'style="fill:{C["yellow"]}">PREVIEW · SAMPLE NUMBERS</text>') if on else ""

# ------------------------------------------------------------------ panels
def panel_header():
    dot = lambda x, c: f'<circle cx="{x}" cy="26" r="5.5" fill="{c}" opacity=".85"/>'
    P = lambda s: f'<tspan fill="{C["green"]}">$</tspan><tspan fill="{C["text"]}"> {s}</tspan>'
    def line(x, y, delay, inner, fs=14):
        return f'<g class="in" style="animation-delay:{delay:.2f}s"><text x="{x}" y="{y}" font-size="{fs}">{inner}</text></g>'
    foc = ["artificial intelligence &amp; ML", "agentic AI", "data engineering", "backend development", "software engineering"]
    left = line(30, 190, .6, P("cat focus.yml")) + line(30, 218, .75, f'<tspan fill="{C["yellow"]}">interests:</tspan>')
    for i, t in enumerate(foc):
        left += line(46, 246 + i * 25, .9 + i * .12, f'<tspan fill="{C["purple"]}">-</tspan><tspan fill="{C["text"]}"> {t}</tspan>')
    groups = [("languages", ["python", "c", "java", "javascript", "sql"]), ("frameworks", ["react", "fastapi", "flutter"]),
              ("data", ["numpy", "pandas", "scikit-learn"]), ("tools", ["git", "github"])]
    right, y = line(410, 190, .9, P("ls stack/")), 222
    sep = f'<tspan fill="{C["dim"]}"> · </tspan>'
    for gi, (g, items) in enumerate(groups):
        right += line(410, y, 1 + gi * .18, f'<tspan fill="{C["yellow"]}">{g}/</tspan>', 13)
        right += line(426, y + 21, 1.05 + gi * .18, f'<tspan fill="{C["cyan"]}">' + sep.join(items) + '</tspan>')
        y += 46
    body = f"""
{dot(30, C['cyan'])}{dot(50, C['purple'])}{dot(70, C['green'])}
<text x="{W/2}" y="31" text-anchor="middle" class="s">fathima@mits : ~/profile</text>
<line x1="1" x2="{W-1}" y1="52" y2="52" stroke="{C['line']}"/>
<text x="30" y="108" font-size="34" font-weight="700" fill="{C['text']}" filter="url(#soft)" class="in">{e(NAME)}</text>
<text x="30" y="136" font-size="14" class="in" style="animation-delay:.2s"><tspan fill="{C['cyan']}">b.tech cse</tspan><tspan fill="{C['dim']}"> · </tspan><tspan fill="{C['mute']}">Muthoot Institute of Technology and Science</tspan></text>
<line x1="30" x2="{W-30}" y1="158" y2="158" stroke="{C['line']}" stroke-dasharray="2 5"/>
{left}{right}
<line x1="30" x2="{W-30}" y1="398" y2="398" stroke="{C['line']}"/>
<text x="30" y="428" font-size="14" fill="{C['green']}">$</text><rect class="blink" x="46" y="415" width="8" height="16" fill="{C['cyan']}"/>
"""
    return base(450, body)

def panel_stats(st, joined, total_all, sample):
    st = st or {}
    items = [("stars earned", st.get("stars"), C["yellow"]), ("commits · last year", st.get("commits"), C["cyan"]),
             ("pull requests", st.get("prs"), C["purple"]), ("issues opened", st.get("issues"), C["green"]),
             ("repos contributed to", st.get("repos"), C["cyan"]), ("contributions · total", total_all, C["purple"])]
    tw, th, gx = 224, 84, 14
    body = label("01", "GITHUB") + sample_mark(sample)
    for i, (lab, v, col) in enumerate(items):
        x, y = 30 + (i % 3) * (tw + gx), 62 + (i // 3) * (th + gx)
        nxt, frac = milestone(v)
        body += (f'<g class="in" style="animation-delay:{i*.08:.2f}s"><rect x="{x}" y="{y}" width="{tw}" height="{th}" rx="12" fill="{C["tile"]}" stroke="{C["line"]}"/>'
                 + ring(x + 14 + 29, y + th / 2, 25, frac, col, 5, i * .08)
                 + f'<text x="{x+14+29}" y="{y+th/2+4.5}" text-anchor="middle" font-size="11" fill="{C["mute"]}">{"" if nxt is None else str(round(frac*100)) + "%"}</text>'
                 + f'<text x="{x+88}" y="{y+39}" font-size="26" font-weight="700" fill="{col}" filter="url(#soft)">{fmt(v)}</text>'
                 + f'<text x="{x+88}" y="{y+59}" class="s">{lab}</text>'
                 + (f'<text x="{x+88}" y="{y+75}" font-size="10.5" fill="{C["dim"]}">next milestone {nxt}</text>' if nxt else "")
                 + '</g>')
    h = 62 + 2 * th + gx + 28
    return base(h, body)

def panel_activity(days, joined, total_all):
    days = days or []
    cur, cur_start, best, brng = streaks(days)
    year_total = sum(c for _, c, _ in days)
    body = label("02", "ACTIVITY")
    # streak ring
    cx, cy = 100, 118
    body += ring(cx, cy, 40, min(cur / max(best, 1), 1), C["cyan"], 6)
    body += f'<text x="{cx}" y="{cy+9}" text-anchor="middle" font-size="28" font-weight="700" fill="{C["purple"]}" filter="url(#soft)">{cur}</text>'
    body += f'<text x="{cx}" y="{cy+66}" text-anchor="middle" font-size="12.5" font-weight="700" fill="{C["cyan"]}">current streak</text>'
    body += f'<text x="{cx}" y="{cy+83}" text-anchor="middle" class="s">{("since " + dshort(cur_start)) if cur else "no active streak"}</text>'
    body += f'<line x1="200" x2="200" y1="66" y2="214" stroke="{C["line"]}"/>'
    # longest
    rng = f"{dshort(brng[0])} – {dshort(brng[1])}" if brng else "—"
    body += (f'<text x="330" y="124" text-anchor="middle" font-size="34" font-weight="700" fill="{C["green"]}" filter="url(#soft)">{best}</text>'
             f'<text x="330" y="150" text-anchor="middle" font-size="12.5" font-weight="700" fill="{C["green"]}">longest streak</text>'
             f'<text x="330" y="168" text-anchor="middle" class="s">{rng}</text>'
             f'<line x1="460" x2="460" y1="66" y2="214" stroke="{C["line"]}"/>')
    # totals
    first = days[0][0] if days else None
    body += (f'<text x="600" y="124" text-anchor="middle" font-size="34" font-weight="700" fill="{C["yellow"]}" filter="url(#soft)">{fmt(year_total if days else None)}</text>'
             f'<text x="600" y="150" text-anchor="middle" font-size="12.5" font-weight="700" fill="{C["yellow"]}">contributions · 12 months</text>'
             f'<text x="600" y="168" text-anchor="middle" class="s">{("all time " + fmt(total_all)) if total_all is not None else (dshort(first) + " – today" if first else "")}</text>')
    # heatmap
    if days:
        step, cell, x0, y0 = 13, 11, 36, 252
        first = days[0][0]
        sun = first - dt.timedelta(days=(first.weekday() + 1) % 7)
        mx = max(days, key=lambda d: d[1])
        last_m = None
        for d, c, l in days:
            col, row = (d - sun).days // 7, (d.weekday() + 1) % 7
            x, y = x0 + col * step, y0 + row * step
            extra = ''
            if d == days[-1][0]: extra = f' stroke="{C["purple"]}" stroke-width="1.4"'
            elif c and (d, c, l) == mx: extra = f' stroke="{C["yellow"]}" stroke-width="1.4"'
            glow = ' filter="url(#soft)"' if l >= 3 else ""
            body += f'<rect x="{x}" y="{y}" width="{cell}" height="{cell}" rx="2.5" fill="{HEAT[l]}"{extra}{glow}/>'
            if d.day <= 7 and row == 0 and d.month != last_m and x < x0 + 52 * step - 20:
                body += f'<text x="{x}" y="{y0-10}" font-size="11" fill="{C["mute"]}">{d.strftime("%b").lower()}</text>'
                last_m = d.month
        for r, t in ((1, "mon"), (3, "wed"), (5, "fri")):
            body += f'<text x="30" y="{y0 + r*step + 9}" text-anchor="end" font-size="9.5" fill="{C["dim"]}">{t}</text>'
        ly = y0 + 7 * step + 22
        body += (f'<rect x="{x0}" y="{ly}" width="11" height="11" rx="2.5" fill="none" stroke="{C["yellow"]}" stroke-width="1.4"/><text x="{x0+17}" y="{ly+9}" class="s" font-size="11">peak day</text>'
                 f'<rect x="{x0+90}" y="{ly}" width="11" height="11" rx="2.5" fill="none" stroke="{C["purple"]}" stroke-width="1.4"/><text x="{x0+107}" y="{ly+9}" class="s" font-size="11">today</text>')
        lx = W - 30 - 5 * 15 - 60
        body += f'<text x="{lx}" y="{ly+9}" text-anchor="end" class="s" font-size="11">less</text>'
        for i, col_ in enumerate(HEAT):
            body += f'<rect x="{lx+8+i*15}" y="{ly}" width="11" height="11" rx="2.5" fill="{col_}"/>'
        body += f'<text x="{lx+8+5*15+4}" y="{ly+9}" class="s" font-size="11">more</text>'
        h = ly + 30
    else:
        body += f'<text x="{W/2}" y="270" text-anchor="middle" class="s">calendar unavailable — will refresh on next run</text>'; h = 310
    return base(h, body)

def panel_coding(wk, sample, pending=False):
    body = label("03", "CODING TIME") + sample_mark(sample)
    tw, gx = 165, 14
    if wk:
        since = dt.date.fromisoformat(wk["start"]) if wk["start"] else None
        rng_txt = {"all_time": f"since {since.strftime('%b')} {since.day} {since.year}" if since else "all time",
                   "last_year": "last 12 months", "last_6_months": "last 6 months",
                   "last_30_days": "last 30 days", "last_7_days": "last 7 days"}[wk["range"]]
        bd = dt.date.fromisoformat(wk["best_date"]) if wk["best_date"] else None
        tiles = [("total coded", hm(wk["total"]), C["cyan"], 24), ("daily average", "~" + hm(wk["avg"]), C["green"], 24),
                 ("best day", bd.isoformat() if bd else "—", C["yellow"], 19), ("range", rng_txt, C["purple"], 14)]
    else:
        tiles = [(t, "—", c, 24) for t, c in (("total coded", C["cyan"]), ("daily average", C["green"]), ("best day", C["yellow"]), ("range", C["purple"]))]
    for i, (lab, val, col, fs) in enumerate(tiles):
        x = 30 + i * (tw + gx + 2.5)
        body += (f'<g class="in" style="animation-delay:{i*.08:.2f}s"><rect x="{x}" y="62" width="{tw+2.5}" height="74" rx="12" fill="{C["tile"]}" stroke="{C["line"]}"/>'
                 f'<rect x="{x+16}" y="62" width="{tw-29.5}" height="2" fill="{col}" opacity=".8"/>'
                 f'<text x="{x+(tw+2.5)/2}" y="103" text-anchor="middle" font-size="{fs}" font-weight="700" fill="{col}" filter="url(#soft)">{e(val)}</text>'
                 f'<text x="{x+(tw+2.5)/2}" y="124" text-anchor="middle" class="k" font-size="10.5">{lab.upper()}</text></g>')
    body += f'<line x1="30" x2="{W-30}" y1="166" y2="166" stroke="{C["line"]}"/>'
    body += f'<text x="30" y="192" class="k" font-size="11">LANGUAGES</text>'
    if wk:
        top = max(l["secs"] for l in wk["langs"]) or 1
        for i, l in enumerate(wk["langs"]):
            y, col = 222 + i * 36, LANG_COLORS[i % len(LANG_COLORS)]
            bw = max(4, 340 * l["pct"] / max(wk["langs"][0]["pct"], 1) * .92)
            body += (f'<g class="in" style="animation-delay:{.3 + i*.08:.2f}s"><circle cx="38" cy="{y-4}" r="4.5" fill="{col}" filter="url(#soft)"/>'
                     f'<text x="54" y="{y}" font-size="14" fill="{C["text"]}">{e(l["name"])}</text>'
                     f'<text x="214" y="{y}" font-size="13.5" font-weight="700" fill="{C["text"]}">{hm(l["secs"])}</text>'
                     f'<rect x="318" y="{y-12}" width="340" height="10" rx="5" fill="{C["track"]}"/>'
                     f'<rect class="bar" x="318" y="{y-12}" width="{bw:.1f}" height="10" rx="5" fill="{col}" filter="url(#soft)" style="animation-delay:{.3 + i*.1:.2f}s"/>'
                     f'<text x="{W-30}" y="{y}" text-anchor="end" font-size="13" fill="{col}">{l["pct"]:.1f}%</text></g>')
        h = 222 + len(wk["langs"]) * 36 + 10
    else:
        msg = "waiting for WakaTime data — add the WAKATIME_API_KEY secret, then re-run the workflow"
        body += f'<text x="{W/2}" y="240" text-anchor="middle" class="s">{msg}</text>'
        h = 280
    return base(h, body)

def panel_footer(sample):
    now = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    body = (f'<rect x="1" y="1" width="86" height="{44-2}" rx="15" fill="{C["cyan"]}"/><rect x="40" y="1" width="47" height="42" fill="{C["cyan"]}"/>'
            f'<text x="44" y="27" text-anchor="middle" font-size="12.5" font-weight="700" fill="{C["bg"]}">NORMAL</text>'
            f'<circle cx="112" cy="22" r="4" fill="none" stroke="{C["purple"]}" stroke-width="1.6"/><text x="124" y="27" font-size="12.5" fill="{C["purple"]}">main</text>'
            f'<text x="190" y="27" font-size="12.5" fill="{C["mute"]}">{USER}/README.md</text>'
            f'<text x="{W-24}" y="27" text-anchor="end" font-size="12.5" fill="{C["mute"]}">synced {now}</text><circle class="pulse" cx="{W-24-8*(len(now)+7)-12}" cy="22" r="4" fill="{C["green"]}"/>')
    return base(44, body)

# ------------------------------------------------------------------ main
def sample_data():
    stats = dict(stars=3, commits=431, prs=1, issues=0, repos=6)
    wk = dict(total=284 * 3600 + 180, avg=6360, best_date="2026-08-23", best_secs=20000, start="2026-02-06",
              range="all_time", langs=[dict(name=n, secs=s, pct=p) for n, s, p in
              (("Python", 347100, 30.6), ("TypeScript", 304140, 26.8), ("Other", 112020, 9.9), ("TeX", 75780, 6.7), ("Markdown", 54480, 4.8))])
    return stats, wk, 547, dt.date(2023, 9, 16)

def write(path, txt):
    with open(path, "w", encoding="utf-8") as f: f.write(txt)

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--out", default="assets"); ap.add_argument("--sample", action="store_true")
    a = ap.parse_args(); os.makedirs(a.out, exist_ok=True)
    token = os.environ.get("PROFILE_TOKEN") or os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    stats, days, joined, total_all = github_data(None if a.sample else token)
    wk = None if a.sample else wakatime(os.environ.get("WAKATIME_API_KEY"))
    if a.sample: stats, wk, total_all, joined = sample_data()
    p = lambda n: os.path.join(a.out, n)
    write(p("header.svg"), panel_header())
    write(p("activity.svg"), panel_activity(days, joined, total_all))
    write(p("footer.svg"), panel_footer(a.sample))
    # keep last good numbers if an API call failed this run
    if stats or a.sample or not os.path.exists(p("stats.svg")):
        write(p("stats.svg"), panel_stats(stats, joined, total_all, a.sample))
    if wk or not os.path.exists(p("coding.svg")):
        write(p("coding.svg"), panel_coding(wk, a.sample))
    print("done:", ", ".join(sorted(os.listdir(a.out))))

if __name__ == "__main__":
    main()
