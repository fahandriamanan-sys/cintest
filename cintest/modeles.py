"""Lecture et validation de config.yaml et de loadtests/*.yaml."""
import os
import re
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Optional
from urllib.parse import urlsplit

from dotenv import load_dotenv
from pydantic import BaseModel, ConfigDict, Field, field_validator

from .i18n import tr
from .lecture import ErreurCintest, Source

RACINE = Path.cwd()
VARIABLE = re.compile(r"\$\{(\w+)\}")
DYNAMIQUE = re.compile(r"\{\{\s*(.*?)\s*\}\}")
# Valeurs propres au test en cours : {{unique}} et {{memo.xxx}}
EXECUTION: dict = {"unique": datetime.now().strftime("%m%d%H%M%S"), "memo": {}}
_derniers: set[str] = set()
MOTS_SECRETS = ("PASS", "_PWD", "SECRET", "TOKEN", "MDP", "API_KEY", "APIKEY")
NOM_SECRET = re.compile(r"passw|pwd|passphrase|mot_de_passe|mdp|secret|token|contrasena|senha|kennwort", re.I)


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Seuils(Strict):
    p95_ms: int = Field(1000, gt=0)             # 95 % des réponses doivent être plus rapides
    erreurs_pct: float = Field(1.0, ge=0)
    parcours_ms: Optional[int] = Field(None, gt=0)      # temps serveur p95 d'un scénario complet
    degradation_pct: float = Field(20, gt=0)    # signalé si plus lent que l'essai précédent


class Performance(Strict):
    utilisateurs: int = Field(5, ge=1)
    arrivee_par_seconde: float = Field(1, gt=0)
    duree_secondes: int = Field(60, ge=5)
    pause_secondes: float = Field(1, ge=0)
    seuils: Seuils = Seuils()


PROFILS = ("smoke", "load", "stress", "spike", "soak")


class Charge(Performance):
    """loadtests/<nom>.yaml : des scénarios joués ensemble par de nombreux utilisateurs."""
    nom: str = Field(pattern=r"^[a-z0-9_]+$")
    description: str = ""
    profil: str = "load"
    arrivee_par_seconde: Optional[float] = Field(None, gt=0)
    scenarios: dict[str, int] = Field(min_length=1)     # nom -> part du trafic
    parcours_par_minute: Optional[float] = Field(None, gt=0)    # débit visé, tous scénarios réunis
    navigateur_temoin: bool = False     # mesure aussi ce que voit une personne pendant la charge
    arret_erreurs_pct: float = Field(50, gt=0, le=100)          # protège le serveur testé

    @field_validator("profil")
    @classmethod
    def profil_connu(cls, v):
        if v not in PROFILS:
            raise ValueError(tr("unknown profile \"{0}\". Possible: {1}", v, ', '.join(PROFILS)))
        return v

    @field_validator("scenarios")
    @classmethod
    def parts_positives(cls, v):
        if any(p < 1 for p in v.values()):
            raise ValueError(tr("the share of each scenario must be a positive whole number"))
        return v

    def paliers(self) -> list[tuple[int, int, float]]:
        """Liste de (fin en secondes, utilisateurs, arrivées par seconde)."""
        n, d = self.utilisateurs, self.duree_secondes

        def monter(fin, cible, avant, sur):
            return round(fin), cible, max(0.1, abs(cible - avant) / max(sur, 1))

        if self.profil == "smoke":
            return [monter(d, min(n, 2), 0, 1)]
        if self.profil == "stress":     # de plus en plus d'utilisateurs, pour trouver la limite
            cibles = sorted({max(1, round(n * k / 5)) for k in range(1, 6)})
            pas = d / len(cibles)
            return [monter(pas * (i + 1), c, cibles[i - 1] if i else 0, pas * 0.2) for i, c in enumerate(cibles)]
        if self.profil == "spike":        # afflux soudain, puis retour au calme
            base = max(1, round(n * 0.2))
            return [monter(d * 0.3, base, 0, d * 0.05), monter(d * 0.6, n, base, d * 0.03),
                    monter(d, base, n, d * 0.03)]
        if self.profil == "soak":
            return [monter(d, n, 0, d * 0.05)]
        return [(d, n, self.arrivee_par_seconde or max(0.1, n / max(d * 0.2, 1)))]


