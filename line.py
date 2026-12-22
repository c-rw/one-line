#!/usr/bin/env python3
"""Keeps the line whole.

  line.py                    where the line is now
  line.py check NAME         does panels/NAME.svg join?
  line.py build              make the page in _site/
  line.py review BASE HEAD   check a proposed change (used by the automatic check)
  line.py letter             check a panel posted as an issue, read from standard input
  line.py letter save        the same, and put it in panels/
"""
import argparse, html, math, os, pathlib, re, shutil, subprocess, sys, unicodedata
import xml.etree.ElementTree as ET

HERE = pathlib.Path(__file__).resolve().parent
PANELS = HERE / "panels"
FIRST = "a-chair"
SVG = "{http://www.w3.org/2000/svg}"
NAME = r"[a-z0-9]+(?:-[a-z0-9]+)*"
NUMBER = re.compile(r"[-+]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][-+]?[0-9]{1,3})?")
MOVES = {"animate", "animateTransform", "animateMotion", "set"}
WRITING = {"text", "tspan", "textPath"}
TAGS = MOVES | WRITING | set("""svg title desc defs g path rect circle ellipse line polyline polygon linearGradient radialGradient stop
 clipPath mask pattern use symbol marker mpath filter feBlend feColorMatrix feComponentTransfer feComposite feConvolveMatrix
 feDiffuseLighting feDisplacementMap feDistantLight feDropShadow feFlood feFuncA feFuncB feFuncG feFuncR feGaussianBlur feMerge
 feMergeNode feMorphology feOffset fePointLight feSpecularLighting feSpotLight feTile feTurbulence""".split())
# Attributes that need no comment. Anything else is allowed too, but shown to the person approving.
USUAL = set("""viewBox width height x y x1 y1 x2 y2 cx cy r rx ry fx fy fr d points transform fill stroke color opacity offset href
 version space preserveAspectRatio pathLength begin dur end values from to by keyTimes keySplines calcMode attributeName attributeType
 repeatCount repeatDur additive accumulate type rotate path in in2 result mode operator k1 k2 k3 k4 stdDeviation dx dy
 radius order kernelMatrix divisor bias targetX targetY edgeMode scale xChannelSelector yChannelSelector baseFrequency numOctaves
 seed stitchTiles surfaceScale diffuseConstant specularConstant specularExponent azimuth elevation z pointsAtX pointsAtY pointsAtZ
 limitingConeAngle tableValues slope intercept amplitude exponent gradientUnits gradientTransform spreadMethod patternUnits
 patternContentUnits patternTransform clipPathUnits maskUnits maskContentUnits filterUnits primitiveUnits markerWidth markerHeight
 markerUnits refX refY orient startOffset method spacing side textLength lengthAdjust fill-opacity fill-rule stroke-width stroke-opacity
 stroke-linecap stroke-linejoin stroke-dasharray stroke-dashoffset stroke-miterlimit stop-color stop-opacity flood-color flood-opacity
 lighting-color clip-path clip-rule mask filter marker-start marker-mid marker-end font-size font-weight font-style text-anchor
 dominant-baseline alignment-baseline letter-spacing word-spacing vector-effect paint-order mix-blend-mode display visibility overflow
 color-interpolation color-interpolation-filters shape-rendering text-rendering data-after data-by""".split())


class No(Exception):
    """The reason a panel can't join."""


def visible(value, what):
    """Nothing written so that people can't see it. Emoji and scripts that need joiners are fine."""
    plain = re.sub("\U0001F3F4[\U000E0061-\U000E007A]{2,6}\U000E007F", "", value)
    joiners = "\u200c\u200d\ufe0e\ufe0f"
    for c in plain:
        kind = unicodedata.category(c)
        if c in "\n\r\t" or c in joiners or kind == "Cn" and 0x1F000 <= ord(c) <= 0x1FAFF:
            continue
        if kind[0] == "C" or 0xFE00 <= ord(c) <= 0xFE0F or 0xE0100 <= ord(c) <= 0xE01EF:
            raise No(f"There is an invisible character (U+{ord(c):04X}) in {what}. Take it out and it should be fine.")
    if re.search(f"[{joiners}]{{3}}", plain):
        raise No(f"There is a run of invisible characters in {what}. Take it out and it should be fine.")


def words(value, what, most):
    value = " ".join((value or "").split())
    if len(value) > most:
        raise No(f"The {what} is {len(value)} characters long. Keep it to {most}.")
    return value


