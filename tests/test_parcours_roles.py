"""Scénarios qui en appellent d'autres, livrables QA et performance à plusieurs rôles."""
import csv
import json
import time
import xml.etree.ElementTree as ET

import pytest

from appli_demo import MDP
from test_cintest import banc  # noqa: F401
from test_pages import preparer

PAGE = '''class PageDemandes:
    path = "/demandes"
    def __init__(self, page):
        self.field_objet = page.get_by_label("Objet")
        self.file_justificatif = page.get_by_label("Justificatif")
        self.button_envoyer = page.get_by_role("button", name="Envoyer")
        self.button_valider = page.get_by_role("button", name="Valider")
'''
CREATION = '''name: creer_demande
description: Un créateur envoie une demande avec un justificatif
reference: TC-DEM-001
requirements: [DEM-1]
priority: high
user: creator
pages: [demandes]
data: creation
steps:
  - goto(demandes)
  - fill(field, objet, objet)
  - upload(file, justificatif, piece)
  - click(button, envoyer)
expected:
  - status(POST, /api/demandes, 201)
  - see_text(succes)
'''
VALIDATION = '''name: valider_demande
description: Un valideur valide la demande créée
jira_key: DEM-45
requirements: [DEM-1, DEM-2]
priority: critical
user: valideur
pages: [demandes]
data: validation
steps:
  - scenario(creer_demande)
  - goto(demandes)
  - click_row(button, valider, cible)
expected:
  - status(POST, /api/demandes/*/valider, 200)
  - see_text(succes)
'''


@pytest.fixture
def equipe(banc):  # noqa: F811
    preparer(banc)
    d = banc.dossier
    for x in ("scenarios", "data"):
        (d / x / "create_order.yaml").unlink()
    (d / "users.yaml").write_text(
        "creator: {username: '${TEST_USER}', password: '${TEST_PASSWORD}'}\n"
        "valideur: {username: '${VALIDEUR_USER}', password: '${VALIDEUR_PASSWORD}'}\n", encoding="utf-8")
    (d / "pages" / "demandes.py").write_text(PAGE, encoding="utf-8")
    (d / "data" / "creation.yaml").write_text(
        'nominal:\n  objet: "AUTO-{{unique}}"\n  piece: test_document.pdf\n  succes: Demande envoyée\n', encoding="utf-8")
    (d / "data" / "validation.yaml").write_text(
        'nominal:\n  cible: "AUTO-{{unique}}"\n  succes: Demande validée\n', encoding="utf-8")
    (d / "scenarios" / "creer_demande.yaml").write_text(CREATION, encoding="utf-8")
    (d / "scenarios" / "valider_demande.yaml").write_text(VALIDATION, encoding="utf-8")
    banc.ecrire = lambda nom, texte: (d / "scenarios" / f"{nom}.yaml").write_text(texte, encoding="utf-8")
    return banc


def test_prerequis_avec_un_autre_role(equipe):
    # D'autres lignes existent : il faut valider la bonne.
    equipe.application.demandes.append({"id": 1, "objet": "Autre", "etat": "à valider", "par": "x"})
    assert equipe.lancer("play", "valider_demande") == 0
    autre, d = equipe.application.demandes
    assert autre["etat"] == "à valider"
    assert (d["par"], d["etat"]) == ("alice", "validée") and d["piece"] > 400
    assert equipe.application.logins == 2
    assert "prérequis creer_demande, utilisateur : creator" in equipe.sortie
    html = equipe.rapport()
    assert "evidence_1_creator.webm" in html and "evidence_2_valideur.webm" in html
    assert "fichier : test_document.pdf" in html and "AUTO-" in html


