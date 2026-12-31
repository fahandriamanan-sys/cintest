"""Pages (sélecteurs) et catalogue (actions possibles).

pages/<nom>.py        seul endroit où vivent les sélecteurs ; se modifie à la main
catalog/<nom>.yaml  recalculé depuis pages/ ; ne se modifie jamais à la main
"""
import ast
import importlib.util
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from urllib.parse import urlsplit

import yaml

from .i18n import tr
from .lecture import ErreurCintest, Source, suggestion
from .modeles import RACINE

TYPES = {"button": "button", "textbox": "field", "searchbox": "field", "spinbutton": "field",
         "combobox": "field", "checkbox": "checkbox", "switch": "checkbox", "radio": "radio",
         "link": "link", "tab": "tab", "menuitem": "menu", "heading": "title"}
# Action de Playwright -> action Cintest. Le reste (press, goto...) n'est pas un élément à garder.
GESTES = {"click": "click", "dblclick": "click", "fill": "fill", "check": "check",
          "uncheck": "check", "select_option": "select", "set_input_files": "upload"}
ACTION_DU_TYPE = {"button": "click", "link": "click", "tab": "click", "menu": "click",
                  "radio": "check", "checkbox": "check", "field": "fill", "dropdown": "select",
                  "file": "upload", "option": "select", "choice": "click", "text": "see", "title": "see", "element": "see",
                  "area": "click"}
AVEC_VALEUR = {"fill", "select", "upload"}
ETATS = ("enabled", "disabled", "checked", "unchecked", "empty", "filled")
# Ce qu'on vérifie sur un élément. Sans note : « voir ».
CONTROLES = ("value", "calculation", "remember", "count", "message", *ETATS)
# Notes écrites après « # » dans pages/ -> attribut de l'élément
NOTES = {"uncheck": "decocher", "enter": "entree", "secret": "secret", "other_exit": "autre_sortie"}


def simplifier(texte: str, mots: int = 6) -> str:
    """« Insérer le lieu d'arrivée » -> inserer_le_lieu_d_arrivee"""
    t = unicodedata.normalize("NFKD", texte).encode("ascii", "ignore").decode().lower()
    return "_".join(re.findall(r"[a-z0-9]+", t)[:mots])


@dataclass
class Element:
    type: str
    nom: str
    selecteur: str
    libelle: str = ""
    ligne: int = 0
    decocher: bool = False      # case décochée pendant l'enregistrement
    entree: bool = False        # touche Entrée utilisée dans ce champ
    secret: bool = False        # champ de type mot de passe
    controles: list[str] = field(default_factory=list)
    ouvert_par: str = ""        # élément à utiliser avant, pour faire apparaître celui-ci
    apres: str = ""             # pareil, mais sur une autre page : un scénario peut aussi y aller par « aller »
    autre_sortie: bool = False  # ferme le bloc comme un autre bouton : un seul des deux est utile dans un test
    reponse: str = ""           # réponse à la fenêtre de confirmation : yes, no, ou yes_yes s'il y en a deux
    fin: int = 0                # dernière ligne dans le fichier

    @property
    def parent(self) -> str:
        return self.ouvert_par or self.apres

    @property
    def action(self) -> str:
        return "uncheck" if self.decocher else ACTION_DU_TYPE[self.type]

    @property
    def affectation(self) -> str:
        notes = [n for n, a in NOTES.items() if getattr(self, a)] + self.controles \
            + ([f"answer={self.reponse}"] if self.reponse else []) + ([f"opened_by={self.ouvert_par}"] if self.ouvert_par else []) + ([f"after={self.apres}"] if self.apres else [])
        return f"        self.{self.attribut} = {self.selecteur}" + (f"  # {', '.join(notes)}" if notes else "")

    @property
    def attribut(self) -> str:
        return f"{self.type}_{self.nom}"


@dataclass
class PageDecrite:
    nom: str
    chemin: str = ""
    elements: dict[str, Element] = field(default_factory=dict)


# ---------- lecture de pages/<nom>.py ----------

def _constantes(noeud) -> list[str]:
    """Textes du dernier get_by_... ; les blocs qui précèdent n'en font pas partie."""
    while isinstance(noeud, (ast.Call, ast.Attribute)):
        if isinstance(noeud, ast.Attribute):
            noeud = noeud.value
            continue
        methode = getattr(noeud.func, "attr", "")
        textes = [n.value for a in [*noeud.args, *noeud.keywords] for n in ast.walk(a)
                  if isinstance(n, ast.Constant) and isinstance(n.value, str)]
        if textes and methode != "locator":
            return textes
        noeud = noeud.func
    return []


