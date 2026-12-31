"""Ouvre le navigateur : une seule fenêtre, un seul onglet, sans fenêtre de code."""
import os
import shutil
import sys
from pathlib import Path

from playwright.sync_api import Error

from .i18n import langue_navigateur, tr
from .lecture import ErreurCintest
from .modeles import Config

VUE = {"width": 1280, "height": 720}        # même taille à l'enregistrement et au test
# Le programme lui-même est préféré au petit script de lancement.
EMPLACEMENTS = {
    "firefox": ["/usr/lib64/firefox/firefox", "/usr/lib/firefox/firefox", "/usr/lib/firefox-esr/firefox-esr",
                "/opt/firefox/firefox", "/snap/bin/firefox", "/Applications/Firefox.app/Contents/MacOS/firefox",
                r"C:\Program Files\Mozilla Firefox\firefox.exe", r"C:\Program Files (x86)\Mozilla Firefox\firefox.exe"],
    "chrome": ["/usr/bin/google-chrome", "/usr/bin/google-chrome-stable", "/opt/google/chrome/chrome",
               "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
               r"C:\Program Files\Google\Chrome\Application\chrome.exe"],
    "brave": ["/usr/bin/brave-browser", "/opt/brave.com/brave/brave"],
    "msedge": ["/usr/bin/microsoft-edge", "/opt/microsoft/msedge/msedge",
               "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
               r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"]}
COMMANDES = {"firefox": ["firefox", "firefox-esr"], "chrome": ["google-chrome", "google-chrome-stable"],
             "brave": ["brave-browser"], "msedge": ["microsoft-edge"]}


def _programme(nom: str) -> str:
    trouve = next((c for c in EMPLACEMENTS[nom] if Path(c).exists()), "")
    return trouve or next((c for c in map(shutil.which, COMMANDES[nom]) if c), "")


def choisir(cfg: Config) -> tuple[str, str]:
    """(famille, programme). Famille : firefox ou chromium ; programme vide = Chromium de Playwright."""
    demande = cfg.navigateur
    if demande in ("chromium", "auto"):
        return "chromium", os.environ.get("CINTEST_CHROMIUM", "")
    if "/" in demande or "\\" in demande:
        if not Path(demande).exists():
            raise ErreurCintest(tr("Browser not found: {0}. Check \"browser\" in config.yaml.", demande))
        return "firefox" if "firefox" in Path(demande).name.lower() else "chromium", demande
    programme = _programme(demande)
    if not programme:
        raise ErreurCintest(tr("{0} is not installed, or not in the usual place. In config.yaml, write \"browser: chromium\", or the "
                               "full path of the program.", demande))
    return "firefox" if demande == "firefox" else "chromium", programme


def ecran_disponible() -> bool:
    return not sys.platform.startswith("linux") or bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))


def ouvrir(pw, cfg: Config, visible: bool, ralenti: int = 0):
    famille, programme = choisir(cfg)
    options = {"headless": not visible}
    if programme:
        options["executable_path"] = programme
    if famille == "firefox":
        options["channel"] = "moz-firefox"
    elif visible:
        options["args"] = ["--start-maximized"]
    try:
        nav = getattr(pw, famille).launch(**options)
    except Error as e:
        detail = next((x for x in e.message.splitlines() if x.strip()), "")
        raise ErreurCintest(
            tr("The browser does not start ({0}).\n"
               "Run \"cintest install\", then try again. In config.yaml, keep \"browser: chromium\".\n"
               "{1}", programme or tr("Playwright Chromium"), detail))
    nav.cintest_visible = visible
    # Pas « slow_mo » : il ralentirait aussi les vérifications, qui rateraient un message bref.
    nav.cintest_ralenti = ralenti if visible else 0
    return nav


def ouvrir_adresse(page, cfg: Config):
    """Ouvre l'application, ou explique pourquoi elle ne répond pas."""
    try:
        return page.goto(cfg.url, timeout=cfg.delai_max_secondes * 1000)
    except Error as e:
        msg = e.message.splitlines()[0]
        conseil = tr("Check your network (VPN if your application needs one) and the address in .env.")
        if "CERT" in msg:
            conseil = tr("Certificate not recognised: write \"ignore_certificate_errors: true\" in config.yaml if you trust "
                         "this server.")
        raise ErreurCintest(tr("Application unreachable: {0}\n"
                               "{1}", msg, conseil))


