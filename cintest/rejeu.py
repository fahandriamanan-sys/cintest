"""Utilisateur virtuel Locust qui rejoue un parcours enregistré, avec un ou plusieurs comptes."""
import csv
import html
import itertools
import json
import mimetypes
import os
import random
import re
import time
from collections import defaultdict
from urllib.parse import unquote, urlsplit

import gevent
from locust import HttpUser, LoadTestShape, events, task
from locust.clients import HttpSession
from locust.exception import StopUser
from locust.stats import PERCENTILES_TO_REPORT, StatsCSV

from .i18n import tr

UNE_FOIS = os.environ.get("CINTEST_CHECK_RUN") == "1"
VARIABLE = re.compile(r"\$\{(\w+)\}")
EXTRAITE = re.compile(r"\{\{(\w+)\}\}")
_numeros = itertools.count()
_fichiers: dict[str, bytes] = {}
_tours = defaultdict(lambda: {"durees_ms": [], "echecs": 0, "connexions_refusees": 0, "fins": []})
_essai = {"debut": 0.0, "arret": ""}


class RejeuImpossible(Exception):
    pass


def profil(paliers, arret_erreurs_pct=100):
    """Fait varier le nombre d'utilisateurs dans le temps. Inutile pour le contrôle à 1 utilisateur."""
    if UNE_FOIS:
        return None

    class Profil(LoadTestShape):
        en_echec = 0

        def tick(self):
            _essai["debut"] = _essai["debut"] or time.monotonic()
            total = self.runner.stats.total
            rps, ko = total.current_rps, total.current_fail_per_sec
            # Dix relevés de suite : une erreur isolée n'arrête rien.
            self.en_echec = self.en_echec + 1 if rps and 100 * ko / rps >= arret_erreurs_pct else 0
            if self.en_echec >= 10:
                _essai["arret"] = f"{self.get_run_time():.0f}"
                return None
            return next(((n, arrivee) for fin, n, arrivee in paliers if self.get_run_time() < fin), None)
    return Profil


@events.quitting.add_listener
def _ecrire_tours(environment, **_):
    """Temps des parcours complets, que Locust ne mesure pas, et mesures finales des requêtes.

    Les fichiers --csv de Locust sont écrits chaque seconde : selon sa version, la fin d'un essai court peut y manquer.
    """
    if os.environ.get("CINTEST_ROUNDS"):
        prefixe, tableaux = os.environ["CINTEST_ROUNDS"].removesuffix("_tours.json"), StatsCSV(environment, PERCENTILES_TO_REPORT)
        for nom, ecrire in (("stats", tableaux.requests_csv), ("failures", tableaux.failures_csv)):
            with open(f"{prefixe}_final_{nom}.csv", "w", encoding="utf-8", newline="") as f:
                ecrire(csv.writer(f))
        with open(os.environ["CINTEST_ROUNDS"], "w", encoding="utf-8") as f:
            json.dump({"parcours": _tours, "arret": _essai["arret"]}, f)


def forme(chemin: str) -> str:
    """/tickets/42 et /tickets/43 ont la même forme."""
    morceaux = [":id" if any(c.isdigit() for c in m) else m for m in chemin.split("/")]
    return "/".join(morceaux).split(";")[0].rstrip("/")


def comptes_disponibles(compte) -> list[str]:
    """Suffixes des comptes du .env : '' pour TEST_USER, '_2' pour TEST_USER_2, etc."""
    identifiant, mdp = compte
    suffixes, n = [""], 2
    while os.environ.get(f"{identifiant}_{n}") and os.environ.get(f"{mdp}_{n}"):
        suffixes.append(f"_{n}")
        n += 1
    return suffixes


def _contenu(chemin: str) -> bytes:
    if chemin and chemin not in _fichiers:
        with open(chemin, "rb") as f:
            _fichiers[chemin] = f.read()
    return _fichiers.get(chemin, b"")


