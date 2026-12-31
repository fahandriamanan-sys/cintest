"""L'enregistreur dans un vrai navigateur, piloté comme par une personne."""
import re
import os

import pytest
import yaml
from playwright.sync_api import sync_playwright

from appli_demo import BLOCS, MDP, demarrer
from cintest import diagnostic, jeux, calculs, enregistreur, fonctionnel, gabarits, modeles, navigateurs, pages, reseau, scenarios
from test_pages import projet  # noqa: F401

NAVIGATEURS = ["chromium"] + ([os.environ["CINTEST_FIREFOX"]] if os.environ.get("CINTEST_FIREFOX") else [])


@pytest.fixture(params=NAVIGATEURS, ids=lambda p: "firefox" if "firefox" in p.lower() else p)
def studio(projet, monkeypatch, request):  # noqa: F811
    srv, appli = demarrer()
    for d in ("pages/create_order.py", "data/create_order.yaml", "scenarios/create_order.yaml"):
        (projet / d).unlink()
    p = projet / "pages" / "login.py"
    p.write_text(p.read_text(encoding="utf-8").replace('name="Session"', 'name="Nom d\'utilisateur"')
                 .replace('"/auth/"', '"/login"'), encoding="utf-8")
    for m in (jeux, diagnostic, reseau, fonctionnel, calculs):
        monkeypatch.setattr(m, "RACINE", projet)
    monkeypatch.setenv("TEST_USER", "alice")
    monkeypatch.setenv("TEST_PASSWORD", MDP)
    cfg = cfg_ = modeles.Config(application="x", url=f"http://127.0.0.1:{srv.server_port}", navigateur=request.param,
                         delai_max_secondes=5, connexion=[
                             "goto(login)", "fill(field, session, username)",
                             "fill(field, password, password)", "click(button, se_connecter)",
                             "see(title, tableau_de_bord)"])

    class Studio:
        application, dossier = appli, projet
        cfg = cfg_

        def enregistrer(self, nom, pilote, connexion=True):
            steps = scenarios.etapes_connexion(cfg, pages.synchroniser_catalogue(),
                                                ("TEST_USER", "TEST_PASSWORD")) if connexion else []
            har = projet / "x.har"

            def jouer(page):
                pilote(page)
                if not page.is_closed():
                    page.wait_for_timeout(200)
                    page.get_by_role("button", name="Terminer").click()
            gestes, debut, renommees = enregistreur.enregistrer(cfg, nom, har, steps, pages.donnees_connues(nom), jouer)
            self.modifies = pages.renommer_donnees(nom, renommees)
            moments = []
            _, _, revoir, exemples = pages.enregistrer_page(nom, gestes, moments)
            reseau.enregistrer_requetes(nom, har, cfg.domaines, depuis=debut if connexion else 0, moments=moments)
            har.unlink()
            pages.ecrire_catalogue(pages.lire_page(nom))
            gabarits.modele_de_page(pages.lire_page(nom), exemples)
            self.revoir = revoir
            if nom == "login":
                self.message = gabarits.remplir_connexion(pages.lire_page(nom))
            f = projet / "catalog" / "templates" / f"{nom}.yaml"
            return f.read_text(encoding="utf-8") if f.exists() else ""

        def etapes(self, page):
            gabarits.nouveau_scenario("essai", [page], ["creator"])
            return yaml.safe_load((projet / "scenarios" / "essai.yaml").read_text(encoding="utf-8"))

        def remplir(self, valeurs, nom="essai"):
            """Crée les données du scénario par la commande « createdata », puis remplit chaque valeur."""
            f = projet / "data" / f"{nom}.yaml"
            f.unlink(missing_ok=True)
            jeux.creer(nom, pages.synchroniser_catalogue())
            vides = {k for k, v in yaml.safe_load(f.read_text(encoding="utf-8"))["set_1"].items() if v is None}
            assert vides == set(valeurs)
            f.write_text(yaml.safe_dump({"set_1": valeurs}), encoding="utf-8")
            return f

        def rejouer(self, nom, verdict=True):
            cfg.video = False
            [t] = scenarios.charger_tests(cfg, nom)
            with sync_playwright() as pw:
                nav = navigateurs.ouvrir(pw, cfg, False)
                r = fonctionnel.executer_parcours(nav, t, cfg, projet, projet / "tmp")
                nav.close()
            self.resultat = r
            assert not verdict or r.verdict == "passed", [(x.description, x.statut, x.explication) for x in r.etapes]
    yield Studio()
    srv.shutdown()


def nommer(page, nom):
    page.locator("[data-cintest=nom]").wait_for()
    page.keyboard.type(nom)
    page.keyboard.press("Enter")
    page.locator("[data-cintest=nom]").wait_for(state="detached")


def sans_question(page):
    page.wait_for_timeout(150)
    assert page.locator("[data-cintest=nom]").count() == 0


