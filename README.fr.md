# Cintest

**Cinema testing : filmez un parcours une fois, rejouez-le autant de fois que vous voulez.**

Créé par **DIMBINIAINA ANDRIAMANANA Faharetana Tsiory** · [Site web](https://fahandriamanan-sys.github.io/cintest/fr/)

Vous utilisez votre application web dans un navigateur. Cintest enregistre ce que vous faites, puis le transforme en :

| Vous lancez | Vous obtenez |
|---|---|
| `cintest play` | des tests fonctionnels dans un vrai navigateur, avec une vidéo, le détail des requêtes et un verdict clair |
| `cintest runloadtest` | des tests de charge, à partir des mêmes parcours |
| `cintest generatetestcase` | des cas de test rédigés, prêts pour votre équipe ou pour Jira/Xray |

Vous n'écrivez pas de code. Les tests sont de petits fichiers texte que tout le monde peut lire :

```yaml
steps:
  - click(link, new_order):
      - fill(field, customer, customer)
      - select(dropdown, product, product)
      - click(button, create_order)
expected:
  - status(POST, /api/orders, 201)
  - see(text, order_created)
```

Tout s'exécute sur votre ordinateur. Cintest utilise [Playwright](https://playwright.dev/python/) pour le navigateur et [Locust](https://locust.io) pour la charge. Les messages et les rapports sont en français ou en anglais.

**Sommaire :** [Installer](#installer) · [Premier test en 10 minutes](#premier-test-en-10-minutes) · [Sur votre application](#sur-votre-application) · [Commandes](#commandes) · [Enregistrer](#enregistrer) · [Scénarios](#scénarios) · [Données](#données) · [Actions](#actions) · [Vérifications](#vérifications) · [Verdicts](#verdicts) · [Tests de charge](#tests-de-charge) · [Jira et Xray](#jira-et-xray) · [Réglages](#réglages) · [Problèmes et solutions](#problèmes-et-solutions) · [Limites](#limites) · [Confidentialité](#confidentialité)

## Installer

Il faut Python 3.10 ou plus récent. Vérifiez avec `python --version` (`python3 --version` sous Linux et macOS). S'il manque, prenez-le sur [python.org](https://www.python.org/downloads/). Sous Windows, cochez **Add Python to PATH** pendant l'installation.

**1. Créez un dossier et son propre environnement Python.**

Windows (PowerShell) :

```powershell
mkdir mes_tests
cd mes_tests
python -m venv .venv
.venv\Scripts\Activate.ps1
```

Linux et macOS :

```bash
mkdir mes_tests
cd mes_tests
python3 -m venv .venv
source .venv/bin/activate
```

**2. Installez Cintest, puis son navigateur.**

```bash
pip install cintest
cintest install
```

La seconde commande télécharge Chromium, une seule fois. Sous Linux, si le navigateur refuse ensuite de démarrer parce qu'il manque des bibliothèques, lancez `playwright install-deps chromium` (Debian et Ubuntu).

À chaque nouveau terminal, revenez dans le dossier et relancez la ligne d'activation (la dernière ligne de l'étape 1).

## Premier test en 10 minutes

Cintest contient une petite boutique pour s'entraîner. Elle tourne seulement sur votre ordinateur.

**1. Créez un projet.**

```bash
cintest init shop
cd shop
```

**2. Lancez la boutique dans un second terminal** (activez-y aussi l'environnement), et laissez-le ouvert.

```bash
cintest demo
```

**3. Vérifiez que tout est prêt**, dans le premier terminal.

```bash
cintest check
```

**4. Enregistrez la connexion.**

```bash
cintest record login
```

Le navigateur s'ouvre. Connectez-vous avec `demo` et `demo1234`. À chaque clic dans un champ, Cintest demande son nom : appuyez sur Entrée pour garder le nom proposé. Une fois connecté, cliquez sur **Vérifier un élément** dans la barre du bas, cliquez sur le titre « Dashboard », puis choisissez **Il est affiché**. Cliquez enfin sur **Terminer**.

Cintest se connecte maintenant tout seul avant chaque test.

**5. Enregistrez une page.**

```bash
cintest record new_order
```

- Cliquez sur **New order**.
- Tapez un client, choisissez un produit, tapez une quantité.
- Cliquez sur **Vérifier un élément**, cliquez sur le prix unitaire, choisissez **Retenir sa valeur**, nommez-le `price`.
- Cliquez sur **Vérifier un élément**, cliquez sur le total, choisissez **Sa valeur est un calcul**, nommez-le `total`, et écrivez `quantity * price`.
- Cliquez sur **Create order**. Quand le message apparaît, vérifiez qu'il est affiché.
- Cliquez sur **Terminer**.

**6. Créez le test et ses données.**

```bash
cintest new create_order new_order
cintest createdata create_order
```

Ouvrez `data/create_order.yaml` et remplissez les valeurs :

```yaml
set_1:
  customer: Alice
  product: Notebook
  quantity: "4"
```

**7. Jouez-le.**

```bash
cintest play create_order
```

Le terminal donne le verdict et le chemin du rapport. Ouvrez le rapport dans votre navigateur pour voir la vidéo, chaque étape et chaque requête.

**8. Regardez comment une anomalie est signalée.** Arrêtez la boutique avec Ctrl+C, relancez-la avec `cintest demo --bug`, puis rejouez le test. Le total est maintenant faux, et Cintest le dit :

```text
Résultat : affiché « 7.50 € », attendu 14.0 = total(quantity=4, price=3.5)
ANOMALIE PROBABLE
```

## Sur votre application

Testez seulement une application que vous avez le droit de tester, et préférez un serveur de test au vrai.

1. Créez un projet : `cintest init mon_appli`, puis `cd mon_appli`.
2. Ouvrez `.env` et remplacez l'adresse et le compte. Mettez entre guillemets simples un mot de passe qui contient des caractères spéciaux.
3. Lancez `cintest check`. Il ouvre l'adresse sans se connecter.
4. Lancez `cintest record login`. **Pas de connexion ?** Passez cette étape et enregistrez vos pages avec `--noconnect`.
5. Enregistrez, créez, remplissez et jouez, comme dans le premier test.

Plusieurs rôles (un client, un responsable) ? Ajoutez-les dans `users.yaml` et mettez leurs comptes dans `.env`. Enregistrez ensuite avec `--user manager`.

Si une connexion est refusée, corrigez `.env` avant de réessayer : beaucoup de serveurs bloquent un compte après quelques échecs. Cintest s'arrête après une seule connexion refusée.

## Commandes

`cintest --help` affiche cette liste. `cintest play --help` explique une commande.

| Commande | Effet | Options |
|---|---|---|
| `cintest init [dossier]` | crée un projet. Ne remplace jamais un fichier existant | |
| `cintest install` | télécharge le navigateur | |
| `cintest demo` | lance la boutique d'entraînement | `--port`, `--bug` |
| `cintest check` | contrôle l'adresse, le navigateur et vos fichiers | |
| `cintest record <page>` | enregistre une page | `--user <rôle>`, `--noconnect` |
| `cintest new <scénario> <page> ...` | crée un scénario pré-rempli | |
| `cintest createdata <scénario>` | crée son fichier de données | |
| `cintest inspect` | relit tous vos fichiers, sans navigateur, et signale les erreurs avec leur ligne | |
| `cintest play [scénario]` | joue un scénario, ou tous | `--headless` |
| `cintest generatetestcase` | écrit les cas de test | |
| `cintest newloadtest <nom> [scénario ...]` | crée un test de charge pré-rempli | |
| `cintest runloadtest [nom]` | lance un test de charge, ou tous | `--profile`, `--ui`, `--headless` |

`--headless` cache le navigateur : c'est plus rapide, et vous pouvez continuer à travailler.

Codes de sortie, pour les scripts et la CI : `0` tout est réussi, `1` au moins un test n'est pas réussi, `2` erreur dans vos fichiers ou réglages, `3` erreur interne de Cintest, `130` arrêté par vous.

### Fichiers d'un projet

| Fichier ou dossier | Contenu | Qui l'écrit |
|---|---|---|
| `.env` | adresse et comptes. **Secret** | vous |
| `config.yaml` | réglages, et étapes de connexion | vous |
| `users.yaml` | un rôle = un compte | vous |
| `scenarios/` | étapes et résultats attendus | vous |
| `data/` | valeurs de chaque scénario | Cintest crée, vous remplissez |
| `files/` | pièces jointes à envoyer | vous |
| `loadtests/` | tests de charge | vous |
| `pages/` | comment trouver chaque élément, un fichier par page | l'enregistreur, puis vous si un écran change |
| `calculations/` | formules à vérifier | l'enregistreur, puis vous |
| `catalog/`, `requests/`, `lists/` | actions disponibles, requêtes et choix des listes | Cintest seulement |
| `reports/` | résultats et vidéos | Cintest |
| `deliverables/` | cas de test | Cintest |
| `generated/` | fichiers Locust | Cintest |

Pour débuter, vous n'avez besoin que de `scenarios/`, `data/` et `reports/`.

## Enregistrer

Pendant un enregistrement, utilisez l'application normalement. Pour chaque champ, liste, date ou pièce jointe, une petite boîte demande un nom.

| Vous faites | Effet |
|---|---|
| taper `montant`, puis Entrée | la donnée s'appelle `montant` partout |
| Entrée sans rien taper | le nom proposé est gardé |
| Échap après un clic sur un simple texte | ce n'est pas une donnée, le clic est gardé |

Vous pouvez écrire « Montant total » : Cintest l'écrit `montant_total`. Vos touches ne vont dans l'application qu'après le choix du nom.

La barre en bas de la page contient :

- **✥** : déplace la barre si elle cache quelque chose.
- **Données** : la liste des noms. Cliquez sur un nom pour le changer.
- **Vérifier un élément** : cliquez sur l'élément, puis choisissez ce qu'il faut vérifier.
- **Terminer** : sauvegarde. Préférez ce bouton à la fermeture de la fenêtre.

| Choix dans « Vérifier un élément » | Étape créée | Où mettre la valeur attendue |
|---|---|---|
| Il est affiché | `see(...)` | nulle part : le texte est fixe |
| Sa valeur est une variable | `verify(...)` | `data/` |
| Sa valeur est un calcul | `verify_calculation(...)` | `calculations/` |
| Retenir sa valeur | `remember_text(...)` | nulle part : un calcul s'en sert |
| Nombre de lignes | `verify_count(...)` | `data/` |
| Actif, désactivé, coché, décoché, vide, rempli | `verify_state(...)` | nulle part |

Attendez que l'écran ait fini de charger avant l'action suivante : Cintest relie chaque requête à la dernière action faite avant elle.

Vous pouvez enregistrer de nouveau la même page pour ajouter quelque chose. Vos noms et vos sélecteurs sont gardés.

**Quand l'application change**, ouvrez la page dans `pages/` et modifiez seulement la partie à droite du signe `=`. Les scénarios ne changent pas.

```python
self.button_log_in = page.get_by_role("button", name="Sign in")
```

## Scénarios

`cintest new` écrit `scenarios/<nom>.yaml` pour vous. Supprimez les étapes inutiles.

```yaml
name: create_order
description: Un client crée une commande
user: user                     # un rôle de users.yaml, ou plusieurs : [user, manager]
pages: [new_order]
steps:
  - click(link, new_order):
      - fill(field, customer, customer)
      - click(button, create_order)
expected:
  - status(POST, /api/orders, 201)
  - see(text, order_created)
```

- Les `steps` sont jouées de haut en bas. Une étape décalée vers la droite apparaît grâce à l'étape placée au-dessus.
- Toutes les lignes de `expected` doivent être vraies, **peu importe leur ordre**.
- Laissez `expected` vide pour seulement observer : le test est alors marqué « observé », jamais « réussi ».
- Répéter une étape : `click(button, add) x 20`.
- Sans connexion : ajoutez `login: false`.
- Un scénario est joué une fois par jeu de données et par rôle. Pour limiter : `datasets: [set_1]`.

**Fenêtre de confirmation.** Répondez normalement pendant l'enregistrement. Cintest écrit votre réponse sous l'action :

```yaml
- click(button, delete):
    - answer(yes)          # ou answer(no)
```

**Un scénario dans un autre.** Pour valider une commande, il faut d'abord la créer :

```yaml
name: approve_order
user: manager
pages: [orders]
steps:
  - scenario(create_order)                 # joué par son propre utilisateur, avec ses données
  - goto(orders)
  - click_row(button, approve, customer)   # le bouton de la ligne qui contient ce client
expected:
  - see(text, order_approved)
```

Chaque utilisateur a son propre navigateur : pas de déconnexion à écrire. Mettez `customer: "Test {{unique}}"` dans les deux fichiers de données pour retrouver la même commande. `{{unique}}` garde la même valeur pendant tout le test. Pour `click_row`, le sélecteur doit être général : `page.get_by_role("button", name="Approve")`.

Si le scénario appelé échoue, le vôtre est marqué « bloqué », et non échoué.

**Un numéro donné par l'application.** Terminez le premier scénario par `remember(POST, /api/orders, id, number)`, puis écrivez `"{{memo.number}}"` dans les données du second.

## Données

`cintest createdata` crée `data/<scénario>.yaml` avec seulement les variables utilisées par ce scénario. Un bloc = un jeu.

| Vous écrivez | Effet |
|---|---|
| `amount: "90000"` | la valeur est saisie |
| `amount:` | le test ne démarre pas : cette valeur manque |
| `amount: skip` | l'étape est sautée, et le rapport le dit |
| `amount: ""` | le champ est vidé |
| `day: "{{date+14}}"` | la date dans 14 jours |
| `title: "TEST-{{unique}}"` | un numéro différent à chaque lancement |
| `document: contrat.pdf` | le fichier `files/contrat.pdf` |
| `document: [a.pdf, b.pdf]` | plusieurs fichiers |

Mettez les nombres et les codes entre guillemets, sinon `0123` peut perdre son zéro.

Ajoutez `set_2:`, `set_3:` pour jouer le même scénario avec d'autres valeurs.

Si vous changez le scénario plus tard, son fichier de données suit : les nouvelles variables sont ajoutées, celles qui ne servent plus sont retirées. Quand une valeur est retirée, l'ancien fichier est d'abord copié dans `data/old/`.

`catalog/templates/<page>.yaml` contient toutes les variables d'une page. Écrivez-y une valeur par défaut : elle sera copiée dans chaque nouveau fichier de données.

## Actions

Le troisième mot est toujours le **nom** d'une donnée, jamais la valeur elle-même.

| Action | Effet |
|---|---|
| `goto(page)` | ouvre la page (son `path` est dans `pages/`) |
| `click(type, nom)` | clique |
| `click_row(type, nom, donnée)` | clique l'élément de la ligne qui contient la donnée |
| `check(type, nom)`, `uncheck(type, nom)` | coche ou décoche une case |
| `fill(type, nom, donnée)` | remplit un champ |
| `press_enter(type, nom)` | touche Entrée dans un champ |
| `select(dropdown, nom, donnée)` | choisit dans une liste déroulante |
| `select_option(donnée)`, `click_text(donnée)` | clique un choix d'une liste personnalisée |
| `upload(file, nom, donnée)` | envoie une pièce jointe |
| `answer(yes)`, `answer(no)` | répond à une fenêtre de confirmation |
| `scenario(nom)`, `scenario(nom, set_2)` | joue un autre scénario |
| `remember_text(type, nom, variable)` | retient un texte de l'écran |
| `remember(MÉTHODE, /chemin, champ, variable)` | retient une valeur d'une réponse JSON |

Types : `button`, `link`, `field`, `checkbox`, `radio`, `dropdown`, `option`, `file`, `tab`, `menu`, `text`, `title`, `choice`, `area`, `element`. Vous n'avez pas à choisir : l'enregistreur le fait, et `catalog/` liste les actions prêtes à copier.

## Vérifications

| Vérification | Vraie si |
|---|---|
| `see(type, nom)`, `dont_see(type, nom)` | l'élément est affiché, ou non |
| `see_text(donnée)`, `dont_see_text(donnée)` | le texte est affiché, ou non |
| `url_contains(donnée)` | l'adresse contient ce texte |
| `verify(type, nom, donnée)` | la valeur affichée est celle attendue |
| `verify_count(type, nom, donnée)` | le nombre d'éléments est celui attendu |
| `verify_calculation(type, nom, calcul)` | la valeur affichée est le résultat de la formule |
| `verify_state(type, nom, état)` | `enabled`, `disabled`, `checked`, `unchecked`, `empty` ou `filled` |
| `status(POST, /api/orders, 201)` | la requête est partie et toutes ses réponses ont ce code |
| `status(GET, /api/orders/*, 2xx)` | idem ; `*` remplace un numéro, `2xx` accepte 200 à 299 |
| `response_contains(POST, /api/orders, donnée)` | la réponse contient ce texte |
| `no_http_error()` | aucune requête n'a un code de 400 ou plus |

Combinez une vérification HTTP et une vérification à l'écran : certaines applications répondent 200 avec un message d'erreur. Utilisez `dont_see` après un `see` : seul, il serait vrai aussi sur une page vide.

**Les calculs** sont de petites fonctions Python dans `calculations/`. Chaque paramètre est rempli grâce à son nom : une valeur retenue, une donnée ou un élément de la page.

```python
def total(quantity, price):
    return quantity * price
```

« 4 500 € » arrive sous la forme du nombre 4500. Renvoyez la valeur attendue, ou `True` / `False` pour une règle. `90.000` et `1,500` sont lus comme des milliers ; si votre application affiche trois décimales, réglez `decimal_separator` dans `config.yaml`.

## Verdicts

La règle : **Cintest n'accuse jamais l'application sans preuve.**

| Verdict | Sens | À faire |
|---|---|---|
| **réussi** | tout ce qui était attendu est présent | rien |
| **anomalie probable** | erreur 500 du serveur, ou résultat absent alors que ce même test avait déjà réussi | regarder la vidéo, puis créer le ticket proposé |
| **à vérifier** | Cintest ne peut pas décider, par exemple au premier lancement d'un test | regarder la vidéo et répondre à la question du bilan |
| **test à corriger** | un sélecteur, une donnée ou une étape est en cause | suivre l'explication |
| **environnement** | réseau, adresse ou serveur indisponible | réessayer plus tard |
| **bloqué** | la connexion ou un scénario appelé a échoué | corriger d'abord ce qui bloque |
| **observé** | rien n'est attendu dans ce scénario | compléter `expected` |

« Déjà réussi » veut dire : même scénario, mêmes données, mêmes sélecteurs, même adresse. Le verdict reste « probable » : si l'application a changé volontairement, mettez le test à jour.

**Où sont les résultats ?** `reports/index.html` est l'historique. Chaque lancement a son dossier avec `report.html` : vidéo, étapes, requêtes, console du navigateur. `reports/runs/<date>/summary.html` regroupe le dernier lancement. Les vidéos prennent de la place : supprimez les anciens dossiers quand vous voulez, ou écrivez `video: false` dans `config.yaml`.

## Tests de charge

**Un test de charge peut ralentir ou arrêter un serveur. N'en lancez un qu'avec l'accord du responsable.** C'est pourquoi il est bloqué par défaut.

1. Dans `config.yaml`, écrivez `load_tests_allowed: true` et la limite convenue dans `max_users`.
2. Créez-le à partir de scénarios qui réussissent déjà :

   ```bash
   cintest newloadtest matin create_order approve_order
   ```

3. Réglez `loadtests/matin.yaml` :

   ```yaml
   name: matin
   profile: load
   users: 10
   duration_seconds: 300
   pause_seconds: 3
   scenarios:                  # part de chaque scénario
     create_order: 70
     approve_order: 30
   scenarios_per_minute: 20    # objectif facultatif, tous scénarios réunis
   browser_probe: true         # mesure aussi ce que voit une personne pendant la charge
   stop_errors_pct: 50         # arrête si la moitié des requêtes échouent pendant 10 s
   thresholds: { p95_ms: 1000, errors_pct: 1, slowdown_pct: 20 }
   ```

4. Commencez petit, puis lancez pour de vrai :

   ```bash
   cintest runloadtest matin --profile smoke
   cintest runloadtest matin
   ```

| Profil | Question | Utilisateurs |
|---|---|---|
| `smoke` | Le test est-il prêt ? | 1 ou 2 |
| `load` | Tient-elle le nombre prévu ? | montée, puis stable |
| `stress` | À partir de combien ne tient-elle plus ? | 5 paliers croissants |
| `spike` | Supporte-t-elle un afflux soudain ? | 20 %, 100 %, puis 20 % |
| `soak` | Reste-t-elle stable longtemps ? | stable |

Chaque scénario est d'abord joué dans le navigateur, puis par un utilisateur virtuel. La charge ne démarre que si les deux réussissent.

- Partez d'un vrai chiffre : « 200 commandes entre 9 h et 10 h », soit environ 3,3 par minute.
- **p95** : 95 % des réponses sont arrivées plus vite que cette valeur.
- Le rapport compare avec l'essai précédent fait avec les mêmes réglages, et prévient si votre ordinateur était trop chargé.
- `--ui` suit la charge en direct sur http://localhost:8089.
- **De vraies données sont créées** sur le serveur : prévoyez leur nettoyage.
- Beaucoup d'utilisateurs sur un seul compte peuvent fausser le résultat. Ajoutez des comptes dans `.env` : `TEST_USER_2`, `TEST_PASSWORD_2`, etc.

## Jira et Xray

Cintest n'envoie rien à Jira. Il écrit des fichiers que vous relisez, puis importez vous-même.

| Fichier | Usage |
|---|---|
| `deliverables/test_cases.html` | cas de test lisibles et couverture, imprimables en PDF |
| `deliverables/xray_test_cases.csv` | « Test Case Importer » de Xray : associez `Test ID`, `Action`, `Data`, `Expected Result` |
| `reports/runs/<date>/jira_bugs.csv` | import CSV de Jira, un ticket par cause, anomalies probables seulement. Ne cochez pas « Map field value » pour Description |
| `reports/runs/<date>/junit.xml` | résultats pour Xray, Jenkins, GitLab ou GitHub |

Champs facultatifs d'un scénario :

```yaml
reference: TC-001
jira_key: SHOP-45            # si le test existe déjà dans Xray
requirements: [SHOP-12]
priority: high               # critical, high, medium, low
preconditions: Un budget est ouvert
```

## Réglages

Dans `config.yaml`. Seuls `application` et `url` sont obligatoires.

| Réglage | Par défaut | Sens |
|---|---|---|
| `application` | | nom affiché dans les rapports |
| `url` | | adresse, en général `${CINTEST_URL}` |
| `language` | celle de l'ordinateur | `en` ou `fr` |
| `browser_locale` | selon la langue | langue du navigateur, exemple `de-DE` |
| `allowed_domains` | `[]` | autres serveurs de votre application (API, SSO). La charge ne va jamais ailleurs |
| `browser` | `chromium` | `chromium`, `firefox`, `chrome`, `brave`, `msedge` ou le chemin d'un programme |
| `slow_motion_ms` | `300` | pause entre deux actions visibles |
| `timeout_seconds` | `15` | attente maximum d'un élément ou d'un résultat |
| `video` | `true` | enregistre une vidéo |
| `ignore_certificate_errors` | `false` | `true` pour un certificat interne que le navigateur ne connaît pas |
| `decimal_separator` | automatique | `","` ou `"."` |
| `load_tests_allowed` | `false` | voir [Tests de charge](#tests-de-charge) |
| `max_users` | `10` | limite d'utilisateurs virtuels |
| `login` | `[]` | étapes jouées avant chaque test |

## Problèmes et solutions

| Problème | Solution |
|---|---|
| `cintest` n'est pas reconnu | Réactivez l'environnement (voir [Installer](#installer)), ou lancez `python -m cintest` |
| PowerShell refuse `Activate.ps1` | Lancez `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`, ou utilisez `cmd` avec `.venv\Scripts\activate.bat` |
| `pip install` répond « externally-managed-environment » | Créez et activez d'abord le `.venv` (voir [Installer](#installer)) |
| « Le navigateur ne démarre pas » | Lancez `cintest install`. Refaites-le après chaque mise à jour de Playwright |
| Le navigateur ne peut pas être téléchargé (réseau d'entreprise) | Écrivez `browser: chrome`, `msedge` ou `firefox` dans `config.yaml` pour utiliser un navigateur installé |
| « aucun projet Cintest dans ... » | Allez avec `cd` dans le dossier qui contient `config.yaml` |
| Adresse inaccessible | Vérifiez `.env` et votre VPN, et ouvrez la même adresse dans votre navigateur habituel |
| Erreur de certificat sur un serveur interne | `ignore_certificate_errors: true` |
| Connexion refusée | Corrigez `.env`. Mettez le mot de passe entre guillemets simples |
| Un élément est introuvable | L'écran a changé : modifiez sa ligne dans `pages/`, ou enregistrez de nouveau la page |
| Un élément est trouvé plusieurs fois | Précisez son sélecteur dans `pages/`, ou utilisez `click_row` |
| Le test va trop vite ou trop lentement pour vos yeux | Changez `slow_motion_ms` |
| L'application est lente | Augmentez `timeout_seconds` |
| Messages dans la mauvaise langue | `language: fr` dans `config.yaml` |

« ERREUR DANS VOTRE CONFIGURATION OU VOS FICHIERS DE TEST » veut dire que l'application n'a pas été testée : le message donne le fichier et la ligne. « ERREUR INTERNE DE CINTEST » est un défaut de Cintest : [signalez-le](https://github.com/fahandriamanan-sys/cintest/issues), après avoir retiré toute information privée.

## Limites

- Non prévus : glisser-déposer, dessin dans un `canvas`, fenêtre qui demande un texte (`prompt`), applications mobiles et de bureau.
- CAPTCHA, double authentification, connexion Windows automatique et WebSocket ne sont pas rejoués sous charge.
- Les jetons calculés en JavaScript ne peuvent pas être rejoués sous charge. Le contrôle avec un utilisateur le détecte.
- Un calendrier dessiné par l'application est enregistré comme des clics, pas comme une date.
- Tout se passe dans un seul onglet : un lien qui ouvre un nouvel onglet s'ouvre dans l'onglet en cours.
- Sous charge, les images, styles et scripts ne sont pas téléchargés.
- Un test ne vaut que ce que vous écrivez dans `expected`.

C'est une première version. Elle a été essayée sous Linux avec plusieurs sortes d'applications (pages classiques, React, Vue et Svelte) ; vos retours depuis Windows et macOS sont les bienvenus.

## Confidentialité

Tout s'exécute sur votre ordinateur, sans IA ni service externe. Cintest n'envoie aucune statistique.

- `.env`, `reports/` et `generated/` sont exclus de Git par le `.gitignore` du projet.
- Les mots de passe, jetons et cookies sont masqués dans les rapports.
- Les vidéos, rapports, exemples et fichiers générés peuvent contenir des données de votre application. Utilisez des données de test, et relisez-les avant de les partager.

## Licence

Créé par **DIMBINIAINA ANDRIAMANANA Faharetana Tsiory**.

[MIT](https://opensource.org/license/mit). Cintest est fourni sans garantie.
