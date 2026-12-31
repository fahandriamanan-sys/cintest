"""Livrables QA tirés des scénarios : cahier de tests, bilan de campagne, fichiers pour Jira."""
import csv
import re
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path

from .i18n import etat, tr
from .diagnostic import A_CORRIGER, A_VERIFIER, ANOMALIE, APPLICATION, INCERTAIN, PANNE
from .modeles import RACINE, masquer
from .rapports import environnement
from .redaction import identifiant, rediger, titre

CLE_JIRA = re.compile(r"[A-Z][A-Z0-9_]*-\d+")
PRIORITES = {"critical": "Highest", "high": "High", "medium": "Medium", "low": "Low"}
GRAVITE = {v: i for i, v in enumerate((ANOMALIE, A_VERIFIER, A_CORRIGER, PANNE, "blocked", "not run", "observed", "passed"))}


def _csv(fichier: Path, entetes: list[str], lignes: list[list]):
    """UTF-8 et virgules : le format attendu par les imports Jira et Xray."""
    with fichier.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(entetes)
        w.writerows(lignes)


def _cas(tests: list) -> list[dict]:
    """Un cas par scénario et par jeu ; les rôles sont regroupés."""
    cas = {}
    for t in tests:
        c = cas.setdefault((t.origine, t.jeu), {"test": t, "roles": []})
        c["roles"].append(t.utilisateur)
    par_scenario = {}
    for t, _ in cas:
        par_scenario[t] = par_scenario.get(t, 0) + 1
    resultat = []
    for (origine, jeu), c in cas.items():
        t, plusieurs = c["test"], par_scenario[origine] > 1
        resultat.append({
            "id": identifiant(t) + (f" / {jeu}" if plusieurs else ""),
            "titre": titre(t) + (f" ({jeu.replace('_', ' ')})" if plusieurs else ""),
            "test": t, "roles": c["roles"], "lignes": rediger(t),
            "sans_attendu": t.observation, "sans_description": not t.description})
    return resultat


def ecrire_cahier(cfg, tests: list) -> list[Path]:
    dossier = RACINE / "deliverables"
    dossier.mkdir(exist_ok=True)
    cas = _cas(tests)
    exigences = {}
    for c in cas:
        for e in c["test"].exigences:
            exigences.setdefault(e, []).append(c["id"])
    page = dossier / "test_cases.html"
    page.write_text(environnement.get_template("cahier.html.j2").render(
        application=cfg.application, date=datetime.now().strftime("%Y-%m-%d"), cas=cas,
        exigences=sorted(exigences.items()),
        a_completer=[c for c in cas if c["sans_attendu"] or c["sans_description"]]), encoding="utf-8")
    lignes = []
    for c in cas:
        t = c["test"]
        conditions = "\n".join(x for x in (t.prerequis, tr("Role(s): ") + ", ".join(c["roles"])) if x)
        for i, x in enumerate(c["lignes"]):
            commun = [c["titre"], conditions, PRIORITES[t.priorite], " ".join(t.exigences)] if i == 0 else [""] * 4
            lignes.append([c["id"], *commun, x.action, x.donnee, x.attendu])
    tableau = dossier / "xray_test_cases.csv"
    _csv(tableau, ["Test ID", "Summary", "Description", "Priority", "Requirements", "Action", "Data",
                   "Expected Result"], lignes)
    return [page, tableau]


# ---------- campagne ----------

def _signature(f) -> tuple:
    """Deux échecs qui ont la même cause donnent une seule anomalie."""
    e = f.echec
    serveur = next((x for x in reversed(f.echanges) if x.statut >= 500), None)
    if serveur:
        return serveur.methode, re.sub(r"\d+", "*", serveur.chemin), serveur.statut
    return e.bloc.nom, e.description, re.sub(r"\d+", "*", e.explication)