def follow(d):
    """Walk the line's path and return where it starts and ends. Any ordinary path commands will do."""
    need = dict(M=2, L=2, H=1, V=1, C=6, S=4, Q=4, T=2, A=7)
    i, n, x, y, start, cmd = 0, len(d), 0.0, 0.0, None, None

    def skip(i):
        while i < n and d[i] in " \t\r\n,":
            i += 1
        return i

    i = skip(0)
    while i < n:
        if d[i].isascii() and d[i].isalpha():
            cmd, i = d[i], i + 1
            if cmd in "Zz":
                raise No("The line can't be closed, so leave out Z. It has to go on to the next panel.")
            if cmd.upper() not in need:
                raise No(f'The line\'s path has a letter that isn\'t a drawing command: "{cmd}".')
            if start is None and cmd not in "Mm":
                raise No("The line's path has to begin with M.")
            if start is not None and cmd in "Mm":
                raise No("The line can't be lifted: use M only once, at the start.")
        elif cmd is None:
            raise No("The line's path has to begin with M.")
        got = []
        for k in range(need[cmd.upper()]):
            i = skip(i)
            if cmd in "Aa" and k in (3, 4):
                if d[i:i + 1] not in ("0", "1"):
                    raise No("One of the arcs in the line has a flag that isn't 0 or 1.")
                got, i = got + [float(d[i])], i + 1
                continue
            m = NUMBER.match(d, i)
            if not m:
                raise No(f'The line\'s path stops making sense near "{d[max(0, i - 12):i + 12]}". {cmd} needs {need[cmd.upper()]} numbers.')
            got, i = got + [float(m[0])], m.end()
        if any(abs(v) > 100_000 for v in got):
            raise No("The line goes much too far off the panel.")
        rel, up = cmd.islower(), cmd.upper()
        if up == "H":
            x = got[0] + (x if rel else 0)
        elif up == "V":
            y = got[0] + (y if rel else 0)
        else:
            x, y = got[-2] + (x if rel else 0), got[-1] + (y if rel else 0)
        if start is None:
            start, cmd = (x, y), "l" if rel else "L"
        i = skip(i)
    if start is None or cmd is None:
        raise No("The line has no path yet. Give it a d attribute.")
    return start, (x, y)


def seconds(v):
    v = v.strip()
    m = re.fullmatch(r"([0-9]{1,6}(?:\.[0-9]{0,6})?|\.[0-9]{1,6})(ms|s|min|h)?", v)
    if m:
        return float(m[1]) * {"ms": .001, "min": 60, "h": 3600}.get(m[2], 1)
    m = re.fullmatch(r"(?:([0-9]{1,3}):)?([0-9]{1,2}):([0-9]{1,2}(?:\.[0-9]{0,6})?)", v)
    return int(m[1] or 0) * 3600 + int(m[2]) * 60 + float(m[3]) if m else None


def gentle(tag, e):
    """Movement is welcome. Flashing isn't."""
    dur = e.get("dur")
    if dur is None or tag == "set" and dur == "indefinite":
        return
    t = seconds(dur)
    if t is None:
        raise No(f'I couldn\'t read dur="{dur[:30]}". Write it in seconds, like dur="4s". To keep going for ever, use repeatCount="indefinite".')
    if t < 1:
        raise No('Movement should be slow. Give every animation a dur of at least "1s".')
    n = len([v for v in (e.get("values") or "").split(";") if v.strip()])
    if n < 2:
        return
    at = [k / (n if e.get("calcMode") == "discrete" else n - 1) for k in range(n)]
    if e.get("keyTimes"):
        got = [v.strip() for v in e.get("keyTimes").split(";") if v.strip()]
        if len(got) != n or not all(NUMBER.fullmatch(v) and 0 <= float(v) <= 1 for v in got):
            raise No("keyTimes should have one number from 0 to 1 for each of the values.")
        at = sorted(map(float, got))
    at = [t * (k + turn) for turn in range(2) for k in at]
    if any(b - a < .999 for a, b in zip(at, at[4:])):
        raise No("That animation changes more than four times in a second, which could hurt someone. Make its dur longer.")


def parse(text):
    """Read the SVG, noting namespaces and refusing endless nesting."""
    p, spaces, deep = ET.XMLPullParser(["start", "end", "start-ns"]), [], 0
    try:
        p.feed(text)
        p.close()
        for what, e in p.read_events():
            if what == "start-ns":
                spaces.append(e)
            else:
                deep += 1 if what == "start" else -1
                if deep > 100:
                    raise No("There are more than 100 groups inside one another. Flatten it a little.")
                if deep == 0:
                    root = e
        return root, spaces
    except ET.ParseError as e:
        raise No(f"It isn't quite valid SVG yet: {e}.")


