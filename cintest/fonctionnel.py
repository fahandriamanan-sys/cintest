"""Exécute un parcours dans un vrai navigateur et enregistre son trafic réseau."""
import ast
import re
import time
from dataclasses import dataclass, field
from pathlib import Path

from playwright.sync_api import Error, expect

from .i18n import tr
from . import calculs
from .diagnostic import (A_CORRIGER, APPLICATION, CONSEILS, ENVIRONNEMENT, INCERTAIN, TEST, VERDICTS, deja_reussi,
                         expliquer, trancher)
from .modeles import (EXECUTION, RACINE, Config, ErreurCintest, masquer, nouvelle_execution,
                      remplacer_variables)
from .pages import instancier
from .navigateurs import etat_fenetre, garder_un_onglet, options_contexte
from .reseau import SCRIPT_FORMULAIRES, EchecHttp, Reseau, completer_capture, lire_capture
from .scenarios import EtapePage, Test


@dataclass
class ResultatEtape:
    numero: int
    description: str
    donnee: str = ""
    secret: bool = False
    origine: str = ""
    explication: str = ""
    http: str = ""          # codes HTTP reçus pendant l'étape
    connexion: bool = False
    bloc: object = None     # scénario auquel appartient l'étape
    verification: bool = False
    constat: bool = False   # échec d'une vérification : l'application a répondu, mais autrement
    refus: str = ""         # fenêtre de confirmation non prévue, refusée par Cintest
    profondeur: int = 0     # nombre d'actions au-dessus, dans le scénario
    debut: float = 0
    duree_ms: int = 0
    statut: str = "not run"
    erreur: str = ""


@dataclass
class ResultatParcours:
    nom: str
    utilisateur: str = ""
    description: str = ""
    jeu: str = ""
    attendus: list[str] = field(default_factory=list)
    observation: bool = False
    etapes: list[ResultatEtape] = field(default_factory=list)
    videos: list = field(default_factory=list)          # (fichier, utilisateur)
    console: list[str] = field(default_factory=list)
    echanges: list = field(default_factory=list)
    statiques: int = 0
    captures: dict = field(default_factory=dict)        # session -> fichier HAR temporaire
    execution: dict = field(default_factory=dict)
    remarques: list[str] = field(default_factory=list)

    @property
    def reussi(self) -> bool:
        return all(e.statut in ("passed", "skipped") for e in self.etapes)

    @property
    def verdict(self) -> str:
        echec = self.echec
        if echec:       # un prérequis en échec ne dit rien sur la fonction testée
            seule = all(e.connexion for e in self.etapes)       # le test vérifie seulement la connexion
            if not echec.bloc.principal or echec.connexion and not seule:
                return "blocked"
            return VERDICTS.get(echec.origine, A_CORRIGER)
        if not self.reussi:
            return "blocked"
        return "observed" if self.observation else "passed"

    @property
    def duree_ms(self) -> int:
        return sum(e.duree_ms for e in self.etapes)

    @property
    def echec(self):
        """L'échec le mieux prouvé."""
        ordre = [APPLICATION, ENVIRONNEMENT, INCERTAIN, TEST]
        return min(self.echecs, key=lambda e: ordre.index(e.origine) if e.origine in ordre else 9, default=None)

    @property
    def echecs(self) -> list:
        """Une étape manquée arrête le test ; les résultats attendus sont tous vérifiés."""
        return [e for e in self.etapes if e.statut == "failed"]

    @property
    def ignorees(self) -> int:
        return sum(e.statut == "skipped" for e in self.etapes)

    @property
    def conseil(self) -> str:
        return CONSEILS.get(self.verdict, "")

    @property
    def compte_refuse(self):
        return self.echec.bloc.compte if self.echec and self.echec.connexion else None


def _choisir_option(options, texte: str):
    """Clique l'option exacte si elle existe, sinon la première qui contient le texte."""
    proche = options.filter(has_text=texte)
    proche.first.wait_for()
    exacte = options.filter(has_text=re.compile(rf"^\s*{re.escape(texte)}\s*$"))
    (exacte if exacte.count() else proche).first.click()


LIRE = """e => e.matches('select') ? [...e.selectedOptions].map(o => o.text).join(', ')
  : e.matches('input,textarea') ? e.value : e.innerText"""


