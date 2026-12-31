"""Compare ce qui est affiché à une valeur attendue ou au résultat d'une fonction de calculations/<page>.py."""
import ast
import importlib.util
import inspect
import re
from dataclasses import dataclass
from datetime import date, datetime

from .i18n import tr
from .lecture import ErreurCintest, suggestion
from .modeles import RACINE

NOMBRE = re.compile(r"(?<![\w.,/:-])[-−+]?\d(?:[\d\s.,'’]*\d)?(?![\d/:])")
FONCTIONS = {"round", "min", "max", "abs", "sum", "len", "int", "float", "str"}


# ---------- lecture des valeurs ----------

def propre(texte) -> str:
    return " ".join(str(texte).split())


def lire_nombre(texte, decimal: str = "") -> tuple[float, int] | None:
    """« 1 234,50 Ar » -> (1234.5, 2). None si le texte ne contient pas exactement un nombre."""
    trouves = NOMBRE.findall(propre(texte))
    if len(trouves) != 1:
        return None
    brut = trouves[0].replace("−", "-").replace("’", "'")
    if re.search(r"[ '](?!\d{3}(?!\d))", brut):
        return None         # « 12 3 » n'est pas un nombre
    brut = re.sub(r"[ ']", "", brut)
    signes = [c for c in brut if c in ".,"]
    if not signes:
        entier, reste = brut, ""
    else:
        dernier = signes[-1]
        if decimal:
            est_decimal = dernier == decimal
        elif len(set(signes)) == 2:
            est_decimal = True
        else:       # 90.000 et 1,500 : trois chiffres après un seul signe = des milliers
            est_decimal = len(signes) == 1 and len(brut.rsplit(dernier, 1)[1]) != 3
        entier, reste = brut.rsplit(dernier, 1) if est_decimal else (brut, "")
    try:
        return float(re.sub(r"[.,]", "", entier) + "." + (reste or "0")), len(reste)
    except ValueError:
        return None


def lire_date(texte) -> date | None:
    for forme in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y"):
        try:
            return datetime.strptime(propre(texte), forme).date()
        except ValueError:
            pass
    return None


def convertir(texte, decimal: str = "", strict: bool = False):
    """Valeur donnée à une fonction : nombre, date, ou texte."""
    if isinstance(texte, list):
        return [convertir(x, decimal, strict) for x in texte]
    t = propre(texte)
    if re.fullmatch(r"0\d+", t):        # un code comme 0123 reste un texte
        return t
    lu = lire_nombre(t, decimal)
    if lu and not (strict and len(propre(NOMBRE.sub("", t))) > 4):     # « Option 2 » dans les données est un texte
        return int(lu[0]) if lu[0].is_integer() else lu[0]
    return lire_date(t) or t


def comparer(affiche: str, attendu, decimal: str = "") -> bool:
    if isinstance(attendu, datetime):
        attendu = attendu.date()
    if isinstance(attendu, date):
        return lire_date(affiche) == attendu
    if isinstance(attendu, str):
        a, b = propre(affiche), propre(attendu)
        if a == b:
            return True
        if lire_date(b):
            return lire_date(a) == lire_date(b)
        nombre, unite = lire_nombre(b, decimal), propre(NOMBRE.sub("", b))
        if re.fullmatch(r"0\d+", b) or not nombre or len(unite) > 4 or unite not in a \
                or re.fullmatch(r"0\d+", a):
            return False
        attendu = nombre[0]
    lu = lire_nombre(affiche, decimal)
    # L'écran arrondit : 33,33 correspond à 33,3333.
    return lu is not None and abs(lu[0] - float(attendu)) <= 0.5 * 10 ** -lu[1] + 1e-9 * max(1, abs(lu[0]))


# ---------- fonctions de calculations/ ----------

@dataclass
class Calcul:
    nom: str
    fichier: str
    fonction: object
    parametres: dict        # nom -> (origine, valeur)

    def executer(self, lire, affiche: str, decimal: str):
        """Renvoie (résultat, explication « quantite=3, prix=1500 »)."""
        signature, valeurs = inspect.signature(self.fonction).parameters, {}
        for nom, (origine, source) in self.parametres.items():
            attendu = signature[nom].annotation
            brut = affiche if origine == "displayed" else lire(origine, source, attendu is list)
            valeurs[nom] = propre(brut) if attendu is str else convertir(brut, decimal, origine == "data")
        texte = ", ".join(f"{n}={v}" for n, v in valeurs.items())
        try:
            r = self.fonction(**valeurs)
        except Exception as e:
            raise ErreurCintest(tr("{0}, function {1}({2}): {3}: {4}", self.fichier, self.nom, texte, type(e).__name__, e))
        if r is None or r is NotImplemented:
            raise ErreurCintest(tr("{0}: the function \"{1}\" returns nothing. End it with \"return ...\".", self.fichier, self.nom))
        return r, texte


