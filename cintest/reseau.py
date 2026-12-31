"""Requêtes HTTP : capture, masquage des secrets, vérification des codes et détail pour le rapport."""
import base64
import json
import os
import re
import time
from dataclasses import dataclass, field
from datetime import datetime
from http import HTTPStatus
from pathlib import Path
from statistics import median
from urllib.parse import parse_qsl, quote, quote_plus, urlsplit

import yaml

from .i18n import tr
from .diagnostic import ENVIRONNEMENT, INCERTAIN, expliquer_code
from .lecture import ErreurCintest, Source
from .modeles import RACINE, est_secret
from .vocabulaire import traduire_cles

METHODES = ("GET", "POST", "PUT", "PATCH", "DELETE", "HEAD")
ECRITURES = ("POST", "PUT", "PATCH", "DELETE")
ENVOIS = {"document", "xhr", "fetch"}       # le reste (images, styles, scripts...) est seulement compté
CLE_SECRETE = re.compile(r"pass(word|wd|phrase)?|pwd|mdp|mot_?de_?passe|secret|token|jeton|csrf|xsrf|"
                         r"api_?key|authorization|cookie|session_?id|otp", re.I)
JWT = re.compile(r"eyJ[\w-]{8,}\.[\w-]+\.[\w-]*")
CACHE = "******"
TAILLE_MAX = 4000


# ---------- masquage ----------

def _secrets(autres=()) -> list[str]:
    valeurs = {v for k, v in os.environ.items() if est_secret(k)} | set(autres)
    formes = set()
    for v in valeurs:
        if len(v) >= 4:
            formes |= {v, quote(v), quote(v, safe=""), quote_plus(v), json.dumps(v)[1:-1],
                       json.dumps(v, ensure_ascii=False)[1:-1]}
    return sorted(formes, key=len, reverse=True)


def _cacher(texte: str, secrets: list[str]) -> str:
    for s in secrets:
        texte = texte.replace(s, CACHE)
    return JWT.sub(CACHE, texte)


def _cacher_json(o):
    if isinstance(o, dict):
        return {k: CACHE if CLE_SECRETE.search(str(k)) and not isinstance(v, (dict, list)) and v is not None
                else _cacher_json(v) for k, v in o.items()}
    return [_cacher_json(v) for v in o] if isinstance(o, list) else o


def _champs_lisibles(champs: list, secrets: list[str]) -> str:
    def lisible(nom, v):
        if CLE_SECRETE.search(nom):
            return CACHE
        if not isinstance(v, dict):
            return v
        if v.get("texte") is not None:
            return _corps_lisible(v["texte"], v["type"], secrets)
        return tr("[file: {0}, {1} bytes]", v['fichier'], v['taille'])
    return _cacher("\n".join(f"{nom} = {lisible(nom, v)}" for nom, v in champs), secrets)


def _corps_lisible(texte: str, genre: str, secrets: list[str]) -> str:
    if not texte:
        return ""
    if "multipart/form-data" in genre:
        lignes = []
        for m in re.finditer(r'name="([^"]*)"(?:; filename="([^"]*)")?[^\r\n]*\r?\n(.*?)(?=\r?\n--|\Z)', texte, re.S):
            nom, fichier, reste = m.groups()
            if fichier is not None:
                valeur = tr("[file: {0}, content not shown]", fichier)
            else:
                valeur = CACHE if CLE_SECRETE.search(nom) else reste.strip()[:300]
            lignes.append(f"{nom} = {valeur}")
        sortie = "\n".join(lignes) or tr("[form with a file, content not shown]")
    elif "x-www-form-urlencoded" in genre:
        sortie = "\n".join(f"{k} = {CACHE if CLE_SECRETE.search(k) else v}"
                           for k, v in parse_qsl(texte, keep_blank_values=True))
    elif "html" in genre:
        return tr("[HTML page of {0} characters, not shown]", len(texte))
    else:
        try:
            sortie = json.dumps(_cacher_json(json.loads(texte)), ensure_ascii=False, indent=2)
        except ValueError:
            if not re.search(r"json|text|xml|javascript", genre):
                return tr("[content {0}, not shown]", genre or 'binaire')
            sortie = texte
    sortie = _cacher(sortie, secrets)
    return sortie if len(sortie) <= TAILLE_MAX else sortie[:TAILLE_MAX] + tr("\n"
                 "[... rest cut]")


