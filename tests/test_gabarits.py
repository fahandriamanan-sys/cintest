import re

import pytest
import yaml

from cintest import jeux, gabarits, pages
from cintest.modeles import ErreurCintest
from test_cintest import banc  # noqa: F401
from test_pages import BRUT, charger, modifier, preparer, projet  # noqa: F401


def lire(p):
    return yaml.safe_load(p.read_text(encoding="utf-8"))


def test_gabarits_apres_enregistrement(projet):  # noqa: F811
    pages.enregistrer_page("achat", BRUT)
    gabarits.modele_de_page(pages.lire_page("achat"))
    d = lire(projet / "catalog" / "templates" / "achat.yaml")["default_values"]
    assert d["inserer_le_numero_du_client_professionnel"] is None
    assert {"rechercher_une_ville", "rechercher_une_ville_2", "option_absente"} & set(d) == {
        "rechercher_une_ville", "rechercher_une_ville_2"}
    assert "inserer_le_lieu_de_depart" in d and "ajouter_un_ou_plusieurs" in d
    gabarits.nouveau_scenario("essai", ["achat"], ["creator"])
    s = lire(projet / "scenarios" / "essai.yaml")
    assert list(s) == ["name", "description", "reference", "requirements", "priority", "user", "pages", "steps", "expected"]
    assert "uncheck(checkbox, utilise)" in s["steps"] and "check(checkbox, aller_retour)" in s["steps"]
    assert s["user"] == "creator" and len(s["steps"]) == 28
    with pytest.raises(ErreurCintest, match="cintest createdata essai"):
        charger()
    jeux.creer("essai", pages.synchroniser_catalogue())
    f = projet / "data" / "essai.yaml"
    assert set(lire(f)["set_1"]) == set(d)
    with pytest.raises(ErreurCintest, match=r"data/essai.yaml, ligne \d+ : « montant » est à remplir"):
        charger()
    f.write_text(re.sub(r"(?m)^(  \w+:) .*", r"\1 skip", f.read_text(encoding="utf-8")), encoding="utf-8")
    t = next(t for t in charger() if t.origine == "essai")
    assert t.observation and sum(e.ignoree for e in t.etapes) == len(d)
    with pytest.raises(ErreurCintest, match="existe déjà"):
        gabarits.nouveau_scenario("essai", ["achat"], [])
    # une nouvelle variable est ajoutée sans perdre la valeur par défaut déjà écrite
    f = projet / "catalog" / "templates" / "achat.yaml"
    f.write_text(re.sub(r"  montant:.*", '  montant: "5"', f.read_text(encoding="utf-8")), encoding="utf-8")
    pages.enregistrer_page("achat", 'page.get_by_label("Budget").fill("9")')
    gabarits.modele_de_page(pages.lire_page("achat"))
    d = lire(f)["default_values"]
    assert d["montant"] == "5" and d["budget"] is None


def test_donnees_suivent_le_scenario(projet):  # noqa: F811
    """Le fichier de données contient exactement les variables du scénario, jeu par jeu."""
    connues = pages.synchroniser_catalogue()
    gabarits.modele_de_page(connues["create_order"])
    m = projet / "catalog" / "templates" / "create_order.yaml"
    m.write_text(re.sub(r"(?m)^  montant:", '  montant: "10"', m.read_text(encoding="utf-8")), encoding="utf-8")
    s = projet / "scenarios" / "court.yaml"
    s.write_text("""name: court
user: creator
pages: [create_order]
steps:
  - fill(field, client, client)
  - fill(field, montant, montant)
expected:
  - see_text(message)
""", encoding="utf-8")
    jeux.creer("court", connues)
    f = projet / "data" / "court.yaml"
    assert lire(f) == {"set_1": {"client": None, "montant": "10", "message": None}}
    f.write_text("""# mes notes
valide:   # cas normal
  client: "0123"   # le mien
  montant: "10"
  message: Bravo

# second cas
invalide: {client: "9", montant: "-1", message: "Non"}
""", encoding="utf-8")
    avant = f.read_text(encoding="utf-8")
    assert len([t for t in charger() if t.origine == "court"]) == 2 and f.read_text(encoding="utf-8") == avant
    # une étape en plus, une en moins
    texte = s.read_text(encoding="utf-8")
    s.write_text(texte.replace("fill(field, montant, montant)", "fill(field, description, motif)"), encoding="utf-8")
    with pytest.raises(ErreurCintest) as e:
        charger()
    assert "« motif » est à remplir (valide)" in str(e.value) and "« motif » est à remplir (invalide)" in str(e.value)
    assert lire(f) == {"valide": {"client": "0123", "motif": None, "message": "Bravo"},
                       "invalide": {"client": "9", "motif": None, "message": "Non"}}
    nouveau = f.read_text(encoding="utf-8")
    assert "# mes notes" in nouveau and "# le mien" in nouveau and "# second cas\ninvalide:" in nouveau
    [copie] = (projet / "data" / "old").glob("court_*.yaml")
    assert copie.read_text(encoding="utf-8") == avant
    # une faute de frappe ne change jamais les données
    s.write_text(texte.replace("(field, client, client)", "(field, clien, client)"), encoding="utf-8")
    with pytest.raises(ErreurCintest):
        charger()
    assert f.read_text(encoding="utf-8") == nouveau
    # une vérification ne peut pas être ignorée
    s.write_text(texte, encoding="utf-8")
    f.write_text('a:\n  client: skip\n  montant: "1"\n  message: skip\n', encoding="utf-8")
    with pytest.raises(ErreurCintest, match="vérification ne peut pas être ignorée"):
        charger()