def test_commande_noms_exemples_sans_doublon(studio):
    def pilote(page):
        page.get_by_role("link", name="Nouvelles Commandes").click()
        mat = page.get_by_label("Insérer le numéro du client")
        mat.click()
        nommer(page, "Numero agent")
        assert mat.input_value() == "" and mat.evaluate("e => e === document.activeElement")
        page.keyboard.type("1042")
        page.get_by_role("button", name="Sélectionner un type").click()
        page.get_by_text("Livraison express").click()
        nommer(page, "type_livraison")
        page.get_by_role("button", name="Sélectionner un objectif").click()
        page.get_by_role("option", name="Vente directe", exact=True).click()
        boite = page.locator("[data-cintest=nom]")
        page.keyboard.type("numero_agent")
        page.keyboard.press("Enter")
        assert "déjà utilisé" in boite.inner_text()         # nom déjà pris
        for _ in range(20):
            page.keyboard.press("Backspace")
        nommer(page, "objectif")
        page.get_by_label("Décrivez").click()
        nommer(page, "description")
        page.keyboard.type("Visite\nannuelle")
        for bouton, nom, ville in (("départ", "ville_depart", "Paris"), ("d'arrivée", "ville_arrivee", "Lyon")):
            page.get_by_role("button", name=bouton).click()
            page.get_by_label("Rechercher une ville").locator("visible=true").click()
            nommer(page, nom)
            page.keyboard.type(ville)
            page.get_by_role("option", name=ville).locator("visible=true").click()
            sans_question(page)                             # recherche déjà nommée : le choix ne redemande rien
        page.locator("#d1").fill("2027-01-11")
        nommer(page, "date_depart")
        page.get_by_label("Aller-retour").click()
        page.get_by_label("Montant").focus()
        page.keyboard.press("6")                            # au clavier, sans clic : la touche n'est pas perdue
        nommer(page, "montant")
        page.keyboard.type("00")
        assert page.get_by_label("Montant").input_value() == "600"
        page.get_by_label("Utilisé").first.click()
        with page.expect_file_chooser() as choix:
            page.get_by_text("Ajouter un ou plusieurs fichiers").click()
        choix.value.set_files(str(studio.dossier / "a.pdf"))
        nommer(page, "justificatif")
        mat.click()                                         # retour sur un champ déjà nommé
        sans_question(page)
        mat.fill("9999")
        page.get_by_role("button", name="Enregistrer").click()
        page.get_by_role("button", name="Oui, envoyer").click()
        page.get_by_text("Demande expédiée").wait_for()
        page.get_by_role("button", name="Vérifier un élément").click()
        page.get_by_text("Demande expédiée").click()
        page.keyboard.press("1")
    (studio.dossier / "a.pdf").write_bytes(b"%PDF")
    donnees = studio.enregistrer("create_order", pilote)
    print(donnees)
    jeu = yaml.safe_load(donnees)["default_values"]
    assert list(jeu) == ["numero_agent", "type_livraison", "objectif", "description", "ville_depart", "ville_arrivee",
                         "date_depart", "montant", "justificatif"]
    assert not any(jeu.values())
    for ligne in ("exemple : 9999", "exemple : Livraison express", "exemple : Vente directe", "exemple : Paris",
                  "exemple : Lyon", "exemple : 600", "exemple : a.pdf", "exemple : Visite annuelle", "exemple : 2027-01-11"):
        assert ligne in donnees, ligne
    s = studio.etapes("create_order")
    print(s, (studio.dossier / "pages" / "create_order.py").read_text(encoding="utf-8"))
    assert s["steps"] == [{"click(link, nouvelles_commandes)": [
        "fill(field, numero_agent, numero_agent)",
        {"click(button, selectionner_un_type)": ["select(option, type_livraison, type_livraison)"]},
        {"click(button, selectionner_un_objectif)": ["select(option, objectif, objectif)"]},
        "fill(field, description, description)",
        {"click(button, inserer_le_lieu_de_depart)": [
            {"fill(field, ville_depart, ville_depart)": ["select(option, ville_depart, ville_depart)"]}]},
        {"click(button, inserer_le_lieu_d_arrivee)": [
            {"fill(field, ville_arrivee, ville_arrivee)": ["select(option, ville_arrivee, ville_arrivee)"]}]},
        "fill(field, date_depart, date_depart)", "check(checkbox, aller_retour)", "fill(field, montant, montant)",
        "uncheck(checkbox, utilise)", "upload(file, justificatif, justificatif)",
        {"click(button, enregistrer)": ["click(button, oui_envoyer)"]}]}]
    assert "see(text, demande_expediee)" in s["expected"]
    assert {"click(button, oui_envoyer)": ["status(POST, /api/orders, 201)"]} in s["expected"]
    assert studio.application.orders[0]["mat"] == "9999" and studio.application.logins == 1
    # on remplit seulement les valeurs, puis le scénario pré-rempli passe tel quel
    valeurs = {"numero_agent": "1", "type_livraison": "Livraison express", "objectif": "Vente directe",
               "description": "D", "ville_depart": "Lille", "ville_arrivee": "Nice", "date_depart": "2027-02-03",
               "montant": "750", "justificatif": "a.pdf"}
    (studio.dossier / "files").mkdir(exist_ok=True)
    (studio.dossier / "a.pdf").rename(studio.dossier / "files" / "a.pdf")
    studio.remplir(valeurs)
    studio.rejouer("essai")
    m = studio.application.orders[1]
    assert (m["mat"], m["type"], m["obj"], m["dep"], m["arr"], m["mt"]) == (
        "1", "Livraison express", "Vente directe", "Lille", "Nice", "750") and m["pj"] == ["a.pdf"]
    # nouvel enregistrement de la même page : rien n'est redemandé ni dupliqué
    avant = (studio.dossier / "pages" / "create_order.py").read_text(encoding="utf-8")

    def encore(page):
        page.get_by_role("link", name="Nouvelles Commandes").click()
        page.get_by_label("Montant").click()
        sans_question(page)
        page.get_by_label("Montant").fill("750")
    donnees = studio.enregistrer("create_order", encore)
    assert "exemple : 750" in donnees and (studio.dossier / "pages" / "create_order.py").read_text(encoding="utf-8") == avant


