"""Assemble scénario + pages + données + utilisateur en tests exécutables."""
import re
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Literal, Optional, Union

from pydantic import BaseModel, ConfigDict, Field

from .i18n import guillemets, tr
from .lecture import ErreurCintest, Source, suggestion
from .modeles import (RACINE, VARIABLE, Config, Performance, est_secret, nom_secret, remplacer_variables,
                      valeur_lisible)
from . import calculs, jeux as fichiers_jeux
from .pages import ETATS, PageDecrite, appel_de, lire_listes, synchroniser_catalogue
from .reseau import METHODES

APPEL = re.compile(r"\s*(\w+)\s*\(\s*(.*?)\s*\)\s*(?:[xX×]\s*(\d+)\s*)?")
SYNONYMES = {"buttons": "button", "links": "link", "fields": "field", "input": "field", "textbox": "field",
             "list": "dropdown", "select": "dropdown", "options": "option", "texts": "text", "files": "file"}
# action -> forme attendue
FORMES = {
    "goto": ("page",),
    "click_row": ("type", "name", "data"),
    "click": ("type", "name"), "check": ("type", "name"), "uncheck": ("type", "name"),
    "press_enter": ("type", "name"), "answer": ("answer",),
    "see": ("type", "name"), "dont_see": ("type", "name"),
    "fill": ("type", "name", "data"), "select": ("type", "name", "data"),
    "upload": ("type", "name", "data"),
    "select_option": ("data",), "click_text": ("data",),
    "verify": ("type", "name", "data"), "verify_calculation": ("type", "name", "calculation"),
    "verify_count": ("type", "name", "data"), "verify_state": ("type", "name", "state"),
    "see_text": ("data",), "dont_see_text": ("data",), "url_contains": ("data",),
    "status": ("method", "path", "code"), "response_contains": ("method", "path", "data"),
    "no_http_error": (),
    "remember": ("method", "path", "field", "variable"), "remember_text": ("type", "name", "variable")}
VERIFICATIONS = {"see", "dont_see", "see_text", "dont_see_text", "url_contains", "status",
                 "response_contains", "no_http_error", "verify", "verify_calculation", "verify_count", "verify_state"}
NOTES: dict[str, None] = {}             # remarques affichées après la relecture des tests
REPETITIONS_MAX = 1000


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Compte(Strict):
    description: str = ""
    username: str
    password: str


class Scenario(Strict):
    nom: str = Field(pattern=r"^[a-z0-9_]+$")
    description: str = ""
    reference: str = ""                 # numéro du cas de test, exemple : TC-001
    exigences: list[str] = []           # tickets Jira couverts, exemple : [SHOP-12]
    priorite: Literal["critical", "high", "medium", "low"] = "medium"
    cle_jira: str = Field("", pattern=r"^([A-Z][A-Z0-9_]*-\d+)?$")    # test déjà créé dans Jira
    prerequis: str = ""
    utilisateur: Union[str, list[str]]
    connexion: bool = True
    pages: list[str] = []
    donnees: Union[str, list[str], None] = None
    jeux: list[str] = []
    etapes: list[Any] = []              # vide = on vérifie seulement la connexion
    resultat_attendu: list[Any] = []    # vide = simple observation, sans verdict
    performance: Optional[Performance] = None


def derouler(etapes: list, chemin: tuple, niveau: int = 0) -> list[tuple[tuple, str, int, str]]:
    """Étapes écrites les unes dans les autres -> (position dans le fichier, texte, niveau, action au-dessus)."""
    lignes = []
    for i, e in enumerate(etapes):
        ici = (*chemin, i)
        for texte, sous in e.items() if isinstance(e, dict) else [(e, None)]:
            place = (*ici, texte) if isinstance(e, dict) else ici
            if not isinstance(texte, str):
                raise EtapeIllisible(place, tr("\"{0}\" is not a step. Write action(argument, ...)", texte))
            if isinstance(e, dict) and "(" not in texte:
                raise EtapeIllisible(place, tr("badly written step: use action(argument, ...)"))
            if isinstance(sous, str):
                raise EtapeIllisible(place, tr("after \":\", go to a new line, shift to the right and start with \"-\""))
            if sous is not None and not isinstance(sous, list):
                raise EtapeIllisible(place, tr("under this step, each line must start with \"-\""))
            m = APPEL.fullmatch(texte)
            fois = int(m.group(3) or 1) if m and sous else 1        # « x 3 » répète l'étape avec tout son contenu
            if fois * len(sous or []) > REPETITIONS_MAX:
                raise EtapeIllisible(place, tr("too many repeated steps: {0} at most", REPETITIONS_MAX))
            seule = re.sub(r"\s*[xX×]\s*\d+\s*$", "", texte) if fois > 1 else texte
            contenu = [(p, t, n, parent or seule) for p, t, n, parent in derouler(sous or [], place, niveau + 1)]
            lignes += [(place, seule, niveau, ""), *contenu] * fois
    return lignes


