"""Enregistre un parcours dans le navigateur de l'utilisateur, sans fenêtre de code."""
import json
import os
import re
import time
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import Error, sync_playwright

from .i18n import TEXTES, tr
from . import navigateurs
from .fonctionnel import executer_etape
from .modeles import Config, ErreurCintest, nouvelle_execution
from .reseau import SCRIPT_FORMULAIRES, EchecHttp, Reseau, completer_capture

OUVRENT = {"click", "check", "uncheck", "select_option", "option", "ouvrir", "press", "fill"}
SCRIPT = Path(__file__).with_name("enregistreur.js").read_text(encoding="utf-8").replace(
    "const MOTS = {};", f"const MOTS = {json.dumps(TEXTES)};", 1)


def _prefixe(frame) -> str:
    """page.locator("iframe").content_frame pour une action faite dans un cadre."""
    if not frame or not frame.parent_frame:
        return "page"
    local = frame.frame_element().evaluate("el => playwright.generateLocator(el, 'python')")
    return f"{_prefixe(frame.parent_frame)}.{local}.content_frame"


def enregistrer(cfg: Config, nom: str, har: Path, connexion: list, donnees: list[dict],
                pilote=None) -> tuple[list[dict], float, dict]:
    """Renvoie (actions, début, données renommées). Le navigateur se ferme avec « Terminer » ou en fermant sa fenêtre.

    pilote : fonction qui agit à la place de la personne, pour les tests automatiques de Cintest.
    """
    if not pilote and not navigateurs.ecran_disponible():
        raise ErreurCintest(tr("No screen available: recording needs to open a window."))
    gestes, formulaires, fini = [], [], []
    memoire = {"derniere": [], "pages": {}, "gestes": [], "origines": {}, "ouvreur": None, "dernier": None}
    etat = {"donnees": donnees, "page": nom, "position": None, "memoire": memoire}
    origines = {d["nom"]: d["nom"] for d in donnees}        # nom actuel -> nom dans les fichiers

    def noter(source, g):
        g["frame"] = source["frame"]
        gestes.append(g)
        if g["geste"] in OUVRENT:       # ce qui apparaît ensuite vient de cette action, même sur une autre page
            memoire["ouvreur"], memoire["dernier"] = {"id": g["id"]}, g["id"]
            memoire["origines"][g["id"]] = [urlsplit(g["adresse"]).path, g.get("ouvert")]

    def situer():
        for g in gestes:
            if "prefixe" not in g:
                g["prefixe"] = _prefixe(g.pop("frame", None))

    def noter_memoire(_, page_, principale, connues, signatures, suivis):
        memoire["pages"][page_] = connues
        if principale:
            memoire["derniere"], memoire["gestes"] = signatures, suivis

    def noter_donnee(_, d):
        if all(x["nom"] != d["nom"] for x in etat["donnees"]):
            etat["donnees"].append(d)

    def renommer(_, ancien, nouveau):
        for x in etat["donnees"] + gestes:
            if x.get("nom") == ancien:
                x["nom"] = nouveau
            if x.get("formule"):
                x["formule"] = re.sub(rf"\b{ancien}\b", nouveau, x["formule"])
        if ancien in origines:
            origines[nouveau] = origines.pop(ancien)

    # Ce mode ajoute dans la page le générateur de sélecteurs de Playwright, sans aucune fenêtre.
    avant, os.environ["PWDEBUG"] = os.environ.get("PWDEBUG"), "console"
    try:
        with sync_playwright() as pw:
            nav = navigateurs.ouvrir(pw, cfg, not pilote)
            contexte = nav.new_context(**navigateurs.options_contexte(nav, cfg, har))
            contexte.set_default_timeout(cfg.delai_max_secondes * 1000)
            for f, action in (("geste", noter), ("donnee", noter_donnee), ("renommer", renommer),
                              ("etat", lambda _: etat), ("position", lambda _, x, y: etat.update(position=[x, y])), ("fin", lambda _: fini.append(1)),
                              ("memoire", noter_memoire),
                              ("formulaire", lambda _, *x: formulaires.append(x))):
                contexte.expose_binding(f"__cintest_{f}", action)
            contexte.add_init_script(SCRIPT_FORMULAIRES)
            navigateurs.garder_un_onglet(contexte)
            page, reseau = contexte.new_page(), Reseau(contexte)
            if connexion:
                print(tr("Automatic login..."))
                nouvelle_execution()
                try:
                    for i, e in enumerate(connexion):
                        reseau.fenetres.prevoir(e, connexion[i + 1:])
                        executer_etape(page, e, cfg, reseau)
                except (Error, AssertionError, EchecHttp) as x:
                    raise ErreurCintest(tr("The automatic login failed. First test it with \"cintest play login\", or add --noconnect.\n"
                                           "{0}", str(x)[:300]))
            else:
                navigateurs.ouvrir_adresse(page, cfg)
            contexte.add_init_script(SCRIPT)
            reseau.fenetres.libres = True       # la personne répond elle-même aux fenêtres de confirmation
            debut = time.time()
            for f in page.frames:
                f.evaluate(SCRIPT)
            print(tr("Recording. Do your actions, then click \"Finish\" at the bottom of the page."))
            if pilote:
                pilote(page)
            try:
                while not fini and contexte.pages:
                    contexte.pages[0].wait_for_timeout(150)
                    situer()
                situer()        # actions faites juste avant « Terminer »
            except KeyboardInterrupt:
                print(tr("Stop requested: the actions already done are kept."))
            except Error:
                pass        # fenêtre fermée
            try:
                contexte.close()
                nav.close()
            except Error:
                pass
    finally:
        if avant is None:
            os.environ.pop("PWDEBUG", None)
        else:
            os.environ["PWDEBUG"] = avant
    completer_capture(har, formulaires)
    for g in gestes:
        g.setdefault("prefixe", "page")
        g.pop("frame", None)
    return sorted(gestes, key=lambda g: g.get("debut") or g["t"]), debut, {a: n for n, a in origines.items() if a != n}
