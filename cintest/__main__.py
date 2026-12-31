"""Commande « cintest » : lit la ligne de commande et enchaîne les étapes. « cintest --help » liste tout."""
import argparse
import os
import re
import sys
import tempfile
import traceback
from datetime import datetime
from pathlib import Path

from playwright.sync_api import sync_playwright

from . import (__version__, conversion, demo, enregistreur, gabarits, jeux, livrables, navigateurs, pages, performance, projet,
               rapports, reseau)
from .diagnostic import noter_reussite
from .fonctionnel import executer_parcours
from .i18n import etat, tr
from .lecture import suggestion
from .modeles import PROFILS, RACINE, ErreurCintest, charger_config, masquer
from .scenarios import charger_comptes, charger_tests, etapes_connexion


def verifier(cfg):
    """Contrôle le VPN, l'URL et le navigateur, sans se connecter à l'application."""
    with sync_playwright() as pw:
        nav = navigateurs.ouvrir(pw, cfg, False)
        print(tr("OK  browser {0}, version {1}", navigateurs.choisir(cfg)[1] or tr("Playwright Chromium"), nav.version))
        page = nav.new_page(ignore_https_errors=cfg.certificat_interne)
        rep = navigateurs.ouvrir_adresse(page, cfg)
        print(tr("OK  answer {0}, page \"{1}\"", rep.status if rep else "-", page.title()))
        print(tr("OK  final address: {0}", page.url.split('?')[0]))
        nav.close()
    return controler(cfg)


def controler(cfg):
    """Met à jour le catalogue, les modèles et les données, puis relit tous les tests, sans navigateur."""
    connues = pages.synchroniser_catalogue()
    for m in filter(None, map(gabarits.modele_de_page, connues.values())):
        print(m)
    for m in gabarits.completer_scenarios(set(connues)):
        print(m)
    tests = charger_tests(cfg)
    print(tr("OK  catalog up to date, {0} test(s) ready:", len(tests)))
    for t in tests:
        detail = tr("user: {0}", t.utilisateur) + (tr(", observation without verdict") if t.observation else "")
        ignorees = sum(getattr(e, "ignoree", False) for e in t.etapes)
        if ignorees:
            detail += tr(", {0} step(s) skipped as you asked", ignorees)
        if t.appels:
            detail += tr(", calls: ") + ", ".join(f"{b.nom} ({b.utilisateur})" for b in t.appels)
        print(f"      {t.nom}  ({detail})")
    return True


def enregistrer(cfg, args):
    """Enregistre un parcours dans le navigateur, puis crée la page, son catalogue et son modèle de données."""
    nom = args.page
    if not re.fullmatch(r"[a-z][a-z0-9_]*", nom):
        raise ErreurCintest(tr("The name must contain only lowercase letters, digits and _, and start with a letter"))
    connexion = []
    if nom != "login" and cfg.connexion and not args.noconnect:
        comptes = charger_comptes()
        role = args.user or next(iter(comptes), "")
        if role not in comptes:
            raise ErreurCintest(tr("unknown user \"{0}\". {1}", role, suggestion(role, comptes)))
        connexion = etapes_connexion(cfg, pages.synchroniser_catalogue(), comptes[role])
        print(tr("User: {0}", role))
    # La capture réseau contient des secrets : elle est effacée après le nettoyage.
    with tempfile.TemporaryDirectory() as tmp:
        har = Path(tmp) / "reseau.har"
        gestes, debut, renommees = enregistreur.enregistrer(cfg, nom, har, connexion, pages.donnees_connues(nom))
        if not gestes and not renommees:
            raise ErreurCintest(tr("No action recorded"))
        for ancien, nouveau in renommees.items():
            print(tr("Renamed: {0} -> {1}", ancien, nouveau))
        for f in pages.renommer_donnees(nom, renommees):
            print(tr("   updated: {0}", f))
        moments = []
        nombre, existait, a_revoir, exemples = pages.enregistrer_page(nom, gestes, moments)
        requetes = reseau.enregistrer_requetes(nom, har, cfg.domaines, depuis=debut if connexion else 0, moments=moments) if har.exists() else 0
    print(tr("\n"
             "{0}: pages/{1}.py ({2} element(s) added)", tr("Completed") if existait else tr("Created"), nom, nombre))
    if requetes:
        pages.ecrire_catalogue(pages.lire_page(nom))
        print(tr("Updated: requests/{0}.yaml ({1} request(s) with their HTTP code)", nom, requetes))
    else:
        print(tr("Note: no request captured. Finish with the \"Finish\" button rather than by closing the window."))
    print(tr("Updated: catalog/{0}.yaml", nom))
    message = gabarits.modele_de_page(pages.lire_page(nom), exemples)
    if message:
        print(message)
    if nom == "login":
        print(gabarits.remplir_connexion(pages.lire_page(nom)))
    print(tr("Next step: cintest new <scenario_name> {0}", nom))
    for a in a_revoir:
        print(tr("   To review: {0}", a))
    return True