class DonneeVide(ErreurCintest):
    """Une valeur est encore à écrire dans data/."""


class DonneeIgnoree(ErreurCintest):
    """Une vérification utilise une donnée volontairement ignorée."""


class EtapeIllisible(ErreurCintest):
    def __init__(self, place: tuple, message: str):
        super().__init__(message)
        self.place = place


@dataclass
class EtapePage:
    """Une étape comme fill(field, email, email) x 2."""
    action: str
    texte: str                          # affiché, sans la donnée
    page: str = ""
    attribut: str = ""
    selecteur: str = ""                 # « pages/x.py, ligne 12 »
    libelle: str = ""
    chemin: str = ""
    valeur: str = ""
    fichiers: list[str] = field(default_factory=list)
    fois: int = 1
    http: tuple = ()                    # (méthode, chemin, code)
    champ: str = ""                     # champ de la réponse à mémoriser
    variable: str = ""
    ignoree: bool = False               # donnée laissée vide
    calcul: Optional[calculs.Calcul] = None
    cible: str = ""                     # sélecteur, pour reconnaître un test modifié
    etat: str = ""
    profondeur: int = 0                 # nombre d'actions au-dessus, dans le scénario
    declencheur: str = ""               # élément dont l'action doit provoquer cette requête

    def description(self) -> str:
        return self.texte

    @property
    def verification(self) -> bool:
        return self.action in VERIFICATIONS

    @property
    def passive(self) -> bool:
        """Étape qui observe sans agir sur l'application."""
        return self.verification or self.action.startswith("remember") or self.action == "answer"

    @property
    def secret(self) -> bool:
        return any(est_secret(n) for n in VARIABLE.findall(self.valeur)) or \
            est_secret(self.attribut) or nom_secret(self.attribut)

    def donnee_affichee(self) -> str:
        if not self.valeur:
            return ""
        return "******" if self.secret else remplacer_variables(self.valeur)

    def attendu(self) -> str:
        precision = ("******" if self.secret else valeur_lisible(self.valeur)) or self.libelle
        return self.texte + (f": {guillemets(precision)}" if precision else "")


@dataclass
class Bloc:
    """Les étapes d'un scénario dans le plan : le test lui-même, ou un scénario qu'il appelle."""
    numero: int
    nom: str
    description: str
    utilisateur: str
    compte: tuple[str, str]
    jeu: str
    connexion: list                     # vide = pas de connexion
    principal: bool = False
    niveau: int = 0
    actif: bool = True                  # contient au moins une action

    @property
    def session(self) -> tuple:
        """Même compte = même session de navigateur."""
        return self.compte if self.connexion else (tr("not logged in"), self.numero)


@dataclass
class Pas:
    etape: object
    bloc: Bloc
    connexion: bool = False
    attendu: bool = False               # vient de expected : l'ordre ne compte pas


@dataclass
class Test:
    nom: str
    description: str
    plan: list[Pas]
    performance: Optional[Performance]
    utilisateur: str
    compte: tuple[str, str]
    origine: str
    jeu: str = ""
    attendus: list[str] = field(default_factory=list)
    observation: bool = False
    reference: str = ""
    exigences: list[str] = field(default_factory=list)
    priorite: str = "medium"
    prerequis: str = ""
    cle_jira: str = ""

    @property
    def connexion(self) -> list:
        return [p.etape for p in self.plan if p.connexion]

    @property
    def etapes(self) -> list:
        return [p.etape for p in self.plan if not p.connexion]

    @property
    def appels(self) -> list[Bloc]:
        """Scénarios appelés, dans l'ordre."""
        return list({p.bloc.numero: p.bloc for p in self.plan if not p.bloc.principal}.values())

    @property
    def comptes(self) -> set:
        return {p.bloc.compte for p in self.plan if p.connexion}


