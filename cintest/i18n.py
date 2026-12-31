"""Messages en anglais dans le code, et leur traduction dans locales/<langue>.json.

La langue vient, dans l'ordre : de la variable CINTEST_LANG, de « language » dans config.yaml, puis de l'ordinateur.
"""
import json
import locale
import os
import re
import sys
from pathlib import Path

LANGUES = ("en", "fr")


def _du_projet() -> str:
    """« language: fr » dans config.yaml. Lu avant tout le reste : même les erreurs de ce fichier sont traduites."""
    try:
        texte = (Path.cwd() / "config.yaml").read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError):
        return ""
    trouve = re.search(r"(?m)^language\s*:\s*[\"']?([A-Za-z]+)", texte)
    return trouve[1] if trouve else ""


def _de_l_ordinateur() -> str:
    if sys.platform == "win32":
        try:
            import ctypes
            return locale.windows_locale.get(ctypes.windll.kernel32.GetUserDefaultUILanguage(), "")
        except (AttributeError, OSError):
            return ""
    for nom in ("LC_ALL", "LC_MESSAGES", "LANG"):
        if os.environ.get(nom):
            return os.environ[nom]
    return ""


def choisir_langue() -> str:
    voulue = os.environ.get("CINTEST_LANG") or _du_projet() or _de_l_ordinateur()
    code = voulue[:2].lower()
    return code if code in LANGUES else "en"


def _charger(langue: str) -> dict[str, str]:
    fichier = Path(__file__).parent / "locales" / f"{langue}.json"
    return json.loads(fichier.read_text(encoding="utf-8")) if fichier.exists() else {}


LANGUE = choisir_langue()
TEXTES = _charger(LANGUE)


def tr(message: str, *valeurs) -> str:
    """Traduit un message. Avec des valeurs, {0}, {1}... sont remplacés."""
    texte = TEXTES.get(message, message)
    return texte.format(*valeurs) if valeurs else texte


def etat(mot: str, genre: str = "") -> str:
    """Verdict ou état affiché. « genre » distingue « réussi » (un test) de « réussie » (une étape)."""
    return TEXTES.get(f"{mot}|{genre}", TEXTES.get(mot, mot))


def guillemets(texte) -> str:
    return tr('"{0}"', texte)


def langue_navigateur(voulue: str = "") -> str:
    """Langue annoncée à l'application testée. Elle est fixe, pour que chaque ordinateur voie les mêmes écrans."""
    return voulue or {"fr": "fr-FR"}.get(LANGUE, "en-US")