def test_connexion_comme_les_autres_pages(studio):
    (studio.dossier / "pages" / "login.py").unlink()
    (studio.dossier / "config.yaml").write_text(
        "application: x\n\n# Étapes jouées avant chaque test\nlogin: []\n\nvideo: false\n", encoding="utf-8")

    def pilote(page):
        page.get_by_label("Nom d'utilisateur").click()
        nommer(page, "numero compte")
        page.keyboard.type("alice")
        page.get_by_label("Mot de passe").click()
        nommer(page, "code secret")
        page.keyboard.type(MDP)
        page.get_by_label("Nom d'utilisateur").click()
        sans_question(page)
        page.get_by_label("Mot de passe").click()
        sans_question(page)
        page.keyboard.press("Enter")
        page.get_by_text("Tableau de bord").wait_for()
        page.get_by_role("button", name="Vérifier un élément").click()
        page.get_by_text("Tableau de bord").click()
        page.get_by_role("button", name="Il est affiché").click()
    donnees = studio.enregistrer("login", pilote, connexion=False)
    assert yaml.safe_load(donnees)["default_values"] == {"numero_compte": "${TEST_USER}", "code_secret": "${TEST_PASSWORD}"}
    assert "exemple : alice" in donnees
    page = (studio.dossier / "pages" / "login.py").read_text(encoding="utf-8")
    assert "field_code_secret" in page and "# enter, secret" in page
    assert not [f for f in studio.dossier.rglob("*.*") if f.is_file() and MDP.encode() in f.read_bytes()]
    config = yaml.safe_load((studio.dossier / "config.yaml").read_text(encoding="utf-8"))
    assert config["video"] is False and config["login"] == [
        "goto(login)", "fill(field, numero_compte, username)", "fill(field, code_secret, password)",
        "press_enter(field, code_secret)", "see(title, tableau_de_bord)"]
    s = studio.etapes("login")
    assert s["login"] is False and "donnees" not in s and s["steps"] == [
        "goto(login)", "fill(field, numero_compte, numero_compte)", "fill(field, code_secret, code_secret)",
        "press_enter(field, code_secret)"]
    jeux.creer("essai", pages.synchroniser_catalogue())
    studio.rejouer("essai")                         # le test de connexion passe sans rien compléter
    studio.cfg.connexion = config["login"]      # et la connexion automatique aussi

    def suite(page):
        page.get_by_text("Tableau de bord").wait_for()
        page.get_by_label("Titre").click()
        nommer(page, "titre")
    studio.enregistrer("ticket", suite)

    # nouvel enregistrement : un nom choisi trop vite se change, partout
    def renommer(page):
        page.get_by_role("button", name="Données (2)").click()
        page.get_by_role("button", name="numero_compte", exact=True).click()
        nommer(page, "login")
    donnees = studio.enregistrer("login", renommer, connexion=False)
    assert set(yaml.safe_load(donnees)["default_values"]) == {"login", "code_secret"}
    assert studio.modifies == ["pages/login.py", "catalog/templates/login.yaml", "config.yaml", "data/essai.yaml", "scenarios/essai.yaml"]
    textes = [(studio.dossier / f).read_text(encoding="utf-8") for f in studio.modifies]
    assert not any("numero_compte" in t for t in textes) and "fill(field, login, username)" in textes[2] \
        and "fill(field, login, login)" in textes[4]
    studio.rejouer("essai")