def ajouter_connexions(pas: list[Pas], principal: Bloc) -> list[Pas]:
    """Chaque utilisateur se connecte une fois, juste avant sa première étape."""
    plan, ouvertes = [], set()
    for p in pas or [Pas(None, principal)]:
        if p.bloc.session not in ouvertes:
            ouvertes.add(p.bloc.session)
            plan += [Pas(e, p.bloc, True) for e in p.bloc.connexion]
        if p.etape is not None:
            plan.append(p)
    return plan


def charger_comptes() -> dict[str, tuple[str, str]]:
    fichier = RACINE / "users.yaml"
    if not fichier.exists():
        return {}
    src, comptes = Source(fichier), {}
    for role, brut in (src.contenu or {}).items():
        try:
            c = Compte.model_validate(brut)
        except ValueError:
            src.lever(src.ligne(role), tr("\"{0}\" expects username and password", role))
        for champ in ("username", "password"):
            if not VARIABLE.fullmatch(getattr(c, champ)):
                # La ligne n'est pas recopiée : elle peut contenir un vrai mot de passe.
                raise ErreurCintest(tr("{0}, line {1}: for \"{2}\", write ${{NAME_OF_VARIABLE}} and put the real value in .env", src.nom, src.ligne(role, champ), champ))
        a, b = c.username[2:-1], c.password[2:-1]
        if not est_secret(b):
            src.lever(src.ligne(role, "password"), tr("the variable {0} must contain PASSWORD, SECRET or TOKEN in its name, so that it is masked in the "
                                                      "reports", b))
        comptes[role] = (a, b)
    return comptes


def _lire_jeux(nom: str) -> dict[str, dict]:
    """Un fichier contient un ou plusieurs jeux ; le scénario est joué une fois par jeu."""
    fichier = RACINE / "data" / f"{nom}.yaml"
    if not fichier.exists():
        raise ErreurCintest(tr("data/{0}.yaml does not exist. ", nom)
                            + suggestion(nom, [f.stem for f in fichier.parent.glob('*.yaml')]))
    src = Source(fichier)
    if not isinstance(src.contenu, dict):
        src.lever(1, tr("add a data set, for example \"set_1:\" then the values shifted by 2 spaces"))
    jeux = {}
    for jeu, valeurs in src.contenu.items():
        if not re.fullmatch(r"\w+", str(jeu)):
            src.lever(src.ligne(jeu), tr("the set name \"{0}\" must contain neither a space nor a sign", jeu))
        if not isinstance(valeurs, dict):
            src.lever(src.ligne(jeu), tr("\"{0}\" must be a set: shift its values by 2 spaces below it", jeu))
        jeux[str(jeu)] = {}
        for cle, v in valeurs.items():
            if isinstance(v, list) and v and all(isinstance(x, str) for x in v):
                pass
            elif isinstance(v, bool) or not isinstance(v, (str, int, float, date, type(None))):
                src.lever(src.ligne(jeu, cle), tr("put the value of \"{0}\" between quotes", cle))
            else:
                v = None if v is None else str(v)
            jeux[str(jeu)][str(cle)] = v
    return jeux


def charger_donnees(noms: Union[str, list[str], None]) -> dict[str, dict]:
    """Réunit plusieurs fichiers : même nom de jeu ensemble, un jeu unique sert à tous."""
    noms = [noms] if isinstance(noms, str) else noms or []
    lus = {n: _lire_jeux(n) for n in noms}
    if not lus:
        return {"": {}}
    multiples = {n: j for n, j in lus.items() if len(j) > 1}
    if len({frozenset(j) for j in multiples.values()}) > 1:
        raise ErreurCintest(tr("{0} must have the same set names to be used together", tr(' and ').join(f'data/{n}.yaml' for n in multiples)))
    cles = list(next(iter((multiples or lus).values())))
    resultat = {}
    for jeu in cles:
        fusion, origine = {}, {}
        for n, jeux in lus.items():
            for cle, v in (jeux[jeu] if len(jeux) > 1 else next(iter(jeux.values()))).items():
                if cle in fusion:
                    raise ErreurCintest(tr("the data \"{0}\" exists in data/{1}.yaml and data/{2}.yaml. Rename one of the two.", cle, origine[cle], n))
                fusion[cle], origine[cle] = v, n
        resultat[jeu] = fusion
    return resultat


