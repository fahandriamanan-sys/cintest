"""Crée les fichiers pré-remplis : données et scénarios."""
import re
import textwrap

import yaml

from .i18n import tr
from . import jeux
from .lecture import ErreurCintest, Source
from .modeles import RACINE, nom_secret
from .pages import ACTION_DU_TYPE, AVEC_VALEUR, PageDecrite, appels, arbre, lignes_arbre, lire_listes, lire_page, parcourir, requetes_par_action
from .reseau import verifications_proposees

CHOIX_MAX = 60       # au-delà, la liste complète reste dans lists/


def _avec_donnee(page: PageDecrite):
    """Un élément par donnée : une recherche et son choix peuvent partager le même nom."""
    uniques = {}
    for e in parcourir(arbre(page)):
        if ACTION_DU_TYPE[e.type] in AVEC_VALEUR or {"value", "count", "message"} & set(e.controles):
            uniques.setdefault(e.nom, e)
    return list(uniques.values())


def _aide(e, exemples: dict) -> str:
    libelle, exemple = exemples.get(e.nom, ("", ""))
    aide = " ".join((libelle or e.libelle).split()) or (tr("text of the suggestion to choose in the list") if e.type == "option"
                                                                else e.nom.replace("_", " "))
    if e.secret or nom_secret(e.nom):
        exemple = ""
    if "count" in e.controles:
        aide = tr("expected number, {0}", aide)
    elif e.controles:
        aide = tr("value expected on the screen, {0}", aide)
    if exemple:
        aide += tr(", example: {0}", exemple)
        if e.type == "file":
            aide += tr(" (to put in files/)")
    elif e.type == "file":
        aide = tr("name of a file placed in files/, or several: [a.pdf, b.pdf]")
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", exemple) or 'type="date"' in e.selecteur.replace("\\", "").replace("'", '"'):
        aide += tr(", or {{date+14}} for in 14 days")
    return aide


def _ligne_donnee(e, exemples: dict, compte: str = "") -> str:
    return f"  {e.nom + ':' + compte:<34} # {_aide(e, exemples)}\n"


def _lignes_choix(page: str, nom: str) -> list[str]:
    """Tous les choix de la liste, à copier. Les guillemets sont ajoutés seulement quand YAML les exige."""
    choix = lire_listes(page).get(nom) or []
    if not choix:
        return []
    def ecrire(v):
        try:
            simple = yaml.safe_load(f"x: {v}") == {"x": v}
        except yaml.YAMLError:
            simple = False
        return v if simple else '"' + v.replace("\\", "\\\\").replace('"', '\\"') + '"'
    texte = " | ".join(map(ecrire, choix[:CHOIX_MAX]))
    if len(choix) > CHOIX_MAX:
        texte += tr(" | ... {0} more in lists/{1}.yaml", len(choix) - CHOIX_MAX, page)
    return [f"    # {x}\n" for x in textwrap.wrap(tr("Choices: {0}", texte), 110, break_long_words=False, break_on_hyphens=False)]


def _comptes(page: PageDecrite) -> dict[str, str]:
    """Page de connexion : donnée -> « username » ou « password » du compte de test."""
    if page.nom != "login":
        return {}
    champs = [e for e in _avec_donnee(page) if e.type == "field"]
    secret = next((e.nom for e in champs if e.secret or nom_secret(e.nom)), "")
    texte = next((e.nom for e in champs if e.nom != secret), "")
    return {n: c for n, c in ((texte, "username"), (secret, "password")) if n}


def remplir_connexion(page: PageDecrite) -> str:
    """Écrit les étapes de connexion dans config.yaml, seulement si elles sont vides."""
    comptes, fichier = _comptes(page), RACINE / "config.yaml"
    if len(comptes) < 2 or not fichier.exists():
        return tr("Automatic login not set: a field is missing for the account or for the password.")
    if Source(fichier).contenu.get("connexion"):
        return tr("config.yaml: your login steps already exist, they are kept.")
    if not page.chemin:
        source = RACINE / "pages" / "login.py"
        source.write_text(source.read_text(encoding="utf-8").replace('path = ""', 'path = "/"', 1), encoding="utf-8")
    etapes, attendus = _actions([page], comptes)
    preuves = [a for a in attendus if a.startswith(("  - see", "  - verify"))]
    if not preuves:
        etapes.append(tr("  # Add a proof that the login worked, example: - see(text, welcome)\n"))
    bloc = "login:\n  - goto(login)\n" + "".join(etapes) + "".join(preuves)
    texte, vide = fichier.read_text(encoding="utf-8"), r"(?m)^login:[ \t]*(\[\s*\])?[ \t]*(#.*)?$\n?"
    texte = re.sub(vide, lambda _: bloc, texte, count=1) if re.search(vide, texte) else texte.rstrip() + "\n\n" + bloc
    fichier.write_text(texte, encoding="utf-8")
    return tr("Completed: config.yaml (automatic login, with the accounts of users.yaml)")