@pytest.mark.parametrize("nom", ["Lien", "Direct", "Tardif", "Formulaire"])
def test_un_seul_onglet(studio, nom):
    vus = []

    def pilote(page):
        page.context.on("page", lambda p: vus.append(p))
        page.goto(page.url.rstrip("/") + "/liens")
        page.get_by_role("link" if nom == "Lien" else "button", name=nom).click()
        page.wait_for_url("**/order*")
        page.get_by_label("Montant").click()
        nommer(page, "montant")
        page.keyboard.type("5")
        assert len(page.context.pages) == 1
    assert "montant:" in studio.enregistrer("liens", pilote)
    assert not vus


def commande(page):
    """Total calculé, puis le formulaire du bouton 2, dont les libellés existent aussi dans la page."""
    page.goto(page.url.rstrip("/") + "/blocs")
    page.get_by_label("Type").select_option("Page B")
    nommer(page, "type_page")
    page.get_by_label("Quantité").click()
    nommer(page, "quantite")
    page.keyboard.type("3")

    def verifier(texte, choix):
        page.get_by_role("button", name="Vérifier un élément").click()
        b = page.get_by_text(texte, exact=True).first.bounding_box()      # comme une vraie souris
        page.mouse.click(b["x"] + 5, b["y"] + 5)
        page.locator("[data-cintest=verifier]").get_by_role("button", name=choix).click()
    verifier("1 500 €", "Retenir")
    nommer(page, "prix")
    page.get_by_text("4 500 €").wait_for()
    verifier("4 500 €", "est un calcul")
    nommer(page, "total")
    formule = page.locator("[data-cintest=formule]")
    formule.get_by_role("button", name="quantite").click()
    page.keyboard.type(" * pris")
    assert "Nom inconnu : pris" in formule.inner_text()
    page.keyboard.press("Backspace")
    page.keyboard.type("x")
    page.keyboard.press("Enter")
    verifier("4 500 €", "est une variable")
    verifier("Archiver", "désactivé")
    page.get_by_role("button", name="2", exact=True).click()
    bloc = page.locator("section")
    bloc.get_by_label("Type").select_option("F2 vert")
    page.locator("[data-cintest=nom]").wait_for()
    assert "bloc « Formulaire 2 »" in page.locator("[data-cintest=nom]").inner_text()
    nommer(page, "couleur")
    bloc.get_by_label("Nom").click()
    nommer(page, "nom_article")
    page.keyboard.type("Stylo")
    bloc.get_by_role("button", name="Ajouter").click()
    page.get_by_role("button", name="Commander").click()
    page.get_by_text("Commande envoyée").wait_for()
    page.get_by_role("button", name="Vérifier un élément").click()
    page.get_by_text("Stylo").click()
    page.keyboard.press("5")
    nommer(page, "nombre_lignes")


