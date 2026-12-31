"""Courbes de charge en SVG, sans dépendance."""
from markupsafe import Markup, escape

from .i18n import tr

L, H, GAUCHE, DROITE, HAUT, BAS = 1000, 170, 62, 14, 12, 24


def _graduations(maximum: float) -> list[float]:
    """Trois ou quatre valeurs rondes à partir de 0."""
    base = 10 ** (len(str(int(maximum))) - 1) if maximum >= 1 else 0.1
    pas = next(p * base for p in (0.2, 0.25, 0.5, 1, 2, 2.5, 5) if maximum / (p * base) <= 4)
    n = 1
    while pas * n < maximum:
        n += 1
    return [pas * i for i in range(n + 1)]


def _texte(v: float) -> str:
    return f"{v:,.0f}".replace(",", " ") if v == int(v) else f"{v:g}".replace(".", ",")


def courbe(serie: list[dict], cle: str, titre: str, unite: str, seuil=None) -> Markup:
    points = [(p["t"], p[cle]) for p in serie if p[cle] is not None]
    if len(points) < 2:
        return Markup("")
    fin = max(serie[-1]["t"], 1)
    grad = _graduations(max(max(v for _, v in points), (seuil or 0) * 1.1, 1))
    x = lambda t: GAUCHE + t / fin * (L - GAUCHE - DROITE)          # noqa: E731
    y = lambda v: H - BAS - v / grad[-1] * (H - HAUT - BAS)         # noqa: E731
    s = [f'<figure class="courbe" data-cle="{cle}"><figcaption>{escape(titre)} <small>({escape(unite)})</small></figcaption>'
         f'<svg viewBox="0 0 {L} {H}" role="img" aria-label="{escape(titre)}">']
    for g in grad:
        s.append(f'<line class="g" x1="{GAUCHE}" x2="{L - DROITE}" y1="{y(g):.1f}" y2="{y(g):.1f}"/>'
                 f'<text x="{GAUCHE - 8}" y="{y(g) + 4:.1f}" text-anchor="end">{_texte(g)}</text>')
    for i in range(5):
        t = fin * i / 4
        s.append(f'<text x="{x(t):.1f}" y="{H - 5}" text-anchor="{("start", "middle", "middle", "middle", "end")[i]}">'
                 f'{round(t)} s</text>')
    if seuil:
        s.append(tr("<line class=\"s\" x1=\"{0}\" x2=\"{1}\" y1=\"{2:.1f}\" y2=\"{3:.1f}\"/><text x=\"{4}\" y=\"{5:.1f}\" "
                    "text-anchor=\"end\">threshold {6}</text>", GAUCHE, L - DROITE, y(seuil), y(seuil), L - DROITE, y(seuil) - 5, _texte(seuil)))
    trace = " ".join(f"{x(t):.1f},{y(v):.1f}" for t, v in points)
    s.append(f'<polyline points="{trace}"/><line class="r" y1="{HAUT}" y2="{H - BAS}" visibility="hidden"/></svg></figure>')
    return Markup("".join(s))


def reglages() -> dict:
    return {"gauche": GAUCHE, "droite": L - DROITE, "largeur": L}