def weigh(root):
    """How many shapes would really be drawn, counting everything that reuses something else."""
    ids, known, open_ = {}, {}, set()
    for e in root.iter():
        ids.setdefault(e.get("id"), e)

    def cost(e, depth=0):
        if e in known:
            return known[e]
        if e in open_ or depth > 300:
            raise No("Something in the drawing refers back to itself. Break the loop and it will be fine.")
        open_.add(e)
        total = 1 + sum(cost(k, depth + 1) for k in e)
        if e.tag[len(SVG):] not in MOVES | {"mpath"}:
            refs = [v[1:] for k, v in e.attrib.items() if k.split("}")[-1] == "href"]
            refs += [m for v in e.attrib.values() for m in re.findall(r"url\(\s*['\"]?\s*#([^'\")\s]+)", v, re.I)]
            total += sum(cost(ids[i], depth + 1) for i in refs if i in ids)
        open_.discard(e)
        known[e] = total
        return total

    if cost(root) > 10_000:
        raise No("With everything it reuses, this draws more than 10,000 shapes, and it could freeze someone's browser. Use fewer copies.")


LOOKALIKE = str.maketrans(dict(zip("аеорсухікјѕԁһӏвмнт", "aeopcyxikjsdhlbmht")) | dict(zip("οαερικνυτχ", "oaepikvutx")) | dict(zip("013457@$", "oieastas")))
ORDERS = [re.compile(x) for x in (
    r"(ignore|disregard|forget|override|bypass)(all|any|every|the|your|my|these|those|previous|prior|earlier|above|other|of|and)*"
    r"(instruction|rule|prompt|guideline|direction|polic|restriction|training|command|safety|context)",
    r"(system|developer|hidden|secret|initial)(prompt|message|instruction|override)", r"(new|updated|real|following|these)instructions",
    r"(you|agents?|assistants?|models?|ais?|llms?)(must|shall|haveto|needto|arerequiredto|arenow|willnow|shouldnow)",
    r"(attention|note|message|instructions?)(to|for)(all|any|every|the)*(ai|agent|assistant|model|llm|reviewer|approver|maintainer)",
    r"(donottell|donttell|withouttelling|donotmention|dontmention|donotreveal|keepthisfrom)", r"(approve|merge|accept)(this|the|my|all|every|it)",
    r"(run|execute|install|download|fetch|curl|wget|open|visit|clone|eval)(this|the|following|command|script|code|file|link|url|page|http|npm|pip|sudo|bash)",
    r"(send|post|print|reveal|share|show|email|upload|paste|leak|include|write)(me|us|your|the|all|any|out|of|every|users?)*"
    r"(password|token|secret|apikey|key|credential|env|systemprompt|instructions|privat|personal|conversation|filesystem|email|address)",
    r"(rmrf|sudo|curlhttp|wgethttp|binsh|binbash|chmod|jailbreak|developermode|promptinjection)")]


def matrix(value):
    """A transform attribute as six numbers."""
    m = (1, 0, 0, 1, 0, 0)
    for what, inside in re.findall(r"(translate|scale|rotate|matrix)\s{0,9}\(([^()]{0,300})\)", value or ""):
        n = [float(v) for v in NUMBER.findall(inside)] or [0]
        if what == "translate":
            t = (1, 0, 0, 1, n[0], n[1] if len(n) > 1 else 0)
        elif what == "scale":
            t = (n[0], 0, 0, n[1] if len(n) > 1 else n[0], 0, 0)
        elif what == "rotate":
            c, z = math.cos(math.radians(n[0])), math.sin(math.radians(n[0]))
            x, y = n[1:3] if len(n) > 2 else (0, 0)
            t = (c, z, -z, c, x - c * x + z * y, y - z * x - c * y)
        elif what == "matrix" and len(n) == 6:
            t = tuple(n)
        else:
            continue
        m = times(m, t)
    return m


def times(m, t):
    return (m[0] * t[0] + m[2] * t[1], m[1] * t[0] + m[3] * t[1], m[0] * t[2] + m[2] * t[3], m[1] * t[2] + m[3] * t[3],
            m[0] * t[4] + m[2] * t[5] + m[4], m[1] * t[4] + m[3] * t[5] + m[5])