def _url(url: str, secrets: list[str]) -> str:
    base, _, requete = url.partition("?")
    if requete:
        requete = "&".join(f"{k}={CACHE if CLE_SECRETE.search(k) or k in ('code', 'state', 'ticket') else v}"
                           for k, v in parse_qsl(requete, keep_blank_values=True))
    return _cacher(base + (f"?{requete}" if requete else ""), secrets)


# ---------- lecture de la capture (HAR) ----------

@dataclass
class Echange:
    methode: str
    url: str
    chemin: str
    genre: str
    statut: int
    libelle: str
    debut: float
    duree_ms: int
    entetes_envoyes: list = field(default_factory=list)
    envoye: str = ""
    entetes_recus: list = field(default_factory=list)
    recu: str = ""
    erreur: str = ""
    temps: str = ""
    etape: int = 0
    utilisateur: str = ""

    @property
    def en_erreur(self) -> bool:
        return self.statut >= 400 or self.statut <= 0

    @property
    def code(self) -> str:
        return f"{self.statut} {self.libelle}".strip() if self.statut > 0 else tr("no answer")


def libelle_statut(code: int, texte: str = "") -> str:
    """HTTP/2 n'envoie pas de libellé : on le complète."""
    try:
        return texte or HTTPStatus(code).phrase
    except ValueError:
        return texte


def lire_capture(fichier: Path, secrets=()) -> tuple[list[Echange], int]:
    """Renvoie les échanges utiles, secrets masqués, et le nombre de fichiers statiques."""
    if not fichier.exists():
        return [], 0
    secrets, echanges, statiques = _secrets(secrets), [], 0
    for e in json.loads(fichier.read_text(encoding="utf-8"))["log"]["entries"]:
        req, rep = e["request"], e["response"]
        m = urlsplit(req["url"])
        if m.scheme not in ("http", "https"):
            continue
        if e.get("_resourceType", "fetch") not in ENVOIS or req["method"] == "OPTIONS" \
                or m.path.endswith("favicon.ico"):
            statiques += 1
            continue

        def entetes(liste):
            return [(h["name"], CACHE if CLE_SECRETE.search(h["name"]) else _cacher(h["value"], secrets))
                    for h in liste if not h["name"].startswith(":")]

        contenu, post, t = rep.get("content", {}), req.get("postData") or {}, e.get("timings", {})
        texte = contenu.get("text", "")
        if contenu.get("encoding") == "base64":
            texte = base64.b64decode(texte).decode("utf-8", "replace")
        noms = {"dns": "DNS", "connect": tr("connection"), "ssl": "TLS", "send": tr("sending"), "wait": tr("waiting for the server"),
                "receive": tr("receiving")}
        echanges.append(Echange(
            req["method"], _url(req["url"], secrets), _cacher(m.path, secrets), e.get("_resourceType", ""),
            rep["status"], libelle_statut(rep["status"], rep.get("statusText", "")),
            datetime.fromisoformat(e["startedDateTime"].replace("Z", "+00:00")).timestamp(),
            round(max(e["time"], 0)), entetes(req["headers"]),
            _champs_lisibles(post["_champs"], secrets) if "_champs" in post else
            _corps_lisible(post.get("text", ""), post.get("mimeType", ""), secrets) or
            (tr("[form with a file, content not accessible]") if any(
                h["name"].lower() == "content-type" and "multipart" in h["value"] for h in req["headers"]) else ""),
            entetes(rep["headers"]), _corps_lisible(texte, contenu.get("mimeType", ""), secrets),
            _cacher(rep.get("_failureText") or "", secrets),
            ", ".join(f"{n} {t[k]:.0f} ms" for k, n in noms.items() if t.get(k, -1) >= 0)))
    return echanges, statiques


