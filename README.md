# Cintest

**Cinema testing: film a journey once, replay it as many times as you want.**

Created by **DIMBINIAINA ANDRIAMANANA Faharetana Tsiory** · [Website](https://fahandriamanan-sys.github.io/cintest/)

You use your web application in a browser. Cintest records what you do, then turns it into:

| You run | You get |
|---|---|
| `cintest play` | functional tests in a real browser, with a video, the network details and a clear verdict |
| `cintest runloadtest` | load tests, from the same journeys |
| `cintest generatetestcase` | written test cases, ready for your team or for Jira/Xray |

You write no code. Tests are short text files that anyone can read:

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

Everything runs on your computer. Cintest uses [Playwright](https://playwright.dev/python/) for the browser and [Locust](https://locust.io) for the load. Messages and reports are in English or French.

[Guide en français](https://github.com/fahandriamanan-sys/cintest/blob/main/README.fr.md)

**Contents:** [Install](#install) · [First test in 10 minutes](#first-test-in-10-minutes) · [Use it on your application](#use-it-on-your-application) · [Commands](#commands) · [Recording](#recording) · [Scenarios](#scenarios) · [Data](#data) · [Actions](#actions) · [Checks](#checks) · [Verdicts](#verdicts) · [Load tests](#load-tests) · [Jira and Xray](#jira-and-xray) · [Settings](#settings) · [Problems and solutions](#problems-and-solutions) · [Limits](#limits) · [Privacy](#privacy)

## Install

You need Python 3.10 or newer. Check with `python --version` (`python3 --version` on Linux and macOS). If it is missing, get it from [python.org](https://www.python.org/downloads/). On Windows, tick **Add Python to PATH** in the installer.

**1. Create a folder and its own Python environment.**

Windows (PowerShell):

```powershell
mkdir my_tests
cd my_tests
python -m venv .venv
.venv\Scripts\Activate.ps1
```

Linux and macOS:

```bash
mkdir my_tests
cd my_tests
python3 -m venv .venv
source .venv/bin/activate
```

**2. Install Cintest, then its browser.**

```bash
pip install cintest
cintest install
```

The second command downloads Chromium, only once. On Linux, if the browser then refuses to start because of missing system libraries, run `playwright install-deps chromium` (Debian and Ubuntu).

Each time you open a new terminal, go back to the folder and run the activation line again (the last line of step 1).

## First test in 10 minutes

Cintest contains a small shop to practise on. It runs only on your computer.

**1. Create a project.**

```bash
cintest init shop
cd shop
```

**2. Start the shop in a second terminal** (activate the environment there too), and leave it open.

```bash
cintest demo
```

**3. Check that everything is ready**, in the first terminal.

```bash
cintest check
```

**4. Record the login.**

```bash
cintest record login
```

The browser opens. Log in with `demo` and `demo1234`. Each time you click a field, Cintest asks for its name: press Enter to keep the name it suggests. Once logged in, click **Check an element** in the bar at the bottom, click the title "Dashboard", and choose **It is shown**. Then click **Finish**.

From now on, Cintest logs in on its own before each test.

**5. Record a page.**

```bash
cintest record new_order
```

- Click **New order**.
- Type a customer, choose a product, type a quantity.
- Click **Check an element**, click the unit price, choose **Remember its value**, name it `price`.
- Click **Check an element**, click the total, choose **Its value is a calculation**, name it `total`, and write `quantity * price`.
- Click **Create order**. When the message appears, check that it is shown.
- Click **Finish**.

**6. Create the test and its data.**

```bash
cintest new create_order new_order
cintest createdata create_order
```

Open `data/create_order.yaml` and fill in the values:

```yaml
set_1:
  customer: Alice
  product: Notebook
  quantity: "4"
```

**7. Play it.**

```bash
cintest play create_order
```

The terminal gives the verdict and the path of the report. Open the report in your browser to see the video, each step and each request.

**8. See how a bug is reported.** Stop the shop with Ctrl+C, start it again with `cintest demo --bug`, and play the test again. The total is now wrong, and Cintest says so:

```text
Result: shown "7.50 €", expected 14.0 = total(quantity=4, price=3.5)
PROBABLE BUG
```

## Use it on your application

Only test an application you are allowed to test, and prefer a test server to the real one.

1. Create a project: `cintest init my_app`, then `cd my_app`.
2. Open `.env` and replace the address and the account. Put a password with special characters between single quotes.
3. Run `cintest check`. It opens the address without logging in.
4. Run `cintest record login`. **No login?** Skip this step and record your pages with `--noconnect`.
5. Record, create, fill in and play, as in the tutorial.

Several roles (a customer, a manager)? Add them in `users.yaml` and put their accounts in `.env`. Then record with `--user manager`.

If a login is refused, correct `.env` before trying again: many servers lock an account after a few failures. Cintest stops after one refused login.

## Commands

`cintest --help` shows this list. `cintest play --help` explains one command.

| Command | What it does | Options |
|---|---|---|
| `cintest init [folder]` | creates a project. Never replaces an existing file | |
| `cintest install` | downloads the browser | |
| `cintest demo` | starts the practice shop | `--port`, `--bug` |
| `cintest check` | checks the address, the browser and your files | |
| `cintest record <page>` | records a page | `--user <role>`, `--noconnect` |
| `cintest new <scenario> <page> ...` | creates a pre-filled scenario | |
| `cintest createdata <scenario>` | creates its data file | |
| `cintest inspect` | reads all your files again, without a browser, and reports mistakes with their line | |
| `cintest play [scenario]` | plays one scenario, or all of them | `--headless` |
| `cintest generatetestcase` | writes the test cases | |
| `cintest newloadtest <name> [scenario ...]` | creates a pre-filled load test | |
| `cintest runloadtest [name]` | runs one load test, or all of them | `--profile`, `--ui`, `--headless` |

`--headless` hides the browser: faster, and you can keep working.

Exit codes, for scripts and CI: `0` everything passed, `1` at least one test did not pass, `2` mistake in your files or settings, `3` internal Cintest error, `130` stopped by you.

### Files of a project

| File or folder | Contents | Who writes it |
|---|---|---|
| `.env` | address and accounts. **Secret** | you |
| `config.yaml` | settings, and the login steps | you |
| `users.yaml` | one role = one account | you |
| `scenarios/` | steps and expected results | you |
| `data/` | the values of each scenario | Cintest creates, you fill in |
| `files/` | attachments to upload | you |
| `loadtests/` | load tests | you |
| `pages/` | how to find each element, one file per page | the recorder, then you if a screen changes |
| `calculations/` | formulas to check | the recorder, then you |
| `catalog/`, `requests/`, `lists/` | available actions, requests and dropdown choices | Cintest only |
| `reports/` | results and videos | Cintest |
| `deliverables/` | test cases | Cintest |
| `generated/` | Locust files | Cintest |

To begin, you only need `scenarios/`, `data/` and `reports/`.

## Recording

During a recording, use the application normally. For each field, list, date or attachment, a small box asks for a name.

| You do | Result |
|---|---|
| type `amount`, then Enter | the data is called `amount` everywhere |
| press Enter without typing | the suggested name is kept |
| press Escape after clicking a simple text | it is not a data, the click is kept |

You can write "Total amount": Cintest writes it `total_amount`. Your keys go to the application only after you have chosen the name.

The bar at the bottom of the page contains:

- **✥**: drag the bar elsewhere if it hides something.
- **Data**: the list of names. Click one to change it.
- **Check an element**: click the element, then choose what to check.
- **Finish**: saves. Use this button rather than closing the window.

| Choice in "Check an element" | Step created | Where the expected value goes |
|---|---|---|
| It is shown | `see(...)` | nowhere: the text is fixed |
| Its value is a variable | `verify(...)` | `data/` |
| Its value is a calculation | `verify_calculation(...)` | `calculations/` |
| Remember its value | `remember_text(...)` | nowhere: a calculation uses it |
| Number of rows | `verify_count(...)` | `data/` |
| Enabled, disabled, checked, unchecked, empty, filled | `verify_state(...)` | nowhere |

Wait until the screen has finished loading before the next action: Cintest links each request to the last action before it.

You can record the same page again to add something. Your existing names and selectors are kept.

**When the application changes**, open the page in `pages/` and edit only the right side of the `=` sign. The scenarios do not change.

```python
self.button_log_in = page.get_by_role("button", name="Sign in")
```

## Scenarios

`cintest new` writes `scenarios/<name>.yaml` for you. Delete the steps you do not need.

```yaml
name: create_order
description: A customer creates an order
user: user                     # a role of users.yaml, or several: [user, manager]
pages: [new_order]
steps:
  - click(link, new_order):
      - fill(field, customer, customer)
      - click(button, create_order)
expected:
  - status(POST, /api/orders, 201)
  - see(text, order_created)
```

- `steps` are played from top to bottom. A step shifted to the right appears thanks to the step above it.
- `expected` lines must all be true, **in any order**.
- Leave `expected` empty to only observe: the test is then marked "observed", never "passed".
- Repeat a step: `click(button, add) x 20`.
- Without a login: add `login: false`.
- A scenario is played once per data set and per role. To limit: `datasets: [set_1]`.

**Confirmation window.** Answer it normally while recording. Cintest writes your answer below the action:

```yaml
- click(button, delete):
    - answer(yes)          # or answer(no)
```

**A scenario inside another one.** To approve an order, first create it:

```yaml
name: approve_order
user: manager
pages: [orders]
steps:
  - scenario(create_order)                 # played by its own user, with its own data
  - goto(orders)
  - click_row(button, approve, customer)   # the button on the row that contains this customer
expected:
  - see(text, order_approved)
```

Each user has their own browser: no logout to write. Put `customer: "Test {{unique}}"` in both data files to find the same order again. `{{unique}}` keeps the same value during the whole test. For `click_row`, the selector must be general: `page.get_by_role("button", name="Approve")`.

If the scenario called fails, yours is marked "blocked", not failed.

**A number given by the application.** End the first scenario with `remember(POST, /api/orders, id, number)`, then write `"{{memo.number}}"` in the data of the second one.

## Data

`cintest createdata` creates `data/<scenario>.yaml` with only the variables this scenario uses. One block = one set.

| You write | Result |
|---|---|
| `amount: "90000"` | the value is typed |
| `amount:` | the test does not start: this value is missing |
| `amount: skip` | the step is skipped, and the report says so |
| `amount: ""` | the field is emptied |
| `day: "{{date+14}}"` | the date in 14 days |
| `title: "TEST-{{unique}}"` | a different number at each run |
| `document: contract.pdf` | the file `files/contract.pdf` |
| `document: [a.pdf, b.pdf]` | several files |

Put numbers and codes between quotes, otherwise `0123` can lose its zero.

Add `set_2:`, `set_3:` to play the same scenario with other values.

If you change the scenario later, its data file follows: new variables are added, unused ones are removed. When a value is removed, the old file is first copied to `data/old/`.

`catalog/templates/<page>.yaml` contains all the variables of a page. Write a default value there and it will be copied into each new data file.

## Actions

The third word is always the **name** of a data, never the value itself.

| Action | Effect |
|---|---|
| `goto(page)` | opens the page (its `path` is in `pages/`) |
| `click(type, name)` | clicks |
| `click_row(type, name, data)` | clicks the element on the row that contains the data |
| `check(type, name)`, `uncheck(type, name)` | ticks or unticks a box |
| `fill(type, name, data)` | fills in a field |
| `press_enter(type, name)` | presses Enter in a field |
| `select(dropdown, name, data)` | chooses in a dropdown |
| `select_option(data)`, `click_text(data)` | clicks a choice of a custom list |
| `upload(file, name, data)` | sends an attachment |
| `answer(yes)`, `answer(no)` | answers a confirmation window |
| `scenario(name)`, `scenario(name, set_2)` | plays another scenario |
| `remember_text(type, name, variable)` | remembers a text of the screen |
| `remember(METHOD, /path, field, variable)` | remembers a value of a JSON response |

Types: `button`, `link`, `field`, `checkbox`, `radio`, `dropdown`, `option`, `file`, `tab`, `menu`, `text`, `title`, `choice`, `area`, `element`. You do not have to choose: the recorder does it, and `catalog/` lists the actions ready to copy.

## Checks

| Check | True if |
|---|---|
| `see(type, name)`, `dont_see(type, name)` | the element is shown, or not |
| `see_text(data)`, `dont_see_text(data)` | the text is shown, or not |
| `url_contains(data)` | the address contains this text |
| `verify(type, name, data)` | the value shown is the expected one |
| `verify_count(type, name, data)` | the number of elements is the expected one |
| `verify_calculation(type, name, calculation)` | the value shown is the result of the formula |
| `verify_state(type, name, state)` | `enabled`, `disabled`, `checked`, `unchecked`, `empty` or `filled` |
| `status(POST, /api/orders, 201)` | the request was sent and all its responses have this code |
| `status(GET, /api/orders/*, 2xx)` | same; `*` replaces a number, `2xx` accepts 200 to 299 |
| `response_contains(POST, /api/orders, data)` | the response contains this text |
| `no_http_error()` | no request has a code of 400 or more |

Combine an HTTP check with a check on the screen: some applications answer 200 with an error message. Use `dont_see` after a `see`: alone, it would also be true on an empty page.

**Calculations** are small Python functions in `calculations/`. Each parameter is filled in by its name: a remembered value, a data, or an element of the page.

```python
def total(quantity, price):
    return quantity * price
```

"4,500 €" arrives as the number 4500. Return the expected value, or `True` / `False` for a rule. `90.000` and `1,500` are read as thousands; if your application shows three decimals, set `decimal_separator` in `config.yaml`.

## Verdicts

The rule: **Cintest never accuses the application without proof.**

| Verdict | Meaning | What to do |
|---|---|---|
| **passed** | everything expected is there | nothing |
| **probable bug** | server error 500, or the result is missing although this same test has already passed | watch the video, then create the proposed ticket |
| **to check** | Cintest cannot decide, for example at the first run of a test | watch the video and answer the question in the summary |
| **test to fix** | a selector, a data or a step is wrong | follow the explanation |
| **environment** | network, address or server unavailable | try again later |
| **blocked** | the login or a called scenario failed | first fix what blocks |
| **observed** | nothing is expected in this scenario | complete `expected` |

"Already passed" means with the same scenario, data, selectors and address. The verdict stays "probable": if the application was changed on purpose, update the test.

**Where are the results?** `reports/index.html` is the history. Each run has its own folder with `report.html`: video, steps, network requests, browser console. `reports/runs/<date>/summary.html` groups the last run. Videos take space: delete old folders whenever you want, or write `video: false` in `config.yaml`.

## Load tests

**A load test can slow down or stop a server. Only run one with the agreement of the person in charge.** For this reason it is blocked by default.

1. In `config.yaml`, write `load_tests_allowed: true` and the agreed limit in `max_users`.
2. Create it from scenarios that already pass:

   ```bash
   cintest newloadtest morning create_order approve_order
   ```

3. Edit `loadtests/morning.yaml`:

   ```yaml
   name: morning
   profile: load
   users: 10
   duration_seconds: 300
   pause_seconds: 3
   scenarios:                  # share of each scenario
     create_order: 70
     approve_order: 30
   scenarios_per_minute: 20    # optional goal, all scenarios together
   browser_probe: true         # also measures what a person sees during the load
   stop_errors_pct: 50         # stops if half of the requests fail for 10 s
   thresholds: { p95_ms: 1000, errors_pct: 1, slowdown_pct: 20 }
   ```

4. Start small, then run it for real:

   ```bash
   cintest runloadtest morning --profile smoke
   cintest runloadtest morning
   ```

| Profile | Question | Users |
|---|---|---|
| `smoke` | Is the test ready? | 1 or 2 |
| `load` | Does it hold the expected number? | rises, then stable |
| `stress` | From how many does it stop holding? | 5 increasing levels |
| `spike` | Does it survive a sudden rush? | 20 %, 100 %, then 20 % |
| `soak` | Does it stay stable for a long time? | stable |

Each scenario is first played in the browser, then by one virtual user. The load starts only if both succeed.

- Start from a real figure: "200 orders between 9 and 10" is about 3.3 per minute.
- **p95** means that 95 % of the responses were faster than this value.
- The report compares with the previous run made with the same settings, and warns if your computer was overloaded.
- `--ui` follows the load live on http://localhost:8089.
- **Real data is created** on the server: plan its cleaning.
- Many users on one account can distort the result. Add accounts in `.env`: `TEST_USER_2`, `TEST_PASSWORD_2`, and so on.

## Jira and Xray

Cintest sends nothing to Jira. It writes files that you read, then import yourself.

| File | Use |
|---|---|
| `deliverables/test_cases.html` | readable test cases and coverage, printable as PDF |
| `deliverables/xray_test_cases.csv` | Xray "Test Case Importer": map `Test ID`, `Action`, `Data`, `Expected Result` |
| `reports/runs/<date>/jira_bugs.csv` | Jira CSV import, one ticket per cause, probable bugs only. Do not tick "Map field value" for Description |
| `reports/runs/<date>/junit.xml` | results for Xray, Jenkins, GitLab or GitHub |

Optional fields of a scenario:

```yaml
reference: TC-001
jira_key: SHOP-45            # if the test already exists in Xray
requirements: [SHOP-12]
priority: high               # critical, high, medium, low
preconditions: A budget is open
```

## Settings

In `config.yaml`. Only `application` and `url` are required.

| Setting | Default | Meaning |
|---|---|---|
| `application` | | name shown in the reports |
| `url` | | address, usually `${CINTEST_URL}` |
| `language` | that of the computer | `en` or `fr` |
| `browser_locale` | from the language | language of the browser, example `de-DE` |
| `allowed_domains` | `[]` | other servers of your application (API, SSO). The load never goes anywhere else |
| `browser` | `chromium` | `chromium`, `firefox`, `chrome`, `brave`, `msedge` or the path of a program |
| `slow_motion_ms` | `300` | pause between two visible actions |
| `timeout_seconds` | `15` | maximum wait for an element or a result |
| `video` | `true` | records a video |
| `ignore_certificate_errors` | `false` | `true` for an internal certificate your browser does not know |
| `decimal_separator` | automatic | `","` or `"."` |
| `load_tests_allowed` | `false` | see [Load tests](#load-tests) |
| `max_users` | `10` | upper limit of virtual users |
| `login` | `[]` | steps played before each test |

## Problems and solutions

| Problem | Solution |
|---|---|
| `cintest` is not recognized | Activate the environment again (see [Install](#install)), or run `python -m cintest` |
| PowerShell refuses `Activate.ps1` | Run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`, or use `cmd` with `.venv\Scripts\activate.bat` |
| `pip install` says "externally-managed-environment" | Create and activate the `.venv` first (see [Install](#install)) |
| "The browser does not start" | Run `cintest install`. Do it again after each update of Playwright |
| The browser cannot be downloaded (company network) | Write `browser: chrome`, `msedge` or `firefox` in `config.yaml` to use an installed browser |
| "no Cintest project in ..." | Go into the folder that contains `config.yaml` with `cd` |
| Address unreachable | Check `.env` and your VPN, and open the same address in your usual browser |
| Certificate error on an internal server | `ignore_certificate_errors: true` |
| Login refused | Correct `.env`. Put the password between single quotes |
| An element is not found | The screen has changed: edit its line in `pages/`, or record the page again |
| An element is found several times | Make its selector more precise in `pages/`, or use `click_row` |
| The test is too fast or too slow for your eyes | Change `slow_motion_ms` |
| The application is slow | Increase `timeout_seconds` |
| Messages in the wrong language | `language: en` in `config.yaml` |

"ERROR IN YOUR CONFIGURATION OR TEST FILES" means that the application was not tested: the message gives the file and the line. "INTERNAL CINTEST ERROR" is a defect of Cintest: please [report it](https://github.com/fahandriamanan-sys/cintest/issues), after removing any private information.

## Limits

- Not supported: drag and drop, drawing in a `canvas`, windows that ask for a text (`prompt`), mobile and desktop applications.
- CAPTCHA, two-factor authentication, automatic Windows login and WebSocket are not replayed under load.
- Tokens calculated by JavaScript cannot be replayed under load. The check with one user detects it.
- A calendar drawn by the application is recorded as clicks, not as a date.
- Everything happens in one tab: a link that opens a new tab opens in the current one.
- Under load, images, styles and scripts are not downloaded.
- A test is only as good as what you write in `expected`.

This is a first version. It has been tried on Linux with several kinds of applications (classic pages, React, Vue and Svelte); feedback from Windows and macOS is welcome.

## Privacy

Everything runs on your computer, without any AI or external service. Cintest sends no statistics.

- `.env`, `reports/` and `generated/` are excluded from Git by the `.gitignore` of the project.
- Passwords, tokens and cookies are masked in the reports.
- Videos, reports, examples and generated files can contain data of your application. Use test data, and read them again before sharing.

## License

Created by **DIMBINIAINA ANDRIAMANANA Faharetana Tsiory**.

[MIT](https://opensource.org/license/mit). Cintest is provided without warranty.