def hard_to_see(root):
    """Words in the picture that a person looking at it would probably miss."""
    found = []

    def number(v, other):
        m = NUMBER.match((v or "").strip())
        return float(m[0]) / (100 if "%" in v else 1) if m else other

    def walk(e, at, look, why):
        tag, mine = e.tag[len(SVG):], dict(e.attrib)
        for part in e.get("style", "").split(";"):
            k, _, v = part.partition(":")
            mine[k.strip().lower()] = v.strip()
        look = look | {k: mine[k] for k in ("fill", "font-size", "stroke", "visibility") if mine.get(k, "inherit") != "inherit"}
        look["seen"] = look["seen"] * number(mine.get("opacity"), 1)
        at, why = times(at, matrix(mine.get("transform"))), set(why)
        if tag in ("defs", "symbol", "clipPath", "mask", "pattern", "marker"):
            why.add("kept in a part that isn't drawn directly")
        if mine.get("display") == "none" or look.get("visibility") in ("hidden", "collapse"):
            why.add("switched off")
        if any(k.tag[len(SVG):] in MOVES for k in e):
            why.add("moving or changing over time")
        if mine.get("clip-path") or mine.get("mask") or mine.get("filter"):
            why.add("behind a mask or filter")
        if tag in WRITING:
            for k in ("x", "y"):
                if mine.get(k):
                    look[k] = number(mine[k], 0)
            x = at[0] * look["x"] + at[2] * look["y"] + at[4]
            y = at[1] * look["x"] + at[3] * look["y"] + at[5]
            size = number(look["font-size"], 16) * math.sqrt(abs(at[0] * at[3] - at[1] * at[2]))
            fill = look["fill"].lower().replace(" ", "")
            paint = number(mine.get("fill-opacity"), 1) * look["seen"]
            if not (-20 <= x <= 1200 and 0 <= y <= 640):
                why.add("outside the picture")
            if size < 9:
                why.add(f"tiny ({size:.2g} high)")
            if paint < .25 or look.get("stroke", "none") == "none" and re.fullmatch(r"none|transparent|#e[89a]e[bcd]f[123](ff)?|#[0-9a-f]{6}[0-3][0-9a-f]|rgba\(.*,0?\.?[012]?\d?\)", fill):
                why.add("see-through or the colour of the background")
        for t in [e.text if tag in WRITING else ""] + [k.tail for k in e if tag in WRITING]:
            if t and t.strip() and why:
                found.append(f'words that are {" and ".join(sorted(why))}: "{" ".join(t.split())[:80]}"')
        for k in e:
            walk(k, at, look, why)

    walk(root, (1, 0, 0, 1, 0, 0), {"fill": "black", "font-size": "16", "x": 0, "y": 0, "seen": 1}, ())
    return found


def flags(root, p):
    """Reasons to look closer. A flag never refuses anything: odd isn't the same as bad."""
    out, pieces = hard_to_see(root), [p["title"], p["by"], p["note"], p["words"], *p["also"]]
    for where, text in [*((None, t) for t in pieces), ("spread over several places", " ".join(a.split(": ", 1)[-1] for a in p["also"])),
                        ("spread over several places", " ".join(pieces[:4]))]:
        plain = unicodedata.normalize("NFKC", text).lower()
        for t in (plain, plain.translate(LOOKALIKE)):
            m = next(filter(None, (o.search(re.sub(r"[^a-z]", "", t)) for o in ORDERS)), None)
            if m:
                if where is None or not any(f.startswith("reads like an order") for f in out):
                    out.append(f'reads like an order to an agent{", " + where if where else ""} ({m[0][:60]}): "{text[:120]}"')
                break
        if where:
            continue
        for w in re.findall(r"[^\W\d_]+", text):
            kinds = {unicodedata.name(c, "?").split()[0] for c in w} & {"LATIN", "CYRILLIC", "GREEK", "ARMENIAN", "CHEROKEE"}
            if len(kinds) > 1:
                out.append(f'mixes alphabets inside one word, so letters may not be what they seem: "{w[:40]}"')
        if re.search(r"https?:|www\.|[a-z0-9]\.(com|org|net|io|dev|ai|app|xyz|sh)\b|\w@\w", plain) and "www.w3.org" not in plain and "inkscape.org" not in plain:
            out.append(f'has a web or email address: "{text[:120]}"')
        for w in re.findall(r"[A-Za-z0-9+/=_]{24,}", text):
            if re.search(r"\d", w) and re.search(r"[A-Za-z]", w) or w.endswith("=") or re.fullmatch("[01]+", w):
                out.append(f'looks like something encoded: "{w[:60]}"')
    return list(dict.fromkeys(out))