def test_donnees_inutiles_retirees(projet):  # noqa: F811
    f = projet / "data" / "create_order.yaml"
    f.write_text(f.read_text(encoding="utf-8").replace('  montant: "90000"', "  montant:") + "  jamais_utilisee: x\n", encoding="utf-8")
    with pytest.raises(ErreurCintest, match="« montant » est à remplir"):
        charger()
    jeux.creer("create_order", pages.synchroniser_catalogue())
    d = lire(f)["commande_paris_lyon"]
    assert d["montant"] == "skip" and d["client"] == "1042" and "jamais_utilisee" not in d and "message_succes" not in d
    assert "donnees" not in lire(projet / "scenarios" / "create_order.yaml")
    assert any(e.ignoree for t in charger() for e in t.etapes)


def test_etapes_chargees_des_que_pages_est_complete(projet):  # noqa: F811
    gabarits.nouveau_scenario("vide", [], ["creator"])
    f = projet / "scenarios" / "vide.yaml"
    assert gabarits.completer_scenarios({"create_order"}) == []
    with pytest.raises(ErreurCintest, match=r"scenarios/vide.yaml, ligne \d+ : « steps » est vide"):
        charger()
    modifier(f, "pages: []", "pages: [create_order]")
    gabarits.completer_scenarios({"create_order"})
    s = lire(f)
    assert "click(button, responsable)" in s["steps"] and "donnees" not in s


@pytest.mark.parametrize("a, b, attendu", [
    ("description: Un", "description : a: Un", r"ligne 2 : erreur de syntaxe"),
    ("user: creator ", "\tutilisateur: creator ", r"ligne 3 : .*tabulation"),
    ("user: creator ", "utilisateurs: creator ", r"ligne 3 : champ inconnu .*\n.*\n?.*utilisateur"),
    ("click(button, simple)", "click(button, simple", r"ligne 21 : .*parenthèse"),
    ("(field, montant, montant)", "(field, montant, <data>)", r"ligne \d+ : remplacez"),
    ("click(button, simple)", "click(button, simple) x 0", r"ligne 21 : .*répétitions"),
    ("name: create_order", "name: create_order\nname: autre", r"ligne 2 : « name » est déjà écrit à la ligne 1"),
    ("pages: [create_order]", "pages: [create_ordr]", r"ligne 4 : page inconnue .*create_order"),
])
def test_erreurs_avec_ligne(projet, a, b, attendu):  # noqa: F811
    modifier(projet / "scenarios" / "create_order.yaml", a, b)
    with pytest.raises(ErreurCintest, match="scenarios/create_order.yaml, " + attendu):
        charger()


def test_plusieurs_erreurs_en_une_fois_et_donnees(projet):  # noqa: F811
    s = projet / "scenarios" / "create_order.yaml"
    modifier(s, "(button, simple)", "(button, simpl)")
    modifier(s, "(checkbox, aller_retour)", "(checkbox, aller)")
    with pytest.raises(ErreurCintest) as e:
        charger()
    assert "\n2. scenarios/" in str(e.value)
    modifier(s, "(button, simpl)", "(button, simple)")
    modifier(s, "(checkbox, aller)", "(checkbox, aller_retour)")
    modifier(projet / "data" / "create_order.yaml", 'montant: "90000"', "montant: true")
    with pytest.raises(ErreurCintest, match=r"data/create_order.yaml, ligne \d+ : .*guillemets"):
        charger()


def test_mot_de_passe_ecrit_en_clair_non_affiche(projet):  # noqa: F811
    modifier(projet / "users.yaml", "password: ${TEST_PASSWORD}", "password: Azerty99")
    with pytest.raises(ErreurCintest) as e:
        charger()
    assert "ligne 5" in str(e.value) and "Azerty99" not in str(e.value)


