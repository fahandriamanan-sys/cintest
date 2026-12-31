# Publier Cintest sur PyPI

À faire dans le dossier qui contient `pyproject.toml`.

**Avant tout :** vérifiez que votre employeur est d'accord, si Cintest a été fait sur votre temps ou votre matériel de travail. Une publication est publique et un numéro de version ne peut jamais être réutilisé.

## 1. Le compte (une seule fois)

1. Créez un compte sur https://pypi.org/account/register/ et confirmez votre adresse e-mail.
2. Activez la double authentification dans **Account settings**. Gardez les codes de secours.
3. Dans **Account settings → API tokens**, créez un jeton. Pour la première publication, choisissez **Entire account**.

Le jeton est un mot de passe : ne le mettez dans aucun fichier du projet et ne l'envoyez à personne.

## 2. Fabriquer et contrôler

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

```bash
rm -rf dist
```

```bash
python -m build
```

```bash
python -m twine check --strict dist/*
```

## 3. Publier

```bash
python -m twine upload dist/*
```

Utilisateur : `__token__`. Mot de passe : votre jeton, avec `pypi-` au début. Rien ne s'affiche quand vous le collez.

## 4. Vérifier, dans un autre dossier

```bash
python3 -m venv essai && source essai/bin/activate && pip install cintest && cintest --version
```

Supprimez ensuite le jeton « Entire account » et créez-en un limité au projet `cintest`.

## Version suivante

Changez `__version__` dans `cintest/__init__.py`, ajoutez une partie dans `CHANGELOG.md`, puis refaites les étapes 2 et 3. Si une version a un grave défaut, publiez-en une nouvelle et utilisez **Yank** sur l'ancienne dans PyPI.