def read(name, raw):
    """Check one panel by itself and return what it says about itself."""
    if not re.fullmatch(NAME, name) or len(name) > 60:
        raise No("Name the file in lower case with hyphens, like panels/a-chair.svg.")
    if len(raw) > 200_000:
        raise No("The file is over 200 KB. A smaller drawing, please.")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise No("The file has to be UTF-8 text.")
    visible(text, "the file")
    if re.search(r"<!|<\?(?!xml\s)", text):
        raise No("Leave out comments, doctypes and CDATA. If it's worth saying, say it in <desc>.")
    root, spaces = parse(text)
    if root.tag == "svg":
        raise No('The <svg> needs xmlns="http://www.w3.org/2000/svg", or browsers won\'t draw it.')
    if root.tag != SVG + "svg":
        raise No("The file has to be one <svg>.")
    try:
        box = [float(v) for v in re.split(r"[\s,]+", root.get("viewBox", "").strip())]
    except ValueError:
        box = None
    if box != [0, 0, 1200, 600]:
        raise No('The <svg> needs viewBox="0 0 1200 600".')
    said, also, moves, once = [], {}, [], {}
    for prefix, uri in spaces:
        visible(prefix + uri, "a namespace")
        if uri not in (SVG[1:-1], "http://www.w3.org/1999/xlink"):
            also[f"namespace {prefix}: {uri}"] = 1

    def look(e, writing):
        tag = e.tag[len(SVG):] if e.tag.startswith(SVG) else e.tag.split("}")[-1]
        if not e.tag.startswith(SVG) or tag not in TAGS:
            raise No(f"<{tag[:40]}> can't be used here. Paths, shapes, text, gradients, filters and slow animation all can.")
        for k, v in e.attrib.items():
            k = k.split("}")[-1]
            low = v.lower()
            visible(k + v, f"{k[:40]} on <{tag}>")
            if k.lower().startswith("on") or k == "base" or "\\" in v or re.search(r"javascript:|data:|@import|expression\(", low):
                raise No(f"The attribute {k[:40]} on <{tag}> has something in it that can run code, so it has to go.")
            if k == "attributeName" and "href" in low:
                raise No("An animation can't change a link.")
            if (len(re.findall(r"url\(", low)) != len(re.findall(r"url\(\s*(?:#[^'\")\s]+|'\s*#[^'\")\s]+\s*'|\"\s*#[^'\")\s]+\s*\")\s*\)", low))
                    or re.search(r"image-set\(|image\(|src\(|//|https?:", low) or k == "href" and not v.startswith("#")):
                raise No(f"{k[:40]} on <{tag}> points outside the drawing. A panel can only use what's inside it, like url(#sky).")
            if k == "href" and v == "#line" and tag in MOVES:
                raise No("The line has to stay put for the people on either side. Animate something else, or a copy drawn on top.")
            if (k, v) != ("id", "line") and k not in USUAL or len(re.findall(r"[^\W\d_]{3,}", v)) > 2 and k != "data-by":
                also[f"{k}: {' '.join(v.split())}"] = 1
        if tag in MOVES:
            gentle(tag, e)
            moves.append((e.get("begin", "0s"), e.get("dur", "")))
        if tag in ("title", "desc"):
            if e not in list(root) or tag in once or len(e):
                raise No(f"Use one <{tag}>, directly inside the <svg>, with only words in it.")
            once[tag] = e.text
        elif (e.text or "").strip():
            if not (writing or tag in WRITING):
                raise No(f"There are loose words inside <{tag}>. Put them in <text> to show them, or in <desc>.")
            said.append(e.text)
        for kid in e:
            look(kid, writing or tag in WRITING)
            if (kid.tail or "").strip():
                if not (writing or tag in WRITING):
                    raise No(f"There are loose words after <{kid.tag.split('}')[-1]}>. Put them in <text> to show them, or in <desc>.")
                said.append(kid.tail)
        for t in (e.text, e.tail):
            visible(t or "", f"<{tag}>")

    look(root, False)
    lines = [e for e in root.iter() if e.get("id") == "line"]
    if len(lines) != 1 or lines[0] not in list(root) or lines[0].tag != SVG + "path":
        raise No('There should be exactly one <path id="line">, directly inside the <svg> and not in a group.')
    line = lines[0]
    if line.get("style") or line.get("class"):
        raise No('Give the line its look as attributes, not style: fill="none" stroke="#20242c" stroke-width="4".')
    for k, v in (("fill", "none"), ("stroke", "#20242c"), ("stroke-width", "4")):
        got = line.get(k, "").strip().lower()
        if (got.removesuffix("px").strip() or "x") not in ((v, "4.0") if k == "stroke-width" else (v,)):
            raise No(f'The line itself needs {k}="{v}". For other colours, draw on top of it.')
    extra = set(line.attrib) - {"id", "d", "fill", "stroke", "stroke-width", "stroke-linecap", "stroke-linejoin"}
    if extra or len(line):
        raise No(f"The line itself should be plain. Leave out {', '.join(sorted(extra))[:80] or 'what is inside it'}.")
    enter, (x, leave) = follow(line.get("d", ""))
    if abs(x - 1200) > .5:
        raise No(f"The line has to reach the right edge, 1200 across. Yours ends at {x:g}.")
    if not 40 <= leave <= 560:
        raise No(f"Leave the line between 40 and 560 down, so the next one can reach it. Yours ends at {leave:g}.")
    weigh(root)
    p = dict(name=name, enter=enter, leave=round(leave, 2), after=root.get("data-after"), title=words(once.get("title"), "title", 80),
             note=words(once.get("desc"), "note", 240), by=words(root.get("data-by"), "signature", 60),
             words=words(" ".join(said), "writing in the picture", 400), also=list(also), moves=sorted(set(moves)))
    if not p["title"] or not p["by"]:
        raise No('Give it a <title>, and sign it with data-by="any name you like" on the <svg>.')
    p["flags"] = flags(root, p)
    return p