def test_blocs_listes_et_calculs(studio):
    donnees = studio.enregistrer("commande", commande)
    lire = lambda f: (studio.dossier / f).read_text(encoding="utf-8")
    source, s = lire("pages/commande.py"), studio.etapes("commande")
    print(source, donnees, lire("calculations/commande.py"), lire("scenarios/essai.yaml"), lire("catalog/commande.yaml"))
    # listes : tous les choix, et seulement ceux de la bonne liste
    assert "# Choix : Page A | Page B\n" in donnees and '# Choix : F2 rouge | F2 vert | "F2 : bleu"\n' in donnees
    assert yaml.safe_load(lire("lists/commande.yaml"))["couleur"] == ["F2 rouge", "F2 vert", "F2 : bleu"]
    # le sélecteur d'une valeur ne contient pas la valeur
    assert "500" not in source and "x8231" not in source and "couleur = page." in source
    ligne = next(x for x in source.splitlines() if "dropdown_couleur" in x)
    assert "Formulaire 2" in ligne and "opened_by=button_2" in ligne
    assert "opened_by" not in next(x for x in source.splitlines() if "dropdown_type_page" in x)
    assert "def total(quantite, prix):" in lire("calculations/commande.py") and "return quantite * prix" in lire("calculations/commande.py")
    assert s["steps"] == [
        "select(dropdown, type_page, type_page)", "fill(field, quantite, quantite)", "remember_text(text, prix, prix)",
        "verify_calculation(text, total, total)", "verify(text, total, total)", "verify_state(element, archiver, disabled)",
        {"click(button, 2)": ["select(dropdown, couleur, couleur)", "fill(field, nom_article, nom_article)",
                                "click(button, ajouter)"]}, "click(button, commander)"]
    assert "verify_count(element, nombre_lignes, nombre_lignes)" in s["expected"]
    # on remplit seulement les valeurs ; chemin complété comme indiqué
    p = studio.dossier / "pages" / "commande.py"
    p.write_text(source.replace('path = ""', 'path = "/blocs"'), encoding="utf-8")
    jeu = {"type_page": "Page A", "quantite": "7", "total": "10 500", "couleur": "F2 : bleu", "nom_article": "Gomme", "nombre_lignes": "1"}
    f = studio.dossier / "scenarios" / "essai.yaml"
    d = studio.remplir(jeu)
    f.write_text(lire("scenarios/essai.yaml").replace("steps:\n", "steps:\n  - goto(commande)\n"), encoding="utf-8")
    studio.rejouer("essai")
    recu = studio.application.orders[-1]
    assert (recu["bloc"], recu["nom"], recu["type"], recu["page"], recu["q"]) == (2, "Gomme", "F2 : bleu", "Page A", "7")
    assert any("attendu 10500 = total(quantite=7, prix=1500)" in e.http for e in studio.resultat.etapes)
    from cintest import redaction
    [t] = scenarios.charger_tests(studio.cfg, "essai", silencieux=True)
    lignes = redaction.rediger(t)
    print("LIGNES", *lignes, sep="\n")
    assert "calcul « total » (quantite, prix)" in str(lignes) and "est inactif" in str(lignes)
    # anomalie de calcul dans l'application : détectée et expliquée
    p.write_text(p.read_text(encoding="utf-8").replace('"/blocs"', '"/blocs?faux"'), encoding="utf-8")
    studio.rejouer("essai", verdict=False)
    e = studio.resultat.echec
    assert e.description.startswith("verify_calculation") and "affiché « 9 800 € », attendu 10500" in e.explication
    # bloc oublié ou vide : refusé avant d'ouvrir le navigateur
    texte = f.read_text(encoding="utf-8")
    f.write_text(texte.replace("  - click(button, 2):\n", "").replace("      - ", "  - "), encoding="utf-8")
    with pytest.raises(modeles.ErreurCintest, match=r"« couleur » est dans le bloc ouvert par click\(button, 2\)"):
        scenarios.charger_tests(studio.cfg, "essai")
    f.write_text(texte, encoding="utf-8")
    d.write_text(yaml.safe_dump({"set_1": {**jeu, "couleur": "F2 blue"}}), encoding="utf-8")
    scenarios.charger_tests(studio.cfg, "essai", silencieux=True)
    assert any("F2 blue" in n and "F2 : bleu" in n for n in scenarios.NOTES)


@pytest.mark.parametrize("numero", [1, 3])
def test_liste_de_la_page_meme_quand_un_bloc_est_ouvert(studio, numero):
    def pilote(page):
        page.goto(page.url.rstrip("/") + "/blocs")
        page.get_by_role("button", name=str(numero), exact=True).click()
        page.locator("section").get_by_label("Type").select_option(index=1)
        nommer(page, "du_bloc")
        page.locator("p select").select_option("Page B")
        nommer(page, "de_la_page")
    studio.enregistrer("commande", pilote)
    source = (studio.dossier / "pages" / "commande.py").read_text(encoding="utf-8")
    print(source)
    bloc, haut = (next(x for x in source.splitlines() if f"dropdown_{n} " in x) for n in ("du_bloc", "de_la_page"))
    assert f"opened_by=button_{numero}" in bloc and "opened_by" not in haut
    with sync_playwright() as pw:
        nav = navigateurs.ouvrir(pw, studio.cfg, False)
        page = nav.new_page()
        page.set_content(BLOCS)
        page.get_by_role("button", name=str(numero), exact=True).click()
        p = pages.instancier("commande", page)
        p.dropdown_du_bloc.select_option(f"F{numero} vert")
        p.dropdown_de_la_page.select_option("Page A")
        nav.close()


def test_barre_deplacable(studio):
    def pilote(page):
        page.goto(page.url.rstrip("/") + "/liens")
        barre, prise = page.locator("[data-cintest=barre]"), page.get_by_text("✥ Déplacer")
        depart, b = barre.bounding_box(), prise.bounding_box()
        page.mouse.move(b["x"] + 5, b["y"] + 5)
        page.mouse.down()
        page.mouse.move(b["x"] + 200, 200, steps=5)
        page.mouse.move(b["x"] + 205, 105, steps=5)
        page.mouse.up()
        a = barre.bounding_box()
        assert abs(a["x"] - depart["x"] - 200) < 3 and a["y"] < 110
        page.get_by_role("button", name="Caché").click()        # n'est plus masqué
        assert page.title() == "atteint"
        page.goto(page.url.replace("/liens", "/order"))
        barre.wait_for()
        page.wait_for_timeout(100)
        assert barre.bounding_box() == a                        # garde sa place sur la page suivante
        page.set_viewport_size({"width": 800, "height": 90})
        page.wait_for_timeout(100)
        c = barre.bounding_box()                                # reste visible si la fenêtre rétrécit
        assert c["x"] >= 0 and c["x"] + c["width"] <= 800 and c["y"] + c["height"] <= 90
    studio.enregistrer("liens", pilote)
    assert "deplacer" not in (studio.dossier / "pages" / "liens.py").read_text(encoding="utf-8")


