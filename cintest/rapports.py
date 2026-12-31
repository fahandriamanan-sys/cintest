"""Un dossier par exécution, plus un historique : reports/index.html"""
import json
from datetime import datetime
from pathlib import Path

from jinja2 import Environment, FileSystemLoader

from .i18n import LANGUE, etat, tr
from . import graphiques
from .modeles import RACINE

environnement = Environment(loader=FileSystemLoader(Path(__file__).parent, encoding="utf-8"), autoescape=True)
environnement.globals.update(tr=tr, etat=etat, langue=LANGUE)


def creer_dossier(test) -> Path:
    """reports/<scénario>/<date>__<utilisateur>__<jeu>/ ; n'écrase jamais une exécution précédente."""
    base = "__".join(x for x in (datetime.now().strftime("%Y-%m-%d_%H-%M-%S"),
                                 test.utilisateur, test.jeu) if x)
    nom, n = base, 2
    while (RACINE / "reports" / test.origine / nom).exists():
        nom, n = f"{base}_{n}", n + 1
    dossier = RACINE / "reports" / test.origine / nom
    dossier.mkdir(parents=True)
    return dossier


def ecrire(r: dict, cfg) -> Path:
    f, date = r["fonctionnel"], r["date"]
    fichier = r["dossier"] / "report.html"
    fichier.write_text(environnement.get_template("rapport.html.j2").render(
        application=cfg.application, url=cfg.url, date=date.strftime("%Y-%m-%d %H:%M:%S"),
        f=f, test=r["test"], verdict=f.verdict, echec=f.echec), encoding="utf-8")
    (r["dossier"] / "network.json").write_text(
        json.dumps([_pour_developpeurs(x) for x in f.echanges], ensure_ascii=False, indent=1), encoding="utf-8")
    _resultat(r["dossier"], date, r["test"].origine, f.description, f.utilisateur, f.jeu, "functional", f.verdict)
    return fichier


def _pour_developpeurs(x) -> dict:
    """Une requête, avec des noms anglais : ce fichier est lu par d'autres personnes et d'autres outils."""
    return {"step": x.etape, "user": x.utilisateur, "method": x.methode, "url": x.url, "status": x.statut,
            "status_text": x.libelle, "type": x.genre, "duration_ms": x.duree_ms, "timings": x.temps, "error": x.erreur,
            "request_headers": x.entetes_envoyes, "request_body": x.envoye,
            "response_headers": x.entetes_recus, "response_body": x.recu}


def _resultat(dossier: Path, date, scenario, description, utilisateur, jeu, genre, verdict, **autres):
    (dossier / "result.json").write_text(json.dumps({
        "date": date.isoformat(timespec="seconds"), "scenario": scenario, "description": description,
        "user": utilisateur, "dataset": jeu, "type": genre, "verdict": verdict, **autres},
        ensure_ascii=False), encoding="utf-8")


def dossier_performance(charge) -> Path:
    base = f"{datetime.now().strftime('%Y-%m-%d_%H-%M-%S')}__{charge.nom}"
    dossier, n = RACINE / "reports" / "performance" / base, 2
    while dossier.exists():
        dossier, n = dossier.with_name(f"{base}_{n}"), n + 1
    dossier.mkdir(parents=True)
    return dossier


def precedents() -> list[dict]:
    """Résultats des essais de performance déjà faits."""
    lus = []
    for j in (RACINE / "reports" / "performance").glob("*/result.json"):
        try:
            lus.append(json.loads(j.read_text(encoding="utf-8")))
        except ValueError:
            continue
    return lus


def verdict_performance(charge, p: dict) -> str:
    if p["etat"] != "done":
        return "blocked"
    return "measured" if charge.profil == "stress" else "passed" if p["reussi"] else "failed"


def ecrire_performance(charge, p: dict, dossier: Path, cfg, avertissements: list[str], comparaison: str,
                       reglages: dict, fonctionnels: list[dict]) -> Path:
    date, v = datetime.now(), verdict_performance(charge, p)
    fichier = dossier / "report.html"
    courbes = [graphiques.courbe(p["serie"], *a) for a in (
        ("utilisateurs", tr("Active users"), "nombre"),
        ("p95", tr("p95 response time"), "ms", charge.seuils.p95_ms),
        ("debit", tr("Throughput"), tr("requests per second")),
        ("erreurs", tr("Errors"), tr("per second")))] if p["etat"] == "done" else []
    fichier.write_text(environnement.get_template("performance.html.j2").render(
        application=cfg.application, url=cfg.url, date=date.strftime("%Y-%m-%d %H:%M:%S"), c=charge, p=p,
        verdict=v, avertissements=avertissements, comparaison=comparaison, courbes=courbes,
        axes=graphiques.reglages(), fonctionnels=[{
            "nom": r["test"].nom, "verdict": r["fonctionnel"].verdict,
            "lien": "../../" + (r["dossier"] / "report.html").relative_to(RACINE / "reports").as_posix()}
            for r in fonctionnels]), encoding="utf-8")
    _resultat(dossier, date, charge.nom, charge.description, "", "", f"performance ({charge.profil})", v,
              settings=reglages, measures={x["nom"]: x["p95"] for x in p.get("lignes", [])})
    return fichier


def ecrire_index(cfg) -> Path:
    racine, executions = RACINE / "reports", []
    for j in racine.glob("*/*/result.json"):
        try:
            x = json.loads(j.read_text(encoding="utf-8"))
            x["lien"] = (j.parent / "report.html").relative_to(racine).as_posix()
            x["quand"] = datetime.fromisoformat(x["date"]).strftime("%Y-%m-%d %H:%M:%S")
            executions.append(x)
        except (ValueError, KeyError):
            continue
    executions.sort(key=lambda x: x["date"], reverse=True)
    campagnes = [{"nom": datetime.strptime(d.name[:19], "%Y-%m-%d_%H-%M-%S").strftime("%Y-%m-%d %H:%M:%S"),
                  "lien": f"runs/{d.name}/summary.html"}
                 for d in sorted((racine / "runs").glob("*"), reverse=True) if (d / "summary.html").exists()]
    index = racine / "index.html"
    index.write_text(environnement.get_template("index.html.j2").render(
        application=cfg.application, executions=executions, campagnes=campagnes), encoding="utf-8")
    return index