def _anomalie(r: dict, cfg) -> dict:
    t, f = r["test"], r["fonctionnel"]
    e = f.echec
    serveur = next((x for x in reversed(f.echanges) if x.statut >= 500), None)
    etapes, attendu = [], ""
    for x in rediger(t):
        etapes.append(x.action + (f": {x.donnee}" if x.donnee and x.donnee != tr("[test account]") else ""))
        attendu = x.attendu or attendu
        if e.numero in x.etapes:
            break
    constat = (tr("{0} {1} answers {2}", serveur.methode, serveur.chemin, serveur.code) if serveur else
               tr("failed at step \"{0}\"", etapes[-1] if etapes else e.description))
    if serveur and serveur.recu:
        reponse = serveur.recu[:600]
    else:
        reponse = ""
    a_confirmer = e.origine != APPLICATION
    return {"titre": f"[{cfg.application}] {titre(t)}: {constat}"[:250], "etapes": etapes, "attendu": attendu,
            "constate": e.explication, "reponse": reponse, "priorite": t.priorite, "a_confirmer": a_confirmer,
            "environnement": tr("{0}, browser {1}, on {2}", cfg.url, cfg.navigateur, r['date'].strftime('%Y-%m-%d %H:%M')),
            "exigences": list(t.exigences), "tests": [t.nom], "roles": [e.bloc.utilisateur],
            "dossier": r["dossier"].relative_to(RACINE).as_posix(),
            "preuves": [v for v, _ in f.videos] + ["network.json", "report.html"]}


def texte_anomalie(a: dict, wiki: bool) -> str:
    """Description du ticket. « wiki » : mise en forme comprise par l'import CSV de Jira."""
    def partie(nom, contenu):
        return (f"h3. {nom}\n{contenu}\n" if wiki else f"{nom}\n{contenu}\n") if contenu else ""
    etapes = "\n".join(f"# {x}" if wiki else f"{i}. {x}" for i, x in enumerate(a["etapes"], 1))
    reponse = a["reponse"] and (f"{{noformat}}{a['reponse']}{{noformat}}" if wiki else a["reponse"])
    return masquer("\n".join(x for x in (
        partie(tr("To confirm before sending"), tr("The difference may come from the test or from the application: watch the video.")
               if a["a_confirmer"] else ""),
        partie(tr("Environment"), a["environnement"] + tr("\n"
                                                        "Role(s): ") + ", ".join(a["roles"])),
        partie(tr("Steps to reproduce"), etapes), partie(tr("Expected result"), a["attendu"]),
        partie(tr("Actual result"), a["constate"]), partie(tr("Server response"), reponse),
        partie(tr("Evidence to attach"), tr("Folder {0}: ", a['dossier']) + ", ".join(a["preuves"])),
        partie(tr("Tests concerned"), ", ".join(a["tests"])),
        partie(tr("Requirements"), ", ".join(a["exigences"]))) if x).strip())


def _anomalies(resultats: list[dict], cfg, origine: str) -> list[dict]:
    """Un ticket par cause. Une erreur de test ou de VPN n'en crée jamais."""
    groupes = {}
    for r in resultats:
        f = r["fonctionnel"]
        if not f or not f.echec or f.echec.origine != origine or origine == INCERTAIN and f.verdict != A_VERIFIER:
            continue
        cle = _signature(f)
        if cle not in groupes:
            groupes[cle] = _anomalie(r, cfg)
        else:
            a = groupes[cle]
            a["tests"].append(r["test"].nom)
            a["exigences"] += [x for x in r["test"].exigences if x not in a["exigences"]]
            a["roles"] += [x for x in [f.echec.bloc.utilisateur] if x not in a["roles"]]
            a["priorite"] = min(a["priorite"], r["test"].priorite, key=list(PRIORITES).index)
    for a in groupes.values():
        a["texte"] = texte_anomalie(a, False)
    return list(groupes.values())