# Le navigateur ne donne pas toujours le contenu envoyé (pièces jointes, Firefox) : la page nous le transmet.
SCRIPT_FORMULAIRES = """(() => {
  if (window.__cintest_reseau) return;
  window.__cintest_reseau = true;
  const URLENCODE = 'application/x-www-form-urlencoded';
  const noter = (methode, url, corps, genre) => {
    try {
      if (!corps || !window.__cintest_formulaire) return;
      methode = methode.toUpperCase(); url = new URL(url, location.href).href.split('#')[0];
      const emettre = (champs, texte, type) => window.__cintest_formulaire(methode, url, champs, texte, type);
      if (typeof corps === 'string') return emettre(null, corps, genre || 'text/plain');
      if (corps instanceof URLSearchParams) return emettre(null, corps.toString(), URLENCODE);
      if (corps instanceof Blob) return /json|text|urlencoded/.test(corps.type) && corps.text().then(t => emettre(null, t, corps.type));
      if (!(corps instanceof FormData)) return;
      const champs = [...corps], lisible = v => v instanceof Blob && /json|^text/.test(v.type) && v.size < 100000;
      const decrire = (k, v, texte) => [k, v instanceof Blob
        ? {fichier: v.name || 'blob', type: v.type, taille: v.size, texte: texte} : v];
      if (champs.some(([, v]) => lisible(v)))
        Promise.all(champs.map(async ([k, v]) => decrire(k, v, lisible(v) ? await v.text() : null))).then(l => emettre(l, '', ''));
      else emettre(champs.map(([k, v]) => decrire(k, v, null)), '', '');
    } catch (e) {}
  };
  const envoyer = window.fetch;
  window.fetch = function (r, o) {
    try {
      if (o && o.body) noter(o.method || (r && r.method) || 'GET', r && r.url || String(r), o.body, new Headers(o.headers).get('content-type'));
      else if (r instanceof Request && !/GET|HEAD/.test(r.method)) {
        const {method, url} = r, type = r.headers.get('content-type') || '';
        if (!type.includes('multipart')) r.clone().text().then(t => noter(method, url, t, type));
      }
    } catch (e) {}
    return envoyer.apply(this, arguments);
  };
  const X = XMLHttpRequest.prototype, ouvrir = X.open, emettre = X.send, entete = X.setRequestHeader;
  X.open = function (m, u) { this.__cintest = [m, u, '']; return ouvrir.apply(this, arguments); };
  X.setRequestHeader = function (n, v) { if (this.__cintest && /^content-type$/i.test(n)) this.__cintest[2] = v; return entete.apply(this, arguments); };
  X.send = function (c) { if (this.__cintest) noter(this.__cintest[0], this.__cintest[1], c, this.__cintest[2]); return emettre.apply(this, arguments); };
  const formulaire = (f, b) => {
    try {
      const d = new FormData(f, b), methode = b && b.getAttribute('formmethod') || f.method;
      if (/post/i.test(methode)) noter('POST', b && b.getAttribute('formaction') || f.getAttribute('action') || location.href,
        f.enctype === 'multipart/form-data' ? d : new URLSearchParams([...d].map(([k, v]) => [k, v instanceof Blob ? v.name : v])));
    } catch (e) {}
  };
  addEventListener('submit', e => { if (!e.defaultPrevented) formulaire(e.target, e.submitter); });
  const soumettre = HTMLFormElement.prototype.submit;
  HTMLFormElement.prototype.submit = function () { formulaire(this); return soumettre.apply(this); };
})()"""