def cahier(cfg):
    for m in gabarits.completer_scenarios(set(pages.synchroniser_catalogue())):
        print(m)
    tests = charger_tests(cfg, tolerant=True)
    if not tests:
        return False
    for f in livrables.ecrire_cahier(cfg, tests):
        print(tr("Created: {0}", f.relative_to(RACINE).as_posix()))
    return True


def jouer(cfg, tests, visible, temporaire) -> list[dict]:
    """Joue les tests dans le navigateur et écrit un rapport pour chacun."""
    resultats, refuses = [], set()
    with sync_playwright() as pw:
        nav = navigateurs.ouvrir(pw, cfg, visible, cfg.ralenti_ms)
        for t in tests:
            print(tr("\n"
                     ">> {0}  (user: {1})", t.nom, t.utilisateur))
            r = {"test": t, "fonctionnel": None, "dossier": None, "date": datetime.now(), "verdict": "not run"}
            resultats.append(r)
            if t.comptes & refuses:
                print(tr("   Not run: the login of one of its users has already failed."))
                continue
            r["dossier"] = rapports.creer_dossier(t)
            f = r["fonctionnel"] = executer_parcours(nav, t, cfg, r["dossier"], temporaire)
            r["verdict"], bloc = f.verdict, None
            for e in f.etapes:
                if e.bloc is not bloc and (t.appels or bloc):
                    bloc = e.bloc
                    print(tr("   -- {0} {1}, user: {2}", tr("test") if bloc.principal else tr("precondition"), bloc.nom, bloc.utilisateur))
                print(tr("   [{0}] {1}{2}. {3} ({4} ms)", etat(e.statut, "step"), '   ' * e.profondeur, e.numero, e.description, e.duree_ms))
                if e.http and e.verification:
                    print("      " + (tr("HTTP: {0}", e.http) if e.description.startswith(("status", "no_http")) else tr("Result: {0}", e.http)))
                if e.statut == "failed":
                    print(tr("      Probable origin: {0}. {1}", e.origine, e.explication))
            if cfg.video and not f.videos:
                print(tr("   Note: the video could not be recorded. Run \"cintest install\", then try again."))
            if f.compte_refuse:
                print(tr("   Login failed: this account will not be tried again, so that it does not get locked."))
                refuses.add(f.compte_refuse)
            for x in f.remarques:
                print(tr("   Good to know: {0}", x))
            if f.conseil:
                print(f"   {etat(f.verdict).upper()}. {f.conseil}")
            if f.verdict == "passed":
                noter_reussite(t, cfg.url, r["date"].strftime("%Y-%m-%d %H:%M"))
            r["rapport"] = rapports.ecrire(r, cfg)
        nav.close()
    print()
    for r in resultats:
        print(f"{etat(r['verdict']).upper():<17} {r['test'].nom}" + (f"\n                  {r['rapport']}" if r["dossier"] else ""))
    return resultats


def _visible(args) -> bool:
    return not args.headless and navigateurs.ecran_disponible()


