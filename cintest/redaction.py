"""Traduit les scénarios en cas de test rédigés, lisibles par toute l'équipe."""
from dataclasses import dataclass, field

from .i18n import guillemets, tr
from .modeles import valeur_lisible
from .scenarios import EtapePage

NOMS = {"field": tr("the field"), "button": tr("the button"), "checkbox": tr("the checkbox"), "link": tr("the link"), "dropdown": tr("the dropdown"),
        "element": tr("the element"), "option": tr("the suggestion"), "file": tr("the attachment"), "text": tr("the text"), "title": tr("the title")}


@dataclass
class Ligne:
    action: str
    donnee: str = ""
    attendu: str = ""
    etapes: list = field(default_factory=list)      # étapes techniques correspondantes


def _objet(e: EtapePage) -> str:
    genre, _, nom = e.attribut.partition("_")
    return f"{NOMS.get(genre, NOMS['element'])} {guillemets(' '.join(e.libelle.split()) or nom.replace('_', ' '))}"


def action_lisible(e) -> str:
    page = e.page.replace("_", " ")
    objet = _objet(e) if e.attribut else ""
    phrase = {
        "goto": tr("Open the page \"{0}\"", page), "click": tr("Click {0}", objet),
        "click_row": tr("On the row that contains the data, click {0}", objet),
        "check": f"Cocher {objet}", "uncheck": tr("Uncheck {0}", objet),
        "press_enter": tr("Press Enter in {0}", objet), "fill": tr("Fill in {0}", objet),
        "select": tr("Choose a value in {0}", objet), "upload": f"Ajouter {objet}",
        "select_option": tr("Choose the suggestion in the list"), "click_text": tr("Click the text"),
        "answer": tr("In the confirmation window, click \"{0}\"", 'OK' if e.etat == 'yes' else 'Annuler'),
        "remember": tr("Note the value \"{0}\" returned by the server", e.champ),
        "remember_text": tr("Note the value shown by {0}", objet)}.get(e.action, e.texte)
    if e.action == "fill" and not e.valeur:
        phrase = f"Vider {objet}"
    return phrase + (tr(" ({0} times)", e.fois) if e.fois > 1 else "")


def attendu_lisible(e) -> str:
    v = guillemets(valeur_lisible(e.valeur))
    objet = _objet(e) if e.attribut else ""
    objet = objet[:1].upper() + objet[1:]
    if e.http:
        methode, chemin, code = e.http
    if e.action == "verify_calculation":
        return tr("{0} is equal to the calculation \"{1}\" ({2}).", objet, e.calcul.nom.replace('_', ' '), ', '.join(e.calcul.parametres))
    if e.action == "verify_state":
        mots = {"checked": tr("checked"), "unchecked": tr("not checked"), "enabled": "actif", "disabled": "inactif", "empty": "vide",
                "filled": "rempli"}
        return tr("{0} is {1}.", objet, mots.get(e.etat, e.etat))
    return {"verify": tr("{0} has the value {1}", objet, v), "verify_count": tr("{0}: {1} element(s) shown", objet, v),
            "see": tr("{0} is shown", objet), "dont_see": tr("{0} is not shown", objet),
            "see_text": tr("The text {0} is shown", v), "dont_see_text": tr("The text {0} is not shown", v),
            "url_contains": tr("The address of the page contains {0}", v),
            "status": e.http and tr("The server answers {0} to {1} {2}", code, methode, chemin),
            "response_contains": e.http and tr("The response to {0} {1} contains {2}", methode, chemin, v),
            "no_http_error": tr("No request is in error")}[e.action] + "."


def rediger(test) -> list[Ligne]:
    """Étapes d'un cas de test : chaque vérification complète l'action qui la précède."""
    lignes, bloc = [], None
    for numero, p in enumerate(test.plan, 1):
        e = p.etape
        if getattr(e, "ignoree", False) or p.bloc.niveau > 1:
            continue
        if p.bloc is not bloc:
            change, bloc = bloc is not None, p.bloc
            if not bloc.principal:
                lignes.append(Ligne(tr("Precondition: run the test case \"{0}\" with the role \"{1}\"", bloc.nom, bloc.utilisateur),
                                    tr("Data set: {0}", bloc.jeu) if bloc.jeu else "", tr("The test case passes.")))
            elif p.connexion:
                lignes.append(Ligne(tr("Log in with the role \"{0}\"", bloc.utilisateur), tr("[test account]")))
            elif change:
                lignes.append(Ligne(tr("With the role \"{0}\", go back to the home page", bloc.utilisateur)))
        if not bloc.principal or p.connexion and not e.verification:
            lignes[-1].etapes.append(numero)
            continue
        if e.verification:
            if not lignes:
                lignes.append(Ligne(tr("Observe the application")))
            lignes[-1].attendu = "\n".join(x for x in (lignes[-1].attendu, attendu_lisible(e)) if x)
            lignes[-1].etapes.append(numero)
        else:
            lignes.append(Ligne(action_lisible(e), "******" if e.secret else valeur_lisible(e.valeur), etapes=[numero]))
    return lignes


def titre(test) -> str:
    return (test.description or test.origine.replace("_", " ")).strip().rstrip(".")


def identifiant(test) -> str:
    return test.reference or test.cle_jira or test.origine