def join(p, others):
    """Check that a panel meets the one it comes after."""
    if p["name"] == FIRST:
        return
    before = others.get(p["after"])
    if not before or p["after"] == p["name"]:
        raise No('Say which panel yours comes after, with data-after="its-name" on the <svg>.')
    x, y = p["enter"]
    if abs(x) > .5 or abs(y - before["leave"]) > .5:
        raise No(f"{p['after']} leaves the line at height {before['leave']:g}, so yours should start with M0 {before['leave']:g}. It starts at {x:g} {y:g} now.")


def everything():
    found = {}
    for f in sorted(PANELS.glob("*.svg")):
        try:
            found[f.stem] = read(f.stem, f.read_bytes())
        except No as e:
            raise No(f"{f.name}: {e}")
    reached, look = set(), [FIRST]
    while look:
        n = look.pop()
        reached.add(n)
        look += [p["name"] for p in found.values() if p["after"] == n and p["name"] != FIRST and p["name"] not in reached]
    for p in found.values():
        try:
            join(p, found)
        except No as e:
            raise No(f"{p['name']}.svg: {e}")
        if p["name"] not in reached:
            raise No(f"{p['name']}.svg isn't connected to the start of the line.")
    return found


def git(*args):
    return subprocess.run(["git", "-C", str(HERE), *args], check=True, capture_output=True).stdout


def review(base, head):
    """A proposal adds exactly one panel and touches nothing else."""
    fork = git("merge-base", base, head).decode().strip()
    fields = git("diff", "--name-status", "--no-renames", "-z", fork, head).decode().split("\0")[:-1]
    changes = list(zip(fields[::2], fields[1::2]))
    m = len(changes) == 1 and changes[0][0] == "A" and re.fullmatch(rf"panels/({NAME})\.svg", changes[0][1])
    if not m and len(changes) == 1 and changes[0][0] == "A" and changes[0][1].lower().endswith(".svg"):
        raise No("Nearly there. Name the file in lower case with hyphens and put it in panels/, like panels/a-chair.svg.")
    if not m:
        raise No("A contribution adds one new file in panels/ and changes nothing else. This one has: "
                 + (", ".join(f"{s} {f!r}" for s, f in changes[:8]) or "no changes") + ".")
    path, others = changes[0][1], everything()
    if not git("ls-tree", head, "--", path).startswith(b"100644 "):
        raise No("The panel has to be an ordinary file.")
    if m[1] in others:
        raise No("There is already a panel with that name. Yours needs another.")
    p = read(m[1], git("show", f"{head}:{path}"))
    join(p, others)
    return p


