"""Commandes « init » et « install » : un dossier de projet prêt à remplir, et le navigateur de Playwright."""
import os
import subprocess
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

from .i18n import LANGUE, tr
from .lecture import ErreurCintest

DOSSIERS = ("pages", "scenarios", "data", "files", "loadtests")
ADRESSE_DEMO = "http://127.0.0.1:8123"

CONFIG = (
    "application: My application    # name shown in the reports\n"
    "url: ${CINTEST_URL}            # the real address is in .env\n"
    "language: {langue}                   # messages and reports: en or fr\n\n"
    "# Other servers called by the application (API, SSO), example: [api.example.com]\n"
    "# Load tests never send anything to a server that is not listed here.\n"
    "allowed_domains: []\n\n"
    "browser: chromium              # chromium, firefox, chrome, brave, msedge, or the full path of a program\n"
    "slow_motion_ms: 300            # pause between two actions when the browser is visible\n"
    "ignore_certificate_errors: false\n"
    "timeout_seconds: 15            # maximum wait for a page, an element or an expected result\n"
    "video: true\n\n"
    "# Load tests: write true only with the agreement of the person in charge of the server\n"
    "load_tests_allowed: false\n"
    "max_users: 10\n\n"
    "# Steps played before each test. Filled by \"cintest record login\". Keep [] if there is no login.\n"
    "login: []\n")
UTILISATEURS = (
    "# One role = one test account. The real values stay in .env, never here.\n"
    "user:\n"
    "  description: First test account\n"
    "  username: ${TEST_USER}\n"
    "  password: ${TEST_PASSWORD}\n\n"
    "# To add a role: remove the # and add the two variables in .env\n"
    "# manager:\n"
    "#   username: ${MANAGER_USER}\n"
    "#   password: ${MANAGER_PASSWORD}\n")
ENV = (
    "# Address and test accounts. This file stays on your computer: never share it, never commit it.\n"
    "# These values open the demo application (\"cintest demo\"). Replace them with yours.\n"
    "CINTEST_URL={adresse}\n"
    "TEST_USER={compte}\n"
    "TEST_PASSWORD={mdp}\n"
    "# A value with # or a space goes between single quotes: TEST_PASSWORD='my # password'\n\n"
    "# Another role, also declared in users.yaml\n"
    "# MANAGER_USER=manager\n"
    "# MANAGER_PASSWORD=manager1234\n\n"
    "# Load tests: more accounts of the same role, shared between the virtual users\n"
    "# TEST_USER_2=\n"
    "# TEST_PASSWORD_2=\n")
GITIGNORE = ".env\n.venv/\nreports/\ngenerated/\n__pycache__/\n"


def navigateur_present() -> bool:
    if os.environ.get("CINTEST_CHROMIUM"):
        return True
    with sync_playwright() as pw:
        return Path(pw.chromium.executable_path).exists()


def installer() -> bool:
    """Le navigateur de la version de Playwright utilisée par ce Cintest, quel que soit le Python du terminal."""
    code = subprocess.run([sys.executable, "-m", "playwright", "install", "chromium"]).returncode
    print(tr("OK  the browser is ready") if code == 0 else tr(
        "The browser could not be downloaded. Check your Internet connection or your proxy, then try again.\n"
        "You can also use a browser already installed: write \"browser: chrome\" (or firefox, msedge, brave) in config.yaml."))
    return code == 0


def creer(nom: str | None) -> bool:
    racine = Path.cwd() / nom if nom else Path.cwd()
    if (racine / "config.yaml").exists():
        raise ErreurCintest(tr("{0} already contains a Cintest project (config.yaml). Nothing was changed.", racine))
    if racine.exists() and not racine.is_dir():
        raise ErreurCintest(tr("{0} is a file: choose another name", racine))
    for d in DOSSIERS:
        (racine / d).mkdir(parents=True, exist_ok=True)
    exemple = tr(ENV).format(adresse="https://staging.example.com", compte="", mdp="")
    contenus = {
        "config.yaml": tr(CONFIG).replace("{langue}", LANGUE), "users.yaml": tr(UTILISATEURS), ".env.example": exemple,
        ".env": tr(ENV).format(adresse=ADRESSE_DEMO, compte="demo", mdp="demo1234"), ".gitignore": GITIGNORE}
    for f, contenu in contenus.items():
        if (racine / f).exists():
            print(tr("Kept as it was: {0}", f))
        else:
            (racine / f).write_text(contenu, encoding="utf-8")
            print(tr("Created: {0}", f))
    etapes = []
    if nom:
        etapes.append(tr("Go into the folder: cd {0}", f'"{nom}"' if " " in nom else nom))
    if not navigateur_present():
        etapes.append(tr("Download the browser, only once: cintest install"))
    etapes += [tr("Open .env and write the address of your application and your test account.\n"
                  "   To learn without risk, change nothing and start the demo application in a second terminal: cintest demo"),
               tr("Check that everything is ready: cintest check"),
               tr("Record the login: cintest record login   (no login? go to the next step)"),
               tr("Record a page: cintest record <page_name>")]
    print("\n" + tr("Next steps:"))
    for i, e in enumerate(etapes, 1):
        print(f"{i}. {e}")
    return True


def exiger(racine: Path):
    """Message clair quand la commande est lancée ailleurs que dans un projet."""
    if not (racine / "config.yaml").exists():
        raise ErreurCintest(tr("no Cintest project in {0} (config.yaml is missing). Go into your project folder with \"cd\", "
                               "or create a project with \"cintest init my_project\".", racine))