def lire_page(nom: str) -> PageDecrite:
    fichier = RACINE / "pages" / f"{nom}.py"
    if not fichier.exists():
        connues = [f.stem for f in (RACINE / "pages").glob("*.py")]
        raise ErreurCintest(tr("unknown page \"{0}\". {1}", nom, suggestion(nom, connues)))
    source = fichier.read_text(encoding="utf-8")
    try:
        arbre = ast.parse(source)
    except SyntaxError as e:
        raise ErreurCintest(tr("pages/{0}.py, line {1}: writing error ({2})", nom, e.lineno, e.msg))
    page = PageDecrite(nom)
    for n in ast.walk(arbre):
        if not isinstance(n, ast.Assign) or len(n.targets) != 1:
            continue
        cible = n.targets[0]
        if isinstance(cible, ast.Name) and cible.id == "path" and isinstance(n.value, ast.Constant):
            page.chemin = n.value.value
        if isinstance(cible, ast.Attribute) and \
                (ast.get_source_segment(source, n.value) or "").startswith("page."):
            genre, _, reste = cible.attr.partition("_")
            if genre not in ACTION_DU_TYPE or not reste:
                raise ErreurCintest(
                    tr("pages/{0}.py, line {1}: \"{2}\" must start with {3}", nom, n.lineno, cible.attr, ', '.join(t + '_' for t in ACTION_DU_TYPE)))
            if cible.attr in page.elements:
                raise ErreurCintest(tr("pages/{0}.py, line {1}: \"{2}\" is defined twice", nom, n.lineno, cible.attr))
            textes = _constantes(n.value)
            page.elements[cible.attr] = Element(
                genre, reste, ast.get_source_segment(source, n.value),
                "" if genre == "option" else textes[-1] if textes else "", n.lineno, fin=n.end_lineno)
            fin = re.search(r"#\s*([\w=, ]+)$", source.splitlines()[n.end_lineno - 1].rstrip())
            for note in re.split(r"[\s,]+", fin.group(1)) if fin else []:
                e = page.elements[cible.attr]
                if note in NOTES:
                    setattr(e, NOTES[note], True)
                elif note in CONTROLES:
                    e.controles.append(note)
                elif re.fullmatch(r"answer=(yes|no)(_(yes|no))*", note):
                    e.reponse = note[7:]
                elif note.startswith("opened_by="):
                    e.ouvert_par = note[10:]
                elif note.startswith("after="):
                    e.apres = note[6:]
    return page


def instancier(nom: str, page):
    """Charge la classe Python de la page et la relie à l'onglet du navigateur."""
    fichier = RACINE / "pages" / f"{nom}.py"
    spec = importlib.util.spec_from_file_location(f"pages_{nom}", fichier)
    module = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(module)
        classe = next(v for k, v in vars(module).items() if k.startswith("Page") and k != "Page")
        return classe(page)
    except StopIteration:
        raise ErreurCintest(tr("pages/{0}.py does not contain a \"Page...\" class", nom))
    except Exception as e:
        raise ErreurCintest(tr("pages/{0}.py is incorrect: {1}: {2}", nom, type(e).__name__, e))


# ---------- arbre des actions ----------

@dataclass
class Noeud:
    element: Element
    enfants: list["Noeud"] = field(default_factory=list)


def arbre(page: PageDecrite) -> list[Noeud]:
    """Chaque élément sous l'action qui le fait apparaître ; l'ordre du fichier est gardé à chaque niveau."""
    noeuds, racines = {a: Noeud(e) for a, e in page.elements.items()}, []
    for a, n in noeuds.items():
        parent, vus = n.element.parent, {a}
        while parent in noeuds and parent not in vus:       # une boucle écrite à la main ne doit rien faire disparaître
            vus.add(parent)
            parent = noeuds[parent].element.parent
        (racines if n.element.parent not in noeuds or parent in vus else noeuds[n.element.parent].enfants).append(n)
    return racines


def parcourir(noeuds: list[Noeud]):
    """De haut en bas, comme on lit le scénario."""
    for n in noeuds:
        yield n.element
        yield from parcourir(n.enfants)


def lignes_arbre(noeuds: list[Noeud], ecrire, marge: int = 1, donnee="", garder=lambda e: True) -> list[str]:
    """ecrire(appel, marge, a_des_enfants, element) -> ligne. Un élément non gardé laisse sa place à ses enfants."""
    lignes = []
    for n in noeuds:
        e = n.element
        if not garder(e):
            lignes += lignes_arbre(n.enfants, ecrire, marge, donnee, garder)
            continue
        actions = appels(e, donnee(e) if callable(donnee) else donnee)
        if e.entree and ACTION_DU_TYPE[e.type] != "see":
            actions.append(f"press_enter({e.type}, {e.nom})")
        # Une proposition apparaît pendant la frappe ; le reste, après la touche Entrée.
        frappe = [x for x in n.enfants if len(actions) > 1 and x.element.type in ("option", "choice")]
        reste = [x for x in n.enfants if x not in frappe]
        for i, a in enumerate(actions):
            sous = lignes_arbre(reste if i == len(actions) - 1 else frappe if i == 0 else [], ecrire, marge + 2, donnee, garder)
            if e.reponse and i == len(actions) - 1 and not e.autre_sortie:
                sous = [ecrire(f"answer({x})", marge + 2, False, e) for x in e.reponse.split("_")] + sous
            lignes += [ecrire(a, marge, any(not x.lstrip().startswith("#") for x in sous), e), *sous]
    return lignes


def appel_de(page: PageDecrite, attribut: str) -> str:
    e = page.elements[attribut]
    return f"press_enter({e.type}, {e.nom})" if e.entree else appels(e)[0]


