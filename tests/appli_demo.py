"""Petite application locale servant uniquement à vérifier Cintest lui-même."""
import json
import re
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs

MDP = "S3cret&é-demo"


ORDER = """<title>Commande</title><style>[hidden]{display:none}</style>
<input id=mat aria-label="Insérer le numéro du client professionnel"><button>Responsable</button>
<button onclick="ouvre('type')">Sélectionner un type...</button><div id=type hidden><p onclick="prend('type',this)">Livraison express</p></div>
<button onclick="ouvre('obj')">Sélectionner un objectif...</button><div id=obj role=listbox hidden>
<p role=option onclick="prend('obj',this)">Vente directe</p><p role=option>Vente directe bis</p></div>
<textarea id=desc aria-label="Décrivez les objectifs spécifiques"></textarea><button>Simple</button>
<button onclick="ouvre('dep')">Insérer le lieu de départ</button><div id=dep hidden><input aria-label="Rechercher une ville..." oninput="villes(this)"><div role=listbox></div></div>
<button onclick="ouvre('arr')">Insérer le lieu d'arrivée</button><div id=arr hidden><input aria-label="Rechercher une ville..." oninput="villes(this)"><div role=listbox></div></div>
<input type=date id=d1><input type=date id=d2><label><input type=checkbox id=ar>Aller-retour</label>
<label>Nombre de colis<input type=number id=colis></label><button>Express</button>
<input role=combobox id=tr aria-label="Sélectionner ou saisir un transporteur"><label>Montant<input type=number id=mt></label>
<label><input type=checkbox id=u1 checked>Utilisé</label><label><input type=checkbox checked>Utilisé</label>
<label for=pj>Ajouter un ou plusieurs fichiers</label><input type=file id=pj multiple hidden>
<button onclick="conf.hidden=false">Enregistrer</button><div id=conf hidden><button onclick=envoyer()>Oui, envoyer</button></div><p id=msg></p>
<script>let v={},$=i=>document.getElementById(i);function ouvre(i){$(i).hidden=false}
function prend(i,e){v[i]=e.textContent;$(i).hidden=true}
function villes(e){let q=e.value;setTimeout(()=>{e.nextSibling.innerHTML=`<p role=option onclick="prend('${e.parentNode.id}',this)">${q}</p>`},300)}
async function envoyer(){for(let i of['mat','desc','d1','d2','colis','tr','mt'])v[i]=$(i).value;v.ar=$('ar').checked;v.u1=$('u1').checked;
v.pj=[...$('pj').files].map(f=>f.name);await fetch('/api/orders',{method:'POST',body:JSON.stringify(v)});$('msg').textContent='Demande expédiée'}</script>"""


BLOCS = """<title>Commande</title><h1>Commande</h1><style>[hidden]{display:none}</style>
<p><label>Type <select><option value="">Choisir...</option><option>Page A</option><option>Page B</option></select></label></p>
<label>Quantité <input id=q oninput=calcul()></label><label>Remarque <input id=re></label>
<table><tbody><tr><td>Prix unitaire</td><td><b id=x8231>1 500 €</b></td></tr><tr><td>Total</td><td><span>0 €</span></td></tr></tbody></table>
<button onclick="ouvre(1)">1</button><button onclick="ouvre(2)">2</button><button onclick="ouvre(3)">3</button>
<div id=zone></div><button onclick="envoi()">Commander</button><button disabled>Archiver</button><p id=m></p><ul id=l aria-label="Lignes"></ul>
<script>const formes=[0,'','<h2>Formulaire 2</h2>','<h2>Formulaire 3</h2>'],recu={};
function ouvre(n){zone.innerHTML='<section'+(n==3?' role=dialog aria-label="Formulaire 3"':'')+'>'+formes[n]+`<label>Nom <input></label><label>Type <select><option>F${n} rouge</option><option>F${n} vert</option><option>F${n} : bleu</option></select></label>
<label>Taille <select><option>S</option><option>M</option></select></label><button onclick="garder(${n})">Ajouter</button><button onclick="zone.innerHTML=''">Fermer</button></section>`}
function garder(n){recu.bloc=n;recu.nom=zone.querySelector('input').value;recu.type=zone.querySelector('select').value;l.innerHTML+='<li>'+recu.nom+'</li>';zone.innerHTML=''}
function calcul(){let t=document.querySelector('td>span');t.textContent='...';setTimeout(()=>t.textContent=(q.value*(window.faux||1500)).toLocaleString('fr-FR')+' €',300)}
async function envoi(){recu.page=document.querySelector('select').value;recu.q=q.value;await fetch('/api/orders',{method:'POST',body:JSON.stringify(recu)});m.textContent='Commande envoyée'}
if(location.search=='?faux')window.faux=1400</script>"""