def compiler(texte: str, pages: dict[str, PageDecrite], importees: list[str], donnees: dict,
             url: str = "", memos: Optional[set] = None) -> EtapePage:
    m = APPEL.fullmatch(texte)
    if not m:
        conseil = tr("A parenthesis is missing.") if texte.count("(") != texte.count(")") else \
            tr("Write action(argument, ...), or action(argument, ...) x 3 to repeat.")
        raise ErreurCintest(tr("syntax error in \"{0}\". {1}", texte, conseil))
    action, fois = m.group(1), int(m.group(3) or 1)
    args = [a.strip() for a in m.group(2).split(",")] if m.group(2) else []
    if action not in FORMES:
        raise ErreurCintest(tr("unknown action \"{0}\". {1}", action, suggestion(action, FORMES)))
    forme = FORMES[action]
    if len(args) != len(forme) or not all(args):
        raise ErreurCintest(tr("\"{0}\" is written {1}({2})", action, action, ', '.join(map(tr, forme))))
    if not 1 <= fois <= REPETITIONS_MAX:
        raise ErreurCintest(tr("the number of repetitions must be between 1 and {0}", REPETITIONS_MAX))
    recu = dict(zip(forme, args))
    visibles = [a for f, a in recu.items() if f != "data"] or args
    memos = set() if memos is None else memos
    etape = EtapePage(action, "", fois=fois)
    if "method" in recu:
        methode, chemin = recu["method"].upper(), recu["path"]
        if methode not in METHODES:
            raise ErreurCintest(tr("unknown HTTP method \"{0}\". {1}", recu['method'], suggestion(methode, METHODES)))
        if not chemin.startswith(("/", "http://", "https://")):
            raise ErreurCintest(tr("the path \"{0}\" must start with /, example: /api/orders", chemin))
        code = recu.get("code", "")
        if code in donnees:         # code différent selon le jeu de données
            code = donnees[code] or ""
        code = re.sub(r"^(\d{3}) [A-Za-z ]+$", r"\1", code)
        if "code" in recu and not re.fullmatch(r"[1-5](\d\d|[xX]{2})(\s*\|\s*[1-5](\d\d|[xX]{2}))*", code):
            raise ErreurCintest(tr("incorrect HTTP code \"{0}\". Examples: 201, 2xx, 200|201, or the name of a data", recu['code']))
        etape.http = (methode, chemin, code)
        visibles = [methode, chemin, *([code] if code else args[2:] if "variable" in recu else [])]
    if "page" in recu:
        nom = recu["page"] if recu["page"] in pages else recu["page"].removeprefix("page_")
        if nom not in pages:
            raise ErreurCintest(tr("unknown page \"{0}\". {1}", nom, suggestion(nom, pages)))
        if not pages[nom].chemin:
            raise ErreurCintest(tr("complete \"path\" in pages/{0}.py to use goto({1})", nom, nom))
        etape.page, etape.chemin = nom, pages[nom].chemin
        visibles = [url + "/" + etape.chemin.lstrip("/")]
    if "name" in recu:
        attribut = f"{SYNONYMES.get(recu['type'], recu['type'])}_{recu['name']}"
        trouvees = [p for p in importees if attribut in pages[p].elements]
        if not trouvees:
            tous = {f"{e.type}, {e.nom}" for p in importees for e in pages[p].elements.values()}
            ou = tr("the page {0}", ', '.join(importees)) if importees else tr("\"pages\", which is empty")
            raise ErreurCintest(tr("\"{0}, {1}\" does not exist in {2}. {3}", recu['type'], recu['name'], ou, suggestion(recu['type'] + ', ' + recu['name'], tous)))
        if len(trouvees) > 1:
            raise ErreurCintest(tr("\"{0}\" exists in {1}. Rename it in one of the pages.", attribut, tr(' and ').join(trouvees)))
        element = pages[trouvees[0]].elements[attribut]
        etape.page, etape.attribut, etape.libelle = trouvees[0], attribut, element.libelle
        etape.cible = element.selecteur
        etape.selecteur = tr("pages/{0}.py, line {1}", trouvees[0], element.ligne)
    if "variable" in recu:
        if not re.fullmatch(r"\w+", recu["variable"]):
            raise ErreurCintest(tr("\"{0}\": use only letters, digits and _", recu['variable']))
        etape.champ, etape.variable = recu.get("field", ""), recu["variable"]
        memos.add(etape.variable)
    if "state" in recu:
        if recu["state"] not in ETATS:
            raise ErreurCintest(tr("unknown state \"{0}\". Possible: {1}", recu['state'], ', '.join(ETATS)))
        etape.etat = recu["state"]
    if "answer" in recu:
        if recu["answer"] not in ("yes", "no"):
            raise ErreurCintest(tr("write answer(yes) or answer(no)"))
        etape.etat = recu["answer"]
    if "calculation" in recu:
        etape.calcul = calculs.trouver(recu["calculation"], importees, pages, donnees, memos)
    if "data" in recu:
        cle = recu["data"]
        if cle.startswith("<"):
            raise ErreurCintest(tr("replace \"{0}\" with the name of a data. Available: {1}", cle, ' / '.join(sorted(donnees)) or tr('none')))
        if cle not in donnees:
            raise ErreurCintest(tr("unknown data \"{0}\". {1}", cle, suggestion(cle, donnees)))
        valeur = donnees[cle]
        if valeur is None:
            raise DonneeVide(tr("the data \"{0}\" has no value yet.", cle))
        if valeur == fichiers_jeux.IGNORER:
            if etape.verification:
                raise DonneeIgnoree(tr("the data \"{0}\" is \"skip\", but a check cannot be skipped: give its value, or remove this line from "
                                       "the scenario", cle))
            etape.ignoree = True
        elif action == "upload":
            etape.fichiers = [_piece_jointe(f) for f in (valeur if isinstance(valeur, list) else [valeur])]
            etape.valeur = ", ".join(etape.fichiers)
        elif isinstance(valeur, list):
            raise ErreurCintest(tr("\"{0}\" contains a list, which is only for attachments", cle))
        else:
            for calcul in re.findall(r"\{\{.*?\}\}", valeur):
                m = re.fullmatch(r"\{\{\s*memo\.(\w+)\s*\}\}", calcul)
                if not m:
                    remplacer_variables(calcul)
                elif m.group(1) not in memos:
                    raise ErreurCintest(tr("the data \"{0}\" uses memo.{1}, which is not remembered by any previous step. {2}", cle, m.group(1), suggestion(m.group(1), memos)))
            etape.valeur = valeur
            if action == "select" and etape.page and valeur and "{{" not in valeur:
                choix = lire_listes(etape.page).get(recu["name"]) or []
                if choix and not any(valeur == c or etape.attribut.startswith("option_") and valeur in c for c in map(str, choix)):
                    NOTES[tr("\"{0}\" (data {1}) was not in the list during the recording. {2}", valeur, cle, suggestion(valeur, choix[:12]))] = None
    etape.texte = f"{action}({', '.join(visibles)})" + (f" x {fois}" if fois > 1 else "")
    return etape