def requetes_par_action(page: PageDecrite, garder=lambda r, code: True) -> list[tuple[str, list[tuple[str, str]]]]:
    """[(action, [(status(...), « 201 Created »)])], dans l'ordre de lecture du catalogue."""
    from .reseau import ARRIERE_PLAN, libelle_statut, lire_requetes
    groupes = {}
    for r in lire_requetes(page.nom):
        for d, codes in (r.get("declencheurs") or {"?": [r["statut"]]}).items():
            for c in codes:
                if garder(r, c):
                    groupes.setdefault(d if d in page.elements or d in ("", ARRIERE_PLAN) else "?", []).append(
                        (f"status({r['methode']}, {r['chemin']}, {c})", libelle_statut(c)))
    titres = {"": tr("opening of the page"), **{e.attribut: appel_de(page, e.attribut) for e in parcourir(arbre(page))},
              ARRIERE_PLAN: tr("automatic requests, without any action"), "?": tr("unknown action, record the page again")}
    return [(t, groupes[d]) for d, t in titres.items() if d in groupes]


# ---------- catalogue ----------

MARQUE = "# GENERATED BY CINTEST : "        # la même dans toutes les langues


def ecrire_catalogue(page: PageDecrite):
    lignes = [
        MARQUE + tr("do not edit it, your changes would be erased."),
        tr("# To change a selector, edit pages/{0}.py", page.nom),
        tr("# Every element also accepts see(type, name) and dont_see(type, name)."),
        f"page: {page.nom}",
        tr("# An action shifted to the right appears thanks to the action above it."),
        "actions:"]
    if page.chemin:
        lignes.append(f"  - goto({page.nom})")
    def ligne(appel, marge, suite, e):
        libelle = " ".join(e.libelle.split()) or (tr("suggestion to choose in the list") if e.type == "option"
                                                  else e.nom.replace("_", " "))
        texte = f"{'  ' * marge}- {appel}{':' if suite else ''}"
        return f"{texte:<70} # {libelle}" + (tr(" (another way to leave this block)") if e.autre_sortie else "")
    lignes += lignes_arbre(arbre(page), ligne, donnee="<data>")
    groupes = requetes_par_action(page)
    if groupes:
        lignes += ["", tr("# Server responses, grouped by the action that triggers them. To copy into expected."),
                   "http_results:"]
        for titre, appels_http in groupes:
            lignes.append(f"  - {titre}:")
            lignes += [f"{'      - ' + a:<70} # {r}".rstrip(" #") for a, r in appels_http]
    contenu = "\n".join(lignes) + "\n"
    fichier = RACINE / "catalog" / f"{page.nom}.yaml"
    fichier.parent.mkdir(exist_ok=True)
    if fichier.exists():
        if fichier.read_text(encoding="utf-8") == contenu:
            return
        fichier.chmod(0o644)
    fichier.write_text(contenu, encoding="utf-8")
    fichier.chmod(0o444)            # lecture seule


def appels(e: Element, donnee: str = "") -> list[str]:
    """Lignes de scénario possibles pour un élément."""
    donnee = donnee or e.nom
    if ACTION_DU_TYPE[e.type] != "see":
        return [f"{e.action}({e.type}, {e.nom}{f', {donnee}' if e.action in AVEC_VALEUR else ''})"]
    formes = {"value": f"verify({e.type}, {e.nom}, {donnee})", "calculation": f"verify_calculation({e.type}, {e.nom}, {e.nom})",
              "remember": f"remember_text({e.type}, {e.nom}, {e.nom})", "count": f"verify_count({e.type}, {e.nom}, {donnee})",
              "message": f"see_text({donnee})"}
    return [formes.get(c, f"verify_state({e.type}, {e.nom}, {c})") for c in e.controles] or [f"see({e.type}, {e.nom})"]


def lire_listes(nom: str) -> dict[str, list[str]]:
    """Choix vus dans les listes déroulantes : donnée -> valeurs."""
    fichier = RACINE / "lists" / f"{nom}.yaml"
    contenu = yaml.safe_load(fichier.read_text(encoding="utf-8")) if fichier.exists() else {}
    return contenu if isinstance(contenu, dict) else {}


def ecrire_listes(nom: str, listes: dict[str, list[str]]):
    if not listes:
        return
    fichier = RACINE / "lists" / f"{nom}.yaml"
    fichier.parent.mkdir(exist_ok=True)
    fichier.write_text(MARQUE + tr("choices seen in the dropdowns during the recording.\n")
                       + yaml.safe_dump({**lire_listes(nom), **listes}, allow_unicode=True, sort_keys=False, width=200),
                       encoding="utf-8")


def synchroniser_catalogue() -> dict[str, PageDecrite]:
    pages = {f.stem: lire_page(f.stem) for f in sorted((RACINE / "pages").glob("*.py"))
             if not f.stem.startswith("_")}
    for p in pages.values():
        ecrire_catalogue(p)
    for f in (RACINE / "catalog").glob("*.yaml"):
        if f.stem not in pages and f.read_text(encoding="utf-8").startswith(MARQUE):
            f.chmod(0o644)
            f.unlink()
    return pages


# ---------- nettoyage d'un enregistrement Playwright ----------

def _chaine(noeud) -> list[tuple[str, ast.Call]]:
    """page.get_by_role(...).first -> [('get_by_role', appel), ...]"""
    appels = []
    while not isinstance(noeud, ast.Name):
        if isinstance(noeud, ast.Call) and isinstance(noeud.func, ast.Attribute):
            appels.append((noeud.func.attr, noeud))
            noeud = noeud.func.value
        elif isinstance(noeud, ast.Attribute):
            noeud = noeud.value
        else:
            return []
    if not re.fullmatch(r"page\d*", noeud.id):
        return []
    return list(reversed(appels))


