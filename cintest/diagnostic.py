"""Dit si un échec vient plutôt du test, de l'application ou de l'environnement."""
import hashlib
import json
import re
from pathlib import Path

from .i18n import tr
from .modeles import RACINE

TEST = tr("Cintest test")
APPLICATION = tr("Application")
ENVIRONNEMENT = tr("Environment")
INCERTAIN = tr("To check: test or application")


def expliquer(erreur: str, assertion: bool, selecteur: str) -> tuple[str, str]:
    """Renvoie (origine probable, explication)."""
    e = erreur.lower()
    ou = f" ({selecteur})" if selecteur else ""
    if "net::err" in e or "ns_error" in e:
        return ENVIRONNEMENT, tr("The page cannot be reached. Check your network or VPN, the address in .env and \"path\" in pages/.")
    if "has been closed" in e or "crashed" in e:
        return ENVIRONNEMENT, tr("The browser was closed during the test.")
    if "strict mode violation" in e:
        return TEST, tr("The selector{0} finds several elements. Make it more precise, or add .first at the end.", ou)
    if "unexpected token" in e or "not a valid selector" in e or "unknown engine" in e:
        return TEST, tr("The selector{0} is badly written.", ou)
    if "is not an <input>" in e or "not a checkbox" in e or "not a <select>" in e \
            or "is not a <select>" in e or "input[type=" in e and "cannot" in e or "malformed value" in e:
        return TEST, tr("This action or value does not suit this type of element{0}.", ou)
    if "did not find some options" in e:
        return TEST, tr("The requested value does not exist in the list. Check your file in data/.")
    if assertion:
        return INCERTAIN, tr("The expected result did not appear on the screen.")
    if "intercepts pointer events" in e:
        return INCERTAIN, tr("Another element covers this one (a window, a message or a list still open).")
    if "element is not enabled" in e:
        return INCERTAIN, (tr("The element is there but disabled. A step or a required data may be missing before it."))
    if "element is not visible" in e:
        return INCERTAIN, tr("The element exists but is hidden. A step may be missing to show it.")
    if "timeout" in e and "locator resolved to" in e:
        return INCERTAIN, tr("The element is there, but the action could not finish in time. The page may b"
                             "e slow or still loading: see the video, or increase timeout_seconds in config.yaml.")
    if "timeout" in e:
        return INCERTAIN, (tr("Element not found. First check the selector{0}, then see in the video whether the application is on "
                              "the right screen.", ou))
    return INCERTAIN, tr("See the technical detail and the video.")


# ---------- verdict ----------

ANOMALIE, A_CORRIGER, A_VERIFIER = "probable bug", "test to fix", "to check"
PANNE = "environment"
VERDICTS = {APPLICATION: ANOMALIE, TEST: A_CORRIGER, ENVIRONNEMENT: PANNE, INCERTAIN: A_VERIFIER}
COUPURES = re.compile(r"ERR_(CONNECTION|NAME|INTERNET|ADDRESS|TIMED_OUT|NETWORK|PROXY|TUNNEL|SSL)|NS_ERROR_(NET|UNKNOWN_HOST|CONNECTION)", re.I)
CONSEILS = {
    ANOMALIE: tr("Watch the video. If it confirms the difference, create the ticket proposed in the summary."),
    A_CORRIGER: tr("The application is not the cause. Fix the test as shown, then run it again."),
    PANNE: tr("The application could not be tested. Check your network or VPN and the address, then run again "
              "later."),
    A_VERIFIER: tr("Watch the video: is the screen correct? Yes: fix the test. No: it is a bug, and its ticket is ready "
                   "in the summary."),
    "blocked": tr("The tested feature was not checked. First fix what blocks it, then run again."),
    "observed": tr("No expected result is written: this test proves nothing. Complete \"expected\"."),
}


def empreinte(test, url: str) -> str:
    """Change dès que le test, ses sélecteurs, ses données ou l'adresse changent. Ne contient aucun secret."""
    contenu = [url]
    for p in test.plan:
        e = p.etape
        if hasattr(e, "model_dump_json"):           # ancien format parcours/
            contenu.append(e.model_dump_json())
            continue
        contenu += [e.texte, e.cible, e.valeur, str(e.http), str(e.fois), str(e.ignoree), e.etat, *e.fichiers]
        if e.calcul:
            contenu += [e.calcul.nom, (RACINE / "calculations" / Path(e.calcul.fichier).name).read_text(encoding="utf-8"),
                        str({k: v for k, v in e.calcul.parametres.items() if v[0] == "data"})]
    return hashlib.sha256("\n".join(contenu).encode()).hexdigest()[:20]