def _piece_jointe(nom: str) -> str:
    """« contrat.pdf » est cherché dans files/."""
    dossier = RACINE / "files"
    for chemin in (dossier / nom, RACINE / nom):
        if chemin.is_file():
            return chemin.relative_to(RACINE).as_posix() if chemin.is_relative_to(RACINE) else str(chemin)
    presents = [f.name for f in dossier.glob("*") if f.is_file() and not f.name.startswith(".")]
    raise ErreurCintest(tr("attachment \"{0}\" missing from the files/ folder. {1}", nom, suggestion(nom, presents)))


def etapes_connexion(cfg: Config, pages, compte) -> list:
    autres = {}     # domaine, langue... : valeurs par défaut de catalog/templates/login.yaml
    if "login" in pages:
        autres = {k: None if v is None else str(v) for k, v in fichiers_jeux.valeurs_par_defaut("login").items()}
    donnees = {**autres, "username": "${%s}" % compte[0], "password": "${%s}" % compte[1]}
    etapes, src = [], None
    for i, e in enumerate(cfg.connexion):
        try:
            etapes.append(compiler(e, pages, ["login"] if "login" in pages else [], donnees, cfg.url))
        except ErreurCintest as err:
            src = src or Source(RACINE / "config.yaml")
            src.lever(src.ligne("connexion", i), str(err) + (
                tr(" Write its default value in catalog/templates/login.yaml.") if isinstance(err, DonneeVide) else ""))
    return etapes