def _role(appel: ast.Call) -> str:
    return appel.args[0].value if appel.args and isinstance(appel.args[0], ast.Constant) else ""


def _nommer(chaine, geste: str) -> tuple[str, str, str]:
    """Renvoie (type, nom, libellé) d'après la façon dont Playwright a trouvé l'élément."""
    recherches = [(m, a) for m, a in chaine if m.startswith("get_by_") or m in ("locator", "filter")]
    methode, appel = recherches[-1]
    if methode == "filter" and not appel.keywords:
        methode, appel = recherches[0]
    textes = [n.value for k in appel.keywords for n in [k.value]
              if isinstance(n, ast.Constant) and isinstance(n.value, str)]
    premier = _role(appel) if appel.args else ""
    role = premier if methode == "get_by_role" else ""
    libelle = (textes[0] if textes else "") if role else (premier or (textes[0] if textes else ""))
    genre = TYPES.get(role, "area")
    if methode in ("get_by_label", "get_by_placeholder") or geste == "fill":
        genre = "field"
    if methode == "get_by_text":
        genre = "choice" if geste else "text"       # cliqué / seulement vérifié
    genre = {"select_option": "dropdown", "set_input_files": "file"}.get(geste, genre)
    if geste in ("check", "uncheck") and genre != "radio":
        genre = "checkbox"
    return genre, simplifier(libelle) or simplifier(role) or "unnamed", libelle


@dataclass
class Enregistrement:
    chemin: str = ""
    chemin_vu: str = ""         # proposé en commentaire
    elements: list[Element] = field(default_factory=list)
    ignores: list[str] = field(default_factory=list)
    listes: dict[str, list[str]] = field(default_factory=dict)
    calculs: list[tuple] = field(default_factory=list)      # (nom, formule, libellé, exemple)
    completes: list[Element] = field(default_factory=list)  # éléments déjà dans le fichier, à annoter
    ordre: list[str] = field(default_factory=list)          # tous les attributs, dans l'ordre du fichier
    moments: list[tuple] = field(default_factory=list)      # (heure, attribut) de chaque action


def nettoyer(source: str, deja_connus: Counter = Counter(),
             chemins_connus: set[str] = frozenset(),
             libelles_fichiers: set[str] = frozenset()) -> Enregistrement:
    """Garde les éléments manipulés, jamais les valeurs saisies."""
    resultat = Enregistrement()
    vus: dict[object, Element] = {}
    deja_connus = Counter(deja_connus)
    declencheur, precedente = "", None      # dernier bouton cliqué, dernier élément utilisé
    recherches: set[str] = set()            # champs de recherche placés dans une liste
    noms: set[str] = set()
    for ligne in ast.walk(ast.parse(source)):
        if not isinstance(ligne, ast.Expr) or not isinstance(ligne.value, ast.Call) \
                or not isinstance(ligne.value.func, ast.Attribute):
            continue
        appel, geste, cible = ligne.value, ligne.value.func.attr, ligne.value.func.value
        if geste == "goto" and appel.args and isinstance(appel.args[0], ast.Constant):
            m = urlsplit(appel.args[0].value)
            if m.path not in ("", "/") and m.path not in chemins_connus:
                resultat.chemin = m.path + (f"?{m.query}" if m.query else "")
            continue
        verification = isinstance(cible, ast.Call) and isinstance(cible.func, ast.Name) \
            and cible.func.id == "expect" and geste.startswith("to_")
        if verification:
            cible = cible.args[0]
        elif geste not in GESTES:
            continue
        chaine = _chaine(cible)
        if not any(m.startswith("get_by_") or m == "locator" for m, _ in chaine):
            continue
        # Le texte de l'option choisie est une donnée : on garde seulement « la liste propose des options ».
        option = any(m == "get_by_role" and _role(a) in ("option", "listbox") for m, a in chaine)
        if option and geste in ("click", "check"):
            nom = declencheur or (precedente[1] if precedente else "") or "list"
            if precedente and precedente[0] == "field":
                recherches.add(precedente[2])
            cle = ("option", nom)
            if cle not in vus:
                vus[cle] = Element("option", nom, 'page.get_by_role("option")')
            continue
        if any(m == "locator" and _role(a) in ("body", "html") for m, a in chaine):
            continue        # clic dans le vide
        selecteur = re.sub(r"^page\d+", "page", " ".join(ast.get_source_segment(source, cible).split()))
        cle = ast.dump(ast.parse(selecteur))
        apercu = _nommer(chaine, "" if verification else geste)
        if apercu[0] in ("button", "dropdown") or (apercu[0] == "field" and _role(chaine[-1][1]) == "combobox"):
            declencheur = apercu[1]
        precedente = (*apercu[:2], cle)
        if cle in recherches:       # même champ de recherche, dans une autre liste
            recherches.discard(cle)
            cle_vue = (cle, declencheur)
        else:
            cle_vue = next((k for k in reversed(vus) if k == cle or (isinstance(k, tuple) and k[0] == cle)), cle)
        if cle_vue in vus:
            continue
        genre, nom, libelle = _nommer(chaine, "" if verification else geste)
        base, n = nom, 2
        while f"{genre}_{nom}" in noms:
            nom, n = f"{base}_{n}", n + 1
        noms.add(f"{genre}_{nom}")
        vus[cle_vue] = Element(genre, nom, selecteur, libelle, decocher=geste == "uncheck")
        if genre == "area":
            resultat.ignores.append(tr("{0}_{1}: technical selector, keep it only if it is useful", genre, nom))
    # Un « label » cliqué juste pour ouvrir le choix d'un fichier fait doublon avec le champ fichier.
    fichiers = libelles_fichiers | {e.libelle for e in vus.values() if e.type == "file"}
    resultat.elements = [e for e in vus.values()
                         if not (e.type in ("area", "choice", "text") and e.libelle in fichiers)]
    nouveaux = []       # retire ce que la page ou la connexion connaît déjà, même renommé
    for e in resultat.elements:
        cle = ast.dump(ast.parse(e.selecteur))
        if deja_connus[cle] > 0:
            deja_connus[cle] -= 1
        else:
            nouveaux.append(e)
    resultat.elements = nouveaux
    restants = {e.attribut for e in resultat.elements}
    resultat.ignores = [i for i in resultat.ignores if i.split(" ")[0] in restants]
    return resultat