def test_renommer_ignorer_et_fenetre_fermee(studio):
    def pilote(page):
        page.goto(page.url.rstrip("/") + "/demandes")
        page.get_by_label("Objet").click()
        page.locator("[data-cintest=nom]").wait_for()
        page.keyboard.press("Escape")       # garde le nom proposé
        page.keyboard.type("Test")
        page.get_by_role("button", name="Données (1)").click()
        page.get_by_role("button", name="objet", exact=True).click()
        nommer(page, "sujet")
        page.get_by_role("button", name="Envoyer").click()
        page.get_by_text("Demande envoyée").wait_for()
        page.close()
    donnees = studio.enregistrer("demandes", pilote)
    assert "sujet:" in donnees and "exemple : Test" in donnees and "objet:" not in donnees
    assert "click(button, envoyer)" in studio.etapes("demandes")["steps"]


def test_deuxieme_enregistrement_et_renommage(studio):
    studio.enregistrer("commande", commande)
    fichiers = ["pages/commande.py", "calculations/commande.py", "lists/commande.yaml"]
    avant = [(studio.dossier / f).read_text(encoding="utf-8") for f in fichiers]
    studio.etapes("commande")

    def encore(page):
        page.goto(page.url.rstrip("/") + "/blocs")
        page.get_by_label("Quantité").click()
        sans_question(page)
        page.keyboard.type("2")
        page.get_by_text("3 000 €").wait_for()
        page.get_by_role("button", name="Vérifier un élément").click()
        page.get_by_text("3 000 €").click()
        page.keyboard.press("2")                    # même valeur, déjà nommée
        sans_question(page)
    donnees = studio.enregistrer("commande", encore)
    assert [(studio.dossier / f).read_text(encoding="utf-8") for f in fichiers] == avant
    assert "exemple : 3 000 €" in donnees and donnees.count("# Choix :") == 2 and donnees.count("total:") == 1

    def renommer(page):
        for ancien, nouveau in (("quantite", "nb"), ("total", "montant"), ("couleur", "teinte")):
            page.get_by_role("button", name="Données").click()
            page.get_by_role("button", name=ancien, exact=True).click()
            nommer(page, nouveau)
            page.get_by_role("button", name="Données").click()
    donnees = studio.enregistrer("commande", renommer)
    page, calculs_, listes = [(studio.dossier / f).read_text(encoding="utf-8") for f in fichiers]
    assert "def montant(nb, prix):" in calculs_ and "return nb * prix" in calculs_ and "teinte:" in listes
    assert "self.text_montant" in page and "self.dropdown_teinte" in page
    s = (studio.dossier / "scenarios" / "essai.yaml").read_text(encoding="utf-8")
    assert "verify_calculation(text, montant, montant)" in s and "select(dropdown, teinte, teinte)" in s and "couleur" not in s
    assert {"nb", "montant", "teinte"} <= set(yaml.safe_load(donnees)["default_values"])


ECRAN = """<h1>P</h1><label>Pays <input id=pays role=combobox onfocus="ls.hidden=false"></label><ul id=ls hidden role=listbox>
<li role=option onclick="pays.value=innerText;ls.hidden=true">France</li><li role=option>Kenya</li><li role=option>Inde</li></ul>
<button role=tab onclick="t1.hidden=true;t2.hidden=false">Frais</button><div id=t1><label>Montant <input></label></div>
<div id=t2 hidden><label>Montant <input></label><label><input type=checkbox>Remboursé</label></div>"""


def test_liste_personnalisee_onglet_et_case(studio):
    """La liste se ferme au clic, l'onglet révèle un champ de même libellé, la case change d'état avant son clic."""
    def pilote(page):
        page.evaluate("h => document.body.innerHTML = h", ECRAN)
        page.get_by_label("Pays").click()
        page.wait_for_timeout(200)
        if page.locator("[data-cintest=nom]").count():
            page.keyboard.press("Escape")
        page.get_by_role("option", name="France").click()
        nommer(page, "pays")
        page.locator("#t1 input").click()
        nommer(page, "montant")
        page.keyboard.type("5")
        page.get_by_role("tab").click()
        page.locator("#t2 input").first.click()
        nommer(page, "montant_frais")
        page.keyboard.type("6")
        for cible in (page.get_by_text("Remboursé"), page.get_by_role("checkbox")):
            page.get_by_role("button", name="Vérifier un élément").click()
            cible.click()
            page.get_by_role("button", name="Il est décoché").click()
            assert not page.get_by_role("checkbox").is_checked()
    donnees = studio.enregistrer("ecran", pilote)
    source = (studio.dossier / "pages" / "ecran.py").read_text(encoding="utf-8")
    print(source, donnees)
    assert "# Choix : France | Kenya | Inde\n" in donnees
    frais = next(x for x in source.splitlines() if "field_montant_frais" in x)
    assert '"#t2"' in frais and "opened_by=" in frais and "frais" in frais.split("opened_by=")[1]
    assert "verify_state(element, rembourse, unchecked)" in str(studio.etapes("ecran"))


