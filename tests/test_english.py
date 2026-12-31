"""Le guide du README, joué en anglais du début à la fin, sur l'application de démonstration."""
import csv
import os
import re
import subprocess
import sys
import threading
from pathlib import Path

import pytest
import yaml

from cintest import demo, navigateurs

ICI = Path(__file__).parent
MOTS_FRANCAIS = re.compile(r"[éèêàùçîô]|\b(les|des|une|dans|aucune?|données?|étape|utilisateur|connexion|réussi|attendu|affiché|sans|avec)\b", re.I)


def cintest(dossier, *args, script=("-m", "cintest"), attendu=0, langue="en"):
    env = {k: v for k, v in os.environ.items() if not k.lower().endswith("_proxy")}
    env.update(PYTHONPATH=str(ICI.parent), CINTEST_LANG=langue)
    p = subprocess.run([sys.executable, *script, *args], cwd=dossier, env=env, capture_output=True, text=True, encoding="utf-8", timeout=200)
    print(p.stdout + p.stderr)
    assert p.returncode == attendu
    return p.stdout + p.stderr


@pytest.fixture
def boutique():
    serveur = demo.demarrer(0)
    threading.Thread(target=serveur.serve_forever, daemon=True).start()
    yield serveur
    serveur.shutdown()
    serveur.server_close()


def anglais(texte: str):
    assert not MOTS_FRANCAIS.search(texte), MOTS_FRANCAIS.search(texte)


def test_guide(tmp_path, boutique):
    vus = [cintest(tmp_path, "init", "shop")]
    d = tmp_path / "shop"
    env = (d / ".env").read_text(encoding="utf-8")
    (d / ".env").write_text(env.replace(":8123", f":{boutique.server_port}"), encoding="utf-8")
    (d / "config.yaml").write_text((d / "config.yaml").read_text(encoding="utf-8").replace("load_tests_allowed: false", "load_tests_allowed: true")
                                   .replace("timeout_seconds: 15", "timeout_seconds: 4"), encoding="utf-8")
    vus.append(cintest(d, "check"))
    enregistreur = (str(ICI / "tutorial_recorder.py"),)
    vus.append(cintest(d, "record", "login", script=enregistreur))
    vus.append(cintest(d, "record", "new_order", script=enregistreur))
    vus.append(cintest(d, "new", "create_order", "new_order"))
    vus.append(cintest(d, "createdata", "create_order"))
    donnees = d / "data" / "create_order.yaml"
    assert "Choices: Notebook | Pen | Backpack" in donnees.read_text(encoding="utf-8")
    vus.append(cintest(d, "inspect", attendu=2))          # données pas encore remplies
    assert "customer" in vus[-1]
    donnees.write_text('set_1:\n  customer: "Bob {{unique}}"\n  product: Notebook\n  quantity: "4"\n', encoding="utf-8")
    vus.append(cintest(d, "play", "--headless"))
    assert 'shown "14.00 €", expected 14.0' in vus[-1] and "PASSED" in vus[-1]

    boutique.RequestHandlerClass.anomalie = True          # le total affiché devient faux
    vus.append(cintest(d, "play", "--headless", attendu=1))
    assert "PROBABLE BUG" in vus[-1]
    boutique.RequestHandlerClass.anomalie = False

    vus.append(cintest(d, "newloadtest", "morning", "create_order"))
    f = d / "loadtests" / "morning.yaml"
    f.write_text(f.read_text(encoding="utf-8").replace("duration_seconds: 60", "duration_seconds: 6").replace("pause_seconds: 3 ", "pause_seconds: 0.1 "),
                 encoding="utf-8")
    vus.append(cintest(d, "runloadtest", "--headless"))
    vus.append(cintest(d, "generatetestcase"))
    lignes = list(csv.DictReader((d / "deliverables" / "xray_test_cases.csv").open(encoding="utf-8-sig")))
    assert any(x["Action"] == 'Fill in the field "Customer"' for x in lignes)

    for t in vus:
        anglais(t)
    rapports = list(d.glob("reports/**/*.html")) + list(d.glob("deliverables/*.html"))
    assert len(rapports) >= 6
    for f in rapports:
        t = re.sub(r"<(script|style)\b.*?</\1>|<!--.*?-->|<[^>]+>", " ", f.read_text(encoding="utf-8"), flags=re.S)
        anglais(t)
    for f in [*d.glob("*/*.yaml"), *d.glob("*.yaml"), *d.glob("*/*.py"), d / ".env"]:
        if f.parent.name != "generated":        # code interne
            anglais(f.read_text(encoding="utf-8"))


def test_init_ne_detruit_rien(tmp_path):
    (tmp_path / ".env").write_text("CINTEST_URL=https://mine.test\n", encoding="utf-8")
    assert "Kept as it was: .env" in cintest(tmp_path, "init")
    assert (tmp_path / ".env").read_text(encoding="utf-8") == "CINTEST_URL=https://mine.test\n"
    assert "Nothing was changed" in cintest(tmp_path, "init", attendu=2)


@pytest.mark.parametrize("langue", ["en", "fr"])
def test_projet_vide(tmp_path, langue):
    """Hors d'un projet : un message clair, jamais une erreur interne. Puis un projet neuf, lisible."""
    assert "cintest init" in cintest(tmp_path, "play", attendu=2, langue=langue)
    cintest(tmp_path, "init", langue=langue)
    c = yaml.safe_load((tmp_path / "config.yaml").read_text(encoding="utf-8"))
    assert c["language"] == langue and c["login"] == []
    for f in ("users.yaml", ".env.example"):
        assert (tmp_path / f).exists()
    for commande in (["inspect"], ["play"], ["runloadtest"], ["generatetestcase"], ["createdata", "x"], ["new", "x", "y"], ["newloadtest", "x", "y"]):
        env = {**os.environ, "PYTHONPATH": str(ICI.parent), "CINTEST_LANG": langue}
        p = subprocess.run([sys.executable, "-m", "cintest", *commande], cwd=tmp_path, env=env, capture_output=True, text=True, encoding="utf-8")
        print(commande, p.returncode, p.stdout + p.stderr)
        assert p.returncode in (0, 1, 2) and "Traceback" not in p.stderr


@pytest.mark.parametrize("commande", [("check",), ("record", "home", "--noconnect")])
def test_adresse_inaccessible(tmp_path, commande):
    if commande[0] == "record" and not navigateurs.ecran_disponible():
        pytest.skip("l'enregistrement ouvre une fenêtre : il faut un écran")
    cintest(tmp_path, "init")
    f = tmp_path / ".env"
    f.write_text(f.read_text(encoding="utf-8").replace("127.0.0.1:8123", "127.0.0.1:9"), encoding="utf-8")
    t = cintest(tmp_path, *commande, attendu=2)
    assert "Application unreachable" in t and "INTERNAL" not in t
