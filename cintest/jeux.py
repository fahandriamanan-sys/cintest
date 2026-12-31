"""Données : un modèle par page (catalog/templates/), un fichier par scénario (data/).

Le modèle contient toutes les variables de la page. Le fichier d'un scénario contient seulement celles
qu'il utilise, et suit ses changements : une variable ajoutée arrive, une variable retirée part.
"""
import inspect
import re
from datetime import datetime
from pathlib import Path

import yaml

from .i18n import tr
from . import calculs
from .lecture import ErreurCintest, Source, suggestion
from .modeles import RACINE

IGNORER = "skip"         # valeur écrite pour sauter volontairement une étape
DU_COMPTE = {"username", "password"}
ENTETE = tr("# Data of the scenario \"{nom}\". One block = one set; the scenario is played once per set.\n"
            "# Fill in each value. To skip a step: skip. To empty a field: \"\"\n"
            "# Write numbers and codes between quotes: \"0123\". {{{{unique}}}} changes at each run.\n"
            "# The variables follow the scenario: they come and go on their own.\n")


def fichier_modele(page: str) -> Path:
    return RACINE / "catalog" / "templates" / f"{page}.yaml"


def fichier_donnees(scenario: str) -> Path:
    return RACINE / "data" / f"{scenario}.yaml"


def valeurs_par_defaut(page: str) -> dict:
    f = fichier_modele(page)
    contenu = Source(f).contenu if f.exists() else None
    valeurs = next(iter(contenu.values()), None) if isinstance(contenu, dict) else None
    return valeurs if isinstance(valeurs, dict) else {}


def _blocs(lignes: list[str], debut: int, fin: int) -> dict[str, tuple[int, int]]:
    """Lignes de chaque variable d'un jeu, avec les commentaires décalés placés dessous."""
    blocs, nom = {}, None
    for i in range(debut, fin):
        m = re.match(r"  ([\w-]+)\s*:", lignes[i])
        if m:
            nom = m.group(1)
            blocs[nom] = (i, i + 1)
        elif nom and re.match(r"   +\S", lignes[i]):
            blocs[nom] = (blocs[nom][0], i + 1)
        elif lignes[i].strip():
            nom = None
    return blocs


def _lignes_du_modele(page: str) -> dict[str, list[str]]:
    f = fichier_modele(page)
    if not f.exists():
        return {}
    lignes = f.read_text(encoding="utf-8").splitlines()
    return {n: lignes[a:b] for n, (a, b) in _blocs(lignes, 0, len(lignes)).items()}


# ---------- variables d'un scénario ----------

def variables(s, pages: dict, presentes=frozenset()) -> dict[str, tuple[str, str, str]] | None:
    """{variable: (page, nom dans la page, étape)}, dans l'ordre du scénario. None si une ligne est incorrecte :
    un fichier de données n'est jamais modifié à cause d'une faute de frappe."""
    from .scenarios import APPEL, FORMES, SYNONYMES, derouler
    trouvees, memos, fonctions = {}, set(), []
    if any(p not in pages for p in s.pages):
        return None
    try:
        lignes = [x for champ in ("etapes", "resultat_attendu") for x in derouler(getattr(s, champ), (champ,))]
    except ErreurCintest:
        return None
    for _, texte, *_ in lignes:
        m = APPEL.fullmatch(texte)
        if not m or m.group(1) not in FORMES and m.group(1) != "scenario":
            return None
        if m.group(1) == "scenario":
            continue
        args = [a.strip() for a in m.group(2).split(",")] if m.group(2) else []
        forme = FORMES[m.group(1)]
        if len(args) != len(forme) or not all(args):
            return None
        recu, page = dict(zip(forme, args)), ""
        if "name" in recu:
            attribut = f"{SYNONYMES.get(recu['type'], recu['type'])}_{recu['name']}"
            page = next((p for p in s.pages if attribut in pages[p].elements), "")
            if not page:
                return None
        if "variable" in recu:
            memos.add(recu["variable"])
        if "calculation" in recu:
            fonctions.append(recu["calculation"])
        if "code" in recu and re.fullmatch(r"[A-Za-z_]\w*", recu["code"]):
            trouvees.setdefault(recu["code"], ("", recu["code"], texte))
        if "data" in recu:
            if recu["data"].startswith("<"):
                return None
            nom = recu.get("name", recu["data"])
            page = page or next((p for p in s.pages if nom in _lignes_du_modele(p)), "")
            trouvees.setdefault(recu["data"], (page, nom, texte))
    ecrans = {e.nom for p in s.pages for e in pages[p].elements.values() if e.type != "option"}
    for nom in fonctions:
        f = calculs.fonction(nom, s.pages)
        if not f:
            return None
        for p, d in inspect.signature(f).parameters.items():
            if p != "displayed" and p not in memos and p not in trouvees and (
                    p in presentes or p not in ecrans and d.default is inspect.Parameter.empty):
                trouvees[p] = ("", p, f"calcul {nom}")
    modeles = set().union(*(valeurs_par_defaut(p) for p in s.pages))
    return {v: x for v, x in trouvees.items() if v not in DU_COMPTE or v in presentes or v in modeles}