class UtilisateurCintest(HttpUser):
    abstract = True
    scenario = ""
    connexion: list = []
    parcours: list = []
    pause = 1.0
    intervalle = 0.0
    comptes: list = []
    verifier_certificat = True

    def on_start(self):
        rang = next(_numeros)
        self.suffixes = {}
        for compte in self.comptes:
            suffixes = comptes_disponibles(compte)
            for nom in compte:
                self.suffixes[nom] = suffixes[rang % len(suffixes)]
        # Une session par compte, comme des navigateurs séparés.
        self.clients = [self.client] + [
            HttpSession(base_url=self.host, request_event=self.environment.events.request, user=self)
            for _ in self.comptes[1:]]
        for c in self.clients:
            c.verify = self.verifier_certificat
        self.valeurs = {}
        self.prochain = 0.0
        self.nouveau_tour()
        try:
            self.rejouer(self.connexion)
            if self.intervalle and not UNE_FOIS:        # évite que tous partent en même temps
                gevent.sleep(random.uniform(0, self.intervalle))
        except RejeuImpossible:
            _tours[self.scenario]["connexions_refusees"] += 1
            # On ne réessaie pas : des échecs répétés verrouilleraient le compte.
            if UNE_FOIS:
                self.environment.runner.quit()
            raise StopUser()

    def nouveau_tour(self):
        self.valeurs["unique"] = f"{random.randrange(10**9, 10**10)}"
        self.attente = 0.0

    @task
    def executer(self):
        self.nouveau_tour()
        debut = time.monotonic()
        try:
            self.rejouer(self.parcours)
            _tours[self.scenario]["durees_ms"].append(round((time.monotonic() - debut - self.attente) * 1000))
            _tours[self.scenario]["fins"].append(round(time.monotonic() - _essai["debut"], 1))
        except RejeuImpossible:
            _tours[self.scenario]["echecs"] += 1
        if self.intervalle and not UNE_FOIS:
            self.prochain = max(self.prochain, debut) + self.intervalle
            gevent.sleep(max(0, self.prochain - time.monotonic()))
        else:
            self.attendre()
        if UNE_FOIS:
            self.environment.runner.quit()
            raise StopUser()

    def attendre(self):
        duree = self.pause * random.uniform(0.5, 1.5)
        gevent.sleep(duree)
        self.attente += duree

    def rejouer(self, requetes):
        etape = None
        for r in requetes:
            if etape is not None and r["etape"] != etape:
                self.attendre()
            etape = r["etape"]
            self.envoyer(r)

    def remplir(self, o):
        if isinstance(o, dict):
            if set(o) == {"__nombre__"}:
                return int(self.remplir(o["__nombre__"]))
            return {k: self.remplir(v) for k, v in o.items()}
        if isinstance(o, (list, tuple)):
            return type(o)(self.remplir(v) for v in o)
        if isinstance(o, str):
            o = VARIABLE.sub(lambda m: os.environ[m.group(1) + self.suffixes.get(m.group(1), "")], o)
            return EXTRAITE.sub(lambda m: str(self.valeurs[m.group(1)]), o)
        return o

    def formulaire(self, parties):
        """Reconstruit un formulaire avec pièces jointes."""
        resultat = []
        for nom, fichier, contenu, genre in parties:
            if isinstance(contenu, dict) and "__fichier__" in contenu:
                contenu = _contenu(contenu["__fichier__"])
            elif isinstance(contenu, dict):
                contenu = json.dumps(self.remplir(contenu["__json__"]), ensure_ascii=False).encode()
            else:
                contenu = self.remplir(contenu).encode()
            if fichier is None:
                resultat.append((nom, (None, contenu)))
            else:
                genre = genre or mimetypes.guess_type(fichier)[0] or "application/octet-stream"
                resultat.append((nom, (fichier, contenu, genre)))
        return resultat

    def envoyer(self, r):
        with self.clients[r["session"]].request(
                r["methode"], self.remplir(r["url"]), name=r["nom"],
                params=self.remplir(r.get("parametres")), headers=self.remplir(r["entetes"]),
                json=self.remplir(r.get("json")),
                data=self.remplir(r.get("formulaire") or r.get("corps")),
                files=self.formulaire(r["fichiers"]) if r.get("fichiers") else None,
                timeout=60, catch_response=True) as rep:
            probleme = self.controler(r, rep)
            if probleme:
                rep.failure(probleme)
            else:
                rep.success()
        if probleme:
            raise RejeuImpossible(probleme)

    def controler(self, r, rep):
        if rep.status_code == 0:
            return tr("no answer ({0})", type(rep.error).__name__)
        # Un 304 du navigateur (cache) devient un 200 ici.
        attendu = 200 if r["statut"] == 304 else r["statut"]
        if rep.status_code != attendu:
            return tr("status {0} instead of {1}", rep.status_code, attendu)
        obtenu = urlsplit(rep.url).path
        if forme(obtenu) != forme(r["chemin_final"]):
            return tr("redirected to {0} (session lost or login refused?)", forme(obtenu) or '/')
        for nom, (genre, regle) in r.get("extraire", {}).items():
            valeur = self.extraire(genre, regle, rep, self.clients[r["session"]])
            if valeur is None:
                return tr("dynamic value \"{0}\" not found in the response", nom)
            self.valeurs[nom] = valeur
        return None

    def extraire(self, genre, regle, rep, client):
        if genre == "cookie":
            return next((unquote(c.value) for c in client.cookies if c.name == regle), None)
        if genre in ("json", "liste"):
            def suivre(v, chemin):
                for cle in chemin:
                    v = v[cle]
                return v
            try:
                if genre == "json":
                    return suivre(rep.json(), regle)
                liste, repere, texte, champ = regle
                texte = self.remplir(texte)
                return next(suivre(x, champ) for x in suivre(rep.json(), liste) if suivre(x, repere) == texte)
            except (ValueError, KeyError, IndexError, TypeError, StopIteration):
                return None
        m = re.search(regle, rep.text)
        return html.unescape(m.group(1)) if m else None