def lancer_fonctionnel(cfg, args):
    tests = charger_tests(cfg, args.test)
    if not tests:
        return False
    debut = datetime.now()
    # Le HAR contient les mots de passe : il reste dans un dossier temporaire, effacé à la fin.
    with tempfile.TemporaryDirectory() as tmp:
        resultats = jouer(cfg, tests, _visible(args), Path(tmp))
    print(tr("\n"
             "Summary: {0}", livrables.ecrire_campagne(cfg, resultats, debut)))
    print(tr("History: {0}", rapports.ecrire_index(cfg)))
    return all(r["verdict"] in ("passed", "observed") for r in resultats)


def lancer_performance(cfg, args):
    charges = performance.preparer(cfg, charger_tests(cfg, tolerant=True), args.test, args.profile)
    necessaires = list({t.nom: t for _, melange in charges for t, _ in melange}.values())
    genere = RACINE / "generated"
    genere.mkdir(exist_ok=True)
    print(tr("Step 1: each scenario is first played once in the browser."))
    fins = []
    with tempfile.TemporaryDirectory() as tmp:
        joues = {r["test"].nom: r for r in jouer(cfg, necessaires, _visible(args), Path(tmp))}
        print(tr("\n"
                 "Step 2: measurement under load."))
        for c, melange in charges:
            print(tr("\n"
                     ">> performance: {0}", c.nom))
            siens = [joues[t.nom] for t, _ in melange]
            avertissements, comparaison = [], ""
            dossier = rapports.dossier_performance(c)
            rates = [r["test"].nom for r in siens if r["verdict"] not in ("passed", "observed")]
            try:
                if rates:
                    raise ErreurCintest(tr("Load not started: the functional test did not pass ({0}).", ', '.join(rates)))
                conversions = [(conversion.convertir(t, joues[t.nom]["fonctionnel"], cfg), part) for t, part in melange]
                fichier = genere / f"locust_{c.nom}.py"
                conversion.generer(c, conversions, cfg, fichier)
                for x, _ in conversions:
                    avertissements += x["avertissements"]
                    print(tr("   {0}: {1} requests converted, {2} dynamic value(s) linked", x['nom'], x['requetes'], x['correlations']))
                p = performance.tester(c, [x for x, _ in conversions], fichier, dossier, args.ui,
                                       cfg, [t for t, _ in melange])
                comparaison = performance.comparer(c, p, rapports.precedents())
            except ErreurCintest as e:
                p = {"etat": "impossible", "reussi": False, "details": [masquer(str(e))]}
            for ligne in [x for x in (p.get("limite"), comparaison) if x]:
                print("   " + ligne)
            for ligne in p.get("diagnostic") or p.get("details") or []:
                print("   ! " + ligne)
            page = rapports.ecrire_performance(c, p, dossier, cfg, sorted(set(avertissements)), comparaison,
                                               performance.reglages(c), siens)
            fins.append((rapports.verdict_performance(c, p), c.nom, page, p["reussi"]))
    print()
    for v, nom, page, _ in fins:
        print(f"{etat(v).upper():<8} performance {nom}\n         {page}")
    print(tr("History: {0}", rapports.ecrire_index(cfg)))
    return all(ok for *_, ok in fins)


def main():
    os.environ.pop("PWDEBUG", None)     # sinon Playwright afficherait sa fenêtre de code
    for flux in (sys.stdout, sys.stderr):
        if hasattr(flux, "reconfigure"):
            flux.reconfigure(encoding="utf-8", errors="replace")
    args = _analyseur().parse_args()
    try:
        ok = executer(args)
    except ErreurCintest as e:
        print(tr("\n"
                 "ERROR IN YOUR CONFIGURATION OR TEST FILES (the application under test is not the cause)\n"
                 "{0}", masquer(str(e))), file=sys.stderr)
        sys.exit(2)
    except KeyboardInterrupt:
        print(tr("\n"
                 "Stopped as you asked."), file=sys.stderr)
        sys.exit(130)
    except Exception:
        print(tr("\n"
                 "INTERNAL CINTEST ERROR (not your application, and not necessarily your test). Please report this detail:\n"
                 "{0}", masquer(traceback.format_exc())), file=sys.stderr)
        sys.exit(3)
    sys.exit(0 if ok else 1)