def modele_de_page(page: PageDecrite, exemples: dict | None = None) -> str:
    """Crée ou complète catalog/templates/<page>.yaml : toutes les variables de la page, avec leur aide.

    Une valeur par défaut écrite à la main est gardée.
    """
    elements, exemples = _avec_donnee(page), exemples or {}
    fichier = jeux.fichier_modele(page.nom)
    if not elements:
        return ""
    variables = {"username": "${TEST_USER}", "password": "${TEST_PASSWORD}"}      # jamais la vraie valeur
    defauts = {n: variables[c] for n, c in _comptes(page).items()}
    existait, anciennes = fichier.exists(), {}
    if existait:
        anciennes = {n: x[0] for n, x in jeux._lignes_du_modele(page.nom).items()}
        defauts.update({n: v for n, v in jeux.valeurs_par_defaut(page.nom).items() if v is not None})
    lignes = []
    for e in elements:
        valeur = jeux._valeur(defauts[e.nom]) if e.nom in defauts else ""
        ligne = _ligne_donnee(e, exemples, f" {valeur}" if valeur else "")
        if e.nom in anciennes and not exemples.get(e.nom, ("", ""))[1]:         # garde l'exemple déjà vu
            ligne = anciennes[e.nom] + "\n"
        lignes += [ligne, *_lignes_choix(page.nom, e.nom)]
    contenu = (tr("# TEMPLATE of the page \"{0}\": all its variables. Updated by Cintest.\n"
                  "# You can only write a default value after \":\". It is copied into each new file of data/.\n"
                  "# Files already created do not change.\n"
                  "default_values:\n", page.nom) + "".join(lignes))
    if existait and fichier.read_text(encoding="utf-8") == contenu:
        return ""
    fichier.parent.mkdir(parents=True, exist_ok=True)
    fichier.write_text(contenu, encoding="utf-8")
    return tr("{0}: catalog/templates/{1}.yaml ({2} variable(s))", tr("Updated") if existait else tr("Created"), page.nom, len(elements))


def _actions(pages: list[PageDecrite], comptes: dict | None = None) -> tuple[list[str], list[str]]:
    """Étapes dans l'ordre de l'enregistrement, chacune sous l'action qui la fait apparaître.

    Les vérifications faites après la dernière action vont dans expected ; les autres restent à leur place.
    comptes : page de connexion écrite dans config.yaml, sans décalage.
    """
    etapes, attendus, options, deja = [], [], [], {}
    for p in pages:
        noms = {}           # « nom » existe dans deux pages : la seconde donnée s'appelle nom_<page>
        for e in _avec_donnee(p):
            noms[e.nom] = f"{e.nom}_{p.nom}" if e.nom in deja and deja[e.nom] != p.nom else e.nom
            deja.setdefault(e.nom, p.nom)
        noms.update(comptes or {})
        noeuds = arbre(p)
        jouee_avant = p.nom == "login" and comptes is None and len(pages) > 1
        suite = [e for e in parcourir(noeuds) if not e.autre_sortie]
        def verifie(e):
            return ACTION_DU_TYPE[e.type] == "see" and "remember" not in e.controles
        n = 0 if jouee_avant else max((i for i, e in enumerate(suite, 1) if not verifie(e)), default=0)
        finales = {e.attribut for e in suite[n:] if verifie(e)}
        if p is not pages[-1] and not jouee_avant:
            finales = set()             # l'écran aura changé à la fin du test
        if p.nom != "login" and p.chemin:
            etapes.append(f"  - goto({p.nom})\n")

        ecartes = set()
        def ecrire(appel, marge, suite_, e):
            if e.autre_sortie or e.parent in ecartes:
                ecartes.add(e.attribut)
                titre = tr("{0}# Another way to leave this block:\n", '  ' * marge) if e.autre_sortie else ""
                return f"{titre}{'  ' * marge}# - {appel}{':' if suite_ else ''}\n"
            return f"{'  ' * marge}- {appel}{':' if suite_ else ''}\n"
        lignes = lignes_arbre(noeuds, ecrire, donnee=lambda e: noms.get(e.nom, ""),
                              garder=lambda e: e.attribut not in finales and not jouee_avant)
        etapes += [f"  {x.lstrip().removesuffix(':' + chr(10)).rstrip()}\n" for x in lignes] if comptes is not None else lignes
        actives, autres = verifications_proposees(p.nom)
        attendus += _preuves_http(p, actives, "") + [f"  - {a}\n" for e in suite if e.attribut in finales for a in appels(e, noms.get(e.nom, ""))]
        options += _preuves_http(p, autres, "# ")
    return etapes, attendus + options