def depuis_gestes(gestes: list[dict], connus: Counter, ancienne: PageDecrite) -> tuple[Enregistrement, dict]:
    """Actions de l'enregistreur -> éléments de la page, et (libellé, exemple) de chaque donnée."""
    utiles, precis = [], {g["el"]: g["sel"] for g in gestes if g["geste"] == "preciser"}
    for g in gestes:
        if g["geste"] in ("preciser", "disparu", "dialogue"):    # un bloc ouvert ensuite contenait un élément identique
            continue
        if g.get("el") in precis:
            g = {**g, "sel": precis[g["el"]]}
        if g["geste"] == "annuler":     # ce clic ouvrait seulement le choix d'un fichier
            if utiles and utiles[-1]["geste"] == "click":
                utiles.pop()
        elif g.get("sel"):
            utiles.append(g)
    saisis = {(g["sel"], g.get("chemin")) for g in utiles if g["geste"] == "fill"}
    r, exemples, connus = Enregistrement(), {}, Counter(connus)
    prevus, vus = set(ancienne.elements), {}
    attributs, parents = {}, []     # identifiant du geste -> élément ; (élément, geste qui l'a fait apparaître)
    for g in utiles:
        geste, sel = g["geste"], g["sel"]
        if geste == "ouvrir" and (sel, g.get("chemin")) in saisis:
            continue                    # saisir dans le champ suffit à l'ouvrir
        if not sel.startswith("page."):
            sel = f"{g['prefixe']}.{sel}"
        elif g["prefixe"] != "page":
            sel = g["prefixe"] + sel[4:]
        try:
            chaine = _chaine(ast.parse(sel, mode="eval").body)
            cle = ast.dump(ast.parse(sel))
        except SyntaxError:
            r.ignores.append(tr("element not recognised: {0}", g.get('libelle')))
            continue
        if geste == "option":
            genre, nom = "option", g["nom"]
        elif g.get("controle"):
            genre = "text" if g["controle"] in ("value", "calculation", "remember") else "element"
            nom = g.get("nom") or simplifier(g.get("libelle", "")) or "unnamed"
        else:
            genre, nom, _ = _nommer(chaine, "" if geste == "voir" else {"press": "fill"}.get(geste, geste))
            if geste == "ouvrir" or geste == "click" and genre in ("field", "dropdown", "checkbox"):
                genre = "button"
            if geste == "voir" and genre not in ("text", "title"):
                genre = "text"
            if g.get("libelle") and genre in ("area", "button", "text") and nom in ("unnamed", "div", "span", "button"):
                nom = simplifier(g["libelle"]) or nom
            nom = g.get("nom") or nom
        if g.get("nom") and g.get("exemple"):
            exemples[nom] = (" ".join(g.get("libelle", "").split()), g["exemple"])
        elif g.get("nom") and g.get("libelle"):
            exemples.setdefault(nom, (" ".join(g["libelle"].split()), ""))
        for v in g.get("choix") or []:
            liste = r.listes.setdefault(nom, [])
            if v not in liste:
                liste.append(v)
        if g.get("controle") == "calculation":
            r.calculs.append((nom, g.get("formule", ""), g.get("libelle", ""), g.get("exemple", "")))
        if g.get("controle") and f"{genre}_{nom}" in prevus and (g.get("nom") or genre == "element"):
            e = next((e for e in r.elements if e.attribut == f"{genre}_{nom}"), None) or ancienne.elements[f"{genre}_{nom}"]
            if g["controle"] not in e.controles:
                e.controles.append(g["controle"])
                if e.ligne:
                    r.completes.append(e)
            continue
        attributs[g.get("id")] = f"{genre}_{nom}" if f"{genre}_{nom}" in prevus and g.get("nom") else cle
        if geste == "press":
            champ = next((e for e in r.elements if e.type == genre and (e.nom == g.get("nom") or e.selecteur == sel)), None)
            if champ:
                champ.entree = True
            continue
        if g.get("nom"):                # nom choisi : la même donnée n'apparaît qu'une fois
            if f"{genre}_{nom}" in prevus:
                continue
        else:
            # Même bouton « Enregistrer » dans deux blocs : ce sont deux actions différentes.
            vue = (genre, cle, attributs.get(g.get("ouvert"), ""))
            if vue in vus:
                attributs[g.get("id")] = vus[vue]
                continue
            vus[vue] = cle
            if connus[cle] > 0:
                connus[cle] -= 1
                continue
            # « Commande de Marie créée » : ce texte change avec les données, l'attendu va donc dans data/.
            if geste == "voir" and genre in ("text", "title"):
                tape = next((v for _, v in exemples.values() if len(v) >= 3 and v in g.get("libelle", "")), "")
                if tape and ancienne.nom == "login":
                    r.ignores.append(tr("{0}_{1} contains \"{2}\": choose a text common to all accounts instead", genre, nom, tape))
                elif tape:
                    genre, nom, g = "text", "expected_message", {**g, "controle": "message"}
            base, n = nom, 2
            while f"{genre}_{nom}" in prevus:
                nom, n = f"{base}_{n}", n + 1
            if g.get("controle") == "message":
                exemples[nom] = (tr("Text shown, it depends on your data"), g["libelle"])
        prevus.add(f"{genre}_{nom}")
        attributs[g.get("id")] = f"{genre}_{nom}"
        if not g.get("nom"):
            vus[vue] = f"{genre}_{nom}"
        r.elements.append(Element(genre, nom, sel, g.get("libelle", ""), decocher=geste == "uncheck",
                                  secret=bool(g.get("secret")), controles=[g["controle"]] if g.get("controle") else []))
        parents.append((r.elements[-1], g.get("ouvert")))
        if g.get("fragile"):
            r.ignores.append(tr("{0}_{1}: no stable landmark found, its selector depends on the structure of the page", genre, nom))
        if g.get("nom") and not r.chemin_vu and g.get("prefixe", "page") == "page":
            r.chemin_vu = g.get("adresse", "")
        if genre == "area":
            r.ignores.append(tr("{0}_{1}: technical selector, keep it only if it is useful", genre, nom))
    tous = {x.attribut: x for x in [*ancienne.elements.values(), *r.elements]}
    par_cle = {ast.dump(ast.parse(x.selecteur)): a for a, x in tous.items()}
    trouve = {g: a if a in tous else par_cle.get(a, "") for g, a in attributs.items()}
    pages_vues = {g.get("id"): urlsplit(g.get("adresse", "")).path for g in utiles}
    reponses = {}               # geste -> réponses données aux fenêtres de confirmation
    for g in gestes:
        if g["geste"] == "dialogue":
            reponses.setdefault(g["id"], []).append(g["reponse"])
    for g in utiles:
        e = tous.get(trouve.get(g.get("id"), ""))
        if e and g.get("id") in reponses and e.reponse != "_".join(reponses[g["id"]]):
            e.reponse = "_".join(reponses[g["id"]])         # la dernière réponse compte
            if e.ligne:
                r.completes.append(e)
    a_annoter = not any(e.parent for e in ancienne.elements.values())       # fichier d'une version sans blocs
    if a_annoter:
        vus_ici = {id(e) for e, _ in parents}
        for g in utiles:
            e = ancienne.elements.get(trouve.get(g.get("id")))
            if e and id(e) not in vus_ici:
                vus_ici.add(id(e))
                parents.append((e, g.get("ouvert")))
    premiere = {}
    for g in utiles:
        premiere.setdefault(trouve.get(g.get("id")), g)
    for e, parent in parents:
        a, x = trouve.get(parent, ""), None
        x = a
        while x and x != e.attribut:        # jamais de boucle
            x = tous[x].parent if x in tous else ""
        if a and x != e.attribut:
            ailleurs = pages_vues.get(parent) != pages_vues.get(premiere.get(e.attribut, {}).get("id"))
            setattr(e, "apres" if ailleurs else "ouvert_par", a)
            if e.ligne:
                r.completes.append(e)
    _ordonner(r, ancienne, tous, trouve, utiles, gestes)
    return r, exemples