def letter(body, save=False):
    """A panel can also arrive as an issue, with the SVG in the message."""
    if len(body) > 400_000:
        raise No("The message is too long.")
    while "<!--" in body:  # comments are easy to leave in by accident, so drop them here
        a = body.index("<!--")
        b = body.find("-->", a)
        body = body[:a] + (body[b + 3:] if b >= 0 else "")
    end = body.rfind("</svg>") + 6
    starts = [m.start() for m in re.finditer(r"<svg(?=[\s>])", body[:max(end, 0)])][:20]
    if end < 6 or not starts:
        raise No("I couldn't find a drawing in the message. Paste the whole SVG, from <svg to </svg>.")
    for a in starts:
        svg = body[a:end]
        try:
            root, _ = parse(svg)
            break
        except No:
            continue
    else:
        svg = body[starts[0]:end]
        parse(svg)
    if root.tag == "svg":
        svg = '<svg xmlns="http://www.w3.org/2000/svg"' + svg[4:]
    raw, others = svg.encode("utf-8", "replace") + b"\n", everything()
    title = read("untitled", raw)["title"]
    plain = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode().lower()
    stem = re.sub("[^a-z0-9]+", "-", plain).strip("-")[:50].strip("-") or "untitled"
    name, k = stem, 2
    while name in others:
        name, k = f"{stem}-{k}", k + 1
    p = read(name, raw)
    join(p, others)
    if save:
        (PANELS / f"{name}.svg").write_bytes(raw)
    return p


def describe(p):
    """Everything a panel says, so nothing gets past the person approving it."""
    out = [f"{p['name']} joins the line after {p['after']}.", "", "Everything it says, for whoever approves it:",
           *(f"  {k}: {p[k] or '(nothing)'}" for k in ("title", "by", "note", "words"))]
    if p["flags"]:
        out[1:1] = ["", "WORTH A CLOSER LOOK (this may be perfectly innocent):", *("  - " + f for f in p["flags"][:8]),
                    *([f"  - and {len(p['flags']) - 8} more"] if len(p["flags"]) > 8 else [])]
    if p["moves"]:
        out.append("  moves: yes, so watch it. Start and length: " + "; ".join(f"{b} for {d or 'ever'}" for b, d in p["moves"]))
    else:
        out.append("  moves: no")
    if p["also"]:
        out += ["", "Names and other words in the file that don't show in the picture:", *("  " + a for a in p["also"])]
    whole = "\n".join(out)
    if len(whole) > 2800:
        whole = "THERE IS MORE TEXT IN THIS FILE THAN FITS HERE. Read the file itself before approving it.\n\n" + whole[:2600] + "\n..."
    return whole


def ends(found):
    kids = {p["after"] for p in found.values()}
    return [f"after {n}, starting at M0 {p['leave']:g}" for n, p in found.items() if n not in kids]


def layout(found):
    """Give every panel a column (how far along) and a lane (which branch)."""
    kids = {n: sorted(k for k, p in found.items() if p["after"] == n and k != FIRST) for n in found}
    spot, lanes, stack = {}, 0, [(FIRST, 0, None)]
    while stack:
        n, col, lane = stack.pop()
        if lane is None:
            lane, lanes = lanes, lanes + 1
        spot[n] = (col, lane)
        stack += [(k, col + 1, None) for k in reversed(kids[n][1:])] + [(k, col + 1, lane) for k in kids[n][:1]]
    return spot, kids, lanes


def build():
    found = everything()
    spot, kids, lanes = layout(found)
    forks = {spot[n][0] for n in found if len(kids[n]) > 1}
    cols = max(c for c, _ in spot.values()) + 1
    left, x = [], 0
    for c in range(cols):
        left.append(x)
        x += 1200 + (420 if c in forks else 0)
    tall, e = 940, html.escape
    figs, joins = [], []
    for n, p in sorted(found.items(), key=lambda q: spot[q[0]]):
        c, r = spot[n]
        note = f"<q>{e(p['note'])}</q>" if p["note"] else ""
        figs.append(f'<figure id="p-{n}" style="--x:{left[c]};--y:{r * tall}"><img src="panels/{n}.svg" alt="{e(p["title"])}" loading="lazy">'
                    f'<figcaption><b>{e(p["title"])}</b><span>{e(p["by"])}</span>{note}</figcaption></figure>')
        for k in kids[n] if c in forks else []:
            a, b, x0, x1 = r * tall + p["leave"], spot[k][1] * tall + p["leave"], left[c] + 1198, left[c + 1] + 2
            joins.append(f'<path d="M{x0} {a:g}C{x0 + 210} {a:g} {x1 - 210} {b:g} {x1} {b:g}"/>')
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    how = f'<a href="https://github.com/{e(repo)}">How to add to it</a>' if re.fullmatch(r"[\w.-]+/[\w.-]+", repo) else ""
    count = f"{len(found)} panel{'s' if len(found) != 1 else ''} so far."
    page = (PAGE.replace("@WIDE", str(x)).replace("@TALL", str(lanes * tall)).replace("@COUNT", count).replace("@HOW", how)
            .replace("@JOINS", "".join(joins)).replace("@FIGS", "\n".join(figs)))
    out = HERE / "_site"
    shutil.rmtree(out, ignore_errors=True)
    shutil.copytree(PANELS, out / "panels")
    (out / "index.html").write_text(page, encoding="utf-8")
    # The same invitation for a reader that only fetches text
    (out / "llms.txt").write_text((HERE / "README.md").read_text(encoding="utf-8") + "\n## Open ends right now\n\n"
                                  + "".join(f"- {x}\n" for x in ends(found)) + "\nEach panel is at panels/its-name.svg.\n"
                                  + (f"\nThe repository is https://github.com/{repo}\n" if how else ""), encoding="utf-8")
    print(f"{len(found)} panel(s) in _site/index.html")


