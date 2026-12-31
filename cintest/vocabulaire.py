"""Mots écrits dans les fichiers YAML (en anglais) et noms utilisés dans le code de Cintest."""

PERFORMANCE = {"users": "utilisateurs", "spawn_rate": "arrivee_par_seconde", "duration_seconds": "duree_secondes",
               "pause_seconds": "pause_secondes", "thresholds": "seuils", "errors_pct": "erreurs_pct",
               "scenario_ms": "parcours_ms", "slowdown_pct": "degradation_pct"}
CLES = {
    "config": {
        "allowed_domains": "domaines_autorises", "browser": "navigateur", "slow_motion_ms": "ralenti_ms",
        "decimal_separator": "separateur_decimal", "ignore_certificate_errors": "certificat_interne",
        "timeout_seconds": "delai_max_secondes", "load_tests_allowed": "charge_autorisee",
        "max_users": "utilisateurs_max", "login": "connexion", "language": "langue",
        "browser_locale": "langue_navigateur"},
    "scenarios": {
        "name": "nom", "requirements": "exigences", "priority": "priorite", "jira_key": "cle_jira",
        "preconditions": "prerequis", "user": "utilisateur", "login": "connexion", "data": "donnees",
        "datasets": "jeux", "steps": "etapes", "expected": "resultat_attendu"},
    "loadtests": {
        **PERFORMANCE, "name": "nom", "profile": "profil", "scenarios_per_minute": "parcours_par_minute",
        "browser_probe": "navigateur_temoin", "stop_errors_pct": "arret_erreurs_pct"},
    "requests": {
        "method": "methode", "path": "chemin", "status": "statut", "response": "reponse", "duration_ms": "duree_ms",
        "sent_fields": "champs_envoyes", "received_fields": "champs_recus", "triggers": "declencheurs"},
}


def genre_de(chemin) -> str:
    """Quel vocabulaire pour ce fichier : config, scenarios, loadtests, requests, ou aucun."""
    return "config" if chemin.name == "config.yaml" else chemin.parent.name if chemin.parent.name in CLES else ""


def table(genre: str, position: tuple) -> dict[str, str]:
    """Mots reconnus à cet endroit du fichier. Les noms choisis par la personne ne sont jamais traduits."""
    niveau = len(position)
    if genre in ("config", "scenarios") and niveau == 0 or genre == "requests" and niveau == 1:
        return CLES[genre]
    if genre == "scenarios" and position[0] == "performance" or genre == "loadtests" and (not niveau or position[0] == "seuils"):
        return CLES["loadtests"]
    return {}


def interne(mot, genre: str, position: tuple):
    return table(genre, position).get(mot, mot) if isinstance(mot, str) else mot


def affiche(mot, genre: str, position: tuple = ()):
    """Le mot tel qu'il est écrit dans le fichier."""
    return next((a for a, b in table(genre, position).items() if b == mot), mot)


def traduire_cles(d: dict, genre: str) -> dict:
    return {affiche(k, genre, (0,)): v for k, v in d.items()}
