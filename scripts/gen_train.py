#!/usr/bin/env python3
"""Render a GitHub contribution calendar as an isometric 3D city with a little
train weaving through it. Pure standard library; output is a self-animating SVG
(SMIL only, no scripts), so it can be embedded in a GitHub profile README.

Usage:
  GH_TOKEN=... python3 gen_train.py --user LOGIN --out FILE.svg
"""
import argparse
import json
import math
import os
import re
import sys
import urllib.request
from datetime import date

# ---------------------------------------------------------------- look & feel
UX, UY = 12.5, 4.5      # screen offset of +1 world unit along weeks (x)
VX, VY = -8.0, 10.0     # screen offset of +1 world unit along weekdays (y)
MAX_BAR = 66.0          # px height of the tallest bar
GAP = 1.4               # width of each "street" cut between months
N_STREETS = 4
SPEED = 4.2             # train speed, world units per second
PIECE = 1.0             # path is split into pieces this long for depth sorting

# Height and colour come from the same value, so darker always means taller.
RAMP = ["#d3f5d9", "#9be9a8", "#4fcc6a", "#2da44e", "#1a7f37", "#0f5a26", "#06341a"]
EMPTY = "#ebedf0"
PLATE = "#d0d7de"
TEXT, MUTED = "#1f2328", "#59636e"
RAIL, SLEEPER, SMOKE = "#6e7781", "#a1887f", "#b6bec7"
WAGONS = ["#e5534b", "#2f81f7", "#e3b341", "#a371f7"]
LOCO, CAB, CHASSIS = "#24292f", "#cf222e", "#30363d"

LOGIN_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9]|-(?=[A-Za-z0-9])){0,38}$")


def proj(x, y, z=0.0):
    return (x * UX + y * VX, x * UY + y * VY - z)


def hex_rgb(h):
    return tuple(int(h[i:i + 2], 16) for i in (1, 3, 5))


def shade(h, f):
    return "#%02x%02x%02x" % tuple(max(0, min(255, round(c * f))) for c in hex_rgb(h))


def ramp(v):
    """v in [0,1] -> colour interpolated along RAMP."""
    v = max(0.0, min(1.0, v)) * (len(RAMP) - 1)
    i = min(int(v), len(RAMP) - 2)
    f = v - i
    a, b = hex_rgb(RAMP[i]), hex_rgb(RAMP[i + 1])
    return "#%02x%02x%02x" % tuple(round(a[k] + (b[k] - a[k]) * f) for k in range(3))


def poly(points, fill):
    d = "M" + "L".join(f"{x:.1f},{y:.1f}" for x, y in points) + "Z"
    return f'<path d="{d}" fill="{fill}"/>'


def box(x0, x1, y0, y1, z0, z1, color):
    """Visible faces of an axis-aligned box: +y face (left), +x face (right), top."""
    left = [proj(x0, y1, z0), proj(x1, y1, z0), proj(x1, y1, z1), proj(x0, y1, z1)]
    right = [proj(x1, y0, z0), proj(x1, y1, z0), proj(x1, y1, z1), proj(x1, y0, z1)]
    top = [proj(x0, y0, z1), proj(x1, y0, z1), proj(x1, y1, z1), proj(x0, y1, z1)]
    return poly(left, shade(color, 0.80)) + poly(right, shade(color, 0.62)) + poly(top, color)


