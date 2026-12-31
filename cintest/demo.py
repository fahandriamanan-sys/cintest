"""Commande « demo » : une petite boutique, sur cet ordinateur seulement, pour apprendre Cintest sans risque."""
import json
import re
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

from .i18n import tr
from .lecture import ErreurCintest

COMPTES = {"demo": "demo1234", "manager": "manager1234"}
PRODUITS = {"Notebook": 3.5, "Pen": 1.2, "Backpack": 42.0}

GABARIT = """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>%(titre)s - Cintest demo</title><link rel="icon" href="data:,"><style>
body{font:16px/1.5 system-ui,sans-serif;max-width:760px;margin:2rem auto;padding:0 1rem;color:#1c2430}
nav{display:flex;gap:1.2rem;border-bottom:1px solid #d5dae1;padding-bottom:.7rem;margin-bottom:1.4rem}nav span{margin-left:auto}
label{display:block;margin:.8rem 0}input:not([type=checkbox]),select{display:block;font:inherit;padding:.4rem .6rem;width:18rem;box-sizing:border-box}
button{font:inherit;padding:.45rem 1.1rem;cursor:pointer}table{border-collapse:collapse;width:100%%}th,td{text-align:left;padding:.45rem .6rem;border-bottom:1px solid #d5dae1}
.message{font-weight:600;min-height:1.5rem}</style></head><body>%(corps)s</body></html>"""

CONNEXION = """<h1>Demo shop</h1><form method="post" action="/login"><label>Username <input name="username" autocomplete="off"></label>
<label>Password <input name="password" type="password"></label><button>Log in</button></form><p class="message" role="status">%s</p>"""

MENU = """<nav><a href="/">Dashboard</a><a href="/orders/new">New order</a><a href="/orders">Orders</a>
<span>%s</span><a href="/logout">Log out</a></nav>"""

ACCUEIL = """<h1>Dashboard</h1><p>Welcome to the demo shop.</p>"""

NOUVELLE = """<h1>New order</h1><label>Customer <input id="customer"></label>
<label>Product <select id="product"><option value="">Choose...</option>%s</select></label>
<label>Quantity <input id="quantity" inputmode="numeric"></label>
<label><input type="checkbox" id="express"> Express delivery</label>
<table><tbody><tr><td>Unit price</td><td><span id="price">0.00 €</span></td></tr>
<tr><td>Total</td><td><strong id="total">0.00 €</strong></td></tr></tbody></table>
<p><button id="create">Create order</button></p><p class="message" id="message" role="status"></p>
<script>
const prices = %s, bug = %s, $ = i => document.getElementById(i), euros = n => n.toFixed(2) + ' €';
function show() {
  const p = prices[$('product').value] || 0, q = Number($('quantity').value) || 0;
  $('price').textContent = euros(p); $('total').textContent = euros(bug ? p + q : p * q);
}
$('product').onchange = $('quantity').oninput = show;
$('create').onclick = async () => {
  const r = await fetch('/api/orders', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({
    customer: $('customer').value, product: $('product').value, quantity: Number($('quantity').value), express: $('express').checked})});
  const d = await r.json();
  $('message').textContent = r.ok ? 'Order created' : d.error;
};
</script>"""

LISTE = """<h1>Orders</h1><table aria-label="Orders"><thead><tr><th>Number</th><th>Customer</th><th>Product</th><th>Total</th><th>Status</th><th></th></tr></thead>
<tbody id="rows"></tbody></table><p class="message" id="message" role="status"></p>
<script>
const manager = %s;
async function load() {
  const orders = await (await fetch('/api/orders')).json(), rows = document.getElementById('rows');
  rows.replaceChildren(...orders.map(o => {
    const tr = document.createElement('tr');
    for (const v of [o.id, o.customer, o.product, o.total.toFixed(2) + ' €', o.status]) tr.append(Object.assign(document.createElement('td'), {textContent: v}));
    const td = document.createElement('td');
    if (manager && o.status === 'New') {
      const b = Object.assign(document.createElement('button'), {textContent: 'Approve'});
      b.onclick = async () => {
        const r = await fetch(`/api/orders/${o.id}/approve`, {method: 'POST'});
        document.getElementById('message').textContent = r.ok ? 'Order approved' : 'Refused'; load();
      };
      td.append(b);
    }
    tr.append(td); return tr;
  }));
}
load();
</script>"""