def _attendre(page, delai: int, verifier) -> str:
    """Réessaie tant que l'écran n'est pas à jour. verifier() renvoie (réussi, message)."""
    fin = time.monotonic() + delai / 1000
    while True:
        try:
            ok, message = verifier()
        except Error as e:
            if "strict mode" in e.message or time.monotonic() > fin:
                raise
            ok, message = False, tr("element not found")
        except ErreurCintest:       # l'écran n'affiche peut-être pas encore le nombre
            if time.monotonic() > fin:
                raise
            ok, message = False, ""
        if ok:
            return message
        if time.monotonic() > fin:
            raise EchecHttp(message, INCERTAIN, message)
        page.wait_for_timeout(100)


def verifier_valeur(page, e: EtapePage, element, valeur: str, cfg: Config) -> str:
    delai, signe = cfg.delai_max_secondes * 1000, cfg.separateur_decimal

    def lire(origine, source, plusieurs):
        if origine == "memo":
            return EXECUTION["memo"][source]
        if origine == "data":
            return remplacer_variables(source) if isinstance(source, str) else source
        cible = getattr(instancier(source[0], page), source[1])
        if plusieurs:
            return [x.evaluate(LIRE) for x in cible.all()]
        return cible.evaluate(LIRE, timeout=min(delai, 3000))

    def essai():
        if e.action == "verify_count":
            n = element.count()
            return calculs.comparer(str(n), valeur, signe), tr("{0} element(s) shown, {1} expected", n, valeur)
        affiche = calculs.propre(element.evaluate(LIRE, timeout=min(delai, 3000)))
        if e.action == "verify":
            return calculs.comparer(affiche, valeur, signe), tr("shown \"{0}\", expected \"{1}\"", affiche, valeur)
        attendu, detail = e.calcul.executer(lire, affiche, signe)
        formule = f"{e.calcul.nom}({detail})"
        if isinstance(attendu, bool):
            return attendu, tr("shown \"{0}\", rule {1} {2}", affiche, formule, tr("respected") if attendu else tr("not respected"))
        if isinstance(attendu, float):
            attendu = round(attendu, 6)
        return calculs.comparer(affiche, attendu, signe), tr("shown \"{0}\", expected {1} = {2}", affiche, attendu, formule)
    return _attendre(page, delai, essai)


LIGNES = "tr, [role=row], li, [role=listitem], article, .card, .row"


def _survoler(page, e: EtapePage, element, delai: int):
    """Menu qui s'ouvre au passage de la souris : on survole son titre, comme une personne."""
    try:
        return element.first.wait_for(timeout=min(1500, delai))
    except Error:
        arbre = ast.parse(e.cible, mode="eval")
        for n in ast.walk(arbre):           # un élément caché n'est pas trouvé par son rôle, sauf si on le demande
            if isinstance(n, ast.Call) and getattr(n.func, "attr", "") == "get_by_role":
                n.keywords = [k for k in n.keywords if k.arg != "include_hidden"] + [
                    ast.keyword("include_hidden", ast.Constant(True))]
        try:
            cache = eval(compile(ast.fix_missing_locations(arbre), "pages", "eval"), {"page": page, "re": re})
            if cache.count() != 1 or cache.is_visible():
                return
            for _ in range(6):
                cache = cache.locator("xpath=..")
                if cache.is_visible():
                    cache.hover(timeout=1000)
                    page.wait_for_timeout(300)
                    if element.first.is_visible():
                        return
        except (Error, NameError, AttributeError):
            return          # le clic qui suit expliquera ce qui manque


def _basculer(element, coche: bool, delai: int):
    try:
        element.set_checked(coche)
    except Error as e:      # le clic est fait, mais certaines cases attendent la réponse du serveur
        if "did not change its state" not in e.message:
            raise
        expect(element).to_be_checked(checked=coche, timeout=delai)