def _lire_reussites() -> dict:
    try:
        lu = json.loads((RACINE / "reports" / "passed.json").read_text(encoding="utf-8"))
        return lu if isinstance(lu, dict) else {}
    except (OSError, ValueError):
        return {}


def noter_reussite(test, url: str, quand: str):
    """Un test qui a déjà réussi, sans changement depuis, est une preuve plus solide quand il échoue."""
    lues = _lire_reussites()
    lues[test.nom] = {"empreinte": empreinte(test, url), "date": quand}
    f = RACINE / "reports" / "passed.json"
    f.parent.mkdir(exist_ok=True)
    f.write_text(json.dumps(lues, ensure_ascii=False, indent=1), encoding="utf-8")


def deja_reussi(test, url: str) -> str:
    """Date de la dernière réussite du même test, ou rien."""
    lu = _lire_reussites().get(test.nom)
    return lu["date"] if isinstance(lu, dict) and lu.get("empreinte") == empreinte(test, url) else ""


def trancher(resultat, reussite: str):
    """L'application n'est accusée qu'avec une preuve. Dans le doute, on demande de vérifier."""
    for echec in resultat.echecs:
        action = next((e for e in reversed(resultat.etapes[:echec.numero]) if e.debut and not e.verification), None)
        siens = [x for x in resultat.echanges if action and x.etape == action.numero]
        panne = next((x for x in siens if x.statut >= 500), None)
        refus = next((x for x in siens if x.statut in (401, 403) or 400 <= x.statut < 500 and x.methode != "GET"), None)
        coupure = next((x for x in siens if x.statut <= 0 and COUPURES.search(x.erreur)), None)
        if panne:
            texte, echec.origine = expliquer_code(panne.statut)
            if str(panne.statut) not in echec.explication:
                echec.explication += tr(" The server answered {0} to {1} {2}: {3}", panne.code, panne.methode, panne.chemin, texte)
        elif coupure:
            echec.origine = ENVIRONNEMENT
            echec.explication += tr(" The network was cut during {0} {1}.", coupure.methode, coupure.chemin)
        elif echec.origine == ENVIRONNEMENT:
            pass
        elif refus:
            if echec.origine != TEST:
                echec.origine = INCERTAIN
            if str(refus.statut) not in echec.explication:
                echec.explication += (tr(" The server answered {0} to {1} {2}. ", refus.code, refus.methode, refus.chemin)
                                      + expliquer_code(refus.statut)[0])
            if refus.statut in (400, 409, 422):
                echec.explication += (tr(" A data already used by a previous test can be enough to cause this: try \"{{unique}}\" in its value."))
        elif any(e.refus for e in resultat.etapes) and echec.origine != TEST:
            echec.origine = INCERTAIN
            echec.explication += tr(" An unexpected confirmation window was refused during this test, see \"Good to know\".")
        elif echec.constat and echec.origine in (APPLICATION, INCERTAIN):
            echec.origine = APPLICATION if reussite else INCERTAIN
            echec.explication += (tr(" This same test passed on {0}.", reussite) if reussite else
                                  tr(" This test has never passed in this form: first check the test."))
        elif reussite:          # une action impossible alors que le test n'a pas changé
            echec.origine = INCERTAIN
            echec.explication += (tr(" This same test passed on {0}: the application or its data has changed. If this change is intended, "
                                     "update pages/; otherwise, it is a bug.", reussite))
        autre = next((x for x in resultat.echanges if x.statut >= 500 and x not in siens), None)
        if autre and not panne:
            echec.explication += (tr(" Also worth reporting: {0} {1} answered {2} during this test, with no proven link to this failure.", autre.methode, autre.chemin, autre.code))


def expliquer_code(code: int) -> tuple[str, str]:
    if code in (502, 503, 504):
        return (tr("The server is unavailable or under maintenance. Run again later; if it continues, report it."),
                ENVIRONNEMENT)
    if code >= 500:
        return tr("The server met an internal error: this is a bug in the application."), APPLICATION
    if code == 401:
        return tr("The session is not recognised by the server."), INCERTAIN
    if code == 403:
        return tr("This user is not allowed to do this action. Check the role used."), INCERTAIN
    if code == 404:
        return tr("This address or item does not exist on the server."), INCERTAIN
    if code in (400, 409, 422):
        return tr("The server refused the data sent. Compare it with its response, in the Network section."), INCERTAIN
    if code >= 400:
        return tr("The server refused the request."), INCERTAIN
    return tr("The server accepted the request, but with a different code than expected."), INCERTAIN
