"""Equations from EPUB (MathML) and Word (OMML) as LaTeX, and LaTeX as readable plain text for equations inside a sentence."""
from __future__ import annotations

import re

_SPECIAL = str.maketrans({"%": r"\%", "#": r"\#", "&": r"\&", "$": r"\$", "_": r"\_", "{": r"\{", "}": r"\}", "\u2061": "", "\u2062": "", "\u2063": "", "\u200b": "", "\xa0": " "})
_ACCENTS = {"¯": "overline", "‾": "overline", "_": "underline", "^": "hat", "ˆ": "hat", "̂": "hat", "~": "tilde", "˜": "tilde", "̃": "tilde", "→": "vec", "⃗": "vec", "˙": "dot", "̇": "dot",
            "¨": "ddot", "̈": "ddot", "̅": "overline", "̄": "bar", "⏞": "overbrace", "⏟": "underbrace"}
_BIG = set("∑∏∐⋃⋂⋁⋀")
_FENCE = {"{": r"\{", "}": r"\}", "⟨": r"\langle", "⟩": r"\rangle", "‖": r"\|", "⌊": r"\lfloor", "⌋": r"\rfloor", "⌈": r"\lceil", "⌉": r"\rceil", "": "."}
_FUNCS = {"sin", "cos", "tan", "cot", "sec", "csc", "log", "ln", "exp", "lim", "max", "min", "det", "gcd", "sinh", "cosh", "tanh", "arg", "dim", "inf", "sup"}


def _name(el) -> str:
    return el.tag.rsplit("}", 1)[-1] if isinstance(el.tag, str) else ""


def _group(s: str) -> str:
    s = s.strip()
    return s if len(s) == 1 else "{" + s + "}"


def _word(text: str) -> str:
    text = text.strip().translate(_SPECIAL)
    if text in _FUNCS:
        return f"\\{text} "
    return rf"\mathrm{{{text}}}" if len(text) > 1 and text.isalpha() else text


def _fence(ch: str) -> str:
    return _FENCE.get(ch, ch)


def _rows(rows: list[list[str]]) -> str:
    return r"\begin{matrix}" + r" \\ ".join(" & ".join(r) for r in rows) + r"\end{matrix}"


# ─── MathML ───────────────────────────────────────────────────────────────────
def from_mathml(el) -> str:
    """LaTeX for a <math> element (or any part of one)."""
    for note in el.iter():  # many books ship the LaTeX they were made from
        if _name(note) == "annotation" and "tex" in (note.get("encoding") or "").lower() and (note.text or "").strip():
            return _tidy(note.text)
    return _tidy(_mml(el))


def _mml(el) -> str:
    kids = [k for k in el if _name(k)]
    part = lambda i: _mml(kids[i]) if i < len(kids) else ""  # noqa: E731
    match _name(el):
        case "mi":
            return _word(el.text or "")
        case "mn":
            return (el.text or "").strip().translate(_SPECIAL)
        case "mo":
            return (el.text or "").strip().translate(_SPECIAL) + " "
        case "mtext" | "ms":
            return rf"\text{{{(el.text or '').translate(_SPECIAL)}}}" if (el.text or "").strip() else r"\ "
        case "mspace":
            return r"\ "
        case "mfrac":
            return rf"\frac{{{part(0)}}}{{{part(1)}}}"
        case "msqrt":
            return rf"\sqrt{{{''.join(map(_mml, kids))}}}"
        case "mroot":
            return rf"\sqrt[{part(1)}]{{{part(0)}}}"
        case "msup":
            return f"{_group(part(0))}^{_group(part(1))}"
        case "msub":
            return f"{_group(part(0))}_{_group(part(1))}"
        case "msubsup" | "munderover":
            return f"{_base(part(0))}_{_group(part(1))}^{_group(part(2))}"
        case "munder":
            accent = _ACCENTS.get(part(1).strip())
            return rf"\underline{{{part(0)}}}" if accent in ("overline", "underline") else rf"\underbrace{{{part(0)}}}" if accent == "underbrace" else f"{_base(part(0))}_{_group(part(1))}"
        case "mover":
            accent = _ACCENTS.get(part(1).strip().replace("\\", ""))
            return rf"\{accent}{{{part(0)}}}" if accent else f"{_base(part(0))}^{_group(part(1))}"
        case "mfenced":
            sep = (el.get("separators") or ",")[:1]
            return rf"\left{_fence(el.get('open', '('))} {f'{sep} '.join(map(_mml, kids))} \right{_fence(el.get('close', ')'))}"
        case "mtable":
            return _rows([[_mml(c) for c in row if _name(c) == "mtd"] for row in kids if _name(row) in ("mtr", "mlabeledtr")])
        case "semantics":
            return part(0)
        case "annotation" | "annotation-xml" | "mphantom" | "none" | "mprescripts":
            return ""
        case _:
            return "".join(map(_mml, kids)) or (el.text or "").strip().translate(_SPECIAL)


def _base(s: str) -> str:
    s = s.strip()
    return s if s in _BIG or s.startswith("\\") and s[1:].isalpha() else _group(s)


# ─── Word (OMML) ──────────────────────────────────────────────────────────────
def from_omml(el) -> str:
    """LaTeX for an m:oMath element (or any part of one)."""
    return _tidy(_omml(el))


