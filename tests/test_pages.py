import shutil
from datetime import date
from pathlib import Path

import pytest
import yaml

from cintest import diagnostic, jeux, gabarits, modeles, pages, scenarios
from cintest.modeles import ErreurCintest
from test_cintest import CONNEXION, PROJET, banc  # noqa: F401

BRUT = (Path(__file__).parent / "recorded_order.txt").read_text(encoding="utf-8")


@pytest.fixture
def projet(tmp_path, monkeypatch):
    for d in ("pages", "data", "scenarios"):
        shutil.copytree(PROJET / d, tmp_path / d)
    shutil.copytree(PROJET / "files", tmp_path / "files")
    shutil.copy(PROJET / "users.yaml", tmp_path)
    for m in (jeux, diagnostic, modeles, pages, scenarios, gabarits):
        monkeypatch.setattr(m, "RACINE", tmp_path)
    return tmp_path


def charger(connexion=()):
    return scenarios.charger_tests(modeles.Config(application="x", url="http://x", connexion=list(connexion)))


def modifier(f, a, b):
    t = f.read_text(encoding="utf-8")
    assert a in t
    f.write_text(t.replace(a, b), encoding="utf-8")


def test_nettoyage(projet):
    (projet / "pages" / "create_order.py").unlink()
    nombre, existait, *_ = pages.enregistrer_page("create_order", BRUT)
    page = (projet / "pages" / "create_order.py").read_text(encoding="utf-8")
    tout = page + (projet / "catalog" / "create_order.yaml").read_text(encoding="utf-8")
    for saisie in ("mdp_secret", "compte_secret", "1042", "Paris", "90000", "NumLock", "2027", "memo.pdf"):
        assert saisie not in tout
    assert "Se connecter" not in page                      # déjà dans pages/login.py
    assert page.count('name="Montant"') == 1 and nombre == 28 and not existait
    assert pages.enregistrer_page("create_order", BRUT)[0] == 0     # aucun doublon
    assert (projet / "pages" / "create_order.py").read_text(encoding="utf-8") == page


def test_verification_enregistree_et_modification_conservee(projet):
    f = projet / "pages" / "create_order.py"
    modifier(f, 'name="Responsable"', 'name="Chef"')
    pages.enregistrer_page("create_order", 'page.locator("body").click()\nexpect(page.get_by_text("Demande expédiée")).to_be_visible()\n'
                           'page1.get_by_role("tab", name="Détail").click()')
    texte = f.read_text(encoding="utf-8")
    assert "body" not in texte and 'name="Chef"' in texte and "self.text_demande_expediee" in texte
    assert 'self.tab_detail = page.get_by_role("tab"' in texte


def test_catalogue_suit_la_page_et_refuse_les_modifications(projet):
    charger()
    cat = projet / "catalog" / "login.yaml"
    assert cat.stat().st_mode & 0o222 == 0
    modifier(projet / "pages" / "login.py", 'name="Se connecter"', 'name="S\'authentifier"')
    cat.chmod(0o644)
    cat.write_text("bidouille", encoding="utf-8")
    charger()
    ligne = next(x for x in cat.read_text(encoding="utf-8").splitlines() if "se_connecter" in x)
    assert ligne.endswith("# S'authentifier")


@pytest.mark.parametrize("fichier, a, b, attendu", [
    ("scenarios/create_order.yaml", "(button, simple)", "(button, simpl)", "button, simple"),
    ("scenarios/create_order.yaml", "(objectif)", "(objectf)", "objectif"),
    ("scenarios/create_order.yaml", "- check(", "- chek(", "check"),
    ("scenarios/create_order.yaml", "user: creator", "user: creato", "creator"),
    ("scenarios/create_order.yaml", "- see(button, enregistrer)", "- click(button, enregistrer)", "seulement"),
    ("users.yaml", "${TEST_PASSWORD}", "motdepasse", ".env"),
])
def test_erreurs_expliquees(projet, fichier, a, b, attendu):
    modifier(projet / fichier, a, b)
    with pytest.raises(ErreurCintest, match=attendu.replace("$", "")):
        charger()