def completer_capture(fichier: Path, formulaires: list):
    """Ajoute à la capture les contenus vus par la page, dans l'ordre d'envoi."""
    if not formulaires or not fichier.exists():
        return
    har, restants = json.loads(fichier.read_text(encoding="utf-8")), list(formulaires)
    for e in har["log"]["entries"]:
        req = e["request"]
        vu = next((f for f in restants if f[0] == req["method"] and f[1] == req["url"]), None)
        if not vu:
            continue
        restants.remove(vu)
        if (req.get("postData") or {}).get("text"):
            continue
        genre = next((h["value"] for h in req["headers"] if h["name"].lower() == "content-type"), "")
        req["postData"] = {"mimeType": "multipart/form-data", "text": "", "_champs": vu[2]} if vu[2] else \
            {"mimeType": genre or vu[4], "text": vu[3]}
    fichier.write_text(json.dumps(har), encoding="utf-8")


# ---------- requêtes observées pendant l'enregistrement ----------

def generaliser(chemin: str) -> str:
    """/api/orders/42 -> /api/orders/*"""
    def variable(s):
        return bool(re.fullmatch(r"\d+|[0-9a-f]{8}-[0-9a-f-]{27}|[0-9a-f]{16,}", s, re.I))
    return "/".join("*" if variable(s) else s for s in chemin.split("/")) or "/"


def _champs(corps: str) -> list[str]:
    """Noms des champs seulement : les valeurs tapées ne sont pas conservées."""
    try:
        o = json.loads(corps)
        o = o[0] if isinstance(o, list) and o else o
        return list(o) if isinstance(o, dict) else []
    except ValueError:
        return re.findall(r"(?m)^([\w.\[\]-]+) = ", corps)


def lire_requetes(page: str) -> list[dict]:
    fichier = RACINE / "requests" / f"{page}.yaml"
    if not fichier.exists():
        return []
    src = Source(fichier)
    liste = src.contenu or []
    if not isinstance(liste, list) or not all(
            isinstance(r, dict) and {"methode", "chemin", "statut"} <= set(r) for r in liste):
        raise ErreurCintest(tr("requests/{0}.yaml is damaged: delete it and record the page again", page))
    return liste


ARRIERE_PLAN = "background"


def _declencheurs(echanges: list, moments: list[tuple]) -> list[str]:
    """Action qui précède chaque requête. "" = ouverture de la page. Une requête envoyée à intervalle régulier,
    comme un compteur de notifications, n'appartient à aucune action."""
    def precedent(e):
        return next((i for i in range(len(moments) - 1, -1, -1) if moments[i][0] <= e.debut + 0.005), -1)

    reponse, par_cle = [], {}
    for e in echanges:
        # L'heure du navigateur et celle de la capture diffèrent de quelques millisecondes.
        i = precedent(e)
        reponse.append(moments[i][1] if i >= 0 else "")
        par_cle.setdefault((e.methode, generaliser(e.chemin)), []).append((e.debut, i))
    for i, e in enumerate(echanges):
        siennes = sorted(par_cle[(e.methode, generaliser(e.chemin))])
        ecarts = [b[0] - a[0] for a, b in zip(siennes, siennes[1:])]
        if e.methode != "GET" or len(ecarts) < 3:
            continue
        rythme = median(ecarts)
        regulier = min(ecarts) > 0.5 and max(ecarts) - min(ecarts) < 0.15 * max(ecarts)
        # Sur un ordinateur lent, le rythme varie. Preuve de plus demandée : la requête repart sans nouvelle action.
        repart = len({x[1] for x in siennes}) < len(siennes)
        presque = rythme > 0.5 and sum(abs(x - rythme) for x in ecarts) / len(ecarts) < 0.25 * rythme
        if regulier or repart and presque:
            reponse[i] = ARRIERE_PLAN
    return reponse


