"""The two looks (tokens.css, glass.css, glass.js): readable ink on every surface, chart colours that stay apart for
colour-blind readers, every Python chart colour known to the page, and no look overrides in the standard style."""

import ast
import itertools
import re

from _common import ROOT, check, done

STATIC = ROOT / "terminal" / "static"
tokens = (STATIC / "tokens.css").read_text(encoding="utf-8")
sheet = (STATIC / "glass.css").read_text(encoding="utf-8")
script = (STATIC / "glass.js").read_text(encoding="utf-8")


def named(selector: str) -> dict:
    body = tokens.split(selector + " {", 1)[1].split("\n}", 1)[0]
    return dict(re.findall(r"--([\w-]+):\s*([^;]+);", body))


def linear(colour: str) -> list:
    channels = [int(colour[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    return [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]


def contrast(a: str, b: str) -> float:
    light, dark = sorted((sum(c * k for c, k in zip(linear(x), (0.2126, 0.7152, 0.0722))) for x in (a, b)), reverse=True)
    return (light + 0.05) / (dark + 0.05)


check(abs(contrast("#ffffff", "#000000") - 21) < 1e-9 and abs(contrast("#777777", "#ffffff") - 4.478) < 1e-3, "contrast formula: two published values")

both = named(":root[data-style]")
for look in ("pro", "glass"):
    ink = {**both, **named(f':root[data-style="{look}"]')}
    for ground in ("page", "surface-1", "head", "surface-2", "stick", "stick-head"):
        for text in ("text", "text-2", "muted", "empty", "accent", "up", "down", "down-hi", "warn"):
            got = contrast(ink[text], ink[ground])
            check(got >= 4.5, f"{look}: --{text} on --{ground} reads at 4.5 or better ({got:.2f})")
    check(contrast(ink["accent-ink"], ink["accent"]) >= 4.5, f"{look}: ink on the accent colour")
    apart = contrast(ink["link"], ink["text"])
    check(apart >= 1.9, f"{look}: a name that opens something is told from plain text without hovering ({apart:.2f})")
    check(min(contrast(ink["link"], ink[g]) for g in ("page", "surface-1", "stick", "stick-head")) >= 4.5, f"{look}: that name reads at 4.5 or better")
    for ground in ("plot-ground", "head"):
        low = min(contrast(both[f"chart-{i}"], ink[ground]) for i in range(1, 9))
        check(low >= 3, f"{look}: chart colours against --{ground} at 3 or better ({low:.2f})")

# ---- controls (kit.css): ink on what a control is filled with, itself laid on a card, a card head or a bar
def over(top: str, ground: str) -> str:
    """A see-through colour (#rrggbbaa) on a solid one."""
    share = int(top[7:9] or "ff", 16) / 255
    return "#" + "".join(f"{round(int(top[i:i + 2], 16) * share + int(ground[i:i + 2], 16) * (1 - share)):02x}" for i in (1, 3, 5))


for look in ("pro", "glass"):
    ink = {**named(f':root[data-style="{look}"]'), **named(f":root[data-style={look}]")}
    for fill in ("cta", "cta-hover"):
        got = contrast(ink["cta-ink"], ink[fill])
        check(got >= 4.5, f"{look}: the main button reads at 4.5 or better on --{fill} ({got:.2f})")
    base_ink = {**both, **ink}
    for note in ("note-warn", "note-info"):
        got = contrast(base_ink[f"{note}-ink"], over(ink[note], ink["surface-1"]))
        check(got >= 4.5, f"{look}: a notice reads at 4.5 or better, --{note} ({got:.2f})")
    for text in ("text", "muted"):
        got = contrast(ink[text], over(ink["field"], ink["surface-1"]))
        check(got >= 4.5, f"{look}: --{text} in a field reads at 4.5 or better ({got:.2f})")
    for ground in ("surface-1", "head", "surface-2"):
        for text, fill in (("text", "c-fill"), ("text", "c-hover"), ("text-2", "c-fill"), ("muted", "c-press"), ("text", "c-seg"), ("c-on-ink", "c-on"), ("down-hi", "c-bad")):
            got = contrast(ink[text], over(ink[fill], ink[ground]))
            check(got >= 4.5, f"{look}: --{text} in a control filled with --{fill} on --{ground} reads at 4.5 or better ({got:.2f})")

# ---- Glass lets the page show through what lies over it: ink on the sheet, whatever is behind
def frosted(colour: str, lens: bool) -> str:
    """What the glass makes of a wide area of one colour, by the formulas of the filter functions: with the lens, or dimmed evenly without."""
    rgb = [int(colour[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    for name, value in re.findall(r"(\w+)\(([\d.]+)\)", glass["frost"] + ("" if lens else glass["dim"])):
        k = float(value)
        grey = sum(c * w for c, w in zip(rgb, (0.213, 0.715, 0.072)))
        rgb = [min(1, max(0, {"saturate": grey + (c - grey) * k, "contrast": (c - 0.5) * k + 0.5, "brightness": c * k}[name])) for c in rgb]
    if lens:
        steps = len(tones["R"]) - 1
        at = [min(int(c * steps), steps - 1) for c in rgb]
        rgb = [t[i] + (t[i + 1] - t[i]) * (c * steps - i) for c, i, t in zip(rgb, at, tones.values())]
    return "#" + "".join(f"{round(c * 255):02x}" for c in rgb)


tones = {c: [float(x) for x in values.split()] for c, values in re.findall(r'([RGB]): "([^"]+)"', script.split("var TONES = ", 1)[1].split(";", 1)[0])}
glass = named(':root[data-style="glass"]')
rule = re.search(r":is\(\.modal, \.pop, #chat-drawer\) \{ (--surface-1.*?)\}", sheet, re.S).group(1)
ink = {**both, **glass, **{k: glass.get(v[6:-1], v) if v.startswith("var(") else v for k, v in re.findall(r"--([\w-]+):\s*([^;]+);", rule)}}
share = int(glass["sheet-fill"][7:9], 16) / 255
check(share <= 0.3 and "blur(" in glass["frost"] and float(glass["bar-veil"]) <= 0.45 and min(t[1] for t in tones.values()) >= 0.2, f"Glass is see-through: a sheet hides {share:.0%} of what is behind it, the scrolled bar {glass['bar-veil']}")
for behind, colour in (("a white document", "#ffffff"), ("the bright sky", "#3267a5"), ("a green cell", "#0a7a14"), ("a red cell", "#a02c2c"), ("a dark page", "#13171a")):
    for lens in (True, False):
        ground = over(glass["sheet-fill"], frosted(colour, lens))
        for text in ("text", "text-2", "muted", "empty", "accent", "link", "up", "down", "warn"):
            got = contrast(ink[text], ground)
            check(got >= 4.5, f"glass: --{text} on a sheet over {behind} reads at 4.5 or better, {'with' if lens else 'without'} the lens ({got:.2f})")

kit = re.sub(r"/\*.*?\*/", "", (STATIC / "kit.css").read_text(encoding="utf-8"), flags=re.S)
depth, start, outer = 0, 0, []
for i, ch in enumerate(kit):
    if ch == "{" and not depth:
        outer.append(kit[start:i].strip())
    depth += (ch == "{") - (ch == "}")
    if ch == "}" and not depth:
        start = i + 1
check(depth == 0 and len(outer) == 3 and all("[data-style" in rule for rule in outer), f"kit.css acts only while a look is on: {outer}")

# ---- colour-blind distance: Machado et al. 2009 at full strength, then distance in OKLab x 100
VISION = {
    "full": ((1, 0, 0), (0, 1, 0), (0, 0, 1)),
    "no red": ((0.152286, 1.052583, -0.204868), (0.114503, 0.786281, 0.099216), (-0.003882, -0.048116, 1.051998)),
    "no green": ((0.367322, 0.860646, -0.227968), (0.280085, 0.672501, 0.047413), (-0.011820, 0.042940, 0.968881)),
    "no blue": ((1.255528, -0.076749, -0.178779), (-0.078411, 0.930809, 0.147602), (0.004733, 0.691367, 0.303900)),
}


def oklab(colour: str, matrix) -> tuple:
    seen = [min(1, max(0, sum(k * c for k, c in zip(row, linear(colour))))) for row in matrix]
    cone = [sum(k * c for k, c in zip(row, seen)) ** (1 / 3) for row in (
        (0.4122214708, 0.5363325363, 0.0514459929), (0.2119034982, 0.6806995451, 0.1073969566), (0.0883024619, 0.2817188376, 0.6299787005))]
    return tuple(sum(k * c for k, c in zip(row, cone)) for row in (
        (0.2104542553, 0.7936177850, -0.0040720468), (1.9779984951, -2.4285922050, 0.4505937099), (0.0259040371, 0.7827717662, -0.8086757660)))


# most charts draw five lines or fewer: those stand further apart, and for full sight no two may look like shades of one colour
for name, matrix in VISION.items():
    seen = [oklab(both[f"chart-{i}"], matrix) for i in range(1, 9)]
    for lines, need in ((5, 20 if name == "full" else 14), (8, 15 if name == "full" else 10)):
        low = min(100 * sum((x - y) ** 2 for x, y in zip(a, b)) ** 0.5 for a, b in itertools.combinations(seen[:lines], 2))
        check(low >= need, f"first {lines} chart colours stay apart, {name}: nearest pair {low:.1f}, needed {need}")

# ---- every colour of the Python charts has a role in glass.js, or it would keep today's colour in a new look
figures = ast.parse((ROOT / "terminal" / "composite" / "core" / "figures.py").read_text(encoding="utf-8"))
known = script.lower()
found = []
for node in figures.body:
    if isinstance(node, ast.Assign) and (isinstance(node.targets[0], ast.Tuple) or getattr(node.targets[0], "id", "") in ("PALETTE", "INK")):
        found += [c.value for c in ast.walk(node.value) if isinstance(c, ast.Constant) and str(c.value).startswith("#")]
check(len(found) == 16, f"figures.py: 8 series, 6 ink and 2 direction colours read ({len(found)})")
for colour in found:
    check(f'"{colour}"' in known, f"glass.js knows {colour}")

# The first block holds the standard palette. Only variables and the dark colour scheme belong there.
base, overrides = tokens.split("}", 1)
check(base.startswith(":root {") and all(re.fullmatch(r"(?:--[\w-]+: [^;{}]+|color-scheme: dark);", line.strip())
      for line in base.splitlines()[1:]), "standard tokens only")
check(":root {" not in (STATIC / "app.css").read_text(encoding="utf-8"), "one source of standard tokens")

# ---- no look on = no overrides
FREE = ("#command-stack", ".style-switch")
rules = re.sub(r"/\*.*?\*/", "", overrides + sheet, flags=re.S)
rules = re.sub(r"@media[^{]+\{", "", rules)
for selectors in re.findall(r"([^{}]+)\{[^{}]*\}", rules):
    depth, part, parts = 0, "", []
    for ch in selectors.strip():
        depth += (ch in "([") - (ch in ")]")
        if ch == "," and not depth:
            parts.append(part)
            part = ""
        else:
            part += ch
    for one in (p.strip() for p in parts + [part]):
        check("[data-style" in one or one.startswith(FREE[:2]), f"only acts while a look is on: {one[:80]}")

done("test_look")
