"""Render the profile README's SVG cards in the style of https://v4-one-theta.vercel.app/.

Text is shaped with HarfBuzz and written out as Geist outlines, because GitHub shows
SVGs as images and they cannot load web fonts. Each card is written twice, once for
GitHub's light theme and once for its dark theme.

    uv run --no-project --with uharfbuzz --with fonttools python scripts/build.py
"""

from dataclasses import dataclass
from pathlib import Path

import uharfbuzz as hb
from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.ttLib import TTFont

ROOT = Path(__file__).resolve().parent.parent
FONTS = ROOT / "scripts" / "fonts"
OUT = ROOT / "assets"

SITE = "https://v4-one-theta.vercel.app"
WIDTH = 800  # close to the README column on desktop, so text renders near 1:1

# Site palette: cream/charcoal page, body text at 50%, headings at 100%.
THEMES = {
    "light": {
        "bg": "#F2F0E5",
        "border": "rgba(0,0,0,0.08)",
        "ink": "#000000",
        "stroke": "rgba(0,0,0,0.55)",
        "figure": "#1a1a1a",
        "tint": "rgba(0,0,0,0.05)",
    },
    "dark": {
        "bg": "#101010",
        "border": "rgba(255,255,255,0.12)",
        "ink": "#ffffff",
        "stroke": "rgba(255,255,255,0.6)",
        "figure": "#e8e5d8",
        "tint": "rgba(255,255,255,0.05)",
    },
}
MUTED = 0.5  # text-black/50
FAINT = 0.375  # opacity-75 on muted text


# ---------------------------------------------------------------- type


class Face:
    def __init__(self, filename: str):
        path = FONTS / filename
        blob = hb.Blob.from_file_path(str(path))
        self.hb = hb.Font(hb.Face(blob))
        self.tt = TTFont(str(path))
        self.glyphs = self.tt.getGlyphSet()
        self.order = self.tt.getGlyphOrder()
        self.upem = self.tt["head"].unitsPerEm


SANS = Face("Geist-Regular.ttf")
SANS_MEDIUM = Face("Geist-Medium.ttf")
SANS_SEMI = Face("Geist-SemiBold.ttf")
MONO = Face("GeistMono-Regular.ttf")
MONO_SEMI = Face("GeistMono-SemiBold.ttf")


def shape(text: str, face: Face, size: float, tracking: float = 0.0):
    """Return [(glyph name, x, y)] in px from the pen origin, and the advance width."""
    buf = hb.Buffer()
    buf.add_str(text)
    buf.guess_segment_properties()
    hb.shape(face.hb, buf, {"kern": True, "liga": True})
    s = size / face.upem
    x, out = 0.0, []
    for info, pos in zip(buf.glyph_infos, buf.glyph_positions):
        out.append((face.order[info.codepoint], x + pos.x_offset * s, pos.y_offset * s))
        x += pos.x_advance * s + tracking
    return out, x - (tracking if out else 0)


def width(text: str, face: Face, size: float, tracking: float = 0.0) -> float:
    return shape(text, face, size, tracking)[1]


def num(v: float) -> str:
    if abs(v) < 0.05:
        return "0"
    s = f"{v:.1f}"
    return s[:-2] if s.endswith(".0") else s


def outline(name: str, face: Face, size: float, x: float, y: float) -> str:
    s = size / face.upem
    pen = SVGPathPen(face.glyphs, ntos=num)
    face.glyphs[name].draw(TransformPen(pen, (s, 0, 0, -s, x, y)))
    return pen.getCommands()


def text_path(text, face, size, x, y, tracking=0.0) -> str:
    glyphs, _ = shape(text, face, size, tracking)
    return "".join(outline(n, face, size, x + gx, y - gy) for n, gx, gy in glyphs)


def ellipsize(text, face, size, max_w) -> str:
    if width(text, face, size) <= max_w:
        return text
    while text and width(text + "…", face, size) > max_w:
        text = text[:-1].rstrip()
    return text + "…"


@dataclass
class Run:
    text: str
    strong: bool = False
    link: bool = False


def layout_runs(runs: list[Run], size: float, max_w: float):
    """Greedy word wrap over styled runs. Returns lines of (Run, x, word)."""
    # Split runs into words, remembering whether a space came before each one, so
    # "pre-construction" + "." stays one visual word.
    words, spaced = [], False
    for run in runs:
        for i, part in enumerate(run.text.split(" ")):
            spaced = spaced or i > 0
            if part:
                words.append((run, part, spaced))
                spaced = False
    lines, line, x = [], [], 0.0
    space = width(" ", SANS, size)
    for run, word, spaced in words:
        face = SANS_SEMI if run.strong else SANS
        w = width(word, face, size)
        gap = space if (line and spaced) else 0.0
        if line and x + gap + w > max_w:
            lines.append(line)
            line, x, gap = [], 0.0, 0.0
        line.append((run, x + gap, word, w))
        x += gap + w
    if line:
        lines.append(line)
    return lines


# ---------------------------------------------------------------- svg


