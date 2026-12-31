import json
import re

import pytest

from cintest import jeux, gabarits, pages, reseau
from cintest.modeles import ErreurCintest
from appli_demo import MDP
from test_cintest import banc  # noqa: F401
from test_pages import charger, modifier, preparer, projet  # noqa: F401


def har(*lignes):
    def entree(methode, url, statut, corps="", genre="application/json", recu="{}", ressource="fetch"):
        return {"startedDateTime": "2026-12-28T10:00:00.000Z", "time": 5, "_resourceType": ressource,
                "request": {"method": methode, "url": url, "headers": [{"name": "Authorization", "value": "Bearer abcdef"},
                                                                       {"name": "Cookie", "value": "sid=abcdef"}],
                            "postData": {"text": corps, "mimeType": genre}},
                "response": {"status": statut, "statusText": "", "headers": [], "content": {
                    "text": recu, "mimeType": "application/json"}}, "timings": {"wait": 4}}
    return json.dumps({"log": {"entries": [entree(*x) for x in lignes]}})


def test_masquage(tmp_path, monkeypatch):
    monkeypatch.setenv("X_PASSWORD", "p&é ss1")
    f = tmp_path / "a.har"
    f.write_text(har(
        ("POST", "http://x/login?token=ttt111", 200, "u=alice&p=p%26%C3%A9+ss1", "application/x-www-form-urlencoded",
         '{"access_token":"zzz999","nom":"Zoé"}'),
        ("POST", "http://x/f", 201, '--b\r\nContent-Disposition: form-data; name="titre"\r\n\r\nA\r\n--b\r\nContent-Disposition: '
         'form-data; name="pj"; filename="c.pdf"\r\nContent-Type: application/pdf\r\n\r\n%PDFsecret\r\n--b--',
         "multipart/form-data; boundary=b")), encoding="utf-8")
    e, _ = reseau.lire_capture(f)
    tout = repr(e)
    for secret in ("ttt111", "ss1", "zzz999", "abcdef", "%PDF"):
        assert secret not in tout
    assert "u = alice" in e[0].envoye and "Zoé" in e[0].recu and e[0].code == "200 OK"
    assert "titre = A" in e[1].envoye and "c.pdf" in e[1].envoye


def test_requetes_enregistrees_et_gabarit(projet, monkeypatch):  # noqa: F811
    for m in (reseau,):
        monkeypatch.setattr(m, "RACINE", projet)
    f = projet / "a.har"
    f.write_text(har(("POST", "http://x/auth", 200, '{"u":"valeur_tapee"}')), encoding="utf-8")
    reseau.enregistrer_requetes("login", f, {"x"})
    f.write_text(har(("POST", "http://x/auth", 200), ("GET", "http://x/api/villes", 200),
                     ("POST", "http://x/api/orders", 201, '{"titre":"valeur_tapee"}'),
                     ("GET", "http://x/api/orders/42", 200), ("GET", "http://pub/x", 200),
                     ("GET", "http://x/a.png", 200, "", "", "", "image")), encoding="utf-8")
    assert reseau.enregistrer_requetes("create_order", f, {"x"}) == 3
    pages.synchroniser_catalogue()
    texte = (projet / "requests" / "create_order.yaml").read_text(encoding="utf-8")
    assert "titre" in texte and "valeur_tapee" not in texte
    assert "status(POST, /api/orders, 201)" in (projet / "catalog" / "create_order.yaml").read_text(encoding="utf-8")
    gabarits.nouveau_scenario("essai", ["create_order"], ["creator"])
    s = (projet / "scenarios" / "essai.yaml").read_text(encoding="utf-8")
    assert "\n  - status(POST, /api/orders, 201)" in s and "\n  # - status(GET, /api/orders/*, 200)" in s
    jeux.creer("essai", pages.synchroniser_catalogue())
    d = projet / "data" / "essai.yaml"
    d.write_text(re.sub(r"(?m)^(  \w+:) .*", r"\1 skip", d.read_text(encoding="utf-8")), encoding="utf-8")
    assert not next(t for t in charger() if t.origine == "essai").observation


@pytest.mark.parametrize("ligne, attendu", [
    ("status(POSTE, /a, 200)", "POST"), ("status(POST, a, 200)", "commencer par /"),
    ("status(POST, /a, 999)", "code HTTP incorrect"), ("status(POST, /a)", "méthode, chemin, code")])
def test_erreurs_statut(projet, ligne, attendu):  # noqa: F811
    modifier(projet / "scenarios" / "create_order.yaml", "- see(button, enregistrer)", f"- {ligne}")
    with pytest.raises(ErreurCintest, match=attendu):
        charger()


def test_codes_et_chemins():
    assert reseau.code_accepte("2xx", 204) and reseau.code_accepte("200|201", 201)
    assert not reseau.code_accepte("20", 201) and not reseau.code_accepte("2xx", 302)
    assert reseau.correspond("/api/m/*", "http://x/api/m/4?z=1") and not reseau.correspond("/api/m", "http://x/api/m/4")
    assert reseau.generaliser("/a/42/b/3f2504e0-4f89-11d3-9a0c-0305e82c3301") == "/a/*/b/*"