def test_jeux_et_roles_multiplient_les_tests(projet):
    with (projet / "users.yaml").open("a", encoding="utf-8") as f:
        f.write("chef: {username: '${CHEF_USER}', password: '${CHEF_PASSWORD}'}\n")
    modifier(projet / "scenarios" / "create_order.yaml", "user: creator", "user: [creator, chef]")
    d = projet / "data" / "create_order.yaml"
    jeu = yaml.safe_load(d.read_text(encoding="utf-8"))["commande_paris_lyon"]
    d.write_text(yaml.safe_dump({"a": jeu, "b": jeu}), encoding="utf-8")
    tests = charger(["fill(field, session, username)"])
    assert len(tests) == 4
    assert [t.connexion[0].valeur for t in tests] == ["${TEST_USER}"] * 2 + ["${CHEF_USER}"] * 2


def preparer(banc, connexion=True):
    for d in ("pages", "data", "scenarios", "files"):
        shutil.copytree(PROJET / d, banc.dossier / d)
    shutil.copy(PROJET / "users.yaml", banc.dossier)
    p = banc.dossier / "pages" / "login.py"
    modifier(p, 'name="Session"', 'name="Nom d\'utilisateur"')
    if connexion:
        banc.config["login"] = list(CONNEXION)
        modifier(p, '"/auth/"', '"/login"')


def test_scenario_complet(banc):  # noqa: F811
    preparer(banc)
    s = banc.dossier / "scenarios" / "create_order.yaml"
    modifier(s, "  # - ", "  - ")
    modifier(s, "  - see(button, enregistrer) ", "  # ")
    modifier(banc.dossier / "data" / "create_order.yaml", "VOTRE MESSAGE DE SUCCÈS", "Demande expédiée")
    assert banc.lancer("play", "create_order") == 0
    assert len(banc.application.orders) == 1
    m = banc.application.orders[0]
    assert (m["mat"], m["dep"], m["arr"], m["mt"]) == ("1042", "Paris", "Lyon", "90000")
    assert [(date.fromisoformat(m[d]) - date.today()).days for d in ("d1", "d2")] == [14, 21]
    assert m["obj"] == "Vente directe" and m["type"] == "Livraison express" and not m["u1"]


def test_performance_depuis_un_scenario(banc):  # noqa: F811
    preparer(banc)
    for d in ("pages", "scenarios", "data"):
        for f in (banc.dossier / d).glob("create_order.*"):
            f.unlink()
    pages_ = banc.dossier / "pages"
    (pages_ / "ticket.py").write_text("""class PageTicket:
    path = "/"
    def __init__(self, page):
        self.field_titre = page.get_by_label("Titre")
        self.button_creer = page.get_by_role("button", name="Créer")
""", encoding="utf-8")
    (banc.dossier / "data" / "ticket.yaml").write_text("panne:\n  titre: Panne\n  ok: 'Ticket créé : Panne'\n",
                                                          encoding="utf-8")
    (banc.dossier / "scenarios" / "ticket.yaml").write_text("""name: ticket
user: creator
pages: [ticket]
data: ticket
steps: ["fill(field, titre, titre)", "click(button, creer)"]
expected: ["see_text(ok)"]
performance: {users: 3, spawn_rate: 3, duration_seconds: 5, pause_seconds: 0.1}
""", encoding="utf-8")
    assert banc.lancer("runloadtest") == 0
    assert len(banc.application.tickets) > 3
    code = next((banc.dossier / "generated").glob("*.py")).read_text(encoding="utf-8")
    assert "${TEST_PASSWORD}" in code


def test_compte_refuse_une_seule_fois(banc):  # noqa: F811
    preparer(banc)
    modifier(banc.dossier / "data" / "create_order.yaml", "commande_paris_lyon:", "a: &a")
    with (banc.dossier / "data" / "create_order.yaml").open("a", encoding="utf-8") as f:
        f.write("b: *a\n")
    assert banc.lancer("play", mdp="mauvais-mdp") == 1
    assert banc.application.logins == 1 and "Non exécuté" in banc.sortie
