"""Transforme le trafic enregistré (HAR) en fichier Locust lisible.

Le point délicat est la « corrélation » : un jeton CSRF ou un identifiant créé
par le serveur change à chaque exécution. On cherche donc de quelle réponse il
vient, et on le relit dans cette réponse au moment du rejeu.
"""
import base64
import json
import pprint
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qsl, unquote, urljoin, urlsplit

from .i18n import tr
from .modeles import (EXECUTION, RACINE, VARIABLE, Config, ErreurCintest, est_secret, remplacer_variables,
                      variable)

STATIQUE = re.compile(r"\.(js|mjs|css|png|jpe?g|gif|svg|ico|woff2?|ttf|map|webp)$", re.I)
ENTETES_GARDES = {"accept", "content-type", "authorization", "origin", "referer"}


@dataclass
class Echange:
    methode: str
    url: str
    entetes: dict
    corps: str
    type_corps: str
    statut: int
    texte: str
    cookies: dict
    url_finale: str
    debut: float
    duree_ms: float
    champs: list = field(default_factory=list)      # formulaire avec pièce jointe
    session: int = 0
    extraire: dict = field(default_factory=dict)


def lire_har(fichier: Path, cfg: Config) -> tuple[list[Echange], list[str]]:
    entrees = json.loads(fichier.read_text(encoding="utf-8"))["log"]["entries"]
    echanges, avertissements, redirections = [], [], {}
    for e in entrees:
        req, rep = e["request"], e["response"]
        url = req["url"].split("#")[0]
        morceaux = urlsplit(url)
        if morceaux.scheme in ("ws", "wss"):
            avertissements.append(tr("WebSocket detected: not replayed by Locust."))
            continue
        if morceaux.scheme not in ("http", "https"):
            continue
        contenu = rep.get("content", {})
        texte = contenu.get("text", "")
        if contenu.get("encoding") == "base64":
            texte = base64.b64decode(texte).decode("utf-8", "replace")
        cookies = {c["name"]: c["value"] for c in rep.get("cookies", [])}
        debut = datetime.fromisoformat(e["startedDateTime"].replace("Z", "+00:00")).timestamp()

        # Locust suit seul les redirections : on fusionne la chaîne en une requête.
        origine = redirections.pop(url, None) if req["method"] in ("GET", "HEAD") else None
        if origine:
            origine.statut, origine.texte, origine.url_finale = rep["status"], texte, url
            origine.cookies.update(cookies)
            origine.duree_ms += max(e["time"], 0)
            courant = origine
        else:
            if morceaux.hostname not in cfg.domaines:
                avertissements.append(tr("Domain ignored (not allowed): {0}", morceaux.hostname))
                continue
            if STATIQUE.search(morceaux.path) or rep["status"] <= 0:
                continue
            post = req.get("postData") or {}
            courant = Echange(
                req["method"], url,
                {h["name"].lower(): h["value"] for h in req["headers"]},
                post.get("text", ""), post.get("mimeType", ""),
                rep["status"], texte, cookies, url, debut, max(e["time"], 0), post.get("_champs", []))
            if "multipart/form-data" in courant.entetes.get("content-type", "") and not courant.champs:
                avertissements.append(tr("Form content not captured, sending to be checked: {0}", morceaux.path))
            echanges.append(courant)
        if rep["status"] in (301, 302, 303, 307, 308) and rep.get("redirectURL"):
            cible = urljoin(url, rep["redirectURL"]).split("#")[0]
            if urlsplit(cible).hostname not in cfg.domaines:
                raise ErreurCintest(
                    tr("The application redirects to {0}. If this server is yours, add it to allowed_domains in config.yaml.", urlsplit(cible).hostname))
            redirections[cible] = courant
    return echanges, sorted(set(avertissements))


def _feuilles(objet, chemin=()):
    if isinstance(objet, dict):
        for k, v in objet.items():
            yield from _feuilles(v, chemin + (k,))
    elif isinstance(objet, list):
        for i, v in enumerate(objet):
            yield from _feuilles(v, chemin + (i,))
    elif isinstance(objet, (str, int, float)) and not isinstance(objet, bool):
        yield chemin, objet