def executer_etape(page, e: EtapePage, cfg: Config, reseau: Reseau):
    delai = cfg.delai_max_secondes * 1000
    valeur = remplacer_variables(e.valeur)
    element = getattr(instancier(e.page, page), e.attribut) if e.attribut else None
    if e.action == "remember":
        EXECUTION["memo"][e.variable] = reseau.lire_champ(page, *e.http[:2], e.champ, cfg.delai_max_secondes)
        return f"{e.variable} = {EXECUTION['memo'][e.variable]}"
    if e.action == "remember_text":
        lu = element.first.inner_text().strip() or element.first.input_value()
        EXECUTION["memo"][e.variable] = lu
        return f"{e.variable} = {lu}"
    if e.action in ("verify", "verify_count", "verify_calculation"):
        return verifier_valeur(page, e, element, valeur, cfg)
    if e.action == "verify_state":
        attente = expect(element.first)
        {"enabled": attente.to_be_enabled, "disabled": attente.to_be_disabled, "checked": attente.to_be_checked,
         "unchecked": attente.not_to_be_checked, "empty": lambda timeout: attente.to_have_value("", timeout=timeout),
         "filled": lambda timeout: attente.not_to_have_value("", timeout=timeout)}[e.etat](timeout=delai)
        return
    if e.action == "status":
        return reseau.verifier_statut(page, *e.http, cfg.delai_max_secondes, e.declencheur)
    if e.action == "response_contains":
        return reseau.verifier_contenu(page, *e.http[:2], valeur, cfg.delai_max_secondes)
    if e.action == "no_http_error":
        return reseau.verifier_sans_erreur(page, cfg.delai_max_secondes)
    if e.action == "answer":
        return reseau.fenetres.verifier(page, cfg.delai_max_secondes)
    if e.action == "goto":
        page.goto(cfg.url + "/" + e.chemin.lstrip("/"))
    elif e.action == "click":
        _survoler(page, e, element, delai)
        element.click()
    elif e.action == "click_row":
        ligne = page.locator(LIGNES).filter(has_text=valeur).filter(has=element)
        ligne.last.locator(element).first.click()
    elif e.action == "check":
        _basculer(element, True, delai)
    elif e.action == "uncheck":
        _basculer(element, False, delai)
    elif e.action == "press_enter":
        element.press("Enter")
    elif e.action == "fill":
        element.fill(valeur)
    elif e.action == "select" and e.attribut.startswith("option_"):
        _choisir_option(element, valeur)
    elif e.action == "select":
        element.select_option(label=valeur)
    elif e.action == "upload":
        element.set_input_files([str(RACINE / f) for f in e.fichiers])
    elif e.action == "select_option":
        _choisir_option(page.get_by_role("option"), valeur)
    elif e.action == "click_text":
        page.get_by_text(valeur).first.click()
    elif e.action == "see":
        expect(element.first).to_be_visible(timeout=delai)
    elif e.action == "dont_see":
        expect(element.first).to_be_hidden(timeout=delai)
    elif e.action == "see_text":
        expect(page.get_by_text(valeur).first).to_be_visible(timeout=delai)
    elif e.action == "dont_see_text":
        expect(page.get_by_text(valeur).first).to_be_hidden(timeout=delai)
    elif e.action == "url_contains":
        expect(page).to_have_url(re.compile(re.escape(valeur)), timeout=delai)


def _executer(page, etape, res: ResultatEtape, cfg: Config, reseau: Reseau):
    """Exécute une étape, répétée si besoin, et explique son échec éventuel."""
    fois, numero = getattr(etape, "fois", 1), 1
    try:
        for numero in range(1, fois + 1):
            res.http = executer_etape(page, etape, cfg, reseau) or ""
        res.statut = "passed"
        return
    except ErreurCintest as e:
        erreur, res.origine, res.explication = str(e), TEST, tr("Fix the file shown below.")
    except EchecHttp as e:
        erreur, res.origine, res.explication, res.http = "", e.origine, masquer(str(e)), e.recu
        res.constat = e.constat and res.verification
    except (Error, AssertionError) as e:
        erreur = str(e)
        res.origine, res.explication = expliquer(
            erreur, isinstance(e, AssertionError), getattr(etape, "selecteur", ""))
        res.constat = res.verification and res.origine == INCERTAIN
    res.statut = "failed"
    if fois > 1:
        res.explication = tr("Failed at repetition {0} of {1}. {2}", numero, fois, res.explication)
    if res.secret and etape.valeur:
        erreur = erreur.replace(remplacer_variables(etape.valeur), "******")
    res.erreur = masquer(erreur)[:1500]


