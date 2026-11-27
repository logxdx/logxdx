"""Render the profile README's SVGs in the style of https://v4-one-theta.vercel.app/.

Text is shaped with HarfBuzz and written out as Geist outlines, because GitHub shows
SVGs as images and they cannot load web fonts. Every image is written twice, once for
GitHub's light theme and once for its dark theme.

The images are transparent so they sit on GitHub's own background; links that need to
be clickable on their own (quick links, connect) stay in the README as markdown.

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

WIDTH = 800  # close to the README column on desktop, so text renders near 1:1

THEMES = {
    "light": {"ink": "#000000", "stroke": "rgba(0,0,0,0.55)", "figure": "#1a1a1a"},
    "dark": {"ink": "#ffffff", "stroke": "rgba(255,255,255,0.6)", "figure": "#e8e5d8"},
}
MUTED = 0.5  # text-black/50
FAINT = 0.375  # opacity-75 on muted text
RULE = 0.15  # link underlines


# ---------------------------------------------------------------- type


class Face:
    def __init__(self, key: str, filename: str):
        path = FONTS / filename
        self.key = key
        self.hb = hb.Font(hb.Face(hb.Blob.from_file_path(str(path))))
        self.tt = TTFont(str(path))
        self.glyphs = self.tt.getGlyphSet()
        self.order = self.tt.getGlyphOrder()
        self.upem = self.tt["head"].unitsPerEm


SANS = Face("r", "Geist-Regular.ttf")
SANS_MEDIUM = Face("m", "Geist-Medium.ttf")
SANS_SEMI = Face("s", "Geist-SemiBold.ttf")
MONO = Face("mr", "GeistMono-Regular.ttf")
MONO_SEMI = Face("ms", "GeistMono-SemiBold.ttf")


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


def wrap(runs: list[Run], size: float, max_w: float):
    """Greedy word wrap over styled runs. Returns lines of (run, x, word, width)."""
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
        w = width(word, SANS, size)
        gap = space if (line and spaced) else 0.0
        if line and x + gap + w > max_w:
            lines.append(line)
            line, x, gap = [], 0.0, 0.0
        line.append((run, x + gap, word, w))
        x += gap + w
    if line:
        lines.append(line)
    return lines


# ---------------------------------------------------------------- canvas


class Canvas:
    """Collects SVG markup. Static glyphs are defined once and placed with <use>."""

    def __init__(self, theme: dict):
        self.t = theme
        self.defs: dict[str, str] = {}
        self.parts: list[str] = []
        self.css = ""

    def glyph_id(self, name, face, size) -> str | None:
        key = f"{face.key}{num(size)}-{name}".replace(".", "_")
        if key not in self.defs:
            d = outline(name, face, size, 0, 0)
            if not d:
                return None
            self.defs[key] = f'<path id="{key}" d="{d}"/>'
        return key

    def text(self, text, face, size, x, y, opacity=1.0, tracking=0.0, underline=False) -> float:
        glyphs, w = shape(text, face, size, tracking)
        uses = []
        for name, gx, gy in glyphs:
            gid = self.glyph_id(name, face, size)
            if gid:
                uses.append(f'<use xlink:href="#{gid}" x="{num(x + gx)}" y="{num(y - gy)}"/>')
        op = f' fill-opacity="{opacity}"' if opacity < 1 else ""
        self.parts.append(f'<g fill="{self.t["ink"]}"{op}>{"".join(uses)}</g>')
        if underline:
            self.rule(x, y + 3.5, w)
        return w

    def rule(self, x, y, w, opacity=RULE):
        self.parts.append(
            f'<rect x="{num(x)}" y="{num(y)}" width="{num(w)}" height="1" '
            f'fill="{self.t["ink"]}" fill-opacity="{opacity}"/>'
        )

    def raw(self, markup: str):
        self.parts.append(markup)

    def render(self, h: float, label: str, w: float = WIDTH) -> str:
        css = ""
        if self.css:
            css = f"<style>{self.css}@media (prefers-reduced-motion: reduce){{*{{animation:none!important}}}}</style>"
        defs = f'<defs>{"".join(self.defs.values())}</defs>' if self.defs else ""
        return (
            f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
            f'width="{num(w)}" height="{num(h)}" viewBox="0 0 {num(w)} {num(h)}" '
            f'role="img" aria-label="{label}"><title>{label}</title>{css}{defs}{"".join(self.parts)}</svg>\n'
        )


# ---------------------------------------------------------------- content

INTRO = [
    "I tinker with LLMs, agentic systems and the software around them.",
    "Building something with LLMs? Let's make it smarter, or at least faster.",
]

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

HERO_CSS = (
    ".st path{{fill:{ink};stroke:{stroke};stroke-width:1;stroke-dasharray:1 1;"
    "animation:draw 1.4s cubic-bezier(.33,1,.68,1) both,fill .7s ease-out both}}"
    "@keyframes draw{{from{{stroke-dashoffset:1}}to{{stroke-dashoffset:0}}}}"
    "@keyframes fill{{from{{fill-opacity:0}}to{{fill-opacity:1}}}}"
    ".fig>*{{stroke-dasharray:1 1;animation:draw 1.6s cubic-bezier(.65,0,.35,1) .9s both}}"
    ".fig .wave{{animation:draw .5s ease-out 2.3s both,wave 1.2s ease-in-out 2.8s 3}}"
    "@keyframes wave{{50%{{opacity:.2}}}}"
    ".rise{{animation:rise .6s ease-out 1.1s both}}"
    "@keyframes rise{{from{{opacity:0;transform:translateY(12px)}}}}"
)


# ---------------------------------------------------------------- sections


def figure(c: Canvas, right, bottom, h, animate=True):
    """The waving line figure from the site's profile card, drawn in after the heading."""
    scale = h / 500
    cls = ' class="fig"' if animate else ""
    c.raw(
        f'<g{cls} transform="translate({num(right - 400 * scale)} {num(bottom - h)}) scale({scale:.4f})" '
        f'fill="none" stroke="{c.t['figure']}" stroke-width="7" stroke-linecap="round" stroke-linejoin="round">'
        + FIGURE.replace("<path ", '<path pathLength="1" ')
        .replace("<circle ", '<circle pathLength="1" ')
        .replace("<ellipse ", '<ellipse pathLength="1" ')
        + "</g>"
    )