PLAN = """<title>Plan</title><h1>Plan</h1><label>A <input></label><label>B <input></label><button onclick="ouvre('C')">C</button>
<div id=zC></div><button onclick="zC.innerHTML='';lire('y1');lire('y2')">Y</button><button onclick="fetch('/api/orders',{method:'POST',body:'{}'})">Z</button>
<script>const P={C:'D X',D:'E P Q R',E:'F G H I',I:'J K L',L:'M N O',R:'S T U',U:'V W'};
const lire=n=>fetch('/api/plan/'+n);
function ouvre(n){lire('ouvre_'+n);if(P[n])document.getElementById('z'+n).innerHTML=P[n].split(' ').map(x=>`<button onclick="ouvre('${x}')">${x}</button><div id="z${x}"></div>`).join('')}
if(location.search=='?compteur')setInterval(()=>lire('compteur'),600)</script>"""

FICHE = """<title>Fiche</title><nav><a href="/fiche">Fiche</a> <a href="/fiche2">Suite</a></nav><h1>TITRE</h1><button onclick="fiche()">Créer</button><div id=z></div><p id=m></p>
<script>function fiche(){z.innerHTML=`<section><h2>Nouvelle fiche</h2><label>Nom <input></label><label>Contact <input></label><button onclick="z.innerHTML=''">Annuler</button>
<button onclick="fetch('/api/orders',{method:'POST',body:JSON.stringify([...z.querySelectorAll('input')].map(x=>x.value))}).then(()=>m.textContent='Fiche créée');z.innerHTML=''">Enregistrer</button></section>`}</script>"""


DEMANDES = """<title>Demandes</title><h1>Demandes</h1><p id=qui></p><label>Objet <input id=o></label>
<label>Justificatif <input type=file id=f></label><button onclick=creer()>Envoyer</button><p id=m></p><table id=t></table>
<script>async function liste(){let l=await(await fetch('/api/demandes')).json();
t.innerHTML=l.map(d=>`<tr><td>${d.objet}</td><td>${d.etat}</td><td><button onclick="valider(${d.id})">Valider</button></td></tr>`).join('')}
async function creer(){let d=new FormData();d.append('demande',new Blob([JSON.stringify({objet:o.value})],{type:'application/json'}));
if(f.files[0])d.append('piece',f.files[0]);let r=await fetch('/api/demandes',{method:'POST',body:d});m.textContent=r.ok?'Demande envoyée':'Erreur';liste()}
async function valider(i){let r=await fetch('/api/demandes/'+i+'/valider',{method:'POST'});m.textContent=r.ok?'Demande validée':'Refusé '+r.status;liste()}
liste()</script>"""