def clics(page, suite):
    for n in suite.split():
        page.get_by_role("button", name=n, exact=True).click()
        page.wait_for_timeout(60)


def lire(studio, f):
    return (studio.dossier / f).read_text(encoding="utf-8")


def test_arbre_malgre_les_allers_retours(studio):
    """Y referme C : on revient plusieurs fois dans les mêmes blocs, chaque action n'apparaît qu'une fois, dans son parent."""
    def pilote(page):
        page.goto(page.url.rstrip("/") + "/plan?compteur")
        page.get_by_label("A").click()
        nommer(page, "a")
        page.get_by_label("B").click()
        nommer(page, "b")
        clics(page, "C D E I R Y C D R T E I L N Y C D E I K Z")
        page.wait_for_timeout(1500)
    studio.enregistrer("plan", pilote)
    s = studio.etapes("plan")
    print(lire(studio, "pages/plan.py"), lire(studio, "catalog/plan.yaml"), lire(studio, "scenarios/essai.yaml"))
    b = "click(button, {})".format
    assert s["steps"] == [
        "fill(field, a, a)", "fill(field, b, b)",
        {b("c"): [{b("d"): [{b("e"): [{b("i"): [{b("l"): [b("n")]}, b("k")]}]}, {b("r"): [b("t")]}]}]},
        b("y"), b("z")]
    http = {k: v for x in yaml.safe_load(lire(studio, "catalog/plan.yaml"))["http_results"] for k, v in x.items()}
    assert http[b("y")] == ["status(GET, /api/plan/y1, 200)", "status(GET, /api/plan/y2, 200)"]
    assert http[b("k")] == ["status(GET, /api/plan/ouvre_K, 200)"] and http[b("z")] == ["status(POST, /api/orders, 201)"]
    assert http["requêtes automatiques, sans action"] == ["status(GET, /api/plan/compteur, 200)"]
    assert "status(GET, /plan, 200)" in http["ouverture de la page"]
    assert s["expected"] == [{b("z"): ["status(POST, /api/orders, 201)"]}]
    p = studio.dossier / "pages" / "plan.py"
    p.write_text(p.read_text(encoding="utf-8").replace('path = ""', 'path = "/plan"'), encoding="utf-8")
    f = studio.dossier / "scenarios" / "essai.yaml"
    studio.remplir({"a": "1", "b": "2"})
    f.write_text(f.read_text(encoding="utf-8").replace("steps:\n", "steps:\n  - goto(plan)\n"), encoding="utf-8")
    studio.rejouer("essai")
    # connexion, aller, A et B ignorés, puis C D E I L N K R T Y Z
    assert [x.profondeur for x in studio.resultat.etapes if not x.verification][-11:] == [0, 1, 2, 3, 4, 5, 4, 2, 3, 0, 0]


def test_bloc_quitte_puis_rouvert(studio):
    """« Annuler » puis réouverture : ce qui est fait ensuite passe avant la sortie, et une seule sortie est jouée."""
    def pilote(page):
        page.goto(page.url.rstrip("/") + "/fiche")
        clics(page, "Créer")
        page.get_by_label("Nom").click()
        nommer(page, "nom")
        page.keyboard.type("Marie")
        clics(page, "Annuler Créer")
        page.get_by_label("Contact").click()
        nommer(page, "contact")
        page.keyboard.type("034")
        clics(page, "Enregistrer")
        page.get_by_text("Fiche créée").wait_for()
        page.get_by_role("link", name="Suite").click()          # autre page, avec le même bouton
        clics(page, "Créer Enregistrer")
    studio.enregistrer("fiche", pilote)
    s = studio.etapes("fiche")
    print(lire(studio, "pages/fiche.py"), lire(studio, "catalog/fiche.yaml"), lire(studio, "scenarios/essai.yaml"))
    assert s["steps"] == [
        {"click(button, creer)": ["fill(field, nom, nom)", "fill(field, contact, contact)", "click(button, enregistrer)"]},
        {"click(link, suite)": [{"click(button, creer_2)": ["click(button, enregistrer_2)"]}]}]
    assert "# Autre façon de quitter ce bloc :\n      # - click(button, annuler)\n" in lire(studio, "scenarios/essai.yaml")
    studio.remplir({"nom": "Paul", "contact": "032"})
    p = studio.dossier / "pages" / "fiche.py"
    p.write_text(p.read_text(encoding="utf-8").replace('path = ""', 'path = "/fiche"'), encoding="utf-8")
    f = studio.dossier / "scenarios" / "essai.yaml"
    f.write_text(f.read_text(encoding="utf-8").replace("steps:\n", "steps:\n  - goto(fiche)\n"), encoding="utf-8")
    studio.rejouer("essai")
    assert studio.application.orders[-2:] == [["Paul", "032"], ["", ""]]