# ---------------------------------------------------------------- data
def fetch_calendar(login, token):
    query = """query($login:String!){user(login:$login){contributionsCollection{
      contributionCalendar{totalContributions weeks{contributionDays{
        date contributionCount weekday}}}}}}"""
    req = urllib.request.Request(
        "https://api.github.com/graphql",
        data=json.dumps({"query": query, "variables": {"login": login}}).encode(),
        headers={"Authorization": f"bearer {token}", "Content-Type": "application/json",
                 "User-Agent": "contrib-train"},
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        body = json.load(resp)
    if body.get("errors") or not (body.get("data") or {}).get("user"):
        raise SystemExit(f"GraphQL error: {body.get('errors')}")
    return body["data"]["user"]["contributionsCollection"]["contributionCalendar"]


def stats(days):
    days = sorted(days, key=lambda d: d["date"])
    longest = run = 0
    for d in days:
        run = run + 1 if d["contributionCount"] > 0 else 0
        longest = max(longest, run)
    current = 0
    for i, d in enumerate(reversed(days)):
        if d["contributionCount"] > 0:
            current += 1
        elif i == 0:          # today may simply not have activity yet
            continue
        else:
            break
    best = max(days, key=lambda d: d["contributionCount"])
    return longest, current, best


# ---------------------------------------------------------------- train sprites
def sprite(kind, direction):
    """Car drawn around the local origin, heading along `direction`."""
    dx, dy = direction
    parts = []

    def sub(p0, p1, half_w, z0, z1, color):
        a, b = sorted((p0, p1))
        if dx:
            xs = sorted((a * dx, b * dx)); ys = (-half_w, half_w)
        else:
            ys = sorted((a * dy, b * dy)); xs = (-half_w, half_w)
        depth = (xs[0] + xs[1]) * UY + (ys[0] + ys[1]) * VY
        parts.append((z0, depth, box(xs[0], xs[1], ys[0], ys[1], z0, z1, color)))

    sub(-0.95, 0.95, 0.30, 0, 2.5, CHASSIS)
    if kind == "loco":
        sub(-0.95, 0.95, 0.38, 2.5, 10.0, LOCO)
        sub(-0.95, -0.15, 0.40, 10.0, 17.0, CAB)
        sub(0.45, 0.72, 0.13, 10.0, 17.0, CHASSIS)
    else:
        sub(-0.85, 0.85, 0.39, 2.5, 11.0, kind)
    parts.sort(key=lambda p: (p[0], p[1]))
    svg = "".join(p[2] for p in parts)
    if kind == "loco":
        cx, cy = proj(0.585 * dx, 0.585 * dy, 17.0)
        for i in range(3):
            b = f'begin="{i * 0.53:.2f}s" dur="1.6s" repeatCount="indefinite"'
            svg += (f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="1.5" fill="{SMOKE}" opacity="0">'
                    f'<animate attributeName="cy" values="{cy:.1f};{cy - 22:.1f}" {b}/>'
                    f'<animate attributeName="r" values="1.6;5" {b}/>'
                    f'<animate attributeName="opacity" values="0.9;0" {b}/></circle>')
    return svg


# ---------------------------------------------------------------- scene
def render(cal, login):
    weeks = cal["weeks"]
    nweeks = len(weeks)
    days = [d for w in weeks for d in w["contributionDays"]]
    nz = sorted(d["contributionCount"] for d in days if d["contributionCount"] > 0)
    cap = max(1, nz[max(0, int(len(nz) * 0.97) - 1)]) if nz else 1

    # streets: cut between months, spread evenly along the year
    month_starts = [i for i in range(1, nweeks)
                    if weeks[i]["contributionDays"][0]["date"][:7]
                    != weeks[i - 1]["contributionDays"][0]["date"][:7]]
    cuts = []
    for k in range(1, N_STREETS + 1):
        target = nweeks * k / (N_STREETS + 1)
        cand = [m for m in month_starts if m not in cuts]
        if cand:
            cuts.append(min(cand, key=lambda m: abs(m - target)))
    cuts.sort()
    xw = [i + GAP * sum(1 for c in cuts if c <= i) for i in range(nweeks)]
    streets = [xw[c] - GAP / 2 for c in cuts]
    xmax = xw[-1] + 1

    # closed track: weave through every street, return along an outer back lane
    yF, yB, yO = 7.8, -0.8, -1.95
    xL, xR = -0.8, xmax + 0.8
    pts = [(xL, yF)]
    for i, s in enumerate(streets):
        if i % 2 == 0:
            pts += [(s, yF), (s, yB)]
        else:
            pts += [(s, yB), (s, yF)]
    if len(streets) % 2:
        pts += [(xR, yB)]
    pts += [(xR, yF)] if not len(streets) % 2 else []
    pts += [(xR, yO), (xL, yO)]
    # segments
    segs = []
    for (ax, ay), (bx, by) in zip(pts, pts[1:] + pts[:1]):
        length = abs(bx - ax) + abs(by - ay)
        if length < 1e-6:
            continue
        d = (int(math.copysign(1, bx - ax)) if bx != ax else 0,
             int(math.copysign(1, by - ay)) if by != ay else 0)
        segs.append(((ax, ay), d, length))
    starts, acc = [], 0.0
    for s in segs:
        starts.append(acc); acc += s[2]
    loop = acc
    period = loop / SPEED
    dir_index = {(1, 0): 0, (0, -1): 1, (-1, 0): 2, (0, 1): 3}

    def at(s):
        s %= loop
        for (a, d, n), st in zip(segs, starts):
            if s <= st + n:
                k = s - st
                return a[0] + d[0] * k, a[1] + d[1] * k
        return segs[0][0]

    # bounds -> canvas
    corners = [proj(x, y, z) for x in (-2.8, xmax + 2.8) for y in (-2.8, 8.8) for z in (0, -6, MAX_BAR + 18)]
    minx = min(p[0] for p in corners); maxx = max(p[0] for p in corners)
    miny = min(p[1] for p in corners); maxy = max(p[1] for p in corners)
    header = 84
    ox, oy = 20 - minx, header - miny + 8
    width, height = math.ceil(maxx - minx + 40), math.ceil(maxy - miny + header + 24)

    out = [f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
           f'width="{width}" height="{height}" viewBox="0 0 {width} {height}" '
           f'font-family="-apple-system,BlinkMacSystemFont,Segoe UI,Helvetica,Arial,sans-serif">',
           # light card background, so the light version also reads well in GitHub dark mode
           f'<rect x="0.5" y="0.5" width="{width - 1}" height="{height - 1}" rx="12" '
           f'fill="#ffffff" stroke="#d0d7de"/>']

    # header, stats, legend
    longest, current, best = stats(days)
    out.append(f'<text x="24" y="40" font-size="20" font-weight="600" fill="{TEXT}">{login}</text>')
    out.append(f'<text x="24" y="64" font-size="13" fill="{MUTED}">'
               f'{cal["totalContributions"]:,} contributions in the last year</text>')
    best_day = date.fromisoformat(best["date"]).strftime("%b %d")
    items = [("Longest streak", f"{longest} days"), ("Current streak", f"{current} days"),
             ("Best day", f'{best["contributionCount"]} · {best_day}')]
    for i, (label, value) in enumerate(items):
        x = width - 380 + i * 125
        out.append(f'<text x="{x}" y="44" font-size="11" fill="{MUTED}">{label}</text>')
        out.append(f'<text x="{x}" y="66" font-size="16" font-weight="600" fill="{TEXT}">{value}</text>')
    lx, ly = 24, height - 34
    out.append(f'<text x="{lx}" y="{ly + 10}" font-size="11" fill="{MUTED}">Less</text>')
    swatches = [EMPTY] + [ramp(i / 5) for i in range(6)]
    for i, c in enumerate(swatches):
        h = 5 + i * 2.2
        out.append(f'<rect x="{lx + 32 + i * 14}" y="{ly + 11 - h:.1f}" width="11" height="{h:.1f}" rx="1.5" fill="{c}"/>')
    out.append(f'<text x="{lx + 32 + len(swatches) * 14 + 4}" y="{ly + 10}" font-size="11" fill="{MUTED}">More</text>')

    # sprite + moving-car definitions
    period_s = f"{period:.2f}s"
    cars = [("loco", 0.0)] + [(c, 2.1 * (i + 1)) for i, c in enumerate(WAGONS)]
    defs = ["<defs>"]
    kinds = {}
    for kind, _ in cars:
        if kind in kinds:
            continue
        kinds[kind] = f"k{len(kinds)}"
        for d, di in dir_index.items():
            defs.append(f'<g id="{kinds[kind]}d{di}">{sprite(kind, d)}</g>')
    for ci, (kind, off) in enumerate(cars):
        keys = [(0.0, at(-off)), (period, at(-off))]
        for (a, _, _), st in zip(segs, starts):
            keys.append((((st + off) / SPEED) % period, a))
        keys.sort(key=lambda k: k[0])
        kt = ";".join(f"{k[0] / period:.5f}" for k in keys)
        vals = ";".join("%.2f,%.2f" % proj(*k[1]) for k in keys)
        for di in range(4):
            defs.append(f'<g id="c{ci}d{di}"><animateTransform attributeName="transform" type="translate" '
                        f'values="{vals}" keyTimes="{kt}" dur="{period_s}" repeatCount="indefinite"/>'
                        f'<use href="#{kinds[kind]}d{di}" xlink:href="#{kinds[kind]}d{di}"/></g>')
    defs.append("</defs>")
    out.extend(defs)

    out.append(f'<g transform="translate({ox:.1f},{oy:.1f})">')
    out.append(box(-2.6, xmax + 2.6, -2.9, 8.7, -6, 0, PLATE))

    # rails (ground level, so they go under everything)
    for (a, d, n) in segs:
        k = 0.0
        while k <= n:
            cx, cy = a[0] + d[0] * k, a[1] + d[1] * k
            p = proj(cx - d[1] * 0.45, cy + d[0] * 0.45)
            q = proj(cx + d[1] * 0.45, cy - d[0] * 0.45)
            out.append(f'<line x1="{p[0]:.1f}" y1="{p[1]:.1f}" x2="{q[0]:.1f}" y2="{q[1]:.1f}" '
                       f'stroke="{SLEEPER}" stroke-width="1.7"/>')
            k += 0.55
    for (a, d, n) in segs:
        for side in (-0.26, 0.26):
            p = proj(a[0] - d[1] * side - d[0] * 0.26, a[1] + d[0] * side - d[1] * 0.26)
            q = proj(a[0] + d[0] * (n + 0.26) - d[1] * side, a[1] + d[1] * (n + 0.26) + d[0] * side)
            out.append(f'<line x1="{p[0]:.1f}" y1="{p[1]:.1f}" x2="{q[0]:.1f}" y2="{q[1]:.1f}" '
                       f'stroke="{RAIL}" stroke-width="1.2"/>')

    # painter's list: bars and train pieces, sorted back-to-front (row-major)
    items = []
    for x, w in enumerate(weeks):
        for d in w["contributionDays"]:
            y, c = d["weekday"], d["contributionCount"]
            if c == 0:
                h, col = 1.5, EMPTY
            else:
                v = (min(c, cap) / cap) ** 0.65
                h, col = 4 + (MAX_BAR - 4) * v, ramp(v)
            X = xw[x]
            items.append(((y + 0.5, X + 0.5), box(X + 0.1, X + 0.9, y + 0.1, y + 0.9, 0, h, col)))

    for (a, d, n), st in zip(segs, starts):
        di = dir_index[d]
        k = 0.0
        while k < n - 1e-6:
            k2 = min(n, k + PIECE)
            mx, my = a[0] + d[0] * (k + k2) / 2, a[1] + d[1] * (k + k2) / 2
            for ci, (kind, off) in enumerate(cars):
                t_in = ((st + k + off) / SPEED) % period / period
                t_out = ((st + k2 + off) / SPEED) % period / period
                if t_in < t_out:
                    vv, vk = "hidden;visible;hidden", f"0;{t_in:.5f};{t_out:.5f}"
                else:
                    vv, vk = "visible;hidden;visible", f"0;{t_out:.5f};{t_in:.5f}"
                items.append(((my, mx + 0.001 * ci),
                              f'<use href="#c{ci}d{di}" xlink:href="#c{ci}d{di}" visibility="hidden">'
                              f'<animate attributeName="visibility" values="{vv}" keyTimes="{vk}" '
                              f'calcMode="discrete" dur="{period_s}" repeatCount="indefinite"/></use>'))
            k = k2
    items.sort(key=lambda it: it[0])
    out.extend(svg for _, svg in items)
    out.append("</g></svg>")
    return "".join(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--user", required=True)
    ap.add_argument("--out", default="contrib-train.svg")
    ap.add_argument("--from-json", help="render from a saved calendar JSON instead of the API")
    args = ap.parse_args()
    if not LOGIN_RE.match(args.user):
        sys.exit("invalid GitHub login")

    if args.from_json:
        with open(args.from_json) as f:
            cal = json.load(f)
    else:
        token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
        if not token:
            sys.exit("GH_TOKEN or GITHUB_TOKEN must be set")
        cal = fetch_calendar(args.user, token)

    out = os.path.realpath(args.out)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w") as f:
        f.write(render(cal, args.user))
    print("wrote", out)


if __name__ == "__main__":
    main()