def enregistrer_requetes(page: str, har: Path, domaines: set[str], motdepasse=(), depuis: float = 0, moments=()) -> int:
    """Écrit requests/<page>.yaml. Une requête déjà connue est mise à jour.

    moments : (heure, élément) de chaque action, pour savoir laquelle a déclenché la requête.
    """
    echanges, _ = lire_capture(har, motdepasse)
    connexion = set() if page == "login" else {(r["methode"], r["chemin"]) for r in lire_requetes("login")}
    connues = {(r["methode"], r["chemin"]): r for r in lire_requetes(page)}
    vus = set()
    for e, action in zip(echanges, _declencheurs(echanges, list(moments))):
        cle = (e.methode, generaliser(e.chemin))
        if urlsplit(e.url).hostname not in domaines or cle in connexion and not action or e.statut <= 0 or e.debut < depuis:
            continue
        declencheurs = dict((connues.get(cle) or {}).get("declencheurs") or {})
        if (cle, action) not in vus:        # un nouvel enregistrement remplace les codes vus avant pour cette action
            declencheurs[action] = []
        vus.add((cle, action))
        if e.statut not in declencheurs[action]:
            declencheurs[action].append(e.statut)
        if cle not in connues:
            connues[cle] = {}
        connues[cle] = {k: v for k, v in {
            "methode": cle[0], "chemin": cle[1], "statut": e.statut, "reponse": e.code, "type": e.genre,
            "duree_ms": e.duree_ms, "champs_envoyes": _champs(e.envoye), "champs_recus": _champs(e.recu),
            "declencheurs": declencheurs}.items()
            if v not in ([], "")}
    if not connues:
        return 0
    fichier = RACINE / "requests" / f"{page}.yaml"
    fichier.parent.mkdir(exist_ok=True)
    fichier.write_text(tr("# GENERATED BY CINTEST : requests seen during the recording, without the typed values.\n")
                       + yaml.safe_dump([traduire_cles(r, "requests") for r in connues.values()], allow_unicode=True, sort_keys=False, width=110),
                       encoding="utf-8")
    return len(connues)


def verifications_proposees(page: str) -> tuple[set, set]:
    """(à activer, à proposer en commentaire), sous la forme (méthode, chemin) : une écriture prouve plus qu'une lecture."""
    requetes = lire_requetes(page)
    bonnes = [r for r in requetes if r["statut"] < 400]
    actives = [r for r in bonnes if r["methode"] in ECRITURES]
    if not actives:
        # Une lecture prouve quelque chose seulement si une action l'a déclenchée.
        actives = [r for r in bonnes if r.get("type") != "document"
                   and ("declencheurs" not in r or set(r["declencheurs"]) - {"", ARRIERE_PLAN})][-1:]
    return {(r["methode"], r["chemin"]) for r in actives}, {(r["methode"], r["chemin"]) for r in bonnes if r not in actives}


# ---------- vérifications pendant le test ----------

class EchecHttp(AssertionError):
    def __init__(self, message: str, origine: str, recu: str = "", constat: bool = True):
        super().__init__(message)
        self.origine, self.recu = origine, recu
        self.constat = constat              # l'application a bien répondu, mais pas comme prévu


def correspond(modele: str, url: str) -> bool:
    """« * » remplace une partie variable : /api/orders/*"""
    m = urlsplit(url)
    adresse = f"{m.scheme}://{m.netloc}{m.path}" if modele.startswith("http") else m.path
    motif = "[^/]+".join(re.escape(x) for x in modele.split("?")[0].rstrip("/").split("*"))
    return re.fullmatch(motif, adresse.rstrip("/")) is not None


def code_accepte(attendu: str, code: int) -> bool:
    return any(re.fullmatch(c.strip().lower().replace("x", r"\d"), str(code)) for c in attendu.split("|"))


@dataclass
class Vue:
    requete: object
    methode: str
    url: str
    genre: str
    reponse: object = None
    echec: str = ""
    bloc: object = None         # scénario pendant lequel la requête est partie