def svg(w: float, h: float, body: str, style: str = "", label: str = "") -> str:
    title = f"<title>{label}</title>" if label else ""
    css = f"<style>{style}@media (prefers-reduced-motion: reduce){{*{{animation:none!important}}}}</style>" if style else ""
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{num(w)}" height="{num(h)}" '
        f'viewBox="0 0 {num(w)} {num(h)}" role="img" aria-label="{label}">{title}{css}{body}</svg>\n'
    )


def card(w, h, t, rx=16) -> str:
    return (
        f'<rect x="0.5" y="0.5" width="{num(w - 1)}" height="{num(h - 1)}" rx="{rx}" '
        f'fill="{t["bg"]}" stroke="{t["border"]}"/>'
    )


def path(d, fill, opacity=1.0) -> str:
    op = f' fill-opacity="{opacity}"' if opacity < 1 else ""
    return f'<path d="{d}" fill="{fill}"{op}/>'


def write(name: str, theme: str, content: str):
    OUT.mkdir(exist_ok=True)
    (OUT / f"{name}-{theme}.svg").write_text(content)


# ---------------------------------------------------------------- cards

FIGURE = """
<circle cx="200" cy="170" r="58"/>
<path d="M176 116c10-14 30-18 44-8"/>
<path d="M170 168c6-9 18-9 24 0"/>
<path d="M206 168c6-9 18-9 24 0"/>
<path d="M176 192c12 18 36 18 48 0"/>
<path d="M188 226l-4 40"/>
<path d="M212 226l4 40"/>
<path d="M170 268c18 16 42 16 60 0"/>
<path d="M98 500c2-128 40-220 72-232"/>
<path d="M230 268c28 8 52 44 62 92"/>
<path d="M300 500c0-36-2-70-6-100"/>
<path d="M292 360c22-34 34-70 36-102"/>
<ellipse cx="332" cy="232" rx="15" ry="20" transform="rotate(14 332 232)"/>
<path class="wave" d="M368 188c10 12 12 28 4 42" stroke-width="5"/>
<path class="wave" d="M384 176c14 18 16 42 4 62" stroke-width="5"/>
"""


def hero(t) -> str:
    """'Hi, I'm Karan.' and 'Research Engineer' drawn stroke-first like the site's StrokeText."""
    pad, h = 48, 300
    lines = [
        ("Hi, I'm Karan.", SANS_SEMI, 44, pad + 44, 0.0),
        ("Research Engineer", SANS_MEDIUM, 24, pad + 44 + 52, 0.5),
    ]
    draw, stagger, i = 1.4, 0.035, 0
    glyph_paths = []
    for text, face, size, baseline, delay in lines:
        glyphs, _ = shape(text, face, size, -0.5)
        for k, (n, gx, gy) in enumerate(glyphs):
            d = outline(n, face, size, pad + gx, baseline - gy)
            if not d:
                continue
            start = delay + k * stagger
            fill_at = start + 0.15 + draw * 0.45
            glyph_paths.append(
                f'<path pathLength="1" d="{d}" style="animation-delay:{start:.3f}s,{fill_at:.3f}s"/>'
            )
            i += 1

    intro_y = pad + 44 + 52 + 28 + 26
    intro = [
        "I tinker with LLMs, agentic systems and the software around them.",
        "Building something with LLMs? Let's make it smarter, or at least faster.",
    ]
    body = "".join(
        path(text_path(s, SANS, 16, pad, intro_y + j * 28), t["ink"], MUTED) for j, s in enumerate(intro)
    )

    # The waving line figure from the site's profile card, drawn in after the heading.
    fig_h = 236
    fig_scale = fig_h / 500
    fig_x = WIDTH - pad - 400 * fig_scale + 8
    fig_y = h - fig_h
    figure = (
        f'<g class="fig" transform="translate({num(fig_x)} {num(fig_y)}) scale({fig_scale:.4f})" '
        f'fill="none" stroke="{t["figure"]}" stroke-width="7" stroke-linecap="round" '
        f'stroke-linejoin="round">'
        + FIGURE.replace("<path ", '<path pathLength="1" ')
        .replace("<circle ", '<circle pathLength="1" ')
        .replace("<ellipse ", '<ellipse pathLength="1" ')
        + "</g>"
    )

    style = (
        f".st path{{fill:{t['ink']};stroke:{t['stroke']};stroke-width:1;stroke-dasharray:1 1;"
        "animation:draw 1.4s cubic-bezier(.33,1,.68,1) both,fill .7s ease-out both}"
        "@keyframes draw{from{stroke-dashoffset:1}to{stroke-dashoffset:0}}"
        "@keyframes fill{from{fill-opacity:0}to{fill-opacity:1}}"
        ".fig>*{stroke-dasharray:1 1;animation:draw 1.6s cubic-bezier(.65,0,.35,1) .9s both}"
        ".fig .wave{animation:draw .5s ease-out 2.3s both,wave 1.2s ease-in-out 2.8s 3}"
        "@keyframes wave{50%{opacity:.2}}"
        ".intro{animation:rise .5s ease-out both}.intro+.intro{animation-delay:.15s}"
        "@keyframes rise{from{opacity:0;transform:translateY(12px)}}"
    )
    intro_g = (
        f'<g class="intro" style="animation-delay:1.1s">{body}</g>'
    )
    content = card(WIDTH, h, t) + f'<g class="st">{"".join(glyph_paths)}</g>' + intro_g + figure
    return svg(WIDTH, h, content, style, "Hi, I'm Karan. Research Engineer.")