def _lignes_variable(nom: str, origine: tuple[str, str, str]) -> list[str]:
    """Ligne reprise du modèle : même aide, mêmes choix, même valeur par défaut."""
    page, dans_page, etape = origine
    lignes = list(_lignes_du_modele(page).get(dans_page, [])) if page else []
    if not lignes:
        return [tr("  {0:<34} # used by {1}", nom + ':', etape)]
    return [re.sub(r"^  [\w-]+\s*:\s*", lambda m: f"  {nom}: ".ljust(len(m.group())), lignes[0]), *lignes[1:]]


# ---------- fichier d'un scénario ----------

def automatique(s) -> bool:
    """Sans ligne « data: », le scénario a son propre fichier. Avec cette ligne, le fichier peut être partagé."""
    return s.donnees is None


def _ecrire(nom: str, lignes: list[str]):
    f = fichier_donnees(nom)
    f.parent.mkdir(exist_ok=True)
    f.write_text("\n".join(lignes) + "\n", encoding="utf-8")


def _archiver(f: Path) -> str:
    dossier = f.parent / "old"
    dossier.mkdir(exist_ok=True)
    base = f"{f.stem}_{datetime.now():%Y-%m-%d_%H-%M-%S}"
    copie, n = dossier / f"{base}.yaml", 2
    while copie.exists():
        copie, n = dossier / f"{base}_{n}.yaml", n + 1
    copie.write_bytes(f.read_bytes())
    return copie.relative_to(RACINE).as_posix()


def _valeur(v) -> str:
    return "" if v is None else yaml.safe_dump(v, allow_unicode=True, default_flow_style=True, width=10 ** 6).split("\n...")[0].strip()


def mettre_a_jour(nom: str, utiles: dict) -> list[str]:
    """Ajoute et retire des variables dans chaque jeu, sans toucher aux autres lignes."""
    f = fichier_donnees(nom)
    src = Source(f)
    if not isinstance(src.contenu, dict):
        return []
    lignes, jeux = list(src.lignes), list(src.contenu.items())
    ajoutees, retirees, perdues = [], [], False
    for i in range(len(jeux) - 1, -1, -1):
        jeu, valeurs = jeux[i]
        if valeurs is not None and not isinstance(valeurs, dict):
            continue            # signalé par la lecture des données
        valeurs = valeurs or {}
        absentes = [v for v in utiles if v not in valeurs]
        en_trop = [v for v in valeurs if v not in utiles]
        if not absentes and not en_trop:
            continue
        ajoutees += [v for v in absentes if v not in ajoutees]
        retirees += [str(v) for v in en_trop if str(v) not in retirees]
        perdues = perdues or any(valeurs[v] not in (None, IGNORER) for v in en_trop)
        debut = src.ligne(jeu)
        fin = src.ligne(jeux[i + 1][0]) - 1 if i + 1 < len(jeux) else len(lignes)
        while fin > debut and (not lignes[fin - 1].strip() or lignes[fin - 1].startswith("#")):
            fin -= 1            # le commentaire placé avant le jeu suivant lui appartient
        blocs = _blocs(lignes, debut, fin)
        textes = {v: lignes[a:b] for v, (a, b) in blocs.items()}
        entete = lignes[debut - 1]
        if set(blocs) != set(map(str, valeurs)):        # jeu écrit sur une ligne : { nom: Rabe }
            textes = {str(v): [f"  {v}: {_valeur(x)}".rstrip()] for v, x in valeurs.items()}
            entete, blocs = f"{jeu}:", {}
        avant = lignes[debut:min((a for a, _ in blocs.values()), default=debut)] if blocs else []
        lignes[debut - 1:fin] = [entete, *avant] + [
            x for v in utiles for x in (textes[v] if v in textes else _lignes_variable(v, utiles[v]))]
    if not ajoutees and not retirees:
        return []
    copie = _archiver(f) if perdues else ""
    messages = []
    if not utiles:
        f.unlink()
        return [tr("Removed: data/{0}.yaml, the scenario no longer uses any variable", nom) + (tr(" (copy: {0})", copie) if copie else "")]
    _ecrire(nom, lignes)
    if ajoutees:
        messages.append(tr("Updated: data/{0}.yaml, new variable(s): {1}", nom, ', '.join(ajoutees)))
    if retirees:
        messages.append(tr("Updated: data/{0}.yaml, removed because the scenario no longer uses them: {1}", nom, ', '.join(retirees))
                        + (tr(" (previous values: {0})", copie) if copie else ""))
    return messages