# Cadre, composant web, menu au survol, zone de texte riche et fenêtre de confirmation.
SPECIAL = """<!doctype html><meta charset=utf-8><title>Special</title><h1>Écran spécial</h1>
<style>.m ul{display:none}.m:hover ul{display:block}</style>
<div class=m><span>Menu</span><ul><li><a href="#x" onclick="dit('Export fait')">Exporter</a></li></ul></div>
<iframe src=/special/cadre width=400 height=120 title=Cadre></iframe>
<mon-champ></mon-champ>
<div contenteditable aria-label="Commentaire" style="border:1px solid;min-height:30px;width:300px"></div>
<label>Date <input type=date id=d></label>
<button onclick="if(confirm('Supprimer ?'))dit('Supprimé '+d.value+' '+document.querySelector('[contenteditable]').innerText)">Supprimer</button><p id=r></p>
<script>function dit(x){r.textContent=x}
customElements.define('mon-champ',class extends HTMLElement{connectedCallback(){let s=this.attachShadow({mode:'open'});s.innerHTML='<label>Code <input></label><button>Tester</button><span></span>';
s.querySelector('button').onclick=()=>s.querySelector('span').textContent='Code lu : '+s.querySelector('input').value}})</script>"""
CADRE = """<!doctype html><meta charset=utf-8><label>Pays <input id=p></label><button onclick="q.textContent='Pays choisi : '+p.value">Valider</button><p id=q></p>"""

# Un message qui disparaît vite, puis un total qui arrive tard.
PREUVES = """<!doctype html><meta charset="utf-8"><h1>Bienvenue</h1><button onclick="setTimeout(()=>{info.textContent='Enregistré';
setTimeout(()=>info.textContent='',600)},150);%s">Envoyer</button><p id="info"></p><p id="total"></p>"""