def _json(texte):
    try:
        return json.loads(texte)
    except (ValueError, TypeError):
        return None


def _semble_dynamique(v: str) -> bool:
    return (len(v) >= 8 and any(c.isdigit() for c in v)) or \
           (len(v) >= 20 and not re.search(r"\s", v))


class Convertisseur:
    def __init__(self, echanges: list[Echange], valeurs_saisies: dict[str, str],
                 textes_saisis: set[str], unique: str, memorisees: set[str]):
        self.echanges = echanges
        self.saisies = valeurs_saisies      # valeur réelle -> nom de variable .env
        self.textes = textes_saisis         # valeurs écrites en clair dans le YAML
        self.unique = unique                # devient un numéro différent à chaque tour
        self.memorisees = memorisees        # à relier même si elles sont courtes
        self.connues: dict[str, str] = {}   # valeur dynamique -> nom de variable extraite
        self.fragiles: set[str] = set()

    def _dynamique(self, v: str) -> bool:
        return v in self.memorisees or _semble_dynamique(v)

    def _dans_liste(self, donnees, chemin) -> tuple | None:
        """Repère l'élément d'une liste par son texte unique plutôt que par sa position."""
        rang = max(i for i, c in enumerate(chemin) if isinstance(c, int))
        ligne = donnees
        for c in chemin[:rang + 1]:
            ligne = ligne[c]
        for cle, v in _feuilles(ligne):
            if isinstance(v, str) and self.unique in v:
                return ("liste", [list(chemin[:rang]), list(cle),
                                  v.replace(self.unique, "{{unique}}"), list(chemin[rang + 1:])])
        return None

    def _source(self, valeur: str, avant: int):
        """Cherche, de la plus récente à la plus ancienne, la réponse qui a fourni la valeur."""
        secours = None
        for ech in reversed(self.echanges[:avant]):
            for nom, v in ech.cookies.items():
                if valeur in (v, unquote(v)) and self._dynamique(valeur):
                    return ech, ("cookie", nom)
            donnees = _json(ech.texte)
            if donnees is not None:
                for chemin, v in _feuilles(donnees):
                    if str(v) == valeur and chemin and (
                            self._dynamique(valeur) or (ech.methode == "POST" and valeur.isdigit())):
                        if not any(isinstance(c, int) for c in chemin):
                            return ech, ("json", list(chemin))
                        regle = self._dans_liste(donnees, chemin)
                        if regle:
                            return ech, regle
                        secours = secours or (ech, ("json", list(chemin)))
            elif self._dynamique(valeur) and len(valeur) > 1:
                m = re.search(rf"(?<![\w-]){re.escape(valeur)}(?![\w-])", ech.texte)
                if m:
                    gauche = ech.texte[max(0, m.start() - 40):m.start()]
                    # Un numéro unique dans le contexte change lui aussi à chaque tour.
                    motif = r"\d{10}".join(re.escape(x) for x in gauche.split(self.unique))
                    return ech, ("regex", motif + r"([^\"'<>&\s/?]+)")
        if secours:
            self.fragiles.add(urlsplit(secours[0].url).path)
        return secours

    def valeur(self, brut: str, i: int) -> str:
        if brut in self.saisies:
            return "${%s}" % self.saisies[brut]
        for reel, nom in self.saisies.items():
            if est_secret(nom) and reel in brut:
                return brut.replace(reel, "${%s}" % nom)
        if self.unique in brut:
            return brut.replace(self.unique, "{{unique}}")
        if not brut or brut in self.textes:
            return brut
        if brut in self.connues:
            return "{{%s}}" % self.connues[brut]
        trouve = self._source(brut, i)
        if not trouve:
            return brut
        ech, regle = trouve
        nom = f"valeur_{len(self.connues) + 1}"
        ech.extraire[nom] = regle
        self.connues[brut] = nom
        return "{{%s}}" % nom

    def requete(self, i: int) -> dict:
        ech = self.echanges[i]
        m = urlsplit(ech.url)
        chemin = "/".join(self.valeur(s, i) for s in m.path.split("/"))
        r = {"methode": ech.methode, "url": f"{m.scheme}://{m.netloc}{chemin}",
             "session": ech.session, "statut": ech.statut, "chemin_final": urlsplit(ech.url_finale).path}
        if m.query:
            r["parametres"] = [(k, self.valeur(v, i))
                               for k, v in parse_qsl(m.query, keep_blank_values=True)]
        entetes = {}
        for nom, v in ech.entetes.items():
            if nom == "referer":
                v = v.split("?")[0]
            if nom == "authorization":
                debut, _, jeton = v.partition(" ")
                remplace = self.valeur(jeton, i) if jeton else self.valeur(v, i)
                if remplace in (jeton, v):
                    raise ErreurCintest(
                        tr("{0} uses an Authorization token whose origin cannot be found. Replay is impossible without copying "
                           "this token: ask a developer for help.", m.path))
                entetes[nom] = f"{debut} {remplace}" if jeton else remplace
            elif nom in ENTETES_GARDES or nom.startswith("x-"):
                entetes[nom] = self.valeur(v, i)
        r["entetes"] = entetes
        if ech.champs:
            entetes.pop("content-type", None)
            r["fichiers"] = [self._partie(nom, v, i) for nom, v in ech.champs]
        elif ech.corps:
            donnees = _json(ech.corps) if "json" in ech.type_corps else None
            if donnees is not None:
                r["json"] = self._dans_json(donnees, i)
                entetes.pop("content-type", None)
            elif "x-www-form-urlencoded" in ech.type_corps:
                r["formulaire"] = [(k, self.valeur(v, i))
                                   for k, v in parse_qsl(ech.corps, keep_blank_values=True)]
            else:
                r["corps"] = ech.corps
        return r

    def _partie(self, nom: str, v, i: int) -> tuple:
        """Un champ de formulaire : (nom, fichier, contenu, type)."""
        if not isinstance(v, dict):
            return nom, None, self.valeur(v, i), None
        if v.get("texte") is not None:
            donnees = _json(v["texte"])
            contenu = self.valeur(v["texte"], i) if donnees is None else {"__json__": self._dans_json(donnees, i)}
            return nom, v["fichier"], contenu, v["type"]
        local = next((f for f in sorted((RACINE / "files").rglob("*")) if f.name == v["fichier"]), None)
        if v["fichier"] and not local:
            raise ErreurCintest(tr("attachment \"{0}\" not found in files/", v['fichier']))
        return nom, v["fichier"], {"__fichier__": local.relative_to(RACINE).as_posix() if local else ""}, v["type"]

    def _dans_json(self, o, i, cle=""):
        if isinstance(o, dict):
            return {k: self._dans_json(v, i, k) for k, v in o.items()}
        if isinstance(o, list):
            return [self._dans_json(v, i, cle) for v in o]
        if isinstance(o, str):
            return self.valeur(o, i)
        if isinstance(o, int) and not isinstance(o, bool):
            # Un petit nombre est plus probablement une quantité, sauf dans un champ « id ».
            if abs(o) < 100 and not re.search(r"(^|_)id|Id$|ID$", cle):
                return o
            v = self.valeur(str(o), i)
            return o if v == str(o) else {"__nombre__": v}
        return o