def options_contexte(nav, cfg: Config, har: Path) -> dict:
    # Fenêtre visible : la page suit la taille réelle de l'écran, sinon le bas peut être coupé.
    taille = {"no_viewport": True} if nav.cintest_visible else {"viewport": VUE}
    return {"ignore_https_errors": cfg.certificat_interne, "locale": langue_navigateur(cfg.langue_navigateur), "service_workers": "block",
            "record_har_path": str(har), "record_har_content": "embed", "record_har_mode": "full", **taille}


def etat_fenetre(page, etat: str):
    """« minimized » ou « maximized ». Sans effet si le navigateur ne le permet pas."""
    try:
        cdp = page.context.new_cdp_session(page)
        fenetre = cdp.send("Browser.getWindowForTarget")
        if fenetre["bounds"].get("windowState") != etat:
            if etat != "normal" and fenetre["bounds"].get("windowState") != "normal":
                cdp.send("Browser.setWindowBounds", {"windowId": fenetre["windowId"], "bounds": {"windowState": "normal"}})
            cdp.send("Browser.setWindowBounds", {"windowId": fenetre["windowId"], "bounds": {"windowState": etat}})
        cdp.detach()
    except Error:
        pass


# Tout ce qui ouvrirait un nouvel onglet s'ouvre dans l'onglet en cours, à l'enregistrement comme au test.
UN_SEUL_ONGLET = r"""(() => {
  if (window.__cintest_onglet) return;
  window.__cintest_onglet = true;
  const interne = t => !t || /^_(self|parent|top)$/i.test(t) || [...document.querySelectorAll('iframe,frame')].some(f => f.name === t);
  const lisible = u => { try { u = new URL(u, document.baseURI); return /^https?:$/.test(u.protocol) && !/\.(pdf|png|jpe?g|gif|svg)$/i.test(u.pathname) ? u.href : ''; } catch (e) { return ''; } };
  const aller = u => { u = lisible(u); if (u) location.href = u; };
  const lien = e => e.composedPath().find(x => x instanceof Element && x.matches('a[href],area[href]'));
  addEventListener('click', e => {
    const a = lien(e);
    if (!a || a.hasAttribute('download') || !lisible(a.href)) return;
    if (!interne(a.getAttribute('target') || document.querySelector('base[target]')?.target)) a.target = '_self';
    if (e.isTrusted && (e.ctrlKey || e.metaKey || e.shiftKey)) { e.preventDefault(); aller(a.href); }
  }, true);
  addEventListener('auxclick', e => { if (e.button === 1 && lien(e)) e.preventDefault(); }, true);
  addEventListener('submit', e => { if (!interne(e.submitter?.getAttribute('formtarget') || e.target.getAttribute('target'))) {
    e.submitter?.removeAttribute('formtarget'); e.target.target = '_self'; } }, true);
  const ouvrir = window.open;
  window.open = function (u, nom) {
    if (nom && interne(nom)) return ouvrir.apply(this, arguments);
    if (u && u !== 'about:blank') aller(u);
    // L'application reçoit une fausse fenêtre : elle peut encore lui donner une adresse.
    const rien = () => {}, adresse = { assign: aller, replace: aller, reload: rien, toString: () => 'about:blank' };
    Object.defineProperty(adresse, 'href', { get: () => 'about:blank', set: aller });
    const f = { closed: false, opener: null, name: nom || '', focus: rien, blur: rien, close() { f.closed = true; }, print: rien, postMessage: rien,
      addEventListener: rien, removeEventListener: rien, document: document.implementation.createHTMLDocument('') };
    f.document.write = f.document.writeln = f.document.close = rien; f.document.open = () => f.document;
    Object.defineProperty(f, 'location', { get: () => adresse, set: aller });
    return f;
  };
})()"""


def garder_un_onglet(contexte):
    """Dernier recours : un onglet ouvert malgré tout est refermé, son adresse passe dans le premier."""
    def fermer(onglet):
        if len(contexte.pages) < 2:
            return
        premier, adresse = contexte.pages[0], onglet.url
        try:
            onglet.close()
            if adresse.startswith("http"):
                premier.goto(adresse, wait_until="commit")
        except Error:
            pass
    contexte.add_init_script(UN_SEUL_ONGLET)
    contexte.on("page", fermer)
