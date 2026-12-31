"""Lecture des fichiers YAML avec des erreurs qui indiquent le fichier, la ligne et la solution."""
import difflib
from pathlib import Path

import yaml
from pydantic import BaseModel, ValidationError

from .i18n import guillemets, tr
from .vocabulaire import affiche, genre_de, interne, table


class ErreurCintest(Exception):
    """Problème dans les fichiers du test ou sa configuration, pas dans l'application testée."""


def suggestion(mot: str, choix) -> str:
    choix = sorted(map(str, choix))
    proche = difflib.get_close_matches(str(mot), choix, 3, 0.5)
    return tr("Did you mean: {0}?", ' / '.join(proche)) if proche else \
        tr("Available: {0}", ' / '.join(choix) or tr('none'))


class Source:
    """Un fichier YAML, son contenu et la ligne de chacune de ses valeurs."""

    def __init__(self, chemin: Path):
        self.nom = f"{chemin.parent.name}/{chemin.name}" if chemin.parent.name in (
            "scenarios", "data", "pages", "loadtests", "templates", "requests") else chemin.name
        self.chemin, self.genre = chemin, genre_de(chemin)
        self.positions: dict[tuple, int] = {}
        if not chemin.exists():
            raise ErreurCintest(tr("File not found: {0}", self.nom))
        try:
            self.texte = chemin.read_text(encoding="utf-8-sig")
        except UnicodeDecodeError:
            raise ErreurCintest(tr("{0}: save this file with the UTF-8 encoding", self.nom))
        self.lignes = self.texte.splitlines()
        try:
            racine = yaml.compose(self.texte, yaml.SafeLoader)
            if racine is not None:
                self._parcourir(racine, ())
            self.contenu = self._interne(yaml.safe_load(self.texte), ())
        except yaml.MarkedYAMLError as e:
            marque = e.problem_mark or e.context_mark
            self.lever(marque.line + 1 if marque else 1, self._traduire(e, marque))
        except (yaml.YAMLError, ValueError) as e:
            raise ErreurCintest(tr("{0}: incorrect writing ({1})", self.nom, e))

    def _traduire(self, e, marque) -> str:
        p = (e.problem or "").lower()
        ligne = self.lignes[marque.line] if marque and marque.line < len(self.lignes) else ""
        if "\\t" in p or ligne.lstrip(" ").startswith("\t"):
            return tr("syntax error: there is a tab. Use spaces.")
        if "mapping values are not allowed" in p:
            return (tr("syntax error: misplaced \":\" or wrong alignment. If the text contains \":\", put it between quotes."))
        if "could not find expected ':'" in p:
            return tr("syntax error: \":\" is missing on this line or the one before.")
        if "expected <block end>" in p or "expected ',' or" in p:
            return (tr("syntax error: wrong alignment, or unclosed quote or bracket, on this line or the one before."))
        if "while scanning a quoted" in (e.context or "") or "end of stream" in p:
            return tr("syntax error: a quote is not closed.")
        return tr("syntax error: {0}", e.problem)

    def _parcourir(self, noeud, chemin):
        self.positions.setdefault(chemin, noeud.start_mark.line + 1)
        if isinstance(noeud, yaml.MappingNode):
            vues = {}
            for cle, valeur in noeud.value:
                nom, ligne = cle.value, cle.start_mark.line + 1
                if isinstance(nom, str) and nom in vues and nom != "<<":
                    self.lever(ligne, tr("\"{0}\" is already written on line {1}. Keep only one.", nom, vues[nom]))
                if isinstance(nom, str):
                    vues[nom] = ligne
                mots = table(self.genre, chemin)
                if nom in mots.values() and nom not in mots:        # mot interne : jamais accepté dans un fichier
                    self.lever(ligne, tr("unknown field \"{0}\". {1}", nom, suggestion(affiche(nom, self.genre, chemin), mots)))
                nom = interne(nom, self.genre, chemin)
                self.positions[chemin + (nom,)] = ligne
                self._parcourir(valeur, chemin + (nom,))
        elif isinstance(noeud, yaml.SequenceNode):
            for i, valeur in enumerate(noeud.value):
                self._parcourir(valeur, chemin + (i,))

    def _interne(self, valeur, chemin):
        """Le contenu, avec les noms utilisés dans le code."""
        if isinstance(valeur, dict):
            return {n: self._interne(v, chemin + (n,)) for n, v in
                    ((interne(k, self.genre, chemin), v) for k, v in valeur.items())}
        if isinstance(valeur, list):
            return [self._interne(v, chemin + (i,)) for i, v in enumerate(valeur)]
        return valeur

    def ligne(self, *chemin) -> int:
        chemin = tuple(chemin)
        while chemin and chemin not in self.positions:
            chemin = chemin[:-1]
        return self.positions.get(chemin, 1)

    def message(self, ligne: int, texte: str) -> str:
        extrait = self.lignes[ligne - 1].rstrip() if 0 < ligne <= len(self.lignes) else ""
        return tr("{0}, line {1}: {2}", self.nom, ligne, texte) + (f"\n      {ligne} | {extrait}" if extrait else "")

    def lever(self, ligne: int, texte: str):
        raise ErreurCintest(self.message(ligne, texte))

    def valider(self, modele: type[BaseModel]):
        """Vérifie les champs. Un champ laissé vide compte comme absent."""
        if not isinstance(self.contenu, dict):
            self.lever(1, tr("this file must contain \"name: value\" lines"))
        brut = {k: v for k, v in self.contenu.items() if v is not None}
        try:
            return modele.model_validate(brut)
        except ValidationError as e:
            messages = {}
            for x in e.errors():
                ligne = self.ligne(*x["loc"])
                messages.setdefault((ligne, x["loc"][0] if x["type"] == "missing" else ""),
                                    self.message(ligne, self._expliquer(x, modele)))
            raise ErreurCintest("\n".join(messages.values()))

    def _expliquer(self, x, modele) -> str:
        interne_ = x["loc"][-1] if x["loc"] else ""
        lieu = [affiche(m, self.genre, tuple(x["loc"][:i])) for i, m in enumerate(x["loc"])]
        champ, genre = lieu[-1] if lieu else "", x["type"]
        if genre == "missing":
            return tr("\"{0}\" is required: add it or complete it.", champ)
        if genre == "extra_forbidden":
            return tr("unknown field \"{0}\". ", champ) + (
                suggestion(champ, [affiche(m, self.genre) for m in modele.model_fields]) if len(x["loc"]) == 1 else "")
        if interne_ == "cle_jira":
            return tr("\"jira_key\" expects the key of a ticket, example: SHOP-45. Received: {0!r}.", x['input'])
        if genre == "literal_error":
            return tr("\"{0}\" accepts only: critical, high, medium, low.", champ)
        if genre == "string_pattern_mismatch":
            return tr("value refused for \"{0}\": {1!r}. Use lowercase letters, digits and _.", champ, x['input'])
        if genre == "string_type" and isinstance(x["input"], dict):
            return tr("badly written step: use action(argument, ...), without \":\".")
        if genre in ("string_type", "list_type", "int_parsing", "float_parsing", "bool_parsing"):
            attendu = {"string_type": tr("a text"), "list_type": tr("a list (lines starting with \"-\")"),
                       "bool_parsing": tr("true or false")}.get(genre, tr("a number"))
            return tr("\"{0}\" expects {1}.", lieu[0], attendu)
        return f"{guillemets('.'.join(map(str, lieu)))}: {x['msg'].removeprefix('Value error, ')}"