ENTETE = ("\"\"\"Load test generated by Cintest: {nom}, profile {profil}.\n"
    "\n"
    "Do not edit: this file is written again at each run.\n"
    "${{NAME}}   = value read from .env      {{{{name}}}} = value read from a previous response\n"
    "{{{{unique}}}} = different number at each round\n"
    "\"\"\"\n"
    "from cintest.rejeu import UtilisateurCintest, profil\n"
    "\n"
    "# (end in seconds, users, arrivals per second)\n"
    "Profil = profil({paliers!r}, arret_erreurs_pct={arret})\n")

CLASSE = '''

class {classe}(UtilisateurCintest):
    """{nom}"""
    host = {host!r}
    weight = {poids}
    scenario = {nom!r}
    comptes = {comptes!r}      # one account per session
    pause = {pause!r}
    intervalle = {intervalle!r}      # seconds between two starts of the scenario, 0 = no goal
    verifier_certificat = {verifier!r}
    # Once per virtual user
    connexion = {connexion}
    # Repeated during the whole test
    parcours = {parcours}
'''


def convertir(test, resultat, cfg: Config) -> dict:
    """Transforme un test fonctionnel réussi en requêtes rejouables."""
    EXECUTION.update(resultat.execution)
    echanges, avertissements = [], []
    for n, fichier in enumerate(resultat.captures.values()):
        lus, notes = lire_har(fichier, cfg)
        for e in lus:
            e.session = n
        echanges += lus
        avertissements += notes
    echanges.sort(key=lambda e: e.debut)
    if not echanges:
        raise ErreurCintest(tr("{0}: no usable request recorded", test.nom))

    saisies, textes = {}, set()
    for etape in (p.etape for p in test.plan if p.etape.valeur and not getattr(p.etape, "ignoree", False)):
        noms = VARIABLE.findall(etape.valeur)
        for n in noms:
            saisies[variable(n)] = n
        if not noms and "memo." not in etape.valeur:
            textes.add(remplacer_variables(etape.valeur))

    memorisees = {str(v) for v in EXECUTION["memo"].values()}
    conv = Convertisseur(echanges, saisies, textes, EXECUTION["unique"], memorisees)
    requetes = [conv.requete(i) for i in range(len(echanges))]
    sessions, references, connexion, suite = list(resultat.captures), {}, [], []
    par_session = {n: [e for e in resultat.etapes if e.bloc.session == cle and e.debut and not e.verification]
                   for n, cle in enumerate(sessions)}
    for ech, r in zip(echanges, requetes):
        siennes = par_session[ech.session] or resultat.etapes
        etape = next((e for e in reversed(siennes) if e.debut <= ech.debut + 0.005), siennes[0])
        nom = f"{test.nom} | {etape.numero:02d} | {ech.methode} {urlsplit(r['url']).path or '/'}"
        r = {"nom": nom, "etape": etape.numero, **r}
        if ech.extraire:
            r["extraire"] = ech.extraire
        references.setdefault(nom, {
            "scenario": test.nom, "etape": etape.numero, "description": etape.description,
            "requete": re.sub(r"\{\{\w+\}\}", "*", nom.split(" | ")[-1]), "seul_ms": round(ech.duree_ms)})
        (connexion if etape.connexion else suite).append(r)
    if not suite:
        raise ErreurCintest(tr("{0}: the scenario sends no request to the server after the login, so there is nothing to load", test.nom))
    for chemin in sorted(conv.fragiles):
        avertissements.append(tr("{0}: a value is read at a fixed position in the list {1}. Put {{{{unique}}}} in a data shown by "
                                 "this list to target the right row.", test.nom, chemin))
    return {"nom": test.nom, "connexion": connexion, "parcours": suite, "references": references,
            "comptes": [next(p.bloc.compte for p in test.plan if p.bloc.session == cle) for cle in sessions],
            "avertissements": avertissements, "correlations": len(conv.connues), "requetes": len(requetes),
            "ecritures": sum(r["methode"] in ("POST", "PUT", "PATCH", "DELETE") for r in suite)}


def generer(charge, conversions: list[tuple[dict, int]], cfg: Config, destination: Path):
    code = ENTETE.format(nom=charge.nom, profil=charge.profil, paliers=charge.paliers(), arret=charge.arret_erreurs_pct)
    # Débit constant : chaque utilisateur commence un parcours à intervalle régulier.
    intervalle = round(60 * charge.utilisateurs / charge.parcours_par_minute, 2) if charge.parcours_par_minute else 0
    for n, (c, poids) in enumerate(conversions, 1):
        c["classe"] = f"Scenario{n}"
        code += CLASSE.format(
            classe=c["classe"], nom=c["nom"], host=cfg.url, poids=poids, comptes=c["comptes"],
            pause=charge.pause_secondes, intervalle=intervalle, verifier=not cfg.certificat_interne,
            connexion=pprint.pformat(c["connexion"], width=110, sort_dicts=False),
            parcours=pprint.pformat(c["parcours"], width=110, sort_dicts=False))
    destination.write_text(code, encoding="utf-8")