class Boutique(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    sessions: dict = {}
    commandes: list = []
    verrou = threading.Lock()
    anomalie = False

    def log_message(self, *a):
        pass

    def repondre(self, code: int, corps="", genre="text/html; charset=utf-8", **entetes):
        octets = (corps if isinstance(corps, str) else json.dumps(corps)).encode()
        self.send_response(code)
        self.send_header("Content-Type", genre if isinstance(corps, str) else "application/json")
        self.send_header("Content-Length", str(len(octets)))
        self.send_header("Cache-Control", "no-store")
        for n, v in entetes.items():
            self.send_header(n.replace("_", "-"), v)
        self.end_headers()
        self.wfile.write(octets)

    def page(self, titre: str, corps: str, code=200):
        self.repondre(code, GABARIT % {"titre": titre, "corps": corps})

    def compte(self) -> str:
        m = re.search(r"demo_session=(\w+)", self.headers.get("Cookie", ""))
        return self.sessions.get(m[1], "") if m else ""

    def do_GET(self):
        chemin, qui = urlsplit(self.path).path, self.compte()
        if chemin == "/login":
            erreur = "Wrong username or password" if urlsplit(self.path).query == "error" else ""
            return self.page("Log in", CONNEXION % erreur)
        if not qui:
            if chemin.startswith("/api/"):
                return self.repondre(401, {"error": "Log in first"})
            return self.repondre(302, Location="/login")
        if chemin == "/logout":
            return self.repondre(302, Location="/login", Set_Cookie="demo_session=; Max-Age=0; Path=/")
        if chemin == "/api/orders":
            with self.verrou:
                return self.repondre(200, self.commandes[:-51:-1])
        if chemin == "/":
            return self.page("Dashboard", MENU % qui + ACCUEIL)
        if chemin == "/orders/new":
            options = "".join(f"<option>{p}</option>" for p in PRODUITS)
            return self.page("New order", MENU % qui + NOUVELLE % (options, json.dumps(PRODUITS), json.dumps(self.anomalie)))
        if chemin == "/orders":
            return self.page("Orders", MENU % qui + LISTE % json.dumps(qui == "manager"))
        self.page("Not found", "<h1>Page not found</h1>", 404)

    def do_POST(self):
        try:
            corps = self.rfile.read(int(self.headers.get("Content-Length", 0))).decode("utf-8")
            if self.path == "/login":
                champs = {k: v[0] for k, v in parse_qs(corps).items()}
                nom = champs.get("username", "")
                if nom not in COMPTES or COMPTES[nom] != champs.get("password"):
                    return self.repondre(302, Location="/login?error")
                cle = secrets.token_hex(16)
                self.sessions[cle] = nom
                return self.repondre(302, Location="/", Set_Cookie=f"demo_session={cle}; HttpOnly; SameSite=Lax; Path=/")
            qui = self.compte()
            if not qui:
                return self.repondre(401, {"error": "Log in first"})
            if self.path == "/api/orders":
                return self.creer(json.loads(corps))
            m = re.fullmatch(r"/api/orders/(\d+)/approve", self.path)
            if m:
                return self.approuver(int(m[1]), qui)
            self.repondre(404, {"error": "Not found"})
        except (ValueError, AttributeError, TypeError):
            self.repondre(400, {"error": "Incorrect request"})

    def creer(self, d: dict):
        client, produit, quantite = str(d.get("customer") or "").strip(), d.get("product"), int(d.get("quantity") or 0)
        if not client or produit not in PRODUITS or not 1 <= quantite <= 1000:
            return self.repondre(422, {"error": "Fill in the customer, the product and a quantity from 1 to 1000"})
        with self.verrou:
            commande = {"id": len(self.commandes) + 1, "customer": client[:100], "product": produit, "quantity": quantite,
                        "express": bool(d.get("express")), "total": round(PRODUITS[produit] * quantite, 2), "status": "New"}
            self.commandes.append(commande)
        self.repondre(201, commande)

    def approuver(self, numero: int, qui: str):
        if qui != "manager":
            return self.repondre(403, {"error": "Only a manager can approve"})
        with self.verrou:
            c = next((x for x in self.commandes if x["id"] == numero), None)
            code = 404 if not c else 409 if c["status"] != "New" else 200
            if code == 200:
                c["status"] = "Approved"
        self.repondre(code, c or {"error": "Not found"})


def demarrer(port: int, anomalie: bool = False) -> ThreadingHTTPServer:
    classe = type("BoutiqueDemo", (Boutique,), {"sessions": {}, "commandes": [], "verrou": threading.Lock(), "anomalie": anomalie})
    return ThreadingHTTPServer(("127.0.0.1", port), classe)


def lancer(port: int, anomalie: bool) -> bool:
    try:
        serveur = demarrer(port, anomalie)
    except (OSError, OverflowError):
        raise ErreurCintest(tr("the port {0} is already used. The demo may be running in another terminal; "
                               "otherwise choose another port: cintest demo --port {1}", port, port + 1 if port < 65000 else 8124))
    print(tr("Demo application: http://127.0.0.1:{0}\n"
             "Accounts: demo / demo1234, and manager / manager1234\n"
             "Keep this terminal open and use Cintest in another one. Ctrl+C to stop.", port))
    if anomalie:
        print(tr("A bug is active: the total shown is wrong."))
    try:
        serveur.serve_forever()
    except KeyboardInterrupt:
        print()
    finally:
        serveur.server_close()
    return True