class Config(Strict):
    application: str
    url: str
    domaines_autorises: list[str] = []
    navigateur: str = "chromium"        # celui de Playwright ; ou firefox, chrome, brave, msedge, un chemin complet
    ralenti_ms: int = Field(300, ge=0)  # pause entre deux actions quand le navigateur est visible
    separateur_decimal: str = Field("", pattern="^[.,]?$")     # vide = reconnu automatiquement
    certificat_interne: bool = False
    delai_max_secondes: int = 15
    video: bool = True
    charge_autorisee: bool = False
    utilisateurs_max: int = 10
    connexion: list[str] = []
    langue: str = ""                    # messages et rapports : en ou fr ; vide = celle de l'ordinateur
    langue_navigateur: str = ""         # exemple : de-DE ; vide = en-US, ou fr-FR en français

    @field_validator("navigateur")
    @classmethod
    def navigateur_connu(cls, v):
        if v not in ("auto", "firefox", "chrome", "brave", "msedge", "chromium") and "/" not in v and "\\" not in v:
            raise ValueError(tr("unknown browser \"{0}\". Possible: chromium, firefox, chrome, brave, msedge, or the full path of the "
                                "program", v))
        return v

    @property
    def domaines(self) -> set[str]:
        return {urlsplit(self.url).hostname, *self.domaines_autorises}


def variable(nom: str) -> str:
    valeur = os.environ.get(nom)
    if not valeur:
        raise ErreurCintest(tr("The variable {0} is empty or missing in the .env file", nom))
    return valeur


def remplacer_variables(texte: str) -> str:
    """${NOM} vient du .env ; {{unique}} et {{date+7}} sont calculés à chaque exécution."""
    texte = DYNAMIQUE.sub(lambda m: _calculer(m.group(1)), texte)
    return VARIABLE.sub(lambda m: variable(m.group(1)), texte)


def _calculer(expression: str) -> str:
    if expression == "unique":
        return EXECUTION["unique"]
    if expression.startswith("memo."):
        if expression[5:] not in EXECUTION["memo"]:
            raise ErreurCintest(tr("\"{0}\" has not been remembered yet", expression))
        return str(EXECUTION["memo"][expression[5:]])
    m = re.fullmatch(r"date(?:\s*([+-])\s*(\d+))?", expression)
    if not m:
        raise ErreurCintest(tr("\"{{{{{0}}}}}\" is unknown: use unique, date, date+7 or memo.name", expression))
    jours = int((m.group(1) or "+") + (m.group(2) or "0"))
    return (date.today() + timedelta(days=jours)).isoformat()


def valeur_lisible(valeur: str) -> str:
    """Pour un texte écrit avant l'exécution, quand {{unique}} n'est pas encore connu."""
    def calcul(m):
        x = m.group(1).replace(" ", "")
        if x == "unique":
            return tr("[unique number]")
        if x.startswith("memo."):
            return tr("[{0} noted earlier]", x[5:])
        jours = re.fullmatch(r"date([+-]\d+)?", x)
        return tr("[today's date {0} days]", jours.group(1)) if jours and jours.group(1) else tr("[today's date]")
    return VARIABLE.sub(tr("[test account]"), re.sub(r"\{\{(.*?)\}\}", calcul, valeur))


def nouvelle_execution():
    """Chaque test a son propre {{unique}}, partagé avec les scénarios qu'il appelle."""
    instant = datetime.now()
    while instant.strftime("%m%d%H%M%S") in _derniers:
        instant += timedelta(seconds=1)
    _derniers.add(instant.strftime("%m%d%H%M%S"))
    EXECUTION.update(unique=instant.strftime("%m%d%H%M%S"), memo={})


def est_secret(nom: str) -> bool:
    return any(mot in nom.upper() for mot in MOTS_SECRETS)


def nom_secret(nom: str) -> bool:
    """Un champ dont la valeur ne doit jamais être montrée, d'après son nom."""
    return bool(NOM_SECRET.search(nom))


def masquer(texte: str) -> str:
    """Retire les mots de passe d'un message avant affichage."""
    for nom, valeur in os.environ.items():
        if est_secret(nom) and len(valeur) >= 4:
            texte = texte.replace(valeur, "******")
    return texte


def charger_config() -> Config:
    load_dotenv(RACINE / ".env", encoding="utf-8")
    cfg = Source(RACINE / "config.yaml").valider(Config)
    cfg.url = remplacer_variables(cfg.url).rstrip("/")
    if "example.com" in cfg.url:
        raise ErreurCintest(tr("Replace the example address with the address of your application in .env"))
    if urlsplit(cfg.url).scheme not in ("http", "https") or not urlsplit(cfg.url).hostname:
        raise ErreurCintest(tr("The URL must start with http:// or https://"))
    return cfg


def charger_charges() -> list[tuple[Source, Charge]]:
    lues = []
    for f in sorted((RACINE / "loadtests").glob("*.yaml")):
        src = Source(f)
        lues.append((src, src.valider(Charge)))
    return lues