def _preuves_http(page: PageDecrite, cles: set, marque: str) -> list[str]:
    """Codes HTTP sous l'action qui les déclenche, comme dans le catalogue."""
    lignes = []
    for titre, appels_http in requetes_par_action(page, lambda r, code: (r["methode"], r["chemin"]) in cles and code < 400):
        groupe = re.fullmatch(r"\w+\(.*\)", titre) is not None
        if groupe:
            lignes.append(f"  {marque}- {titre}:\n")
        lignes += [f"  {marque}{'    ' if groupe else ''}- {a}\n" for a, _ in appels_http]
    return lignes


def _nombre(etapes: list[str]) -> int:
    return sum(x.lstrip().startswith("- ") for x in etapes)


def nouveau_scenario(nom: str, noms_pages: list[str], roles: list[str]) -> list[str]:
    if not re.fullmatch(r"[a-z][a-z0-9_]*", nom):
        raise ErreurCintest(tr("The name must contain only lowercase letters, digits and _, and start with a letter"))
    fichier = RACINE / "scenarios" / f"{nom}.yaml"
    if fichier.exists():
        raise ErreurCintest(tr("scenarios/{0}.yaml already exists: choose another name or delete it", nom))
    if not noms_pages and (RACINE / "pages" / f"{nom}.py").exists():
        noms_pages = [nom]
    pages = [lire_page(p) for p in noms_pages]
    messages = [m for m in map(modele_de_page, pages) if m]
    seule = noms_pages == ["login"]     # le scénario teste la connexion elle-même
    etapes, attendus = _actions(pages)
    if seule:
        etapes.insert(0, "  - goto(login)\n")
    utilisateur = roles[0] if len(roles) == 1 else ""
    if etapes:
        bloc = "steps:\n" + "".join(etapes)
    elif pages:
        bloc = tr("steps: []                    # the login is played automatically\n")
    else:
        bloc = tr("steps:                       # filled by \"inspect\" as soon as pages is completed\n")
    fichier.parent.mkdir(exist_ok=True)
    fichier.write_text(
        tr("name: {0}\n"
           "description:\n"
           "reference:                    # test case number, example: TC-001 (optional)\n"
           "requirements: []              # Jira tickets covered, example: [SHOP-12] (optional)\n"
           "priority: medium              # critical, high, medium, low\n"
           "user: {1:<16} # possible: {2}\n"
           "pages: [{3}]\n", nom, utilisateur, ', '.join(roles) or tr("none, see users.yaml"), ', '.join(noms_pages))
        + (tr("login: false                  # this test logs in by itself\n") if seule else "") +
        tr("# When the steps are ready: cintest createdata {0}   (creates data/{1}.yaml, to fill in)\n"
           "\n"
           "# From top to bottom, in the order of your recording. A step shifted to the right appears\n"
           "# thanks to the step above it. Delete, move or repeat: click(button, add) x 20\n"
           "# Precondition: scenario(other_scenario) plays that scenario with its own user and data.\n"
           "{2}\n"
           "# Possible proofs: status(POST, /path, 201), see(...), see_text(data), no_http_error()\n"
           "# All the proofs must be there, in any order. Without a proof, the test only observes\n"
           "# the application and gives no verdict.\n"
           "expected:\n", nom, nom, bloc) + "".join(attendus), encoding="utf-8")
    return [tr("Created: scenarios/{0}.yaml ({1} step(s))", nom, _nombre(etapes))] + messages


def completer_scenarios(connues: set[str]) -> list[str]:
    """Charge les actions des scénarios dont « pages » est complété et « steps » encore vide."""
    messages = []
    for fichier in sorted((RACINE / "scenarios").glob("*.yaml")):
        try:
            src = Source(fichier)
        except ErreurCintest:
            continue        # signalé ensuite par charger_tests
        c = src.contenu
        if not isinstance(c, dict) or "etapes" not in c or c["etapes"] is not None:
            continue
        noms = c.get("pages")
        if not isinstance(noms, list) or not noms or not set(map(str, noms)) <= connues:
            continue
        pages = [lire_page(p) for p in noms]
        messages += [m for m in map(modele_de_page, pages) if m]
        etapes, attendus = _actions(pages) if noms != ["login"] or c.get("connexion") is False else ([], _actions(pages)[1])
        lignes = src.texte.splitlines(keepends=True)
        ajouts = [("etapes", etapes)]
        if "resultat_attendu" in c and c["resultat_attendu"] is None:
            ajouts.append(("resultat_attendu", attendus))
        for cle, nouvelles in sorted(ajouts, key=lambda a: -src.ligne(a[0])):
            n = src.ligne(cle)
            if not lignes[n - 1].endswith("\n"):
                lignes[n - 1] += "\n"
            if cle == "etapes":
                lignes[n - 1] = "steps:\n" if nouvelles else "steps: []\n"
            lignes[n:n] = nouvelles
        fichier.write_text("".join(lignes), encoding="utf-8")
        messages.append(tr("Completed: {0} ({1} step(s) loaded from the catalog)", src.nom, _nombre(etapes)))
    return messages