def test_complement_a_sa_place(studio):
    """Un second enregistrement insère les nouveautés entre les anciennes, pas à la fin."""
    def premier(page):
        page.goto(page.url.rstrip("/") + "/fiche")
        clics(page, "Créer")
        page.get_by_label("Nom").click()
        nommer(page, "nom")
        clics(page, "Enregistrer")

    def second(page):
        page.goto(page.url.rstrip("/") + "/fiche")
        clics(page, "Créer")
        page.get_by_label("Nom").click()
        page.keyboard.type("Marie")
        page.get_by_label("Contact").click()
        nommer(page, "contact")
        clics(page, "Enregistrer")
    studio.enregistrer("fiche", premier)
    studio.enregistrer("fiche", second)
    print(lire(studio, "pages/fiche.py"), lire(studio, "requests/fiche.yaml"))
    assert studio.etapes("fiche")["steps"] == [{"click(button, creer)": [
        "fill(field, nom, nom)", "fill(field, contact, contact)", "click(button, enregistrer)"]}]


def test_blocs_semblables_l_un_apres_l_autre(studio):
    """Les formulaires 1, 2 et 3 se remplacent au même endroit, avec les mêmes libellés."""
    def pilote(page):
        page.goto(page.url.rstrip("/") + "/blocs")
        for n in "123":
            clics(page, n)
            page.locator("section").get_by_label("Type").select_option(index=1)
            nommer(page, "type_" + n)
            page.locator("section").get_by_label("Taille").select_option("M")
            nommer(page, "taille_" + n)
        clics(page, "Ajouter")
    studio.enregistrer("commande", pilote)
    print(lire(studio, "pages/commande.py"))
    e = studio.etapes("commande")["steps"]
    assert e == [{f"click(button, {n})": [f"select(dropdown, type_{n}, type_{n})", f"select(dropdown, taille_{n}, taille_{n})"]
                  + (["click(button, ajouter)"] if n == 3 else [])} for n in (1, 2, 3)]


def test_ecran_special(studio):
    """Menu au survol, cadre, composant web, texte riche, confirmation, et texte qui dépend des données."""
    def pilote(page):
        page.goto(page.url.rstrip("/") + "/special")
        page.on("dialog", lambda d: d.accept())
        page.get_by_text("Menu").hover()
        page.get_by_role("link", name="Exporter").click()
        cadre = page.frame_locator("iframe")
        cadre.get_by_label("Pays").click()
        cadre.locator("[data-cintest=nom]").wait_for()
        page.keyboard.type("pays")
        page.keyboard.press("Enter")
        page.keyboard.type("Kenya")
        cadre.get_by_role("button", name="Valider", exact=True).click()
        page.get_by_label("Code").click()
        nommer(page, "code")
        page.keyboard.type("A12")
        page.get_by_role("button", name="Tester").click()
        page.get_by_label("Commentaire").click()
        nommer(page, "commentaire")
        page.keyboard.type("bonjour")
        page.get_by_role("button", name="Supprimer").click()
        page.get_by_role("button", name="Vérifier un élément").click()
        page.get_by_text("Supprimé").click()
        page.get_by_role("button", name="Il est affiché").click()
    studio.enregistrer("special", pilote)
    s = studio.etapes("special")
    assert s["steps"] == [
        "click(link, exporter)", "fill(field, pays, pays)", "click(button, valider)", "fill(field, code, code)",
        "click(button, tester)", "fill(field, commentaire, commentaire)", {"click(button, supprimer)": ["answer(yes)"]}]
    assert "see_text(expected_message)" in s["expected"]
    p = studio.dossier / "pages" / "special.py"
    p.write_text(p.read_text(encoding="utf-8").replace('path = ""', 'path = "/special"'), encoding="utf-8")
    f = studio.dossier / "scenarios" / "essai.yaml"
    f.write_text(f.read_text(encoding="utf-8").replace("steps:\n", "steps:\n  - goto(special)\n"), encoding="utf-8")
    studio.remplir({"pays": "Inde", "code": "Z9", "commentaire": "salut", "expected_message": "Supprimé"})
    studio.rejouer("essai")
    # confirmation oubliée : refusée, expliquée, et l'application n'est pas accusée
    f.write_text(re.sub(r":\n\s+- answer\(yes\)", "", f.read_text(encoding="utf-8")), encoding="utf-8")
    studio.rejouer("essai", verdict=False)
    assert studio.resultat.verdict == "to check" and "ajoutez « - answer(yes) »" in studio.resultat.remarques[0]