def _analyseur() -> argparse.ArgumentParser:
    a = argparse.ArgumentParser(prog="cintest", description=tr(
        "Record a web application once in the browser, then replay it as functional tests and load tests."))
    a.add_argument("--version", action="version", version=f"cintest {__version__}")
    sous = a.add_subparsers(dest="commande", required=True, metavar=tr("command"))
    i = sous.add_parser("init", help=tr("create a new project"))
    i.add_argument("dossier", nargs="?", help=tr("name of the folder to create (default: the current folder)"))
    sous.add_parser("install", help=tr("download the browser, only once"))
    d = sous.add_parser("demo", help=tr("start a small application on your computer, to learn without risk"))
    d.add_argument("--port", type=int, default=8123)
    d.add_argument("--bug", action="store_true", help=tr("add a bug, to see how Cintest reports it"))
    sous.add_parser("check", help=tr("check the address, the browser and all your files"))
    e = sous.add_parser("record", help=tr("record a page: its elements, its actions and its HTTP requests"))
    e.add_argument("page", help=tr("name of the page, example: create_order"))
    e.add_argument("--user", help=tr("role to log in before recording (default: the first one)"))
    e.add_argument("--noconnect", action="store_true", help=tr("start on the login page, without logging in"))
    n = sous.add_parser("new", help=tr("create a pre-filled scenario from recorded pages"))
    n.add_argument("nom", metavar="name", help=tr("name of the scenario"))
    n.add_argument("pages", nargs="*", metavar="page", help=tr("pages to use, see catalog/"))
    d = sous.add_parser("createdata", help=tr("create the data file of a scenario"))
    d.add_argument("scenario", help=tr("name of the scenario"))
    sous.add_parser("inspect", help=tr("update the catalog and read all the tests again, without a browser"))
    f = sous.add_parser("play", help=tr("play the functional tests in the browser"))
    f.add_argument("test", nargs="?", help=tr("name of a single test"))
    sous.add_parser("generatetestcase", help=tr("write the test cases, as a page and as a file for Jira/Xray"))
    c = sous.add_parser("newloadtest", help=tr("create a pre-filled load test"))
    c.add_argument("nom", metavar="name", help=tr("name of the load test"))
    c.add_argument("scenarios", nargs="*", metavar="scenario", help=tr("scenarios to mix"))
    p = sous.add_parser("runloadtest", help=tr("run the load tests"))
    p.add_argument("test", nargs="?", help=tr("name of a file in loadtests/"))
    p.add_argument("--profile", choices=PROFILS, help=tr("replace the profile written in the file"))
    p.add_argument("--ui", action="store_true", help=tr("follow Locust live in your browser"))
    for x in (f, p):
        x.add_argument("--headless", action="store_true", help=tr("do not show the browser, faster"))
    return a


def executer(args) -> bool:
    if args.commande == "init":
        return projet.creer(args.dossier)
    if args.commande == "install":
        return projet.installer()
    if args.commande == "demo":
        return demo.lancer(args.port, args.bug)
    projet.exiger(RACINE)
    if args.commande == "new":
        for m in gabarits.nouveau_scenario(args.nom, args.pages, list(charger_comptes())):
            print(m)
        print(tr("1. Read scenarios/{0}.yaml and delete the steps you do not need.", args.nom))
        print(tr("2. Create its data: cintest createdata {0}", args.nom))
        return True
    if args.commande == "createdata":
        connues = pages.synchroniser_catalogue()
        for p in connues.values():
            gabarits.modele_de_page(p)
        messages, reste = jeux.creer(args.scenario, connues)
        print("\n".join(messages))
        print(tr("Fill in this file, then run: cintest inspect") if reste else tr("Next step: cintest play {0}", args.scenario))
        return True
    if args.commande == "newloadtest":
        print("\n".join(performance.nouvelle_charge(args.nom, args.scenarios)))
        return True
    cfg = charger_config()
    if args.commande == "check":
        return verifier(cfg)
    if args.commande == "inspect":
        return controler(cfg)
    if args.commande == "record":
        return enregistrer(cfg, args)
    if args.commande == "generatetestcase":
        return cahier(cfg)
    if args.commande == "runloadtest":
        return lancer_performance(cfg, args)
    return lancer_fonctionnel(cfg, args)


if __name__ == "__main__":
    main()
