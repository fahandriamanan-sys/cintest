"""Les deux guides citent toutes les commandes, actions et réglages, et rien qui n'existe pas."""
import re
from pathlib import Path

import pytest
import yaml

from cintest import __main__, __version__, scenarios, vocabulaire

RACINE = Path(__file__).parent.parent


def ancre(titre: str) -> str:
    return re.sub(r"[^\w\- ]", "", titre.lower()).replace(" ", "-")


@pytest.mark.parametrize("nom", ["README.md", "README.fr.md"])
def test_guide_complet(nom):
    t = (RACINE / nom).read_text(encoding="utf-8")
    commandes = set(__main__._analyseur()._subparsers._group_actions[0].choices)
    citees = set(re.findall(r"(?:`|^\s*)cintest ([a-z]+)", t, re.M))
    assert citees == commandes
    assert set(re.findall(r"\]\(#([^)]+)\)", t)) <= {ancre(x) for x in re.findall(r"(?m)^#+ (.+)$", t)}
    for action in scenarios.FORMES:
        assert f"`{action}(" in t, action
    for reglage in vocabulaire.CLES["config"]:
        assert f"| `{reglage}` |" in t, reglage
    for bloc in re.findall(r"```yaml\n(.*?)```", t, re.S):
        yaml.safe_load(re.sub(r"(?m)^   ", "", bloc) if bloc.startswith("   ") else bloc)


def test_version_dans_le_journal():
    assert f"## {__version__}" in (RACINE / "CHANGELOG.md").read_text(encoding="utf-8")