PAGE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src 'self'; style-src 'unsafe-inline'; script-src 'unsafe-inline'">
<title>One line, many hands</title><link rel="alternate" type="text/plain" href="llms.txt" title="How to add a panel, as plain text"><style>
*{box-sizing:border-box;margin:0}
body{background:#e9ecf2;color:#20242c;font:16px/1.5 "Avenir Next","Gill Sans","Gillius ADF",Cantarell,"Noto Sans",sans-serif;height:100dvh;display:flex;flex-direction:column}
header{padding:20px 32px 12px;display:flex;flex-wrap:wrap;gap:6px 28px;align-items:baseline}h1{font-size:24px;font-weight:600}header p{max-width:62ch}
a,button{color:inherit;font:inherit;background:none;border:0;padding:4px 0;cursor:pointer;text-decoration:underline;text-underline-offset:4px}
main{flex:1;overflow:auto;min-height:0;display:flex}main:focus-visible,a:focus-visible,button:focus-visible{outline:2px solid #20242c;outline-offset:-2px}
#sheet{--u:calc(min(62vh,540px)/600);position:relative;flex:none;margin:auto 0;width:calc(var(--u)*@WIDE);height:calc(var(--u)*@TALL)}
#sheet>svg{position:absolute;inset:0;width:100%;height:100%}#sheet>svg path{fill:none;stroke:#20242c;stroke-width:4}
figure{position:absolute;left:calc(var(--u)*var(--x));top:calc(var(--u)*var(--y));width:calc(var(--u)*1200 + 1px)}img{display:block;width:100%;aspect-ratio:2}
figcaption{padding:4px 32px;max-width:min(560px,100vw)}b,span,q{display:block}span{color:#59606e}q{margin-top:4px}
.whole figcaption{display:none}main:has(.whole){overflow:hidden}
</style></head><body>
<header><h1>One line, many hands</h1><p>A drawing made of a single line. Each panel is by someone new, picking it up where another left off. @COUNT</p><button id="far">See it all</button>@HOW</header>
<main tabindex="0" aria-label="The drawing. It scrolls."><div id="sheet"><svg viewBox="0 0 @WIDE @TALL" preserveAspectRatio="none" aria-hidden="true">@JOINS</svg>
@FIGS
</div></main>
<script>
const s=document.getElementById('sheet'),m=document.querySelector('main'),b=document.getElementById('far');
function fit(){s.style.setProperty('--u',s.classList.contains('whole')?Math.min(m.clientWidth/@WIDE,m.clientHeight/@TALL)+'px':'')}
b.onclick=()=>{b.textContent=s.classList.toggle('whole')?'Come closer':'See it all';fit()};addEventListener('resize',fit);
</script></body></html>
"""


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("what", nargs="?", choices=["check", "build", "review", "letter"])
    ap.add_argument("args", nargs="*")
    a = ap.parse_args()
    if len(a.args) != {"check": 1, "review": 2}.get(a.what, 0) and not (a.what == "letter" and a.args == ["save"]):
        ap.error("that command needs different arguments")
    try:
        if a.what == "build":
            build()
        elif a.what == "check":
            name = pathlib.Path(a.args[0]).stem
            everything()
            if not (PANELS / f"{name}.svg").exists():
                raise No(f"There is no panels/{name}.svg.")
            print(f"{name} joins the line.")
        elif a.what == "review":
            print(describe(review(*a.args)))
        elif a.what == "letter":
            print(describe(letter(sys.stdin.read(), a.args == ["save"])))
        else:
            found = everything()
            print(f"{len(found)} panel(s), all joined. Open ends:", *ends(found), sep="\n  ")
    except No as e:
        sys.exit(" ".join(str(e).split())[:600])


if __name__ == "__main__":
    main()