def label(text: str, t) -> str:
    _, w = shape(text, MONO_SEMI, 16)
    return svg(w + 2, 24, path(text_path(text, MONO_SEMI, 16, 0, 18), t["ink"]), label=text)


WORK = [
    {
        "dates": "May 2026 - Present",
        "company": "Attentive.ai",
        "role": "Research Engineer - I",
        "about": [Run("Building models", strong=True), Run(" for "), Run("pre-construction", strong=True), Run(".")],
    },
    {
        "dates": "May 2025 - Jul 2025",
        "company": "IIT Delhi",
        "role": "Research Intern | Prof. Brejesh Lall",
        "about": [
            Run("Enhanced", strong=True),
            Run(" "),
            Run("LucaProt’s", strong=True, link=True),
            Run(" protein function annotation", strong=True),
            Run(" by leveraging "),
            Run("AlphaFold2’s", strong=True, link=True),
            Run(" high-fidelity sequence-structure predictions", strong=True),
            Run(" using MSA based evolutionary reasoning."),
        ],
    },
]


def work(t) -> str:
    pad, inner = 32, WIDTH - 64
    parts, y = [], pad
    for n, job in enumerate(WORK):
        if n:
            y += 16
        parts.append(path(text_path(job["dates"], MONO, 14, pad, y + 15), t["ink"], FAINT))
        y += 20
        parts.append(path(text_path(job["company"], MONO_SEMI, 16, pad, y + 18), t["ink"]))
        y += 24
        parts.append(path(text_path(job["role"], MONO, 14, pad, y + 15), t["ink"], FAINT))
        y += 20 + 4
        for line in layout_runs(job["about"], 16, inner):
            base = y + 20
            for run, x, word, w in line:
                face = SANS_SEMI if run.strong else SANS
                parts.append(path(text_path(word, face, 16, pad + x, base), t["ink"], 1 if run.strong else MUTED))
                if run.link:
                    parts.append(
                        f'<rect x="{num(pad + x)}" y="{num(base + 3)}" width="{num(w)}" height="1" '
                        f'fill="{t["ink"]}" fill-opacity="0.2"/>'
                    )
            y += 28
    h = y + pad - 4
    return svg(WIDTH, h, card(WIDTH, h, t) + "".join(parts), label="Work experience")


POSTS = [
    {
        "slug": "my-own-jarvis",
        "eyebrow": "Nov 19, 2026 · Personal experiment",
        "title": "Making my own Jarvis",
        "description": "How my pi agent grew from driving my niri desktop into a voice assistant that uses the computer, researches the web and asks a bigger model for help.",
    },
    {
        "slug": "one-policy-gradient",
        "eyebrow": "Oct 21, 2026",
        "title": "Every RL method for LLMs is the same policy gradient",
        "description": "How REINFORCE, PPO, GRPO, DAPO, GSPO and CISPO all come from one policy-gradient formula, with each method changing one small piece of it.",
    },
]


def post(p, t) -> str:
    """The site's ArrowCard, shown in its hover state: tinted surface, ink title, full arrow."""
    h, px = 88, 20
    text_w = WIDTH - px - 56
    desc = ellipsize(p["description"], SANS, 14, text_w)
    body = (
        card(WIDTH, h, t, rx=12)
        + path(text_path(p["eyebrow"], MONO, 12, px, 30), t["ink"], FAINT)
        + path(text_path(p["title"], SANS_SEMI, 16, px, 54), t["ink"])
        + path(text_path(desc, SANS, 14, px, 74), t["ink"], MUTED)
        + f'<g transform="translate({WIDTH - 44} {h / 2 - 12})" fill="none" stroke="{t["ink"]}" '
        'stroke-opacity="0.5" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">'
        '<line x1="5" y1="12" x2="19" y2="12"/><polyline points="12 5 19 12 12 19"/></g>'
    )
    return svg(WIDTH, h, body, label=p["title"])


def main():
    for theme, t in THEMES.items():
        write("hero", theme, hero(t))
        write("work", theme, work(t))
        for p in POSTS:
            write(f"post-{p['slug']}", theme, post(p, t))
        for name, text in [
            ("label-links", "Quick links"),
            ("label-work", "Work Experience"),
            ("label-writing", "Latest writing"),
            ("label-connect", "Connect"),
        ]:
            write(name, theme, label(text, t))
    print("wrote", len(list(OUT.glob("*.svg"))), "files to", OUT.relative_to(ROOT))


if __name__ == "__main__":
    main()