class Fenetres:
    """Répond aux fenêtres « Voulez-vous supprimer ? » du navigateur, comme le scénario le demande."""

    def __init__(self, contexte):
        self.libres = False             # pendant l'enregistrement, c'est la personne qui répond
        self.prevues: list[str] = []
        self.repondues, self.refusees = 0, []
        contexte.on("dialog", self._ouverte)

    def prevoir(self, etape, suivantes: list):
        """Une réponse s'écrit juste après l'action qui ouvre la fenêtre."""
        if getattr(etape, "action", "") == "answer":
            return
        self.prevues, self.repondues = [], 0
        for e in suivantes:
            if getattr(e, "action", "") != "answer":
                break
            self.prevues.append(e.etat)

    def _ouverte(self, d):
        if self.libres:
            return
        if d.type in ("confirm", "prompt"):
            if self.prevues:
                reponse = self.prevues.pop(0)
                self.repondues += 1
            else:
                reponse = "no"
                self.refusees.append(" ".join(d.message.split())[:150])
            if reponse == "no":
                return d.dismiss()
        d.accept(d.default_value if d.type == "prompt" else None)     # simple message, ou page que l'on quitte

    def verifier(self, page, delai_s) -> str:
        fin = time.time() + delai_s
        while not self.repondues and time.time() < fin:
            page.wait_for_timeout(50)
        if not self.repondues:
            raise EchecHttp(tr("No confirmation window opened after the previous action."), INCERTAIN)
        self.repondues -= 1
        return ""