class Appli(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    sessions, csrf, tickets, orders, verrou = {}, set(), {}, [], threading.Lock()
    logins, lenteur, panne, panne_apres, demandes = 0, 0.0, 0, 0, []

    def log_message(self, *a):
        pass

    def rep(self, code, corps="", genre="text/html; charset=utf-8", **h):
        b = corps.encode()
        self.send_response(code)
        self.send_header("Content-Type", genre)
        self.send_header("Content-Length", str(len(b)))
        for k, v in h.items():
            self.send_header(k.replace("_", "-"), v)
        self.end_headers()
        self.wfile.write(b)

    def session(self):
        m = re.search(r"sid=(\w+)", self.headers.get("Cookie", ""))
        return self.sessions.get(m.group(1)) if m else None

    def corps(self):
        return self.rfile.read(int(self.headers.get("Content-Length", 0))).decode("latin-1" if "multipart" in
                                                                                 self.headers.get("Content-Type", "") else "utf-8")

    def do_GET(self):
        s = self.session()
        if self.path == "/favicon.ico":
            return self.rep(404)
        if self.path == "/login":
            t = secrets.token_hex(16)
            self.csrf.add(t)
            return self.rep(200, f"""<title>Connexion</title><form method=post action=/login>
<input type=hidden name=csrf value="{t}"><label>Nom d'utilisateur <input name=u></label>
<label>Mot de passe <input type=password name=p></label><button>Se connecter</button></form>""")
        if not s:
            return self.rep(302, Location="/login")
        if self.path == "/":
            return self.rep(200, """<title>Accueil</title><h1>Tableau de bord</h1><a href="/order">Nouvelles Commandes</a>
<label>Titre <input id=t></label><button onclick=creer()>Créer</button><p id=r></p><script>
async function creer(){let j=await(await fetch('/api/jeton')).json();
let x=await(await fetch('/api/tickets',{method:'POST',headers:{'Content-Type':'application/json',
Authorization:'Bearer '+j.acces.jeton},body:JSON.stringify({titre:t.value})})).json();
let y=await(await fetch('/api/tickets/'+x.id)).json();r.textContent='Ticket créé : '+y.titre}</script>""")
        if self.path.split("?")[0] == "/blocs":
            return self.rep(200, BLOCS)
        if self.path.split("?")[0] == "/plan":
            return self.rep(200, PLAN)
        if self.path in ("/fiche", "/fiche2"):
            return self.rep(200, FICHE.replace("TITRE", self.path))
        if self.path.startswith("/api/plan/"):
            return self.rep(200, "{}", "application/json")
        if self.path == "/special":
            return self.rep(200, SPECIAL)
        if self.path == "/special/cadre":
            return self.rep(200, CADRE)
        if self.path == "/preuves":
            return self.rep(200, PREUVES % ("" if self.panne else "setTimeout(()=>total.textContent='Total : 5',1200)"))
        if self.path == "/liens":
            return self.rep(200, """<title>Liens</title><a href="/order" target="_blank">Lien</a>
<button onclick="window.open('/order')">Direct</button><button onclick="let f=window.open('');setTimeout(()=>{f.location='/order'},100)">Tardif</button>
<form action="/order" target="_blank"><button>Formulaire</button></form>
<button style="position:fixed;left:0;bottom:0;width:300px;height:70px" onclick="document.title='atteint'">Caché</button>""")
        if self.path == "/demandes":
            return self.rep(200, DEMANDES)
        if self.path == "/api/demandes":
            with self.verrou:
                return self.rep(200, json.dumps(self.demandes[::-1]), "application/json")
        if self.path in ("/order", "/order?"):
            return self.rep(200, ORDER)
        if self.path == "/api/jeton":
            return self.rep(200, json.dumps({"acces": {"jeton": s["jeton"]}}), "application/json")
        m = re.fullmatch(r"/api/tickets/(\d+)", self.path)
        if m and self.tickets.get(int(m[1])):
            t = self.tickets[int(m[1])]
            if t["par"] == s["sid"]:
                return self.rep(200, json.dumps(t), "application/json")
        self.rep(404, "{}", "application/json")

    def do_POST(self):
        c = self.corps()
        if self.path == "/login":
            type(self).logins += 1
            f = {k: v[0] for k, v in parse_qs(c).items()}
            if f.get("csrf") not in self.csrf or f.get("p") != MDP:
                return self.rep(302, Location="/login")
            self.csrf.discard(f["csrf"])
            sid = secrets.token_hex(12)
            self.sessions[sid] = {"sid": sid, "nom": f.get("u"), "jeton": secrets.token_urlsafe(24)}
            return self.rep(302, Location="/", Set_Cookie=f"sid={sid}; HttpOnly; Path=/")
        s = self.session()
        if s and self.path == "/api/demandes":
            if self.panne_apres and len(self.demandes) >= self.panne_apres:
                return self.rep(503, "{}", "application/json")
            if self.panne:
                return self.rep(self.panne, json.dumps({"erreur": "base indisponible"}), "application/json")
            objet = json.loads(re.search(r'{"objet".*?}', c)[0])["objet"]
            with self.verrou:
                self.demandes.append({"id": len(self.demandes) + 1, "objet": objet, "etat": "à valider", "par": s["nom"],
                                      "piece": len(c) if "%PDF" in c else 0})
                return self.rep(201, json.dumps({"id": len(self.demandes)}), "application/json")
        m = re.fullmatch(r"/api/demandes/(\d+)/valider", self.path)
        if s and m:
            d = self.demandes[int(m[1]) - 1]
            with self.verrou:
                code = 403 if s["nom"] != "bob" else 409 if d["etat"] == "validée" else 200
                if code == 200:
                    d["etat"] = "validée"
            return self.rep(code, "{}", "application/json")
        if s and self.path == "/api/orders":
            self.orders.append(json.loads(c))
            return self.rep(201, "{}", "application/json")
        if not s or self.headers.get("Authorization") != "Bearer " + s["jeton"]:
            return self.rep(401, "{}", "application/json")
        if self.panne:
            return self.rep(self.panne, json.dumps({"erreur": "détail de la panne"}), "application/json")
        with self.verrou:           # goulot d'étranglement volontaire
            time.sleep(self.lenteur)
            n = len(self.tickets) + 1
            self.tickets[n] = {"id": n, "par": s["sid"], **json.loads(c)}
        self.rep(201, json.dumps({"id": n}), "application/json")


def demarrer():
    classe = type("Instance", (Appli,), {"sessions": {}, "csrf": set(), "tickets": {}, "orders": [], "demandes": [], "logins": 0})
    srv = ThreadingHTTPServer(("127.0.0.1", 0), classe)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, classe