def test_sans_donnees_memorisation_et_retour_au_premier_role(equipe):
    equipe.application.demandes.append({"id": 1, "objet": "Ancienne", "etat": "à valider", "par": "x"})
    equipe.ecrire("valider_existante", """name: valider_existante
user: valideur
pages: [demandes]
steps: [goto(demandes), "click(button, valider)"]
expected: ["status(POST, /api/demandes/*/valider, 200)"]
""")
    (equipe.dossier / "data" / "suivi.yaml").write_text('a:\n  id: "{{memo.numero}}"\n', encoding="utf-8")
    equipe.ecrire("suivi", """name: suivi
user: creator
pages: [demandes]
data: suivi
steps:
  - scenario(valider_demande)
  - goto(demandes)
  - click(button, envoyer)
  - "remember(POST, /api/demandes, id, numero)"
expected: ["response_contains(POST, /api/demandes, id)"]
""")
    assert equipe.lancer("play", "valider_existante") == 0
    assert equipe.application.demandes[0]["etat"] == "validée"
    assert equipe.lancer("play", "suivi") == 0
    assert "remember(POST, /api/demandes, id, numero)" in equipe.sortie and "numero = 3" in equipe.rapport()
    assert equipe.application.logins == 1 + 2        # le créateur ne se reconnecte pas


def test_verdict_bloque_et_livrables(equipe):
    equipe.application.panne = 500
    assert equipe.lancer("play") == 1
    assert "BLOQUÉ" in equipe.sortie and "Le prérequis « creer_demande » a échoué" in equipe.sortie
    [c] = (equipe.dossier / "reports" / "runs").glob("*")
    bilan = (c / "summary.html").read_text(encoding="utf-8")
    assert "DEM-2" in bilan and "base indisponible" in bilan and MDP not in bilan
    with (c / "jira_bugs.csv").open(encoding="utf-8", newline="") as f:
        [a] = csv.DictReader(f)          # deux tests touchés, une seule cause
    assert "creer_demande" in a["Description"] and "valider_demande" in a["Description"]
    assert a["Priority"] == "Highest" and "h3. Étapes pour reproduire" in a["Description"]
    x = ET.parse(c / "junit.xml").getroot()
    assert (x.get("failures"), x.get("skipped")) == ("1", "1")
    assert {p.get("value") for p in x.iter("property") if p.get("name") == "test_key"} == {"DEM-45"}


def test_cahier(equipe):
    assert equipe.lancer("generatetestcase") == 0 and equipe.application.logins == 0
    with (equipe.dossier / "deliverables" / "xray_test_cases.csv").open(encoding="utf-8", newline="") as f:
        lignes = list(csv.DictReader(f))
    v = [x for x in lignes if x["Test ID"] == "DEM-45"]
    assert v[0]["Summary"] == "Un valideur valide la demande créée"
    assert "exécuter le cas de test « creer_demande » avec le rôle « creator »" in v[0]["Action"]
    assert "Se connecter avec le rôle « valideur »" == v[1]["Action"]
    assert "Demande validée" in v[-1]["Expected Result"] and "[numéro unique]" in v[-1]["Data"]
    assert all(x["Action"] for x in lignes)


@pytest.mark.parametrize("a, b, attendu", [
    ("scenario(creer_demande)", "scenario(creer_demand)", "scénario inconnu « creer_demand »"),
    ("scenario(creer_demande)", "scenario(valider_demande)", "en boucle : valider_demande > valider_demande"),
    ("scenario(creer_demande)", "scenario(creer_demande, x)", "jeu inconnu « x » dans creer_demande"),
    ("priority: critical", "priority: urgente", "critical, high, medium, low"),
    ("jira_key: DEM-45", "jira_key: dem45", "attend la clé d'un ticket")])
def test_erreurs(equipe, a, b, attendu):
    equipe.ecrire("valider_demande", VALIDATION.replace(a, b))
    assert equipe.lancer("inspect") == 2
    assert attendu in equipe.sortie and "scenarios/valider_demande.yaml, ligne" in equipe.sortie


def ecrire_charge(equipe, **autres):
    (equipe.dossier / "loadtests").mkdir(exist_ok=True)
    c = {"name": "journee", "profile": "load", "users": 6, "duration_seconds": 8, "pause_seconds": 0.1,
         "scenarios": {"creer_demande": 70, "valider_demande": 30}, **autres}
    (equipe.dossier / "loadtests" / "journee.yaml").write_text(json.dumps(c), encoding="utf-8")