def synchroniser(lus: dict, pages: dict) -> list[str]:
    """lus : {nom: (source, scénario)}. Un scénario incorrect garde ses données telles quelles."""
    messages = []
    for nom, (_, s) in lus.items():
        f = fichier_donnees(nom)
        if not automatique(s) or not f.exists():
            continue
        try:
            contenu = Source(f).contenu
            presentes = {str(v) for j in contenu.values() if isinstance(j, dict) for v in j} if isinstance(contenu, dict) else set()
            utiles = variables(s, pages, presentes)
            if utiles is not None and (utiles or not s.etapes == []):
                messages += mettre_a_jour(nom, utiles)
        except ErreurCintest:
            continue            # signalé ensuite avec sa ligne
    return messages


def creer(nom: str, pages: dict) -> tuple[list[str], bool]:
    """Commande « createdata » : crée data/<scénario>.yaml avec les seules variables du scénario.

    Renvoie les messages, et vrai s'il existe un fichier à remplir.
    """
    from .scenarios import Scenario
    fichier = RACINE / "scenarios" / f"{nom}.yaml"
    if not fichier.exists():
        connus = [f.stem for f in fichier.parent.glob("*.yaml")]
        raise ErreurCintest(tr("unknown scenario \"{0}\". {1}", nom, suggestion(nom, connus)))
    src = Source(fichier)
    s = src.valider(Scenario)
    f, anciennes, messages = fichier_donnees(s.nom), {}, []
    if not automatique(s):          # ancien format : on reprend ses valeurs dans son propre fichier
        from .scenarios import charger_donnees
        anciennes = charger_donnees(s.donnees)
        partage = [x.stem for x in (RACINE / "scenarios").glob("*.yaml") if x != fichier and s.nom in _sources(x)]
        if partage:
            raise ErreurCintest(tr("data/{0}.yaml is also used by: {1}. First run \"cintest createdata {2}\".", s.nom, ', '.join(partage), partage[0]))
        s = s.model_copy(update={"donnees": None})
    presentes = {v for j in anciennes.values() for v in j}
    utiles = variables(s, pages, presentes)
    if utiles is None:
        raise ErreurCintest(tr("first fix scenarios/{0}.yaml: \"cintest inspect\" shows the line", nom))
    if anciennes:
        if f.exists():
            messages.append(tr("Copy of the previous file: {0}", _archiver(f)))
        n = src.ligne("donnees") - 1
        texte = fichier.read_text(encoding="utf-8").splitlines(keepends=True)
        fin = n + 1
        while fin < len(texte) and re.match(r"\s+-|-", texte[fin]):
            fin += 1
        texte[n:fin] = []
        fichier.write_text("".join(texte), encoding="utf-8")
        messages.append(tr("Updated: scenarios/{0}.yaml now uses its own data file", nom))
    elif f.exists():
        messages = mettre_a_jour(s.nom, utiles) if utiles else []
        return messages or [tr("data/{0}.yaml already exists and contains the right variables", s.nom)], bool(utiles)
    if not utiles:
        return [*messages, tr("The scenario \"{0}\" uses no data: nothing to fill in", s.nom)], False
    lignes = ENTETE.format(nom=s.nom).splitlines()
    for jeu, valeurs in (anciennes or {"set_1": {}}).items():
        lignes.append(f"{jeu}:")
        for v, origine in utiles.items():
            bloc = _lignes_variable(v, origine)
            if v in valeurs:
                aide = bloc[0].partition(" # ")[2]
                ecrit = _valeur(valeurs[v] if valeurs[v] is not None else IGNORER)      # vide voulait dire « étape ignorée »
                bloc[0] = f"  {v + ': ' + ecrit:<34}" + (f" # {aide}" if aide else "")
            lignes += bloc
    _ecrire(s.nom, lignes)
    vides = sum(v is None for j in Source(f).contenu.values() for v in j.values())
    return [*messages, tr("Created: data/{0}.yaml ({1} variable(s)", s.nom, len(utiles)) + (tr(", {0} to fill in)", vides) if vides else ")")], True


def _sources(fichier: Path) -> list[str]:
    try:
        d = (Source(fichier).contenu or {}).get("donnees") or []
    except (ErreurCintest, AttributeError):
        return []
    return [d] if isinstance(d, str) else d