def _fonctions(fichier) -> dict:
    spec = importlib.util.spec_from_file_location(f"calculs_{fichier.stem}", fichier)
    module = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(module)
    except SyntaxError as e:
        raise ErreurCintest(tr("calculations/{0}, line {1}: writing error ({2})", fichier.name, e.lineno, e.msg))
    except Exception as e:
        raise ErreurCintest(tr("calculations/{0} is incorrect: {1}: {2}", fichier.name, type(e).__name__, e))
    return {n: f for n, f in vars(module).items()
            if inspect.isfunction(f) and f.__module__ == module.__name__ and not n.startswith("_")}


def fonction(nom: str, importees: list[str]):
    fichiers = sorted((RACINE / "calculations").glob("*.py"), key=lambda f: (f.stem not in importees, f.stem))
    return next((x[nom] for x in map(_fonctions, fichiers) if nom in x), None)


def trouver(nom: str, importees: list[str], pages: dict, donnees: dict, memos: set) -> Calcul:
    """Relie chaque paramètre à une donnée, une valeur retenue ou un élément affiché, avant d'ouvrir le navigateur."""
    fichiers = sorted((RACINE / "calculations").glob("*.py"), key=lambda f: (f.stem not in importees, f.stem))
    tout = {f: _fonctions(f) for f in fichiers}
    fichier = next((f for f, fonctions in tout.items() if nom in fonctions), None)
    if not fichier:
        raise ErreurCintest(tr("unknown calculation \"{0}\". Write \"def {1}(...):\" in calculations/{2}.py. {3}", nom, nom, (importees or ['commun'])[0], suggestion(nom, {n for x in tout.values() for n in x})))
    fonction, parametres = tout[fichier][nom], {}
    if "NotImplementedError" in inspect.getsource(fonction):
        raise ErreurCintest(tr("calculations/{0}: complete the formula of \"{1}\"", fichier.name, nom))
    ecrans = {e.nom: (p, e.attribut) for p in reversed(importees) for e in reversed(list(pages[p].elements.values()))
              if e.type in ("text", "title", "element", "field", "dropdown")}
    for p, details in inspect.signature(fonction).parameters.items():
        if p == "displayed":
            parametres[p] = ("displayed", None)
        elif p in memos:
            parametres[p] = ("memo", p)
        elif donnees.get(p) not in (None, "skip"):
            parametres[p] = ("data", donnees[p])
        elif p in ecrans:
            parametres[p] = ("screen", ecrans[p])
        elif details.default is inspect.Parameter.empty:
            if p in donnees:
                raise ErreurCintest(tr("fill in the data \"{0}\": the calculation \"{1}\" needs it", p, nom))
            raise ErreurCintest(tr("calculations/{0}: \"{1}\" uses \"{2}\", which is not a data, a remembered value or an element of the "
                                   "page. {3}", fichier.name, nom, p, suggestion(p, {*donnees, *memos, *ecrans})))
    return Calcul(nom, f"calculations/{fichier.name}", fonction, parametres)


def ajouter_fonction(page: str, nom: str, formule: str, libelle: str, exemple: str) -> str:
    """Écrit la fonction préparée pendant l'enregistrement. Une fonction existante n'est jamais changée."""
    fichier = RACINE / "calculations" / f"{page}.py"
    texte = fichier.read_text(encoding="utf-8") if fichier.exists() else (
        tr("\"\"\"Calculations of the page \"{0}\".\n"
           "\n"
           "Each parameter is filled automatically, by its name: a remembered value, a data of the set,\n"
           "or an element of the page. \"4,500 €\" arrives as the number 4500.\n"
           "\"\"\"\n", page))
    if re.search(rf"(?m)^def {nom}\(", texte):
        return ""
    noms = []
    try:
        arbre = ast.parse(formule or "0", mode="eval")
        noms = list(dict.fromkeys(n.id for n in ast.walk(arbre) if isinstance(n, ast.Name) and n.id not in FONCTIONS))
    except SyntaxError:
        formule = ""
    corps = f"    return {formule}\n" if formule else (
        tr("    # Put the useful names between the parentheses, then the formula. Example: return quantity * "
           "price\n"
           "    raise NotImplementedError(\"formula to write\")\n"))
    vu = " ".join(tr("{0} (seen: {1})", libelle, exemple).replace('"""', "").replace("\\", "/").split())
    fichier.parent.mkdir(exist_ok=True)
    fichier.write_text(f'{texte.rstrip()}\n\n\ndef {nom}({", ".join(noms)}):\n    """{vu}"""\n{corps}', encoding="utf-8")
    return f"calculations/{page}.py : {nom}({', '.join(noms)})" + ("" if formule else tr(", formula to complete"))