class Reseau:
    """Suit en direct les requêtes du navigateur."""

    def __init__(self, contexte):
        self.vues: list[Vue] = []
        self.bloc: object = None        # numéro du scénario en cours, ou « login »
        self.actions: list[tuple] = []  # (heure, élément) de chaque action jouée
        self.avec_connexion = False     # un scénario sans action vérifie sa propre connexion
        self.fenetres = Fenetres(contexte)
        contexte.on("request", self._partie)
        contexte.on("response", self._recue)
        contexte.on("requestfailed", self._echouee)

    def _partie(self, r):
        if r.resource_type in ENVOIS and r.method != "OPTIONS":
            self.vues.append(Vue(r, r.method, r.url, r.resource_type, bloc=self.bloc))

    def _trouver(self, requete):
        return next((v for v in reversed(self.vues) if v.requete == requete), None)

    def _recue(self, rep):
        v = self._trouver(rep.request)
        if v:
            v.reponse = rep

    def _echouee(self, r):
        v = self._trouver(r)
        if v and not v.reponse:
            v.echec = r.failure or tr("failure")

    def scenario(self) -> list[Vue]:
        return [v for v in self.vues if v.bloc == self.bloc or self.avec_connexion and v.bloc == "login"]

    def declencheur(self, v: Vue) -> str:
        t = v.requete.timing["startTime"] / 1000
        return next((a for d, a in reversed(self.actions) if d <= t + 0.005), "")

    def calme(self, page, delai_s: float = 3, repos_s: float = 0.4):
        """Attend que toutes les réponses soient arrivées et qu'aucune requête ne parte pendant un court repos."""
        fin, vues, depuis = time.time() + delai_s, -1, time.time()
        while time.time() < fin and not page.is_closed():
            if len(self.vues) != vues or any(not (v.reponse or v.echec) for v in self.vues):
                vues, depuis = len(self.vues), time.time()
            elif time.time() - depuis >= repos_s:
                return
            page.wait_for_timeout(50)

    def attendre(self, page, methode: str, chemin: str, delai_s: int) -> list[Vue]:
        """Attend que les requêtes demandées soient parties et aient toutes leur réponse."""
        fin = time.time() + delai_s
        while True:
            vues = [v for v in self.scenario() if v.methode == methode and correspond(chemin, v.url)]
            if (vues and all(v.reponse or v.echec for v in vues)) or time.time() > fin:
                break
            page.wait_for_timeout(100)
        if not vues:
            autres = list(dict.fromkeys(f"{v.methode} {generaliser(urlsplit(v.url).path)}" for v in self.scenario()))
            raise EchecHttp(
                tr("No request {0} {1} was sent: the action sent nothing to the server (incomplete form, inactive "
                   "button, or wrong path in the test). Requests seen: {2}.", methode, chemin, ', '.join(autres[-8:]) or tr('none')), INCERTAIN)
        for v in vues:
            if not v.reponse:
                if v.echec:
                    raise EchecHttp(tr("{0} {1} did not complete: {2}.", methode, chemin, v.echec), ENVIRONNEMENT)
                raise EchecHttp(tr("The server did not answer {0} {1} in time. It may be overloaded.", methode, chemin), INCERTAIN, constat=False)
        return vues

    def verifier_statut(self, page, methode, chemin, attendu, delai_s, action="") -> str:
        vues = self.attendre(page, methode, chemin, delai_s)
        siennes = [v for v in vues if self.declencheur(v) == action] if action else vues
        remarque = "" if siennes else tr(" (triggered by another action than during the recording)")
        vues = siennes or vues
        codes = [v.reponse.status for v in vues]
        mauvais = [c for c in codes if not code_accepte(attendu, c)]
        if mauvais:
            code = mauvais[0]
            combien = tr(" ({0} times out of {1})", len(mauvais), len(codes)) if len(codes) > 1 else ""
            explication, origine = expliquer_code(code)
            raise EchecHttp(tr("{0} {1} answered {2} {3}{4} instead of {5}. {6}", methode, chemin, code, libelle_statut(code), combien, attendu, explication), origine,
                            f"{code} {libelle_statut(code)}")
        return ", ".join(f"{c} {libelle_statut(c)}" + (f" x {codes.count(c)}" if codes.count(c) > 1 else "")
                         for c in dict.fromkeys(codes)) + remarque

    def verifier_contenu(self, page, methode, chemin, texte, delai_s) -> str:
        vues = self.attendre(page, methode, chemin, delai_s)
        corps = vues[-1].reponse.text()
        try:
            corps += "\n" + json.dumps(json.loads(corps), ensure_ascii=False)   # \u00e9 -> é
        except ValueError:
            pass
        if texte not in corps:
            raise EchecHttp(tr("The response of {0} {1} does not contain \"{2}\".", methode, chemin, texte), INCERTAIN)
        return f"{vues[-1].reponse.status} {libelle_statut(vues[-1].reponse.status)}"

    def lire_champ(self, page, methode, chemin, champ, delai_s):
        """Lit « id » ou « data.order.id » dans la dernière réponse JSON."""
        reponse = self.attendre(page, methode, chemin, delai_s)[-1].reponse
        try:
            valeur = json.loads(reponse.text())
        except ValueError:
            raise EchecHttp(tr("The response of {0} {1} is not JSON: \"{2}\" cannot be read in it.", methode, chemin, champ), INCERTAIN, f"{reponse.status} {libelle_statut(reponse.status)}")
        for cle in champ.split("."):
            try:
                valeur = valeur[int(cle)] if isinstance(valeur, list) else valeur[cle]
            except (KeyError, IndexError, ValueError, TypeError):
                presents = ", ".join(valeur) if isinstance(valeur, dict) else tr("none")
                raise EchecHttp(tr("The response of {0} {1} does not contain \"{2}\". Fields present: {3}.", methode, chemin, champ, presents), INCERTAIN,
                                f"{reponse.status} {libelle_statut(reponse.status)}")
        if isinstance(valeur, (dict, list)) or valeur is None:
            raise EchecHttp(tr("\"{0}\" does not contain a simple value.", champ), INCERTAIN)
        return valeur

    def verifier_sans_erreur(self, page, delai_s) -> str:
        fin = time.time() + delai_s
        while any(not (v.reponse or v.echec) for v in self.scenario()) and time.time() < fin:
            page.wait_for_timeout(100)
        mauvais = [(v, v.reponse.status) for v in self.scenario() if v.reponse and v.reponse.status >= 400]
        if mauvais:
            v, code = mauvais[0]
            explication, origine = expliquer_code(code)
            raise EchecHttp(tr("{0} request(s) in error, including {1} {2}: {3} {4}. {5}", len(mauvais), v.methode, urlsplit(v.url).path, code, libelle_statut(code), explication), origine,
                            f"{code} {libelle_statut(code)}")
        return tr("{0} request(s) without error", len(self.scenario()))