def _omml(el) -> str:
    kids = {}
    for k in el:
        kids.setdefault(_name(k), k)
    part = lambda name: _omml(kids[name]) if name in kids else ""  # noqa: E731

    def prop(name: str, default: str | None = None) -> str | None:
        props = next((k for n, k in kids.items() if n.endswith("Pr")), None)
        hit = next((p for p in props if _name(p) == name), None) if props is not None else None
        if hit is None:
            return default
        return next((v for a, v in hit.attrib.items() if a.rsplit("}", 1)[-1] == "val"), "")

    match _name(el):
        case "r":
            text = "".join(t.text or "" for t in el if _name(t) == "t")
            return _word(text) if text.strip().isalpha() and text.strip() in _FUNCS else text.translate(_SPECIAL)
        case "f":
            return rf"\frac{{{part('num')}}}{{{part('den')}}}"
        case "rad":
            deg = part("deg").strip()
            return rf"\sqrt[{deg}]{{{part('e')}}}" if deg else rf"\sqrt{{{part('e')}}}"
        case "sSup":
            return f"{_group(part('e'))}^{_group(part('sup'))}"
        case "sSub":
            return f"{_group(part('e'))}_{_group(part('sub'))}"
        case "sSubSup":
            return f"{_group(part('e'))}_{_group(part('sub'))}^{_group(part('sup'))}"
        case "nary":
            low, high = part("sub").strip(), part("sup").strip()
            return (prop("chr") or "∫") + (f"_{_group(low)}" if low else "") + (f"^{_group(high)}" if high else "") + " " + part("e")
        case "d":
            inner = [_omml(k) for k in el if _name(k) == "e"]
            return rf"\left{_fence(prop('begChr', '('))} {(prop('sepChr') or '|').join(inner)} \right{_fence(prop('endChr', ')'))}"
        case "func":
            return f"{part('fName')} {part('e')}"
        case "limLow":
            return f"{part('e').strip()}_{_group(part('lim'))}"
        case "limUpp":
            return f"{part('e').strip()}^{_group(part('lim'))}"
        case "acc":
            return rf"\{_ACCENTS.get(prop('chr') or '^', 'hat')}{{{part('e')}}}"
        case "bar":
            return rf"\{'overline' if prop('pos') == 'top' else 'underline'}{{{part('e')}}}"
        case "m":
            return _rows([[_omml(c) for c in row if _name(c) == "e"] for row in el if _name(row) == "mr"])
        case "eqArr":
            return _rows([[_omml(k)] for k in el if _name(k) == "e"])
        case name if name.endswith("Pr"):
            return ""
        case _:
            return "".join(_omml(k) for k in el)


def _tidy(latex: str) -> str:
    return " ".join(latex.replace("$$", " ").split())


# ─── Plain text ───────────────────────────────────────────────────────────────
_SUPER = str.maketrans("0123456789+-=()n", "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾ⁿ")
_SUB = str.maketrans("0123456789+-=()", "₀₁₂₃₄₅₆₇₈₉₊₋₌₍₎")
_ARG = r"(?:\{((?:[^{}]|\\[{}])*)\}|([^\s{}\\]))"


def readable(latex: str) -> str:
    """LaTeX as text a sentence can carry: x², (a)/(b), √(x)."""
    s = latex
    arg = lambda m, i: (m.group(i) if m.group(i) is not None else m.group(i + 1) or "").strip()  # noqa: E731
    wrap = lambda t: t if re.fullmatch(r"[\w.]*", t) else f"({t})"  # noqa: E731

    def script(m, table, mark):
        t = arg(m, 1)
        return t.translate(table) if t and all(ord(c) in table for c in t) else f"{mark}{wrap(t)}"

    for _ in range(12):  # innermost braces first
        before = s
        s = re.sub(r"\\(?:mathrm|text|mathbf|mathit|operatorname)\{((?:[^{}\\]|\\.)*)\}", r"\1", s)
        s = re.sub(r"\\frac" + _ARG + _ARG, lambda m: f"{wrap(arg(m, 1))}/{wrap(arg(m, 3))}", s)
        s = re.sub(r"\\sqrt(?:\[[^\]]*\])?" + _ARG, lambda m: f"√{wrap(arg(m, 1))}", s)
        s = re.sub(r"\\(?:hat|bar|vec|dot|ddot|tilde|overline|underline|overbrace|underbrace)" + _ARG, lambda m: arg(m, 1), s)
        s = re.sub(r"(?<!\\)\^" + _ARG, lambda m: script(m, _SUPER, "^"), s)
        s = re.sub(r"(?<!\\)_" + _ARG, lambda m: script(m, _SUB, "_"), s)
        s = re.sub(r"(?<![\\a-zA-Z^_])\{([^{}\\]*)\}", r"\1", s)
        if s == before:
            break
    s = re.sub(r"\\(?:left|right)\s*\.?", "", s)
    s = re.sub(r"\\(?:begin|end)\{matrix\}", " ", s).replace(r"\\", "; ")
    s = re.sub(r"\\([%#&$_{}| ])", r"\1", s)
    s = re.sub(r"\\([a-zA-Z]+)", r"\1", s)
    return " ".join(s.split())