class Assembleur:
    """Construit le plan complet d'un test, y compris les scénarios qu'il appelle."""

    def __init__(self, cfg, pages, comptes, lus: dict[str, tuple[Source, Scenario]]):
        self.cfg, self.pages, self.comptes, self.lus = cfg, pages, comptes, lus

    def controler(self, src: Source, s: Scenario) -> dict:
        """Vérifie l'en-tête du fichier et renvoie ses jeux de données."""
        soucis = []
        if src.contenu.get("etapes", 0) is None:
            src.lever(src.ligne("etapes"), tr("\"steps\" is empty. Complete \"pages\", then run \"cintest inspect\" to load the actions, or write "
                                              "\"steps: []\"."))
        for i, p in enumerate(s.pages):
            if p not in self.pages:
                soucis.append(src.message(src.ligne("pages", i),
                                          tr("unknown page \"{0}\". {1}", p, suggestion(p, self.pages))))
        for role in _roles(s):
            if role not in self.comptes:
                soucis.append(src.message(src.ligne("utilisateur"),
                                          tr("unknown user \"{0}\". {1}", role, suggestion(role, self.comptes))))
        jeux = {}
        try:
            noms = s.donnees
            if fichiers_jeux.automatique(s):
                noms = s.nom if fichiers_jeux.fichier_donnees(s.nom).exists() else None
                if not noms and fichiers_jeux.variables(s, self.pages):
                    raise ErreurCintest(tr("this scenario does not have its data yet. Run: cintest createdata {0}", s.nom))
            jeux = charger_donnees(noms)
            for i, j in enumerate(s.jeux):
                if j not in jeux:
                    soucis.append(src.message(src.ligne("jeux", i), tr("unknown set \"{0}\". {1}", j, suggestion(j, jeux))))
        except ErreurCintest as e:
            soucis.append(_situer(src, ("donnees",) if s.donnees else ("nom",), e))
        if soucis:
            raise ErreurCintest("\n".join(soucis))
        return jeux

    def bloc(self, s: Scenario, role: str, jeu: str, numero: int, niveau: int) -> Bloc:
        compte = self.comptes[role]
        return Bloc(numero, s.nom, s.description, role, compte, jeu,
                    etapes_connexion(self.cfg, self.pages, compte) if s.connexion else [], niveau == 0, niveau,
                    any(not re.match(r"\s*(%s)\b" % "|".join(VERIFICATIONS), t) for _, t, *_ in derouler(s.etapes, ())))

    def pas(self, src, s: Scenario, role: str, jeu: str, jeux: dict, pile: tuple, memos: set,
            compteur: list) -> tuple[Bloc, list[Pas], list]:
        """Étapes d'un scénario. Un scénario appelé garde son utilisateur et ses données."""
        compteur[0] += 1
        bloc = self.bloc(s, role, jeu, compteur[0], len(pile) - 1)
        compte = self.comptes[role]
        valeurs = {"username": "${%s}" % compte[0], "password": "${%s}" % compte[1], **jeux[jeu]}
        plan, attendus, soucis, faites = [], [], self.a_remplir(s, jeu, valeurs), {}
        valeurs = {k: fichiers_jeux.IGNORER if v is None else v for k, v in valeurs.items()} if soucis else valeurs
        vides = bool(soucis)
        for champ, textes in (("etapes", s.etapes), ("resultat_attendu", s.resultat_attendu)):
            for place, texte, niveau, dessus in derouler(textes, (champ,)):
                try:
                    titre = champ == "resultat_attendu" and re.match(r"\s*(\w+)", texte)
                    if titre and titre.group(1) in FORMES and titre.group(1) not in VERIFICATIONS and len(place) % 2 == 1:
                        self.declencheur(texte, s, plan)        # titre d'un groupe de codes HTTP, déjà joué dans steps
                        continue
                    m = APPEL.fullmatch(texte)
                    if m and m.group(1) == "scenario":
                        if champ != "etapes":
                            raise ErreurCintest(tr("scenario(...) is used in \"steps\", not in \"expected\""))
                        plan += self.appel(m, pile, memos, compteur)
                        continue
                    e = compiler(texte, self.pages, s.pages, valeurs, self.cfg.url, memos)
                    self.verifier_bloc(e, faites)
                    e.profondeur = niveau if champ == "etapes" else 0
                    if champ == "resultat_attendu" and dessus and e.http:
                        e.declencheur = self.declencheur(dessus, s, plan)
                    if champ == "resultat_attendu":
                        if not e.verification:
                            raise ErreurCintest(tr("expected accepts only {0}", ', '.join(sorted(VERIFICATIONS))))
                        attendus.append(e)
                    plan.append(Pas(e, bloc, attendu=champ == "resultat_attendu"))
                except ErreurCintest as err:
                    if not (vides and isinstance(err, DonneeIgnoree)):       # déjà dit : donnée à remplir
                        soucis.append(_situer(src, place, err))
        if soucis:
            raise ErreurCintest("\n".join(dict.fromkeys(soucis)))
        return bloc, plan, attendus

    def a_remplir(self, s: Scenario, jeu: str, valeurs: dict) -> list[str]:
        """Une valeur oubliée arrête tout : un test qui saute une étape sans le dire peut réussir à tort."""
        utiles = fichiers_jeux.variables(s, self.pages, set(valeurs))
        if utiles is None:
            utiles = {}
        noms = [s.nom] if fichiers_jeux.automatique(s) else [s.donnees] if isinstance(s.donnees, str) else s.donnees
        messages = []
        for v in [v for v in utiles if v in valeurs and valeurs[v] is None]:
            for n in noms:
                src = Source(fichiers_jeux.fichier_donnees(n))
                j = jeu if jeu in (src.contenu or {}) else next(iter(src.contenu or {}), "")
                if v in ((src.contenu or {}).get(j) or {}):
                    messages.append(src.message(src.ligne(j, v), tr("\"{0}\" has no value yet ({1}). Write its value, or \"skip\" to skip this step.", v, j)))
        return messages

    def declencheur(self, texte: str, s: Scenario, plan: list[Pas]) -> str:
        """« click(button, envoyer): » dans expected : l'élément dont on vérifie les requêtes."""
        m = APPEL.fullmatch(texte)
        args = [a.strip() for a in m.group(2).split(",")] if m else []
        if len(args) < 2:
            raise ErreurCintest(tr("in expected, write the action that triggers these codes, example: click(button, send)"))
        attribut = f"{SYNONYMES.get(args[0], args[0])}_{args[1]}"
        if not any(getattr(p.etape, "attribut", "") == attribut and not p.etape.passive for p in plan):
            raise ErreurCintest(tr("\"{0}\" is not in \"steps\": this action cannot trigger anything", texte))
        return attribut

    def verifier_bloc(self, e: EtapePage, faites: dict):
        """Un élément caché dans un bloc demande d'abord l'action qui ouvre ce bloc."""
        if not e.attribut:
            if e.action == "goto":
                faites.clear()
            return
        page = self.pages[e.page]
        parent = page.elements[e.attribut].ouvert_par
        # Une saisie facultative ne bloque pas ce qui est apparu après elle.
        if parent in page.elements and not parent.startswith("field_") and not e.ignoree and e.action != "dont_see" \
                and not faites.get((e.page, parent)):
            appel, nom = appel_de(page, parent), e.attribut.partition("_")[2]
            raise ErreurCintest(
                tr("\"{0}\" is in the block opened by {1}. ", nom, appel) +
                (tr("The data of this action is \"skip\": give it a value, or skip this one too.") if (e.page, parent) in faites else
                 tr("Add \"- {0}:\" above and shift this line to the right. If the block opens another way, delete "
                    "\"opened_by={1}\" in {2}.", appel, parent, e.selecteur)))
        if not e.passive:
            faites[(e.page, e.attribut)] = faites.get((e.page, e.attribut)) or not e.ignoree

    def appel(self, m, pile, memos, compteur) -> list[Pas]:
        args = [a.strip() for a in m.group(2).split(",")] if m.group(2) else []
        if m.group(3) or len(args) not in (1, 2):
            raise ErreurCintest(tr("write scenario(name) or scenario(name, set), without repetition"))
        nom = args[0]
        if nom in pile:
            raise ErreurCintest(tr("the scenarios call each other in a loop: {0}", ' > '.join((*pile, nom))))
        if nom not in self.lus:
            raise ErreurCintest(tr("unknown scenario \"{0}\", or containing errors. {1}", nom, suggestion(nom, self.lus)))
        src, s = self.lus[nom]
        jeux = self.controler(src, s)
        jeu = args[1] if len(args) == 2 else next(iter(s.jeux or jeux))
        if jeu not in jeux:
            raise ErreurCintest(tr("unknown set \"{0}\" in {1}. {2}", jeu, nom, suggestion(jeu, jeux)))
        return self.pas(src, s, _roles(s)[0], jeu, jeux, (*pile, nom), memos, compteur)[1]

    def tests(self, src: Source, s: Scenario) -> list[Test]:
        jeux, tests, soucis = self.controler(src, s), [], []
        for role in _roles(s):
            for jeu in s.jeux or jeux:
                try:
                    bloc, plan, attendus = self.pas(src, s, role, jeu, jeux, (s.nom,), set(), [-1])
                except ErreurCintest as e:      # les valeurs à remplir de tous les jeux, en une fois
                    soucis.append(str(e))
                    continue
                tests.append(Test(
                    "__".join(x for x in (s.nom, role, jeu) if x), s.description, ajouter_connexions(plan, bloc),
                    s.performance, role, self.comptes[role], s.nom, jeu, [a.attendu() for a in attendus],
                    not attendus, s.reference, s.exigences, s.priorite, s.prerequis, s.cle_jira))
        if soucis:
            raise ErreurCintest("\n".join(dict.fromkeys(soucis)))
        return tests