ANNULE = re.compile(r"annul|ferm|retour|preced|cancel|close|back|quitter|abandon|^x$|^$")


def _ordonner(r: Enregistrement, ancienne: PageDecrite, tous: dict, trouve: dict, utiles: list, gestes: list):
    """Place chaque nouvel élément dans l'ordre de l'enregistrement, parmi ceux de son bloc.

    Une action déjà faite n'est pas répétée. Si vous fermez un bloc puis le rouvrez pour y faire autre chose,
    cette autre chose passe donc avant le bouton qui ferme le bloc.
    """
    suite = [(trouve.get(g.get("id"), ""), g) for g in utiles]
    fermes = {}                 # élément -> actions qui l'ont fait disparaître
    for g in gestes:
        if g["geste"] == "disparu":
            fermes.setdefault(trouve.get(g["id"], ""), set()).add(trouve.get(g["par"], ""))

    def lignee(a):
        vus = []
        while a in tous and a not in vus:
            vus.append(a)
            a = tous[a].parent
        return vus
    sorties = {a for a, par in fermes.items() if a and any(a in lignee(p) for p in par)}    # a quitté l'écran par sa propre action
    r.ordre = list(ancienne.elements)
    noms = {e.attribut for e in r.elements}
    debut = {}
    for i, (a, _) in enumerate(suite):
        debut.setdefault(a, i)
    for e in sorted(r.elements, key=lambda e: debut.get(e.attribut, len(suite))):
        i = debut.get(e.attribut, len(suite))
        freres = [a for a in r.ordre if tous[a].parent == e.parent]
        def frere(a):
            return next((x for x in lignee(a) if x in freres), "")
        avant = {f for a, _ in suite[:i] if (f := frere(a))}
        apres = next((f for a, _ in suite[i + 1:] if (f := frere(a)) and f not in noms and f not in avant), "")
        place = max((r.ordre.index(f) for f in avant), default=-1) + 1 if avant else \
            r.ordre.index(apres) if apres else len(r.ordre)
        if avant:               # après le bloc complet du frère précédent
            while place < len(r.ordre) and lignee(r.ordre[place])[1:] and set(lignee(r.ordre[place])[1:]) & avant:
                place += 1
        revenus = {trouve.get(x, "") for x in (suite[i][1].get("avant") or [])} if i < len(suite) else set()
        for f in freres:
            if f not in sorties or f not in revenus or f not in avant:
                continue
            dernier = max(k for k, (a, _) in enumerate(suite[:i]) if frere(a) == f)
            rouvert = any(a and a in lignee(e.parent) for a, _ in suite[dernier + 1:i])
            refait = any(a == f for a, _ in suite[i + 1:])
            if rouvert or refait:
                place = min(place, r.ordre.index(f))
                if e.attribut in sorties:       # deux façons de quitter le même bloc
                    perdant = e if ANNULE.search(simplifier(e.libelle)) and not ANNULE.search(simplifier(tous[f].libelle)) else tous[f]
                    if not perdant.autre_sortie:
                        perdant.autre_sortie = True
                        if perdant.ligne:
                            r.completes.append(perdant)
        r.ordre.insert(place, e.attribut)
    r.elements.sort(key=lambda e: r.ordre.index(e.attribut))
    r.moments = [((g.get("debut") or g["t"]) / 1000, a) for a, g in suite if a]