def _relier(resultat: ResultatParcours):
    """Rattache chaque requête à l'action qui l'a déclenchée."""
    actions = [e for e in resultat.etapes if e.debut and not e.verification]
    for x in resultat.echanges:
        etape = next((e for e in reversed(actions) if e.debut <= x.debut + 0.005
                      and e.bloc.utilisateur == x.utilisateur), None)
        x.etape = etape.numero if etape else 0
    for e in actions:
        siennes = [x for x in resultat.echanges if x.etape == e.numero]
        notables = [x for x in siennes if x.methode != "GET" or x.en_erreur]
        lignes = [f"{x.methode} {x.chemin}: {x.code}" for x in notables[:5]]
        reste = len(siennes) - len(lignes)
        if reste:
            lignes.append(tr("{0}{1} request(s)", '+ ' if lignes else '', reste) + ("" if notables[5:] else tr(" GET without error")))
        e.http = "\n".join(lignes)


NEGATIVES = {"dont_see", "dont_see_text", "no_http_error"}


def _executer_attendus(s, groupe: list, cfg: Config):
    """Vérifie toutes les preuves ensemble : seule leur présence compte, pas leur ordre.

    Elles sont relues à tour de rôle, pour voir aussi un message qui disparaît vite. Une absence se
    vérifie à la fin, quand l'écran est à jour.
    """
    court = cfg.model_copy(update={"delai_max_secondes": 0.15})
    presences = [x for x in groupe if x[0].etape.action not in NEGATIVES]
    absences = [x for x in groupe if x[0].etape.action in NEGATIVES]
    debut = repere = time.time()
    s.page.set_default_timeout(1000)
    restants, dernier_tour = presences, False
    while restants:
        for pas, res in restants:
            res.debut = debut
            _executer(s.page, pas.etape, res, court, s.reseau)
            if res.statut == "passed":
                res.origine = res.explication = res.erreur = ""
                res.constat = False
                res.duree_ms, repere = round((time.time() - repere) * 1000), time.time()
        restants = [x for x in restants if x[1].statut != "passed"]
        if dernier_tour or s.page.is_closed():
            break
        dernier_tour = time.time() - debut > cfg.delai_max_secondes
        if restants:
            s.page.wait_for_timeout(50)
    for _, res in restants:
        res.duree_ms, repere = round((time.time() - repere) * 1000), time.time()
    s.page.set_default_timeout(cfg.delai_max_secondes * 1000)
    statuts = [x for x in presences if x[0].etape.action == "status" and x[1].statut == "passed"]
    if absences or statuts:
        s.stabiliser()
        s.reseau.calme(s.page)
    # Un code HTTP est relu : une dernière réponse, arrivée après les autres, peut être en erreur.
    for pas, res in statuts:
        _executer(s.page, pas.etape, res, cfg, s.reseau)
    for pas, res in absences:
        res.debut = time.time()
        _executer(s.page, pas.etape, res, cfg, s.reseau)
        res.duree_ms = round((time.time() - res.debut) * 1000)
    for pas, res in groupe:
        res.donnee = pas.etape.donnee_affichee() if res.origine != TEST else ""


def _deja_visibles(page, groupe: list) -> list[str]:
    """Preuves déjà à l'écran avant la dernière action : elles réussiraient même si l'action ne faisait rien."""
    vues = []
    for pas, _ in groupe:
        e = pas.etape
        try:
            valeur = remplacer_variables(e.valeur) if e.valeur else ""
            if e.action == "see":
                deja = getattr(instancier(e.page, page), e.attribut).first.is_visible()
            elif e.action == "see_text":
                deja = page.get_by_text(valeur).first.is_visible()
            else:
                deja = e.action == "url_contains" and valeur in page.url
        except (Error, ErreurCintest):      # donnée pas encore mémorisée, page en cours de chargement
            continue
        if deja:
            vues.append(e.texte)
    return vues