@pytest.fixture
def ticket(banc):  # noqa: F811
    preparer(banc)
    d = banc.dossier
    for x in ("scenarios", "data"):
        (d / x / "create_order.yaml").unlink()
    (d / "pages" / "ticket.py").write_text('''class PageTicket:
    path = "/"
    def __init__(self, page):
        self.field_titre = page.get_by_label("Titre")
        self.button_creer = page.get_by_role("button", name="Créer")
''', encoding="utf-8")
    (d / "data" / "ticket.yaml").write_text('set_1:\n  titre: "Été"\n  code: "201"\n', encoding="utf-8")

    def ecrire(attendus, fois=1, steps=True):
        (d / "scenarios" / "t.yaml").write_text(
            "name: t\nuser: creator\npages: [ticket]\ndata: ticket\n"
            + (f"steps:\n  - fill(field, titre, titre)\n  - click(button, creer) x {fois}\n" if steps else "")
            + "expected:\n" + "".join(f"  - {a}\n" for a in attendus), encoding="utf-8")
    banc.ecrire = ecrire
    return banc


def test_statut_reussi_et_rapport(ticket):
    ticket.ecrire(["status(POST, /api/tickets, code)", "response_contains(GET, /api/tickets/*, titre)",
                   "status(GET, /api/tickets/*, 200 OK)", "no_http_error()"], fois=3)
    assert ticket.lancer("play", "t") == 0
    assert "201 Created x 3" in ticket.sortie
    html = ticket.rapport()
    assert "Network" in html and "Payload envoyé" in html and "/api/tickets: 201 Created" in html
    assert "&#34;titre&#34;: &#34;Été&#34;" in html
    session = next(iter(ticket.application.sessions.values()))
    for f in ticket.dossier.glob("reports/**/*"):
        if f.is_file():
            contenu = f.read_bytes()
            assert MDP.encode() not in contenu
            for s in ticket.application.sessions.values():
                assert s["jeton"].encode() not in contenu
    assert session


@pytest.mark.parametrize("code, origine", [(500, "Application."), (422, "À vérifier")])
def test_statut_en_erreur(ticket, code, origine):
    ticket.application.panne = code
    ticket.ecrire(["status(POST, /api/tickets, 201)"])
    assert ticket.lancer("play", "t") == 1
    assert re.search(rf"Origine probable : {origine}.*a répondu {code} .* au lieu de 201", ticket.sortie)
    assert "détail de la panne" in ticket.rapport() and f"HTTP : {code}" in ticket.sortie


def test_requete_automatique_sur_ordinateur_lent():
    from types import SimpleNamespace

    def trouver(instants, moments):
        return reseau._declencheurs([SimpleNamespace(methode="GET", chemin="/api/x", debut=t) for t in instants], moments)
    clics = [(0.1, "a"), (1.0, "b"), (2.0, "z")]
    assert set(trouver([0.6, 1.2, 1.95, 2.4, 3.0, 3.75], clics)) == {reseau.ARRIERE_PLAN}
    # une requête envoyée une seule fois par clic appartient à ce clic, même si les clics sont presque réguliers
    assert trouver([0.1, 0.9, 1.5, 2.3], [(0.1, "a"), (0.9, "b"), (1.5, "c"), (2.3, "d")]) == ["a", "b", "c", "d"]


def test_element_trouve_mais_action_trop_longue():
    from cintest import diagnostic
    trouve = "Timeout 3000ms exceeded.\nCall log:\n - waiting for locator\n - locator resolved to <button>"
    assert "timeout_seconds" in diagnostic.expliquer(trouve, False, "")[1]
    assert "timeout_seconds" not in diagnostic.expliquer("Timeout 3000ms exceeded. waiting for locator", False, "")[1]


def test_derniere_reponse_en_erreur(ticket, monkeypatch):
    """Trois envois : la dernière réponse arrive après les autres et en erreur. Le test ne doit pas réussir."""
    import time
    normal, recus = ticket.application.do_POST, []

    def do_POST(self):
        if self.path != "/api/tickets":
            return normal(self)
        recus.append(1)
        if len(recus) < 3:
            return normal(self)
        self.corps()
        time.sleep(0.6)
        self.rep(500, "{}", "application/json")
    monkeypatch.setattr(ticket.application, "do_POST", do_POST)
    ticket.ecrire(["status(POST, /api/tickets, 201)"], fois=3)
    assert ticket.lancer("play", "t") == 1
    assert len(recus) == 3 and "500" in ticket.sortie


def test_requete_jamais_partie_et_connexion_seule(ticket):
    ticket.ecrire(["status(DELETE, /api/tickets, 204)"])
    assert ticket.lancer("play", "t") == 1
    assert "Aucune requête DELETE /api/tickets" in ticket.sortie and "POST /api/tickets" in ticket.sortie
    ticket.ecrire(["status(POST, /login, 302)"], steps=False)
    assert ticket.lancer("play", "t") == 0


