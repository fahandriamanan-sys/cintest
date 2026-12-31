"""Tests de performance : contrôle à 1 utilisateur, puis montée en charge selon un profil."""
import csv
import json
import os
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

from .i18n import tr
from . import navigateurs
from .fonctionnel import executer_parcours
from .lecture import ErreurCintest, suggestion
from .modeles import PROFILS, RACINE, Charge, Config, charger_charges, masquer

QUESTIONS = {
    "smoke": tr("Is the test ready, and does the application answer normally with 1 or 2 users?"),
    "load": tr("Does the application support the planned number of users?"),
    "stress": tr("From how many users does the application no longer hold?"),
    "spike": tr("Does the application survive a sudden rush, and does it recover?"),
    "soak": tr("Does the application stay stable over time?")}


# ---------- préparation ----------

def preparer(cfg: Config, tests: list, demande: str | None, profil: str | None) -> list[tuple[Charge, list]]:
    """Réunit loadtests/*.yaml et les sections « performance » des scénarios : (charge, [(test, part)])."""
    charges, soucis = [], []
    connus = {t.origine for t in tests} | {t.nom for t in tests}
    for src, c in charger_charges():
        if demande and demande != c.nom:
            continue
        for s in c.scenarios:
            if s not in connus:
                soucis.append(src.message(src.ligne("scenarios", s),
                                          tr("unknown scenario \"{0}\". {1}", s, suggestion(s, connus))))
        charges.append(c)
    if soucis:
        raise ErreurCintest("\n".join(soucis))
    if not (demande and charges):
        for t in tests:
            if t.performance and (not demande or demande in (t.nom, t.origine)):
                charges.append(Charge(nom=t.nom, description=t.description, scenarios={t.nom: 1},
                                      **t.performance.model_dump()))
    if not charges:
        noms = [c.nom for _, c in charger_charges()]
        raise ErreurCintest(
            (tr("\"{0}\" is neither a file of loadtests/ nor a scenario with a \"performance\" section. {1}", demande, suggestion(demande, noms)) if demande else tr("No load test."))
            + tr("\n"
                 "Create one with \"cintest newloadtest <name> <scenario>\"."))
    if len({c.nom for c in charges}) < len(charges):
        raise ErreurCintest(tr("A file of loadtests/ and a scenario with a \"performance\" section have the same name"))
    resultat = []
    for c in charges:
        if profil:
            c.profil = profil
        controler_autorisation(c, cfg)
        melange = []
        for nom, part in c.scenarios.items():
            siens = [t for t in tests if nom in (t.nom, t.origine)]
            # Plusieurs jeux ou rôles se partagent la part du scénario.
            melange += [(t, part * 100 // len(siens) or 1) for t in siens]
        resultat.append((c, melange))
    return resultat


def controler_autorisation(c: Charge, cfg: Config):
    if not cfg.charge_autorisee:
        raise ErreurCintest(
            tr("Load tests are blocked. Get the agreement of the person in charge of this server, then write "
               "\"load_tests_allowed: true\" in config.yaml."))
    if c.utilisateurs > cfg.utilisateurs_max:
        raise ErreurCintest(tr("{0} asks for {1} users, the agreed limit is {2} (max_users)", c.nom, c.utilisateurs, cfg.utilisateurs_max))


def nouvelle_charge(nom: str, scenarios: list[str]) -> list[str]:
    if not nom.replace("_", "").isalnum() or nom != nom.lower() or not nom.isascii():
        raise ErreurCintest(tr("The name must contain only lowercase letters, digits and _, and start with a letter"))
    fichier = RACINE / "loadtests" / f"{nom}.yaml"
    if fichier.exists():
        raise ErreurCintest(tr("loadtests/{0}.yaml already exists: choose another name or delete it", nom))
    existants = sorted(f.stem for f in (RACINE / "scenarios").glob("*.yaml"))
    for s in scenarios:
        if s not in existants:
            raise ErreurCintest(tr("unknown scenario \"{0}\". {1}", s, suggestion(s, existants)))
    noms = scenarios or existants[:1] or ["nom_du_scenario"]
    parts = [100 // len(noms)] * len(noms)
    parts[0] += 100 - sum(parts)
    fichier.parent.mkdir(exist_ok=True)
    fichier.write_text(
        tr("name: {0}\n"
           "description:\n"
           "\n"
           "# Which goal?\n", nom) + "".join(f"#   {p:<10} {QUESTIONS[p]}\n" for p in PROFILS) +
        tr("profile: smoke\n"
           "\n"
           "users: 5                      # maximum at the same time, limited by max_users in config.yaml\n"
           "duration_seconds: 60\n"
           "pause_seconds: 3              # thinking time of a person between two actions\n"
           "\n"
           "# Share of each scenario in the traffic. Each one keeps its user and its data.\n"
           "scenarios:\n") + "".join(f"  {s}: {p}\n" for s, p in zip(noms, parts)) +
        tr("\n"
           "# Throughput goal, all scenarios together. Remove the # to use it.\n"
           "# scenarios_per_minute: 10\n"
           "browser_probe: true           # also plays a scenario in a real browser during the load\n"
           "stop_errors_pct: 50           # stops the run if half of the requests fail for 10 s\n"
           "\n"
           "thresholds:\n"
           "  p95_ms: 1000                # 95 % of the responses must arrive in less than 1000 ms\n"
           "  errors_pct: 1\n"
           "  # scenario_ms: 5000         # maximum server time for a complete scenario\n"
           "  slowdown_pct: 20            # warns if it is 20 % slower than the previous run\n"), encoding="utf-8")
    return [tr("Created: loadtests/{0}.yaml", nom)]


# ---------- exécution ----------

def _locust(fichier: Path, prefixe: Path, arguments: list[str], verification: bool, delai: int, pendant=None) -> dict:
    """Lance Locust. « pendant » est appelée en boucle tant que la charge dure."""
    sortie, journal = prefixe.parent / f"{prefixe.name}_tours.json", prefixe.parent / f"{prefixe.name}_journal.txt"
    chemins = [str(Path(__file__).parent.parent), os.environ.get("PYTHONPATH", "")]     # le même Cintest que celui-ci
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(filter(None, chemins)), "PYTHONIOENCODING": "utf-8", "PYTHONWARNINGS": "ignore",
           "CINTEST_CHECK_RUN": "1" if verification else "0", "CINTEST_ROUNDS": str(sortie)}
    env.pop("PWDEBUG", None)
    commande = [sys.executable, "-m", "locust", "-f", str(fichier), "--csv", str(prefixe),
                "--only-summary", *arguments]
    limite = time.monotonic() + delai
    with journal.open("w", encoding="utf-8") as f:
        p = subprocess.Popen(commande, env=env, cwd=RACINE, stdout=f, stderr=subprocess.STDOUT)
        try:
            while p.poll() is None:
                if time.monotonic() > limite:
                    raise ErreurCintest(tr("Locust did not stop in the expected time"))
                if not pendant or not pendant():
                    try:
                        p.wait(timeout=0.5)
                    except subprocess.TimeoutExpired:
                        pass
        finally:
            if p.poll() is None:
                p.terminate()
                try:
                    p.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    p.kill()
                    p.wait()
    texte = journal.read_text(encoding="utf-8", errors="replace")
    journal.unlink()
    stats = Path(f"{prefixe}_stats.csv")
    if not stats.exists():
        raise ErreurCintest(tr("Locust did not start:\n") + masquer(texte[-1500:]))
    lu = json.loads(sortie.read_text(encoding="utf-8")) if sortie.exists() else {"parcours": {}, "arret": ""}
    for nom in ("stats", "failures"):
        final = Path(f"{prefixe}_final_{nom}.csv")
        if final.exists():
            final.replace(f"{prefixe}_{nom}.csv")
    return {"stats": _lire(stats), "echecs": _lire(Path(f"{prefixe}_failures.csv")),
            "historique": _lire(Path(f"{prefixe}_stats_history.csv")), **lu,
            "pc_sature": "CPU usage above" in texte or "CPU usage was too high" in texte}


def _lire(fichier: Path) -> list[dict]:
    if not fichier.exists():
        return []
    with fichier.open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def _nombre(v) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


class Temoin:
    """Joue les scénarios dans un vrai navigateur, seul puis pendant la charge.

    Les requêtes rapides ne garantissent pas un écran rapide : on compare le temps vécu.
    """

    def __init__(self, cfg: Config, tests: list, navigateur, dossier: Path):
        self.cfg, self.tests = cfg.model_copy(update={"video": False}), tests
        self.navigateur, self.dossier, self.rang, self.actif = navigateur, dossier, 0, True
        self.mesures = {t.nom: {"seul": [], "charge": [], "echecs": 0, "raison": "", "etapes": {}} for t in tests}

    def jouer(self, test, moment: str):
        m = self.mesures[test.nom]
        f = executer_parcours(self.navigateur, test, self.cfg, self.dossier, self.dossier / f"{moment}_{self.rang}")
        self.rang += 1
        if f.verdict not in ("passed", "observed"):
            m["echecs"] += 1
            m["raison"] = m["raison"] or tr("step {0}, {1}: {2}", f.echec.numero, f.echec.description, f.echec.explication)
            # Une connexion refusée n'est jamais réessayée, pour ne pas verrouiller le compte.
            self.actif = self.actif and not f.compte_refuse
            return
        utiles = [e for e in f.etapes if not e.connexion]
        m[moment].append(sum(e.duree_ms for e in utiles))
        for e in utiles:
            m["etapes"].setdefault((e.numero, e.description), {"seul": [], "charge": []})[moment].append(e.duree_ms)

    def seul(self):
        for t in self.tests:
            self.jouer(t, "seul")

    def pendant(self) -> bool:
        if not self.actif:
            return False
        self.jouer(self.tests[self.rang % len(self.tests)], "charge")
        return True

    def bilan(self) -> list[dict]:
        lignes = []
        for nom, m in self.mesures.items():
            ecarts = sorted(({"etape": n, "description": d, "seul": round(statistics.median(x["seul"])),
                              "charge": round(statistics.median(x["charge"]))}
                             for (n, d), x in m["etapes"].items() if x["seul"] and x["charge"]),
                            key=lambda x: x["seul"] - x["charge"])
            lignes.append({"nom": nom, "seul": round(statistics.median(m["seul"])) if m["seul"] else None,
                           "charge": round(statistics.median(m["charge"])) if m["charge"] else None,
                           "pire": max(m["charge"], default=None), "essais": len(m["charge"]), "echecs": m["echecs"],
                           "raison": m["raison"], "etapes": [x for x in ecarts[:3] if x["charge"] - x["seul"] >= 100]})
        return lignes


def tester(c: Charge, conversions: list[dict], fichier: Path, dossier: Path, interface: bool, cfg: Config,
           tests: list) -> dict:
    references = {n: r for x in conversions for n, r in x["references"].items()}
    for x in conversions:
        print(tr("   Check with 1 user: {0}...", x['nom']))
        lu = _locust(fichier, dossier / f"controle_{x['classe'].lower()}",
                     ["--headless", "-u", "1", "-r", "1", "-t", "300s", x["classe"]], True, 360)
        jouees = {s["Name"] for s in lu["stats"] if _nombre(s["Request Count"])}
        manquantes = [n for n in x["references"] if n not in jouees]
        if lu["echecs"] or manquantes:
            details = [f"{e['Name']}: {masquer(e['Error'])}" for e in lu["echecs"]] or \
                      [tr("request not replayed: {0}", n) for n in manquantes]
            details.append(tr("This scenario passed once in the browser, but not a second time. If a data can be used only once "
                              "(order already approved, name already taken), create it in the scenario with scenario(...) and make "
                              "it different with {{unique}}."))
            return {"etat": "check failed", "reussi": False, "details": details}

    ecritures = sum(x["ecritures"] for x in conversions)
    if ecritures:
        print(tr("   Warning: these scenarios create or change real data ({0} write(s) per round).", ecritures))
    args = ["--html", str(dossier / "locust.html"), "--stop-timeout", "10"]
    if interface:
        args += ["--autostart", "--autoquit", "3", "--web-host", "127.0.0.1"]
    else:
        args += ["--headless"]

    def charger(pendant=None):
        print(tr("   Profile \"{0}\": up to {1} users for {2} s...", c.profil, max(n for _, n, _ in c.paliers()), c.duree_secondes))
        if interface:
            print(tr("   Live view: http://localhost:8089"))
        return _locust(fichier, dossier / "charge", args, False, c.duree_secondes + 180, pendant)

    if not c.navigateur_temoin:
        return analyser(c, references, charger(), [])
    with sync_playwright() as pw, tempfile.TemporaryDirectory() as tmp:
        nav = navigateurs.ouvrir(pw, cfg, False)
        temoin = Temoin(cfg, tests, nav, Path(tmp))
        print(tr("   Browser probe: measurement without load..."))
        temoin.seul()
        lu = charger(temoin.pendant)
        nav.close()
    return analyser(c, references, lu, temoin.bilan())


# ---------- analyse ----------

def analyser(c: Charge, references: dict, lu: dict, temoin: list[dict]) -> dict:
    stats, echecs = lu["stats"], lu["echecs"]
    lignes, total = [], None
    for s in stats:
        nb, ko = int(_nombre(s["Request Count"])), int(_nombre(s["Failure Count"]))
        ligne = {"nom": s["Name"], "nombre": nb, "echecs": ko, "erreurs_pct": round(100 * ko / nb, 2) if nb else 0,
                 "mediane": round(_nombre(s["50%"])), "p95": round(_nombre(s["95%"])),
                 "p99": round(_nombre(s["99%"])),
                 "maximum": round(_nombre(s["Max Response Time"])),
                 "debit": round(_nombre(s["Requests/s"]), 1), **references.get(s["Name"], {})}
        if s["Name"] == "Aggregated":
            total = ligne
        elif nb:
            ligne["trop_lente"] = ligne["p95"] > c.seuils.p95_ms
            ligne["trop_erreurs"] = ligne["erreurs_pct"] > c.seuils.erreurs_pct
            lignes.append(ligne)
    if not total or not total["nombre"]:
        raise ErreurCintest(tr("No request sent during the load"))
    lignes.sort(key=lambda x: x["nom"])
    serie = _serie(lu["historique"])
    paliers = _paliers(c, serie)
    limite = _limite(paliers) if c.profil == "stress" else None
    parcours, debit = _parcours(c, lu["parcours"]), _debit(c, lu["parcours"])
    hors_seuil = [x for x in lignes if x["trop_lente"] or x["trop_erreurs"]] + [x for x in parcours if x["trop_long"]]
    if debit and not debit["atteint"]:
        hors_seuil.append(debit)
    return {"etat": "done", "reussi": not lu["arret"] and (c.profil == "stress" or not hors_seuil),
            "arret": lu["arret"], "pc_sature": lu["pc_sature"], "temoin": temoin, "debit": debit, "lignes": lignes, "total": total,
            "question": QUESTIONS[c.profil], "serie": serie, "paliers": paliers, "limite": limite,
            "parcours": parcours,
            "ecritures": sum(x["nombre"] - x["echecs"] for x in lignes
                             if x.get("requete", "").split(" ")[0] in ("POST", "PUT", "PATCH", "DELETE")),
            "erreurs": [tr("{0}: {1} ({2} times)", e['Name'], masquer(e['Error']), e['Occurrences']) for e in echecs],
            "diagnostic": _alertes(c, lu, parcours, debit, temoin) + diagnostiquer(lignes, c)}


def _serie(historique: list[dict]) -> list[dict]:
    points = []
    for h in historique:
        if h["Name"] != "Aggregated":
            continue
        t = _nombre(h["Timestamp"])
        points.append({"t": round(t - (points[0]["origine"] if points else t)), "origine": points[0]["origine"] if points else t,
                       "utilisateurs": int(_nombre(h["User Count"])), "debit": round(_nombre(h["Requests/s"]), 1),
                       "erreurs": round(_nombre(h["Failures/s"]), 2),
                       "p95": round(_nombre(h["95%"])) if h["95%"] not in ("N/A", "") else None})
    return points


def _paliers(c: Charge, serie: list[dict]) -> list[dict]:
    """Mesures de chaque palier, sans son début (montée des utilisateurs et fenêtre glissante de Locust)."""
    resultat, debut = [], 0
    for fin, utilisateurs, _ in c.paliers():
        stables = [p for p in serie if debut + (fin - debut) * 0.4 <= p["t"] < fin and p["p95"] is not None]
        if stables:
            debit = sum(p["debit"] for p in stables)
            erreurs = round(100 * sum(p["erreurs"] for p in stables) / debit, 2) if debit else 0
            p95 = round(statistics.median(p["p95"] for p in stables))
            resultat.append({"debut": debut, "fin": fin, "utilisateurs": utilisateurs, "p95": p95,
                             "debit": round(debit / len(stables), 1), "erreurs_pct": erreurs,
                             "tenu": p95 <= c.seuils.p95_ms and erreurs <= c.seuils.erreurs_pct})
        debut = fin
    return resultat


def _limite(paliers: list[dict]) -> str:
    if not paliers:
        return tr("Run too short to measure a limit: increase duration_seconds.")
    tenus = 0
    for p in paliers:
        if not p["tenu"]:
            if not tenus:
                return tr("The thresholds are exceeded from the first level, with {0} user(s).", p['utilisateurs'])
            return (tr("The thresholds hold up to {0} users and are exceeded at {1} (p95 {2} ms, {3} % errors).", tenus, p['utilisateurs'], p['p95'], p['erreurs_pct']))
        tenus = p["utilisateurs"]
    return tr("Limit not reached: the thresholds still hold with {0} users.", tenus)


def _parcours(c: Charge, tours: dict) -> list[dict]:
    lignes = []
    for nom, t in sorted(tours.items()):
        d = sorted(t["durees_ms"])
        lignes.append({"nom": nom, "termines": len(d), "echecs": t["echecs"], "refus": t["connexions_refusees"],
                       "mediane": round(statistics.median(d)) if d else None,
                       "p95": d[min(len(d) - 1, int(len(d) * 0.95))] if d else None})
        lignes[-1]["trop_long"] = bool(c.seuils.parcours_ms and d and lignes[-1]["p95"] > c.seuils.parcours_ms)
    return lignes


def _debit(c: Charge, tours: dict) -> dict | None:
    """Parcours terminés par minute quand tous les utilisateurs sont présents, comparés à l'objectif."""
    if not c.parcours_par_minute or c.profil not in ("load", "soak"):
        return None
    debut = c.duree_secondes * 0.4
    fins = [t for x in tours.values() for t in x["fins"] if debut <= t <= c.duree_secondes]
    minutes = (c.duree_secondes - debut) / 60
    # Un parcours de marge : sur un essai court, un seul parcours pèse déjà plusieurs pour cent.
    return {"vise": c.parcours_par_minute, "obtenu": round(len(fins) / minutes, 1),
            "atteint": len(fins) + 1 >= 0.9 * c.parcours_par_minute * minutes}


def _alertes(c: Charge, lu: dict, parcours, debit, temoin) -> list[str]:
    phrases = []
    if lu["arret"]:
        phrases.append(tr("Run stopped automatically after {0} s: at least {1:g} % of the requests were failing. Tell the "
                          "person in charge of this server before running again.", lu['arret'], c.arret_erreurs_pct))
    if lu["pc_sature"]:
        phrases.append(tr("Your computer was saturated during the run: the measured times are not reliable. Close some "
                          "programs or reduce the number of users."))
    if debit and not debit["atteint"]:
        phrases.append(tr("Throughput not reached: {0} scenarios per minute instead of {1:g}. The application is too slow, or "
                          "more users are needed for this pace.", debit['obtenu'], debit['vise']))
    for x in parcours:
        if x["trop_long"]:
            phrases.append(tr("The scenario {0} needs {1} ms of server time (p95). Threshold: {2} ms.", x['nom'], x['p95'], c.seuils.parcours_ms))
    for x in temoin:
        if x["echecs"]:
            phrases.append(tr("In the browser probe, {0} failed {1} time(s): {2}", x['nom'], x['echecs'], x['raison']))
        if x["seul"] and x["charge"] and x["charge"] > 1.5 * x["seul"] and x["charge"] - x["seul"] > 500:
            pire = tr(" The most slowed step: {0}.", x['etapes'][0]['description']) if x["etapes"] else ""
            phrases.append(tr("A person playing {0} waits {1} ms during the load, instead of {2} ms.{3}", x['nom'], x['charge'], x['seul'], pire))
    return phrases


def diagnostiquer(lignes, c) -> list[str]:
    """Relie la requête en cause à l'action de l'utilisateur."""
    phrases = []
    for x in sorted(lignes, key=lambda x: -x["p95"]):
        etape = tr("step {0} of {1} (\"{2}\")", x.get('etape'), x.get('scenario'), x.get('description'))
        requete = x.get("requete", x["nom"])
        if x["trop_erreurs"]:
            phrases.append(tr("{0} fails under load: {1} returns {2} % errors with {3} users.", etape, requete, x['erreurs_pct'], c.utilisateurs))
        if x["trop_lente"]:
            phrases.append(tr("{0} works but slows down: {1} goes from {2} ms for one person to {3} ms (p95) with {4} users. "
                              "Threshold: {5} ms.", etape, requete, x.get('seul_ms'), x['p95'], c.utilisateurs, c.seuils.p95_ms))
    return [p[0].upper() + p[1:] for p in phrases]


def comparer(c: Charge, perf: dict, precedents: list[dict]) -> str:
    """Compare au dernier essai fait avec les mêmes réglages."""
    if perf["etat"] != "done":
        return ""
    semblables = [x for x in precedents if x.get("settings") == reglages(c) and x.get("measures")]
    if not semblables:
        return tr("First run with these settings: it will be the reference for the next one.")
    avant, plus_lentes = max(semblables, key=lambda x: x["date"]), 0
    for x in perf["lignes"]:
        ancien = avant["measures"].get(x["nom"])
        if ancien:
            x["ecart_pct"] = round(100 * (x["p95"] - ancien) / ancien)
            x["degradee"] = x["ecart_pct"] > c.seuils.degradation_pct and x["p95"] - ancien >= 50
            plus_lentes += x["degradee"]
    quand = avant["date"][:16].replace("T", " ")
    return (tr("{0} request(s) clearly slower than in the run of {1}.", plus_lentes, quand) if plus_lentes
            else tr("No notable slowdown since the run of {0}.", quand))


def reglages(c: Charge) -> dict:
    return {"name": c.nom, "profile": c.profil, "users": c.utilisateurs, "duration": c.duree_secondes,
            "pause": c.pause_secondes, "scenarios": c.scenarios, "throughput": c.parcours_par_minute}