def test_repetition_observation_rapports(banc):  # noqa: F811
    preparer(banc)
    d = banc.dossier
    for x in ("scenarios", "data"):
        (d / x / "create_order.yaml").unlink()
    (d / "pages" / "ticket.py").write_text('''class PageTicket:
    path = "/"
    def __init__(self, page):
        self.field_titre = page.get_by_label("Titre")
        self.button_creer = page.get_by_role("button", name="Créer")
        self.button_absent = page.get_by_role("button", name="Absent")
''', encoding="utf-8")
    (d / "data" / "ticket.yaml").write_text('set_1:\n  titre: "Panne"\n', encoding="utf-8")
    s = d / "scenarios" / "clics.yaml"
    s.write_text("""name: clics
description: Clics répétés
user: creator
pages: [ticket]
data: ticket
steps:
  - fill(field, titre, titre)
  - click(button, creer) x 20
""", encoding="utf-8")
    assert banc.lancer("play", "clics") == 0
    assert banc.lancer("play", "clics") == 0
    assert "OBSERVÉ" in banc.sortie and len(banc.application.tickets) == 40
    rapports = list(d.glob("reports/clics/*/report.html"))
    assert len(rapports) == 2 and all((r.parent / "evidence_1_creator.webm").stat().st_size > 5000 for r in rapports)
    html = rapports[0].read_text(encoding="utf-8")
    assert "Clics répétés" in html and "fill(field, titre)</td>" in " ".join(html.split()).replace("</td>", "</td>")
    assert "<td>Panne</td>" in html and "<td>alice</td>" in html and "<td>******</td>" in html
    assert re.search(r"goto\(http://127\.0\.0\.1:\d+/login\)", html)
    assert (d / "reports" / "index.html").read_text(encoding="utf-8").count("report.html") == 2
    modifier(s, "(button, creer)", "(button, absent)")
    assert banc.lancer("play", "clics") == 1
    assert "pages/ticket.py, ligne 6" in banc.sortie and "répétition 1 sur 20" in banc.sortie


def test_etapes_imbriquees(projet):  # noqa: F811
    f = projet / "scenarios" / "arbre.yaml"
    entete = "name: arbre\nuser: creator\npages: [p]\nsteps:\n"
    (projet / "pages" / "p.py").write_text(
        'class PageP:\n    path = "/p"\n    def __init__(self, page):\n'
        '        self.button_a = page.get_by_role("button", name="A")\n'
        '        self.button_b = page.get_by_role("button", name="B")  # opened_by=button_a\n'
        '        self.button_c = page.get_by_role("button", name="C")  # opened_by=button_b\n', encoding="utf-8")

    def jouer(corps):
        f.write_text(entete + corps, encoding="utf-8")
        t = next(t for t in charger() if t.origine == "arbre")
        return [(e.texte, e.profondeur) for e in t.etapes], t
    a, b, c = (f"click(button, {x})" for x in "abc")
    assert jouer(f"  - {a}:\n      - {b}:\n          - {c}\n")[0] == [(a, 0), (b, 1), (c, 2)]
    assert jouer(f"  - {a}\n  - {b}\n  - {c} x 2\n")[0] == [(a, 0), (b, 0), (f"{c} x 2", 0)]          # ancien format
    assert jouer(f"  - {a} x 2:\n      - {b}\n")[0] == [(a, 0), (b, 1)] * 2                              # tout le bloc
    assert jouer(f"  - {a}:\n")[0] == [(a, 0)]
    http = "expected:\n  - click(button, {}):\n      - status(POST, /x, 201)\n  - status(GET, /p, 200)\n"
    assert [e.declencheur for e in jouer(f"  - {a}\n" + http.format("a"))[1].etapes if e.http] == ["button_a", ""]
    for corps, message in (
            (f"  - {b}\n", r"ligne 5 : « b » est dans le bloc ouvert par click\(button, a\)"),
            (f"  - {a}:\n      - {c}\n", r"ligne 6 : « c » est dans le bloc ouvert par click\(button, b\)"),
            (f"  - {a}: {b}\n", "ligne 5 : après « : », allez à la ligne"),
            (f"  - {a}:\n      {b}: 3\n", "ligne 5 : sous cette étape, chaque ligne"),
            (f"  - {a}:\n      - clik(button, b)\n", "ligne 6 : action inconnue"),
            (f"  - {a}\n" + http.format("b"), "ligne 7 : .*n'est pas dans « steps »")):
        with pytest.raises(ErreurCintest, match=message):
            jouer(corps)
