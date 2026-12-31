import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from appli_demo import MDP, demarrer

RACINE = Path(__file__).parent.parent
PROJET = Path(__file__).parent / "project"
CONNEXION = ["goto(login)", "fill(field, session, username)", "fill(field, password, password)",
             "click(button, se_connecter)", "see(title, tableau_de_bord)"]
PAGE_TICKET = '''class PageTicket:
    path = "/"
    def __init__(self, page):
        self.field_titre = page.get_by_label("Titre")
        self.button_creer = page.get_by_role("button", name="Créer")
'''


@pytest.fixture
def banc(tmp_path):
    srv, appli = demarrer()
    cfg = yaml.safe_load((PROJET / "config.yaml").read_text(encoding="utf-8"))
    cfg.update(load_tests_allowed=True, timeout_seconds=8 if os.environ.get("CI") else 3)     # une machine partagée est plus lente

    class Banc:
        dossier, application = tmp_path, appli
        config = cfg

        def lancer(self, *args, mdp=MDP):
            (tmp_path / "config.yaml").write_text(yaml.safe_dump(cfg), encoding="utf-8")
            (tmp_path / ".env").write_text(
                f"CINTEST_URL=http://127.0.0.1:{srv.server_port}\nTEST_USER=alice\n"
                f"TEST_PASSWORD='{mdp}'\nVALIDEUR_USER=bob\nVALIDEUR_PASSWORD='{mdp}'\n", encoding="utf-8")
            env = {k: v for k, v in os.environ.items() if not k.lower().endswith("_proxy")}
            env["PYTHONPATH"] = str(RACINE)
            p = subprocess.run([sys.executable, "-m", "cintest", *args], cwd=tmp_path, env=env,
                               capture_output=True, text=True, encoding="utf-8", timeout=200)
            self.sortie = p.stdout + p.stderr
            print(self.sortie)
            return p.returncode

        def scenario(self, nom="ticket", **perf):
            """Se connecter, créer un ticket, vérifier son message."""
            for d in ("pages", "data", "scenarios"):
                (tmp_path / d).mkdir(exist_ok=True)
            shutil.copy(PROJET / "users.yaml", tmp_path)
            page = (PROJET / "pages" / "login.py").read_text(encoding="utf-8")
            (tmp_path / "pages" / "login.py").write_text(
                page.replace('name="Session"', 'name="Nom d\'utilisateur"').replace('"/auth/"', '"/login"'), encoding="utf-8")
            cfg["login"] = CONNEXION
            (tmp_path / "pages" / "ticket.py").write_text(PAGE_TICKET, encoding="utf-8")
            (tmp_path / "data" / f"{nom}.yaml").write_text(
                "set_1:\n  titre: Panne imprimante\n  message: 'Ticket créé : Panne imprimante'\n", encoding="utf-8")
            d = {"name": nom, "user": "creator", "pages": ["ticket"],
                 "steps": ["fill(field, titre, titre)", "click(button, creer)"], "expected": ["see_text(message)"],
                 "performance": {"users": 4, "spawn_rate": 4, "duration_seconds": 6, "pause_seconds": 0.1, **perf}}
            (tmp_path / "scenarios" / f"{nom}.yaml").write_text(yaml.safe_dump(d), encoding="utf-8")

        def rapport(self):
            return "".join(f.read_text(encoding="utf-8") for f in tmp_path.glob("reports/*/*/report.html"))

    yield Banc()
    srv.shutdown()


def test_chaine_complete(banc):
    banc.scenario()
    assert banc.lancer("runloadtest") == 0
    assert len(banc.application.tickets) > 5        # de vraies créations via Locust
    assert banc.application.logins <= 6             # navigateur + contrôle + 4 utilisateurs
    code = next((banc.dossier / "generated").glob("locust_ticket*.py")).read_text(encoding="utf-8")
    assert "{{valeur_" in code and "${TEST_PASSWORD}" in code
    for f in banc.dossier.rglob("*"):               # aucun mot de passe hors du .env
        if f.is_file() and f.name != ".env":
            assert MDP.encode() not in f.read_bytes(), f


def test_lenteur_reliee_a_l_etape(banc):
    banc.application.lenteur = 0.15
    banc.scenario(thresholds={"p95_ms": 250})
    assert banc.lancer("runloadtest") == 1
    assert "(« click(button, creer) »)" in banc.sortie
    assert "ralentit : POST /api/tickets passe de" in banc.sortie


def test_echec_fonctionnel(banc):
    banc.scenario()
    f = banc.dossier / "data" / "ticket.yaml"
    f.write_text(f.read_text(encoding="utf-8").replace("Ticket cr", "Absent cr"), encoding="utf-8")
    assert banc.lancer("runloadtest") == 1
    assert "échouée" in banc.sortie and "Charge non lancée" in banc.rapport()


def test_mauvais_mot_de_passe_une_seule_tentative(banc):
    banc.scenario("a")
    banc.scenario("b")
    assert banc.lancer("play", mdp="mauvais-mdp") == 1
    assert banc.application.logins == 1
    assert "mauvais-mdp" not in banc.sortie + banc.rapport()


def test_charge_bloquee_sans_accord(banc):
    banc.config["load_tests_allowed"] = False
    banc.scenario()
    assert banc.lancer("runloadtest") == 2
    assert banc.application.logins == 0


def test_verifier_url_inaccessible(banc):
    banc.scenario()
    assert banc.lancer("check") == 0 and "1 test(s)" in banc.sortie
    banc.config["url"] = "http://127.0.0.1:1"
    assert banc.lancer("check") == 2 and "VPN" in banc.sortie