def _roles(s: Scenario) -> list[str]:
    return [s.utilisateur] if isinstance(s.utilisateur, str) else s.utilisateur


def _situer(src: Source, chemin: tuple, e: ErreurCintest) -> str:
    """Ajoute fichier et ligne à un message, sauf s'il les contient déjà."""
    m = str(e)
    return m if re.match(r"\S+, (ligne|line) \d+ ?: ", m) else src.message(src.ligne(*chemin), m)


def charger_tests(cfg: Config, seulement: Optional[str] = None, silencieux: bool = False, tolerant: bool = False) -> list[Test]:
    """Relit tout et signale toutes les erreurs avant d'ouvrir le navigateur.

    tolerant : un scénario pas encore terminé est laissé de côté, il n'empêche pas les autres.
    """
    pages, comptes = synchroniser_catalogue(), charger_comptes()
    tests, noms, soucis, lus = [], {}, [], {}
    for fichier in sorted((RACINE / "scenarios").glob("*.yaml")):
        nom = fichier.stem
        try:
            src = Source(fichier)
            if isinstance(src.contenu, dict) and src.contenu.get("nom"):
                nom = str(src.contenu["nom"])
            if nom in noms:
                src.lever(src.ligne("nom"), tr("the name \"{0}\" is already used by {1}", nom, noms[nom]))
            noms[nom] = src.nom
            s = src.valider(Scenario)
            for champ in ("etapes", "resultat_attendu"):
                try:
                    derouler(getattr(s, champ), (champ,))
                except EtapeIllisible as e:
                    src.lever(src.ligne(*e.place), str(e))
            lus[nom] = (src, s)
        except ErreurCintest as e:
            noms.setdefault(nom, f"scenarios/{fichier.name}")
            soucis.append((nom, str(e)))
    for m in fichiers_jeux.synchroniser(lus, pages):
        print(m)
    assembleur = Assembleur(cfg, pages, comptes, lus)
    for nom, (src, s) in lus.items():
        try:
            tests += assembleur.tests(src, s)
        except ErreurCintest as e:
            soucis.append((nom, str(e)))
    if seulement:
        concernes = [m for n, m in soucis if n == seulement or seulement.startswith(n + "__")]
        if len(concernes) < len(soucis):
            print(tr("Note: {0} other incorrect scenario(s). Details with \"cintest inspect\".", len(soucis) - len(concernes)))
        messages = concernes
    elif tolerant and tests and soucis:
        ecartes = sorted({n for n, _ in soucis})
        print(tr("Note: {0} incomplete or incorrect scenario(s) left out: {1}. Details with \"cintest inspect\".",
                 len(ecartes), ", ".join(ecartes)))
        messages = []
    else:
        messages = [m for _, m in soucis]
    if messages:
        lignes = list(dict.fromkeys(x for m in messages for x in re.split(r"\n(?=\S)", m)))
        raise ErreurCintest("\n".join(f"{i}. {m}" for i, m in enumerate(lignes, 1)))
    if seulement:
        tests = [t for t in tests if seulement in (t.nom, t.origine)]
        if not tests:
            raise ErreurCintest(tr("unknown test \"{0}\". {1}", seulement, suggestion(seulement, noms)))
    if silencieux:
        return tests
    for note in NOTES:
        print(tr("Note: {0}", note))
    NOTES.clear()
    if not tests:
        print(tr("Note: no test yet. Create one with \"cintest new <name> <page>\""))
    elif not cfg.connexion:
        print(tr("Note: the \"login\" section of config.yaml is empty, the tests do not log in."))
    return tests