# Each section draws onto a canvas from (x, y) within a column of width w and
# returns the y where it ends. Sizes and spacing follow the site's Tailwind classes.


def hero(c: Canvas, x, y, w, with_figure=True) -> float:
    """'Hi, I'm Karan.' and 'Research Engineer' drawn stroke-first like the site's StrokeText."""
    t = c.t
    c.css += HERO_CSS.format(ink=t["ink"], stroke=t["stroke"])
    glyph_paths = []
    lines = [("Hi, I'm Karan.", SANS_SEMI, 44, y + 44, 0.0), ("Research Engineer", SANS_MEDIUM, 24, y + 96, 0.5)]
    for text, face, size, baseline, delay in lines:
        for k, (name, gx, gy) in enumerate(shape(text, face, size, -0.5)[0]):
            d = outline(name, face, size, x + gx, baseline - gy)
            if d:
                start = delay + k * 0.035
                glyph_paths.append(
                    f'<path pathLength="1" d="{d}" style="animation-delay:{start:.3f}s,{start + 0.78:.3f}s"/>'
                )
    c.raw(f'<g class="st">{"".join(glyph_paths)}</g>')

    intro_y = y + 96 + 20 + 28  # space-y-5 below the subtitle, then 16px text on 28px lines
    c.raw('<g class="rise">')
    for i, line in enumerate(INTRO):
        c.text(line, SANS, 16, x, intro_y + i * 28, MUTED)
    c.raw("</g>")
    end = intro_y + 28 + 8

    if with_figure:
        figure(c, x + w, end, 236)
    return end


def work(c: Canvas, x, y, w) -> float:
    """Dates, company, role, then a plain muted description. Only the company is strong,
    so each job reads as one block led by its name."""
    for n, job in enumerate(WORK):
        if n:
            y += 24
        c.text(job["dates"], MONO, 14, x, y + 15, FAINT)
        c.text(job["company"], MONO_SEMI, 16, x, y + 38)
        c.text(job["role"], MONO, 14, x, y + 59, FAINT)
        y += 68
        for line in wrap(job["about"], 16, w):
            for run, wx, word, ww in line:
                c.text(word, SANS, 16, x + wx, y + 20, MUTED, underline=run.link)
            y += 28
    return y


def post(c: Canvas, p, x, y, w) -> float:
    """The site's ArrowCard at rest: eyebrow, ink title, one-line description, chevron."""
    px = 16
    c.text(p["eyebrow"], MONO, 12, x + px, y + 11, FAINT)
    c.text(p["title"], SANS_SEMI, 16, x + px, y + 33)
    c.text(ellipsize(p["description"], SANS, 14, w - px - 40), SANS, 14, x + px, y + 53, MUTED)
    c.raw(
        f'<g transform="translate({num(x + w - 32)} {num(y + 30 - 12)})" fill="none" '
        f'stroke="{c.t["ink"]}" stroke-opacity="{MUTED}" stroke-width="2" stroke-linecap="round" '
        'stroke-linejoin="round"><polyline points="12 5 19 12 12 19"/></g>'
    )
    return y + 60


# ---------------------------------------------------------------- variants


def write(name: str, theme: str, content: str):
    OUT.mkdir(exist_ok=True)
    (OUT / f"{name}-{theme}.svg").write_text(content)


def build(theme: str, t: dict):
    """Transparent pieces placed between markdown links; text sits on GitHub's own background."""
    x, w = 0, WIDTH

    c = Canvas(t)
    end = hero(c, x + 4, 8, w - 8)
    write("hero", theme, c.render(end + 8, "Hi, I'm Karan. Research Engineer."))

    c = Canvas(t)
    end = work(c, x, 0, w)
    write("work", theme, c.render(end + 4, "Work experience"))

    for p in POSTS:
        c = Canvas(t)
        end = post(c, p, x - 16, 0, w + 16)
        write(f"post-{p['slug']}", theme, c.render(end, p["title"]))

    for name, text in [
        ("label-links", "Quick links"),
        ("label-work", "Work Experience"),
        ("label-writing", "Latest writing"),
        ("label-connect", "Connect"),
    ]:
        c = Canvas(t)
        c.text(text, MONO_SEMI, 16, 0, 42)
        # Labels keep their natural width so they don't scale with the column.
        write(name, theme, c.render(48, text, w=width(text, MONO_SEMI, 16) + 2))


def main():
    for old in OUT.glob("*.svg"):
        old.unlink()
    for theme, t in THEMES.items():
        build(theme, t)
    print("wrote", len(list(OUT.glob("*.svg"))), "files to", OUT.relative_to(ROOT))


if __name__ == "__main__":
    main()