class Session:
    """Un navigateur vierge par utilisateur : plusieurs rôles restent connectés en même temps."""

    def __init__(self, navigateur, cfg: Config, bloc, numero: int, dossier: Path, resultat):
        self.cfg, self.utilisateur, self.resultat = cfg, bloc.utilisateur, resultat
        self.har = dossier / f"session_{numero}.har"
        self.accueil, self.bloc, self.onglets, self.formulaires = "", None, [], []
        options = {}
        if cfg.video:
            options = {"record_video_dir": str(dossier / "video"),
                       "record_video_size": {"width": 1280, "height": 720}}
        self.contexte = navigateur.new_context(**options_contexte(navigateur, cfg, self.har), **options)
        self.visible, self.fermee = navigateur.cintest_visible, False
        self.contexte.set_default_timeout(cfg.delai_max_secondes * 1000)
        self.contexte.expose_binding("__cintest_formulaire", lambda _, *f: self.formulaires.append(f))
        self.contexte.add_init_script(SCRIPT_FORMULAIRES)
        self.reseau = Reseau(self.contexte)
        self.contexte.on("page", self._surveiller)
        garder_un_onglet(self.contexte)
        try:
            self.page = self.contexte.new_page()
        except Error as e:
            if "ffmpeg" in e.message:
                raise ErreurCintest(tr("The video recorder is missing. Run \"cintest install\", or write \"video: false\" in config.yaml."))
            raise

    def _surveiller(self, page):
        self.onglets.append(page)

        def noter(texte):
            if len(self.resultat.console) < 200:
                self.resultat.console.append(masquer(f"({self.utilisateur}) {texte}")[:1500])

        page.on("console", lambda m: noter(
            f"[{m.type}] {m.text}" + (f"\n    {m.location['url'].split('?')[0]}:{m.location['lineNumber'] + 1}"
                                      if m.location.get("url") else "")))
        page.on("pageerror", lambda e: noter(tr("[JavaScript exception] {0}", e.stack or e)))

    def entrer(self, pas):
        """Prépare la session avant une étape, et revient à l'accueil si le scénario a changé."""
        if pas.connexion:
            self.reseau.bloc = "login"
            return
        if self.bloc is pas.bloc:
            return
        if self.bloc is None:
            self.stabiliser()       # fin de la connexion : cette page est le point de départ
            self.accueil = self.page.url
        else:
            self.reseau.bloc = "accueil"
            self.page.goto(self.accueil if self.accueil.startswith("http") else self.cfg.url + "/")
        self.bloc, self.reseau.bloc = pas.bloc, pas.bloc.numero
        self.reseau.avec_connexion = not pas.bloc.actif

    def stabiliser(self):
        try:
            self.page.wait_for_load_state("networkidle", timeout=3000)
        except Error:
            pass

    def fermer(self):
        if self.fermee:
            return
        self.fermee = True
        if self.cfg.video and not self.page.is_closed():
            self.page.wait_for_timeout(600)
        self.contexte.close()
        completer_capture(self.har, self.formulaires)