def ecrire_campagne(cfg, resultats: list[dict], debut: datetime) -> Path:
    """resultats : test, verdict, date, et si le test a été joué : fonctionnel, dossier."""
    base = RACINE / "reports" / "runs" / debut.strftime("%Y-%m-%d_%H-%M-%S")
    dossier, n = base, 2
    while dossier.exists():
        dossier, n = base.with_name(f"{base.name}_{n}"), n + 1
    dossier.mkdir(parents=True)
    anomalies = _anomalies(resultats, cfg, APPLICATION)
    causes = {_signature(r["fonctionnel"]) for r in resultats if r["fonctionnel"] and r["fonctionnel"].echec
              and r["fonctionnel"].echec.origine == APPLICATION}
    douteux = _anomalies([r for r in resultats if r["fonctionnel"] and r["fonctionnel"].echec
                          and _signature(r["fonctionnel"]) not in causes], cfg, INCERTAIN)
    comptes = {v: sum(r["verdict"] == v for r in resultats) for v in reversed(GRAVITE)}
    exigences = {}
    for r in resultats:
        for e in r["test"].exigences:
            exigences.setdefault(e, []).append(r)
    couverture = [{"cle": e, "tests": [r["test"].nom for r in rs],
                   "verdict": min((r["verdict"] for r in rs), key=GRAVITE.get)} for e, rs in sorted(exigences.items())]
    a_corriger = [r for r in resultats if r["fonctionnel"] and r["fonctionnel"].echec
                  and r["verdict"] in (A_CORRIGER, PANNE, "blocked") and r["fonctionnel"].echec.origine != APPLICATION]
    page = dossier / "summary.html"
    page.write_text(environnement.get_template("campagne.html.j2").render(
        application=cfg.application, url=cfg.url, navigateur=cfg.navigateur, resultats=resultats,
        debut=debut.strftime("%Y-%m-%d %H:%M"), secondes=round((datetime.now() - debut).total_seconds()),
        comptes=comptes, couverture=couverture, anomalies=anomalies, douteux=douteux, a_corriger=a_corriger,
        lien=lambda r: "../../" + (r["dossier"] / "report.html").relative_to(RACINE / "reports").as_posix()),
        encoding="utf-8")
    _junit(dossier / "junit.xml", cfg, resultats, debut)
    if anomalies:
        _csv(dossier / "jira_bugs.csv", ["Summary", "Description", "Issue Type", "Priority", "Labels"],
             [[a["titre"], texte_anomalie(a, True), "Bug", PRIORITES[a["priorite"]], "Cintest"] for a in anomalies])
    return page


def _xml(texte: str) -> str:
    """Retire les caractères interdits en XML."""
    return re.sub(r"[^\t\n\r\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]", "", masquer(texte))


def _junit(fichier: Path, cfg, resultats: list[dict], debut: datetime):
    """Un cas par scénario : une clé Jira ne doit apparaître qu'une fois."""
    groupes = {}
    for r in resultats:
        groupes.setdefault(r["test"].origine, []).append(r)
    pires = {o: min((r["verdict"] for r in rs), key=GRAVITE.get) for o, rs in groupes.items()}
    suite = ET.Element("testsuite", name=_xml(cfg.application), tests=str(len(groupes)), errors="0",
                       failures=str(sum(v == ANOMALIE for v in pires.values())),
                       skipped=str(sum(v not in (ANOMALIE, "passed") for v in pires.values())),
                       timestamp=debut.isoformat(timespec="seconds"))
    for origine, rs in groupes.items():
        t, pire = rs[0]["test"], pires[origine]
        duree = sum(r["fonctionnel"].duree_ms for r in rs if r["fonctionnel"]) / 1000
        cas = ET.SubElement(suite, "testcase", classname="cintest", name=origine, time=f"{duree:.3f}")
        proprietes = ET.SubElement(cas, "properties")
        ET.SubElement(proprietes, "property", name="test_summary", value=_xml(titre(t)))
        if t.cle_jira:
            ET.SubElement(proprietes, "property", name="test_key", value=t.cle_jira)
        liees = [e for e in t.exigences if CLE_JIRA.fullmatch(e)]
        if liees:
            ET.SubElement(proprietes, "property", name="requirements", value=",".join(liees))
        detail = _xml("\n".join(f"{r['test'].nom}: {etat(r['verdict'])}" + (
            f". {r['fonctionnel'].echec.explication}" if r["fonctionnel"] and r["fonctionnel"].echec else "") for r in rs))
        if pire == ANOMALIE:
            ET.SubElement(cas, "failure", message=detail.splitlines()[0][:300]).text = detail
        elif pire != "passed":      # rien de prouvé : ni une réussite, ni un échec de l'application
            ET.SubElement(cas, "skipped", message=detail.splitlines()[0][:300])
    ET.ElementTree(ET.indent(suite) or suite).write(fichier, encoding="utf-8", xml_declaration=True)