def test_performance_roles_melanges(equipe):
    ecrire_charge(equipe)
    assert equipe.lancer("runloadtest", "journee") == 0
    ds = equipe.application.demandes
    validees = [d for d in ds if d["etat"] == "validée"]
    assert len(validees) > 5 and len(ds) > len(validees)
    assert all(d["piece"] > 400 for d in ds) and len({d["objet"] for d in ds}) == len(ds)
    assert "Premier essai" in equipe.sortie
    for f in equipe.dossier.rglob("*"):
        if f.is_file() and f.name != ".env":
            assert MDP.encode() not in f.read_bytes(), f
    assert equipe.lancer("runloadtest", "journee") in (0, 1) and "essai du" in equipe.sortie


def test_temoin_debit_et_seuil_parcours(equipe):
    ecrire_charge(equipe, users=4, duration_seconds=15, scenarios_per_minute=60, browser_probe=True,
                  scenarios={"creer_demande": 1}, thresholds={"scenario_ms": 1})
    assert equipe.lancer("runloadtest", "journee") == 1
    assert "demande" in equipe.sortie and "Seuil : 1 ms" in equipe.sortie and "Débit non atteint" not in equipe.sortie
    html = equipe.rapport()
    assert "Ce que vit une personne pendant la charge" in html and "obtenu" in html
    assert 10 < len(equipe.application.demandes) < 60        # 15 parcours au rythme voulu, plus ceux du témoin, pas des centaines


def test_arret_de_securite(equipe):
    equipe.application.panne_apres = 12
    ecrire_charge(equipe, users=3, duration_seconds=60, stop_errors_pct=20, scenarios={"creer_demande": 1})
    debut = time.time()
    assert equipe.lancer("runloadtest", "journee") == 1
    assert "arrêté automatiquement" in equipe.sortie and time.time() - debut < 50


def test_stress(equipe):
    ecrire_charge(equipe, profile="stress", users=5, duration_seconds=10, scenarios={"creer_demande": 1})
    assert equipe.lancer("runloadtest", "journee") == 0
    assert "Limite non atteinte" in equipe.sortie and "MESURÉ" in equipe.sortie


def test_donnee_utilisable_une_seule_fois(equipe):
    equipe.application.demandes.append({"id": 1, "objet": "Ancienne", "etat": "à valider", "par": "x"})
    equipe.ecrire("valider_existante", """name: valider_existante
user: valideur
pages: [demandes]
steps: [goto(demandes), "click(button, valider)"]
expected: ["status(POST, /api/demandes/*/valider, 200)"]
""")
    assert equipe.lancer("newloadtest", "essai", "valider_existante", "creer_demande") == 0
    assert "valider_existante: 50" in (equipe.dossier / "loadtests" / "essai.yaml").read_text(encoding="utf-8")
    ecrire_charge(equipe, scenarios={"valider_existante": 1})
    assert equipe.lancer("runloadtest", "journee", "--profile", "smoke") == 1
    assert "statut 409 au lieu de 200" in equipe.sortie and "ne sert qu'une fois" in equipe.sortie


def test_profils_et_limite():
    from cintest.modeles import Charge
    from cintest.performance import _limite, _paliers
    c = {p: Charge(nom="x", profil=p, utilisateurs=10, duree_secondes=100, scenarios={"a": 1})
         for p in ("smoke", "load", "stress", "spike", "soak")}
    assert [n for _, n, _ in c["stress"].paliers()] == [2, 4, 6, 8, 10]
    assert [n for _, n, _ in c["spike"].paliers()] == [2, 10, 2]
    assert [n for _, n, _ in c["smoke"].paliers()] == [2]
    serie = [{"t": t, "p95": 300 if t < 60 else 2000, "debit": 10.0, "erreurs": 0.0} for t in range(100)]
    paliers = _paliers(c["stress"], serie)
    assert [p["tenu"] for p in paliers] == [True, True, True, False, False]
    assert "tenus jusqu'à 6 utilisateurs et dépassés à 8" in _limite(paliers)