def executer_parcours(navigateur, test: Test, cfg: Config, dossier: Path, temporaire: Path) -> ResultatParcours:
    nouvelle_execution()
    resultat = ResultatParcours(test.nom, test.utilisateur, test.description, test.jeu,
                                test.attendus, test.observation)
    resultat.etapes = [ResultatEtape(i, p.etape.description(), secret=p.etape.secret, connexion=p.connexion,
                                     bloc=p.bloc, verification=p.etape.passive, profondeur=getattr(p.etape, "profondeur", 0))
                       for i, p in enumerate(test.plan, 1)]
    temporaire = temporaire / test.nom
    temporaire.mkdir(parents=True, exist_ok=True)
    sessions: dict[tuple, Session] = {}
    active = None
    try:
        couples, i = list(zip(test.plan, resultat.etapes)), 0
        finales = [x for x in couples if getattr(x[0], "attendu", False) and x[0].bloc.principal]
        actions = [x[1] for x in couples if x[0].bloc.principal and not x[0].connexion and not x[1].verification
                   and not getattr(x[0].etape, "passive", True) and not getattr(x[0].etape, "ignoree", False)]
        derniere, deja = actions[-1] if actions else None, []
        while i < len(couples):
            pas, res = couples[i]
            groupe = [couples[i]]
            while pas.attendu and i + len(groupe) < len(couples) and couples[i + len(groupe)][0].attendu \
                    and couples[i + len(groupe)][0].bloc is pas.bloc:
                groupe.append(couples[i + len(groupe)])
            i += len(groupe)
            cle, etape = pas.bloc.session, pas.etape
            if active and active is not sessions.get(cle):      # une seule fenêtre à l'écran
                active.stabiliser()
                if any(p.bloc.session == active.cle for p in test.plan[res.numero:]):
                    if active.visible:
                        etat_fenetre(active.page, "minimized")
                else:
                    active.fermer()
                if cle in sessions and sessions[cle].visible:
                    etat_fenetre(sessions[cle].page, "maximized")
            if cle not in sessions:
                sessions[cle] = Session(navigateur, cfg, pas.bloc, len(sessions) + 1, temporaire, resultat)
            s = active = sessions[cle]
            s.cle = cle
            if getattr(etape, "ignoree", False):
                res.statut = "skipped"
                continue
            try:
                s.entrer(pas)
            except Error as e:
                res.statut, res.erreur = "failed", masquer(str(e))[:1500]
                res.origine, res.explication = expliquer(str(e), False, "")
                break
            if pas.attendu:
                _executer_attendus(s, groupe, cfg)
                if cfg.video and not s.page.is_closed():
                    s.page.wait_for_timeout(400)
                if any(r.statut == "failed" for _, r in groupe):
                    break
                continue
            if res is derniere:
                deja = _deja_visibles(s.page, finales)
            s.reseau.fenetres.prevoir(etape, [p.etape for p, _ in couples[i:] if p.bloc is pas.bloc and not p.attendu])
            if navigateur.cintest_ralenti and not s.page.is_closed():
                s.page.wait_for_timeout(navigateur.cintest_ralenti)
            refus = len(s.reseau.fenetres.refusees)
            res.debut = time.time()
            if getattr(etape, "attribut", "") and not etape.passive:
                s.reseau.actions.append((res.debut, etape.attribut))
            _executer(s.page, etape, res, cfg, s.reseau)
            res.duree_ms = round((time.time() - res.debut) * 1000)
            for message in s.reseau.fenetres.refusees[refus:]:
                res.refus = message
                resultat.remarques.append(tr("The window \"{0}\" opened during \"{1}\". Cintest clicked Cancel. To accept it, add \"- answer(yes)\" "
                                             "under this step.", message, res.description))
            res.donnee = etape.donnee_affichee() if res.origine != TEST else ""
            # Rend la vidéo lisible, hors mesure. Jamais avant une vérification : un message bref serait raté.
            if cfg.video and not s.page.is_closed() and not any(p.attendu for p, _ in couples[i:i + 1]):
                s.page.wait_for_timeout(400)
            if res.statut == "failed":
                break
        if resultat.reussi and sessions:
            s.stabiliser()  # laisse finir les derniers appels réseau avant de fermer la capture
    finally:
        for s in sessions.values():
            s.fermer()
    if resultat.reussi and deja:
        resultat.remarques.append(
            tr("Already on the screen before \"{0}\": {1}. ", derniere.description, ', '.join(deja))
            + (tr("So no proof appeared thanks to this action: add one, for example an HTTP status.")
               if len(deja) == len(finales) else tr("Do not count on it as a proof.")))
    if resultat.ignorees:
        resultat.remarques.append(tr("{0} step(s) skipped, because their data is \"skip\".", resultat.ignorees))
    echec = resultat.echec
    if echec and echec.connexion and not all(e.connexion for e in resultat.etapes):
        echec.explication = (tr("The login failed, so this test did not start. Check the account in .env, then pages/login.py. ")
                             + echec.explication)
    elif echec and not echec.bloc.principal:
        echec.explication = (tr("The precondition \"{0}\" failed, so this test could not be played. ", echec.bloc.nom)
                             + echec.explication)
    secrets = [remplacer_variables(p.etape.valeur) for p in test.plan if p.etape.secret and p.etape.valeur]
    for cle, s in sessions.items():
        resultat.captures[cle] = s.har
        echanges, statiques = lire_capture(s.har, secrets)
        for x in echanges:
            x.utilisateur = s.utilisateur
        resultat.echanges += echanges
        resultat.statiques += statiques
        for i, onglet in enumerate(s.onglets if cfg.video else [], 1):
            nom = f"evidence_{len(resultat.videos) + 1}_{s.utilisateur}.webm"
            try:
                onglet.video.save_as(str(dossier / nom))
                resultat.videos.append((nom, s.utilisateur + (tr(", tab {0}", i) if i > 1 else "")))
            except (Error, AttributeError):
                pass
    resultat.echanges.sort(key=lambda x: x.debut)
    resultat.execution = {"unique": EXECUTION["unique"], "memo": dict(EXECUTION["memo"])}
    _relier(resultat)
    trancher(resultat, deja_reussi(test, cfg.url))
    return resultat