def donnees_connues(nom: str) -> list[dict]:
    """Données déjà nommées dans cette page : l'enregistreur ne les redemande pas."""
    if not (RACINE / "pages" / f"{nom}.py").exists():
        return []
    vues = {}
    for e in lire_page(nom).elements.values():
        if ACTION_DU_TYPE[e.type] in AVEC_VALEUR:
            vues.setdefault(e.nom, {"nom": e.nom, "genre": "liste" if e.type == "option" else "champ",
                                    "sel": e.selecteur.removeprefix("page."), "chemin": "", "libelle": e.libelle})
        elif set(e.controles) & {"value", "calculation", "remember", "count"}:
            vues.setdefault(e.nom, {"nom": e.nom, "genre": "verif", "sel": e.selecteur.removeprefix("page."), "chemin": "",
                                    "libelle": e.libelle})
    return list(vues.values())


def renommer_donnees(nom: str, noms: dict[str, str]) -> list[str]:
    """Donnée renommée pendant l'enregistrement : le nom change partout où cette page est utilisée."""
    fichier = RACINE / "pages" / f"{nom}.py"
    if not noms or not fichier.exists():
        return []
    types = "|".join(t for t, a in ACTION_DU_TYPE.items() if a in AVEC_VALEUR or t in ("text", "element"))
    vieux = "|".join(map(re.escape, noms))
    donnees = RACINE / "data" / f"{nom}.yaml"

    def appels(texte, avec_donnee):
        # fill(field, ancien, ancien) ; la donnée ne change que si elle vient de cette page
        def changer(m):
            valeur = m.group(4)
            if valeur and avec_donnee:
                valeur = noms.get(valeur, valeur)
            return f"{m.group(1)}{m.group(2)}, {noms[m.group(3)]}" + (f", {valeur}" if valeur else "") + ")"
        return re.sub(rf"(\w+\(\s*)({types})\s*,\s*({vieux})\s*(?:,\s*(\w+)\s*)?\)", changer, texte)

    changes = [(fichier, lambda t: re.sub(rf"(?m)((?:self\.|opened_by=|after=)(?:{types})_)({vieux})(?=\s*=|,|\s*$)", lambda m: m.group(1) + noms[m.group(2)], t))]
    def cles(t):
        return re.sub(rf"(?m)^(\s+)({vieux})(?=\s*:)", lambda m: m.group(1) + noms[m.group(2)], t)

    modele = RACINE / "catalog" / "templates" / f"{nom}.yaml"
    if donnees.exists():
        changes.append((donnees, cles))
    if modele.exists():
        changes.append((modele, cles))
    if (RACINE / "lists" / f"{nom}.yaml").exists():
        changes.append((RACINE / "lists" / f"{nom}.yaml", lambda t: re.sub(rf"(?m)^({vieux})(?=:)", lambda m: noms[m.group(1)], t)))
    if (RACINE / "requests" / f"{nom}.yaml").exists():
        changes.append((RACINE / "requests" / f"{nom}.yaml", lambda t: re.sub(rf"(?m)^(    (?:{types})_)({vieux})(?=:)", lambda m: m.group(1) + noms[m.group(2)], t)))
    if (RACINE / "calculations" / f"{nom}.py").exists():
        changes.append((RACINE / "calculations" / f"{nom}.py", lambda t: re.sub(rf"\b({vieux})\b", lambda m: noms[m.group(1)], t)))
    if nom == "login":
        changes.append((RACINE / "config.yaml", lambda t: appels(t, True)))
    for f in sorted((RACINE / "scenarios").glob("*.yaml")):
        try:
            c = Source(f).contenu
        except ErreurCintest:
            continue        # signalé par « inspect »
        if isinstance(c, dict) and nom in (c.get("pages") or []):
            sources = c.get("donnees") or []
            propre = RACINE / "data" / f"{c.get('nom') or f.stem}.yaml"
            if not sources:             # données propres au scénario
                sources = [nom]
                if propre.exists() and propre != donnees:
                    changes.append((propre, cles))
            changes.append((f, lambda t, a=nom in ([sources] if isinstance(sources, str) else sources): appels(t, a)))
    modifies = []
    for f, changer in changes:
        avant = f.read_text(encoding="utf-8") if f.exists() else ""
        apres = changer(avant)
        if apres != avant:
            f.write_text(apres, encoding="utf-8")
            modifies.append(f.relative_to(RACINE).as_posix())
    return modifies