@pytest.fixture
def preuves(ticket):
    d = ticket.dossier
    (d / "pages" / "preuves.py").write_text('''class PagePreuves:
    path = "/preuves"
    def __init__(self, page):
        self.button_envoyer = page.get_by_role("button", name="Envoyer")
        self.text_bienvenue = page.get_by_text("Bienvenue")
        self.text_enregistre = page.get_by_text("Enregistré")
        self.text_total = page.get_by_text("Total : 5")
''', encoding="utf-8")

    def ecrire(*attendus, bouton="envoyer"):
        (d / "scenarios" / "t.yaml").write_text(
            f"name: t\nuser: creator\npages: [preuves]\nsteps:\n  - goto(preuves)\n  - click(button, {bouton})\n"
            "expected:\n" + "".join(f"  - see(text, {a})\n" for a in attendus), encoding="utf-8")
    ticket.ecrire = ecrire
    return ticket


def bilan(banc):  # noqa: F811
    c = max((banc.dossier / "reports" / "runs").glob("*"))
    return (c / "summary.html").read_text(encoding="utf-8"), (c / "jira_bugs.csv").exists(), (c / "junit.xml").read_text(encoding="utf-8")


def test_preuves_sans_ordre_et_verdicts(preuves):
    """Le total arrive après la disparition du message : tout ordre d'écriture doit réussir."""
    for ordre in (("total", "enregistre", "bienvenue"), ("enregistre", "total")):
        preuves.ecrire(*ordre)
        assert preuves.lancer("play", "t") == 0
        assert ("Déjà à l'écran avant « click(button, envoyer) » : see(text, bienvenue)" in preuves.sortie) == (len(ordre) == 3)
    # le même test a déjà réussi : l'application est accusée, avec un ticket
    preuves.application.panne = 1
    assert preuves.lancer("play", "t") == 1
    assert "ANOMALIE PROBABLE" in preuves.sortie and "Ce même test avait réussi le" in preuves.sortie
    html, ticket_pret, junit = bilan(preuves)
    assert "Anomalies probables" in html and ticket_pret and 'failures="1"' in junit
    # test modifié, jamais réussi : on demande de vérifier, et toutes les preuves manquantes sont citées
    preuves.ecrire("total", "enregistre", "bienvenue", "total")
    assert preuves.lancer("play", "t") == 1
    assert "À VÉRIFIER" in preuves.sortie and preuves.sortie.count("[échouée]") == 2 and "encore jamais réussi" in preuves.sortie
    html, ticket_pret, junit = bilan(preuves)
    assert "À vérifier par vous" in html and "afficher le ticket" in html and not ticket_pret and 'failures="0"' in junit


def test_selecteur_faux_ou_ecran_change(preuves):
    preuves.ecrire("total")
    assert preuves.lancer("play", "t") == 0
    f = preuves.dossier / "pages" / "preuves.py"
    bon = f.read_text(encoding="utf-8")
    f.write_text(bon.replace('name="Envoyer"', 'name="Envoyé"'), encoding="utf-8")
    assert preuves.lancer("play", "t") == 1 and "À VÉRIFIER" in preuves.sortie
    f.write_text(bon.replace('get_by_role("button", name="Envoyer")', 'locator("h1, button")'), encoding="utf-8")
    assert preuves.lancer("play", "t") == 1 and "TEST À CORRIGER" in preuves.sortie
    assert not bilan(preuves)[1]


@pytest.mark.parametrize("statut, methode, erreur, constat, reussite, attendu", [
    (500, "GET", "", False, "", "probable bug"), (503, "GET", "", True, "hier", "environment"),
    (0, "POST", "net::ERR_INTERNET_DISCONNECTED", True, "hier", "environment"), (0, "GET", "net::ERR_ABORTED", True, "hier", "probable bug"),
    (422, "POST", "", True, "hier", "to check"), (403, "GET", "", True, "hier", "to check"),
    (404, "GET", "", True, "hier", "probable bug"), (200, "POST", "", True, "", "to check"),
    (200, "POST", "", False, "hier", "to check")])
def test_application_accusee_seulement_avec_preuve(statut, methode, erreur, constat, reussite, attendu):
    from types import SimpleNamespace

    from cintest import diagnostic, fonctionnel
    bloc = SimpleNamespace(principal=True)
    r = fonctionnel.ResultatParcours("t")
    r.etapes = [fonctionnel.ResultatEtape(1, "clic", bloc=bloc, debut=1, statut="passed"),
                fonctionnel.ResultatEtape(2, "voir", bloc=bloc, debut=2, statut="failed", verification=True,
                                          constat=constat, origine=diagnostic.INCERTAIN)]
    r.echanges = [reseau.Echange(methode, "http://x/a", "/a", "fetch", statut, "", 1, 5, erreur=erreur, etape=1)]
    diagnostic.trancher(r, reussite)
    assert r.verdict == attendu, r.echec.explication
    # une erreur 500 d'une autre action est signalée, sans servir de preuve
    r.echec.origine, r.echec.constat = diagnostic.INCERTAIN, False
    r.echanges = [reseau.Echange("GET", "http://x/b", "/b", "fetch", 500, "", 1, 5, etape=0)]
    diagnostic.trancher(r, "")
    assert r.verdict == "to check" and "/b a répondu 500" in r.echec.explication