def _cles(page: PageDecrite) -> Counter:
    return Counter(ast.dump(ast.parse(e.selecteur)) for e in page.elements.values())


def enregistrer_page(nom: str, source: str | list[dict], moments: list | None = None) -> tuple[int, bool, list[str], dict]:
    """Crée pages/<nom>.py, ou le complète sans toucher à ce que vous avez modifié.

    source : actions de l'enregistreur, ou script Python produit par « playwright codegen ».
    moments : reçoit (heure, élément) pour chaque action, afin de relier les requêtes HTTP.
    """
    connus, chemins = Counter(), set()
    if nom != "login" and (RACINE / "pages" / "login.py").exists():
        connexion = lire_page("login")
        connus, chemins = _cles(connexion), {connexion.chemin}
    fichier = RACINE / "pages" / f"{nom}.py"
    existe = fichier.exists()
    ancienne = lire_page(nom) if existe else PageDecrite(nom)
    exemples = {}
    if isinstance(source, str):
        propre = nettoyer(source, connus + _cles(ancienne), chemins,
                          {e.libelle for e in ancienne.elements.values() if e.type == "file"})
    else:
        propre, exemples = depuis_gestes(source, connus + _cles(ancienne), ancienne)
    if moments is not None:
        moments += propre.moments
    if existe:
        for e in propre.elements:
            base, n = e.nom, 2
            while e.attribut in ancienne.elements:
                e.nom, n = f"{base}_{n}", n + 1
            ancienne.elements[e.attribut] = e
        if propre.completes:
            source = fichier.read_text(encoding="utf-8").splitlines()
            for e in propre.completes:
                if e.ligne and source[e.ligne - 1].strip().startswith(f"self.{e.attribut} = {e.selecteur}"):
                    source[e.ligne - 1] = e.affectation
            fichier.write_text("\n".join(source) + "\n", encoding="utf-8")
        if propre.elements:         # chaque nouvelle ligne à sa place, sans déplacer les vôtres
            lignes = fichier.read_text(encoding="utf-8").rstrip().splitlines()
            premiere = min((e.ligne for e in ancienne.elements.values() if e.ligne), default=len(lignes) + 1)
            place, ajouts = premiere - 1, {}
            for a in propre.ordre or list(ancienne.elements):
                e = ancienne.elements[a]
                if e.ligne:
                    place = e.fin
                else:
                    ajouts.setdefault(place, []).append(e.affectation)
            for n in sorted(ajouts, reverse=True):
                lignes[n:n] = ajouts[n]
            fichier.write_text("\n".join(lignes) + "\n", encoding="utf-8")
    else:
        if not propre.elements:
            raise ErreurCintest(tr("No element recorded: the page was not created"))
        if nom == "login":      # l'application y renvoie d'elle-même, comme à l'enregistrement
            propre.chemin = propre.chemin or "/"
        classe = "Page" + "".join(m.capitalize() for m in nom.split("_"))
        vu = tr("seen during the recording: {0}", propre.chemin_vu) if propre.chemin_vu else tr("example: /orders/new")
        corps = "\n".join(e.affectation for e in propre.elements)
        fichier.parent.mkdir(exist_ok=True)
        fichier.write_text(tr("\"\"\"Selectors of the page \"{0}\".\n"
                              "\n"
                              "If the screen changes, edit only what is on the RIGHT of the = sign.\n"
                              "The name on the left is used by the scenarios: do not change it.\n"
                              "\"\"\"\n"
                              "from playwright.sync_api import Page\n"
                              "\n"
                              "\n"
                              "class {1}:\n"
                              "    path = \"{2}\"  # address without the domain, {3}\n"
                              "\n"
                              "    def __init__(self, page: Page):\n"
                              "{4}\n", nom, classe, propre.chemin, vu, corps), encoding="utf-8")
    ecrire_listes(nom, propre.listes)
    from .calculs import ajouter_fonction
    for x in propre.calculs:
        message = ajouter_fonction(nom, *x)
        if message:
            propre.ignores.append(tr("{0} (created)", message))
    ecrire_catalogue(lire_page(nom))
    return len(propre.elements), existe, propre.ignores, exemples
