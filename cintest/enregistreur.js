/* Enregistreur Cintest : note les actions dans la page et demande le nom de chaque donnée.
   Les touches tapées dans la petite fenêtre de nom n'atteignent jamais l'application,
   et le champ garde le curseur : les listes ouvertes restent ouvertes. */
(() => {
  if (window.__cintest_pret || !window.__cintest_geste) return;
  window.__cintest_pret = true;
  const MOTS = {};      // rempli par enregistreur.py : anglais -> langue de la personne
  const T = (m, ...v) => v.reduce((t, x, i) => t.split(`{${i}}`).join(x), MOTS[m] || m);
  const TEXTE = 'input:not([type=button],[type=submit],[type=reset],[type=image],[type=hidden],[type=checkbox],[type=radio],[type=file]),textarea,[contenteditable=""],[contenteditable=true]';
  const ACTIF = 'button,a,summary,[role=button],[role=link],[role=tab],[role=menuitem],[role=combobox],input,select,textarea';
  const noeuds = new WeakMap();       // élément -> donnée
  let etat = { donnees: [], page: '', position: null }, boite = null, barre = null, verifie = false;
  let declencheur = null, entree = 0, dernier = '';

  const cible = e => e.composedPath()[0] instanceof Element ? e.composedPath()[0] : e.target;
  const chez_nous = e => e.composedPath().some(x => x instanceof Element && x.hasAttribute('data-cintest'));
  const brut = el => { try { return [playwright.generateLocator(el, 'python'), playwright.selector(el)]; } catch (x) { return ['', '']; } };
  const seul = (interne, el) => { try { const l = playwright.$$(interne); return l.length === 1 && l[0] === el; } catch (x) { return false; } };
  const py = t => JSON.stringify(t);
  const vraie_id = n => n.id && /^[A-Za-z][\w-]*$/.test(n.id) && !/\d{3,}|--\d+$|^(radix|mui|react|headlessui|cdk|ember|ng|el-id|q-|mat-|pn_id|ext-|dijit|rc[-_])/i.test(n.id);

  // ---------- blocs : quel clic a fait apparaître chaque élément ----------
  const PIECES = 'button,a,input,select,textarea,summary,[role],[contenteditable],h1,h2,h3,h4,legend';
  let ouvreur = null, vus = new WeakMap(), signatures = new Map(), numero = 0;
  const visible = n => n.checkVisibility ? n.checkVisibility({ visibilityProperty: true }) : n.getClientRects().length > 0;
  // Place dans la page, calculée une fois par parcours : le rang compte les frères de même balise.
  let places = new Map();
  const place = n => {
    if (!n || n === document.body) return '';
    if (!places.has(n)) {
      const rangs = {}, haut = place(n.parentElement);
      for (const x of n.parentElement?.children || []) places.set(x, `${haut}>${x.tagName}${rangs[x.tagName] = (rangs[x.tagName] || 0) + 1}`);
    }
    return places.get(n) || '';
  };
  const contenu = n => [n.tagName, n.id, n.name, n.type, n.getAttribute('aria-label'), n.placeholder, court(n.labels?.[0]?.textContent, 40), n.children.length ? '' : court(n.textContent, 30)].join('|');
  const code = t => { let h = 5381; for (let i = 0; i < t.length; i++) h = (h * 33 ^ t.charCodeAt(i)) >>> 0; return h.toString(36); };
  const signature = n => code(place(n) + contenu(n));
  const actuel = () => ouvreur ? ouvreur.id : null;
  const cle_page = () => (window === top ? '' : 'cadre ') + location.pathname;
  let photo = 0, envoye = '', pages = {}, parents = {};      // geste -> page où il a été fait, geste qui a ouvert son bloc
  let derniere = new Map(), carnet = {}, page_vue = '', porteurs = new Map();      // carnet : page -> signatures vues
  const NAVIGATION = 'nav,header,aside,footer,[role=navigation],[role=banner],[role=menubar],[role=tablist]';
  const du_menu = n => n.matches('a,[role=link],[role=tab],[role=menuitem]') || !!n.closest(NAVIGATION);
  /* Élément neuf qui ressemble à un ancien : le même redessiné, ou le contenu d'un autre bloc venu à sa place ? */
  function meme(n, k) {
    const ici = carnet[cle_page()], o = ici?.has(k) ? ici.get(k) : derniere.has(k) && du_menu(n) ? derniere.get(k) : undefined;
    if (o === undefined || o === '?' || o === null) return o === '?' ? undefined : o;
    for (let x = actuel(), i = 0; x && i < 50; x = parents[x], i++) if (x === o) return o;      // action faite dans ce bloc
  }
  const gestes = new Map();           // signature -> { id, disparu } : que devient un élément après son utilisation ?
  let dernier_geste = null;
  function photographier() {
    photo = performance.now();
    const id = actuel(), nouveaux = [], page_ = cle_page(); places = new Map();
    if (page_vue !== page_) { derniere = signatures.size ? signatures : derniere; page_vue = page_; }
    signatures = new Map(); const porteurs_avant = porteurs; porteurs = new Map();
    let tous = document.body ? document.body.querySelectorAll('*') : [];
    if (tous.length > 12000) tous = document.body.querySelectorAll(PIECES + ',form,fieldset,section,dialog,div[id]');
    for (const n of tous) {
      if (n.hasAttribute('data-cintest') || !visible(n)) { vus.delete(n); continue; }
      if (!n.matches(PIECES)) { if (!vus.has(n)) vus.set(n, id); continue; }
      const s = signature(n), c = '~' + code(contenu(n));
      if (!vus.has(n)) {          // même élément redessiné, ou page rechargée : il garde son origine
        const o = meme(n, s);
        if (o !== undefined) vus.set(n, o); else { vus.set(n, id); nouveaux.push([n, s, c]); }
      }
      signatures.set(s, vus.get(n));
      signatures.set(c, signatures.has(c) ? '?' : vus.get(n));       // « ? » : plusieurs éléments identiques
      porteurs.set(c, new WeakRef(n));
    }
    // Déplacé par un ajout au-dessus de lui : reconnu par son contenu, s'il est unique.
    for (const [n, s, c] of nouveaux) {
      const ancien = porteurs_avant.get(c)?.deref();
      if (signatures.get(c) === '?' || ancien && ancien !== n && ancien.isConnected) continue;      // l'ancien existe toujours, caché
      const o = meme(n, c);
      if (o !== undefined) { vus.set(n, o); signatures.set(s, o); signatures.set(c, o); }
    }
    carnet[page_] = new Map([...(carnet[page_] || []), ...signatures]);
    for (const [s, g] of gestes) {
      if ((g.page === page_ || g.menu) && (signatures.has(s) || signatures.has(g.c))) { g.present = true; continue; }
      if (g.present && dernier_geste) window.__cintest_geste({ geste: 'disparu', id: g.id, par: dernier_geste, t: performance.timeOrigin + photo });
      g.present = false; g.disparu = true;
    }
    memoriser();
    preciser();
  }
  /* Python garde ces notes : elles survivent à un changement de page. */
  function memoriser() {
    let somme = signatures.size; for (const [k, v] of signatures) for (let i = 0; i < k.length; i++) somme = (somme * 31 + k.charCodeAt(i) + (v ? v.length : 0)) >>> 0;
    const marque = cle_page() + somme + [...gestes.values()].map(g => +g.present).join('');
    if (marque !== envoye && signatures.size < 20000) { envoye = marque; window.__cintest_memoire(cle_page(), window === top, [...carnet[cle_page()] || []], [...signatures], [...gestes]); }
  }
  function retrouver(m) {
    if (!m) return;
    if (window === top && !derniere.size) derniere = new Map(m.derniere);
    carnet[cle_page()] = new Map([...(m.pages[cle_page()] || []), ...(carnet[cle_page()] || [])]);
    if (window === top) for (const [k, v] of m.gestes) if (!gestes.has(k)) gestes.set(k, v);
    for (const [k, [p, o]] of Object.entries(m.origines)) { pages[k] = pages[k] || p; if (!(k in parents)) parents[k] = o; } dernier_geste = dernier_geste || m.dernier;
    // Adresse tapée à la main : cette page n'a pas été ouverte par la dernière action.
    if (!ouvreur && m.ouvreur && (document.referrer || window !== top)) ouvreur = m.ouvreur;
  }
  const hote_de = n => n.getRootNode() instanceof ShadowRoot ? n.getRootNode().host : null;      // composant web
  const origine = n => {
    if (vus.has(n)) return vus.get(n);
    if (hote_de(n)) return origine(hote_de(n));
    if (!visible(n)) {        // un champ fichier est souvent caché derrière un joli bouton
      let v = [...(n.labels || [])].find(visible) || n.parentElement;
      while (v && !vus.has(v)) v = v.parentElement;
      return v ? vus.get(v) : actuel();
    }
    places = new Map();
    if (!n.matches(PIECES)) return actuel();
    const o = meme(n, signature(n));
    return o !== undefined ? o : actuel();
  };
  /* Le plus grand élément apparu en même temps que celui-ci. */
  const racine = el => {
    const o = origine(el); let r = null;
    if (!o || pages[o] !== location.pathname) return null;      // autre page : ce n'est pas un bloc
    for (let n = el.parentElement; n && n !== document.body && origine(n) === o; n = n.parentElement) r = n;
    return r;
  };
  const titre_de = r => {
    const par = document.getElementById(r?.getAttribute('aria-labelledby') || '');
    return r ? court(r.getAttribute('aria-label') || par?.innerText || r.querySelector('h1,h2,h3,h4,h5,legend,[role=heading],summary')?.innerText, 40) : '';
  };
  /* Repère stable d'un bloc : [python, interne], ou rien. */
  function repere(n) {
    const essais = [];
    if (vraie_id(n)) essais.push([`locator(${py('#' + n.id)})`, 'css=#' + n.id]);
    const [p, i] = brut(n);
    if (/^get_by_(role\("(dialog|alertdialog|tabpanel|form|region|group|table|grid)"[^)]*\)|test_id\("[^"]*"\))$/.test(p)) essais.push([p, i]);
    const h = n.querySelector('h1,h2,h3,h4,h5,h6,legend');
    if (h && court(h.innerText) && !/\d{3}/.test(h.innerText)) for (let m = h.parentElement, haut = '..', k = 0; m && k < 3; m = m.parentElement, haut += '/..', k++)
      if (m === n) essais.push([`get_by_text(${py(court(h.innerText))}, exact=True).locator("xpath=${haut}")`, `internal:text=${py(court(h.innerText))}s >> xpath=${haut}`]);
    return essais.find(([, x]) => seul(x, n));
  }
  const morceaux = (p, i) => {      // dernier morceau utile d'un sélecteur, sans .first ni .nth()
    const a = p.split(/\.(?=get_by_|locator\(|filter\(|nth\(|first$|last$)/).filter(x => !/^(nth\(|first$|last$)/.test(x)), b = i.split(' >> ').filter(x => !/^nth=/.test(x));
    return [a.pop() || '', b.pop() || ''];
  };
  /* Un bouton se reconnaît à son texte. Un data-testid est souvent partagé par tous les boutons du même style. */
  function par_role(el) {
    const role = el.getAttribute('role') || { BUTTON: 'button', A: 'link', SUMMARY: '' }[el.tagName], nom = court(el.getAttribute('aria-label') || el.innerText, 60);
    if (!/^(button|link|tab|menuitem|checkbox|radio|switch)$/.test(role || '') || !nom) return;
    const c = [`get_by_role(${py(role)}, name=${py(nom)})`, `internal:role=${role}[name=${py(nom)}i]`];
    return seul(c[1], el) ? c : undefined;
  }
  function selecteur(el) {
    let [p, i] = brut(el);
    if (/^get_by_test_id\(/.test(p)) [p, i] = par_role(el.closest('button,a,[role=button],[role=link],[role=tab],[role=menuitem]') || el) || [p, i];
    const essais = [[p, i]], court_ = morceaux(p, i), label = el.closest('label');
    if (el.matches('select') && label) {       // le texte du label contiendrait aussi les choix de la liste
      const t = libelle(el), c = [`get_by_label(${py(t)})`, `internal:label=${py(t)}i`];
      essais.unshift(c); if (seul(c[1], el)) [p, i] = c;
    }
    essais.push(court_);
    const r = racine(el), ambigu = /\.(first|last|nth\(\d+\))$|filter\(has_text/.test(p);
    if (!r && !ambigu) return p;
    const cadres = [];
    for (let n = el.parentElement; n && n !== document.body; n = n.parentElement) {
      if (n === r || n.matches('dialog,[role=dialog],[role=tabpanel],form,fieldset,section,article,[id]') || n.querySelector(':scope > h1,:scope > h2,:scope > h3,:scope > h4,:scope > legend')) cadres.push(n);
      if (n === r) break;
    }
    for (const n of cadres.reverse().slice(0, 6)) {
      const c = repere(n);
      if (c) for (const [a, b] of essais) if (a && !/\.(first|last|nth\(\d+\))$/.test(a) && seul(`${c[1]} >> ${b}`, el)) return `${c[0]}.${a}`;
    }
    return p;
  }
  /* Un montant change : son sélecteur ne doit jamais contenir le texte affiché. */
  function selecteur_valeur(el) {
    const texte = court(lire(el), 200), propre_ = p => !(p.match(/"(?:[^"\\]|\\.)*"/g) || []).some(x => { const t = JSON.parse(x); return t && !/^[a-z]+$/.test(t) && texte.includes(t) || texte && t.includes(texte); });
    const p = selecteur(el);
    if (el.matches('input,select,textarea') || propre_(p) && !/\.(first|last|nth\(\d+\))$/.test(p)) return [p, false];
    const essais = [];
    if (vraie_id(el)) essais.push([`locator(${py('#' + el.id)})`, 'css=#' + el.id]);
    for (const [ancre, xpath] of voisins(el)) essais.push([`get_by_text(${py(ancre)}, exact=True).locator(${py('xpath=' + xpath)})`, `internal:text=${py(ancre)}s >> xpath=${xpath}`]);
    const debut = texte.match(/^([^\d]{3,40}?)\s*[-−]?\d/)?.[1]?.trim();
    if (debut && !/^\W*$/.test(debut)) essais.push([`get_by_text(${py(debut)})`, `internal:text=${py(debut)}i`]);
    const classes = [...el.classList].filter(c => /^[a-zA-Z][\w-]*$/.test(c) && !/\d{2}|^(css|sc|jsx|ng)-/.test(c));
    for (const c of classes) essais.push([`locator(${py(el.tagName.toLowerCase() + '.' + c)})`, `css=${el.tagName.toLowerCase()}.${c}`]);
    const r = racine(el), cadres = [];
    for (let n = el.parentElement; n && n !== document.body; n = n.parentElement) { const c = repere(n); if (c) cadres.push([n, c]); if (n === r) break; }
    for (const [a, b] of essais) {
      if (seul(b, el)) return [a, false];
      for (const [, c] of cadres) if (seul(`${c[1]} >> ${b}`, el)) return [`${c[0]}.${a}`, false];
    }
    const [haut, c] = cadres[0] || [document.body, null], pas = [];      // dernier recours : position dans la page
    for (let n = el; n !== haut; n = n.parentElement) pas.unshift(`${n.tagName.toLowerCase()}:nth-of-type(${[...n.parentElement.children].filter(x => x.tagName === n.tagName).indexOf(n) + 1})`);
    return [`${c ? c[0] + '.' : ''}locator(${py((c ? ':scope > ' : 'body > ') + pas.join(' > '))})`, true];
  }
  /* « Total » placé avant « 4 500 Ar » : [texte, chemin de l'un à l'autre]. */
  function voisins(el) {
    const trouves = [];
    for (let n = el, i = 0; n && n !== document.body && i < 4; n = n.parentElement, i++)
      for (let p = n.previousElementSibling, k = 0; p && k < 3; p = p.previousElementSibling, k++) {
        let a = p; const t = court(p.innerText);
        if (!t || t.length > 60 || /\d/.test(t) || p.querySelector('input,select,textarea,button')) continue;
        while (a.children.length === 1 && court(a.children[0].innerText) === t) a = a.children[0];
        let commun = a, haut = '';
        while (!commun.contains(el)) { commun = commun.parentElement; haut += haut ? '/..' : '..'; }
        const bas = [];
        for (let m = el; m !== commun; m = m.parentElement) bas.unshift(`${m.tagName.toLowerCase()}[${[...m.parentElement.children].filter(x => x.tagName === m.tagName).indexOf(m) + 1}]`);
        trouves.push([t, `${haut}/${bas.join('/')}`]);
      }
    return trouves;
  }
  const lire = el => el.matches('select') ? [...el.selectedOptions].map(o => o.text).join(', ') : el.matches('input,textarea') ? el.value : el.innerText || '';
  const simplifier = t => (t.normalize('NFKD').replace(/[\u0300-\u036f]/g, '').toLowerCase().match(/[a-z0-9]+/g) || []).join('_');
  const court = (t, n = 80) => (t || '').replace(/\s+/g, ' ').trim().slice(0, n);
  const chemin = el => {
    const m = [];
    for (let n = el; n && n.parentElement; n = n.parentElement) m.unshift(n.tagName + [...n.parentElement.children].indexOf(n));
    return location.pathname.replace(/\d+/g, '*') + ' ' + m.join('>');
  };
  const libelle = el => {
    const par = (el.getAttribute('aria-labelledby') || '').split(' ').map(i => document.getElementById(i)?.innerText).join(' ');
    let t = court(el.getAttribute('aria-label')) || court(par) || court([...(el.labels || [])].map(l => {
      const c = l.cloneNode(true); c.querySelectorAll('input,select,textarea,option').forEach(x => x.remove()); return c.textContent; }).join(' '));
    if (!t) for (let n = el, i = 0; n && i < 3 && !t; n = n.parentElement, i++) {      // texte juste au-dessus du champ
      const p = n.previousElementSibling;
      if (p && !p.querySelector('input,select,textarea') && p.innerText && p.innerText.length < 60) t = court(p.innerText);
    }
    return (t || court(el.placeholder) || court(el.name) || court(el.innerText, 60) || 'donnee').replace(/[*:\s]+$/, '');
  };
  const identifiants = new WeakMap(), suivis = [];
  const OUVRENT = ['click', 'check', 'uncheck', 'select_option', 'option', 'ouvrir', 'press', 'fill'];
  let depart = 0;        // moment où l'application a reçu l'action : le nom d'une donnée est parfois demandé après
  const maintenant = () => performance.timeOrigin + performance.now();
  function envoyer(g, el) {
    g.t = performance.timeOrigin + performance.now(); g.adresse = location.pathname + location.search;
    g.id = `${performance.timeOrigin}-${++numero}`; g.debut = depart || g.t;
    if (el) {
      if (!identifiants.has(el)) { identifiants.set(el, g.id); if (!['option', 'voir'].includes(g.geste)) suivis.push({ el, sel: g.sel }); }
      g.el = g.geste === 'option' || g.geste === 'voir' ? '' : identifiants.get(el);
      g.ouvert = origine(el);
      const s = el.matches(PIECES) && !hote_de(el) ? signature(el) : '';
      g.avant = [...gestes.values()].filter(x => x.disparu && x.present).map(x => x.id);     // disparus après usage, puis revenus
      if (s && g.geste !== 'voir') { if (!gestes.has(s)) gestes.set(s, { id: g.id, c: '~' + code(contenu(el)), page: cle_page(), menu: du_menu(el), present: true, disparu: false }); dernier_geste = gestes.get(s).id; }
      else if (g.geste !== 'voir') dernier_geste = g.id;
    }
    if (OUVRENT.includes(g.geste)) { ouvreur = { id: g.id }; pages[g.id] = location.pathname; parents[g.id] = g.ouvert || null; }
    dernier = g.resume || dernier; dessiner(); return window.__cintest_geste(g);
  }
  /* Un bloc ouvert ensuite peut contenir un élément identique : on précise le sélecteur du premier. */
  function preciser() {
    for (const x of suivis) {
      if (!x.el.isConnected || !visible(x.el)) continue;
      const [p] = brut(x.el);
      if (x.brut === undefined) { x.brut = p; continue; }
      if (p === x.brut) continue;
      x.brut = p;
      const n = selecteur(x.el);
      if (n && n !== x.sel && !/\.nth\(\d+\)$/.test(n)) {
        for (const d of etat.donnees) if (d.sel === x.sel && d.chemin === chemin(x.el)) d.sel = n;
        x.sel = n; window.__cintest_geste({ geste: 'preciser', el: identifiants.get(x.el), sel: n, t: performance.timeOrigin + performance.now() });
      }
    }
  }

  // ---------- données déjà nommées ----------
  const connue = (el, genre) => {
    if (noeuds.has(el)) return noeuds.get(el);
    const sel = selecteur(el), ou = chemin(el);
    const d = etat.donnees.find(x => x.genre === genre && x.chemin === ou && (genre === 'liste' || x.sel === sel))
      || (() => { const m = etat.donnees.filter(x => x.genre === genre && !x.chemin && x.sel === sel); return m.length === 1 ? m[0] : null; })();
    if (d) noeuds.set(el, d);
    return d;
  };
  const ranger = (el, genre, nom, lib) => {
    const sel = selecteur(el);
    let d = etat.donnees.find(x => x.nom === nom);
    if (!d) { d = { nom, genre, sel, chemin: chemin(el), libelle: lib }; etat.donnees.push(d); }
    noeuds.set(el, d); window.__cintest_donnee(d); dessiner(); return d;
  };
  const libre = base => { let n = base, i = 2; while (etat.donnees.some(d => d.nom === n)) n = `${base}_${i++}`; return n; };

  // ---------- fenêtre du nom ----------
  const creer = (tag, style, texte) => { const n = document.createElement(tag); n.style.cssText = style; if (texte) n.textContent = texte; return n; };
  const POLICE = 'all:initial;box-sizing:border-box;font:14px/1.4 system-ui,sans-serif;color:#191919;';
  const BOUTON = POLICE + 'display:inline-block;cursor:pointer;padding:4px 10px;border:1px solid #8a8f98;border-radius:4px;background:#fff;margin-right:6px;';
  const hote = () => [...document.querySelectorAll('dialog')].filter(d => { try { return d.matches(':modal'); } catch (x) { return false; } }).pop() || document.documentElement;

  function demander(el, titre, suggestion, sel, accepter, ignorer) {
    fermer(true);
    const cadre = creer('div', POLICE + 'position:fixed;margin:0;z-index:2147483647;width:370px;background:#fff;border:2px solid #257de0;border-radius:6px;padding:10px 12px;box-shadow:0 4px 18px #0004;');
    cadre.setAttribute('data-cintest', 'nom');
    const saisie = creer('div', POLICE + 'display:block;border:1px solid #8a8f98;border-radius:4px;padding:5px 8px;margin:6px 0;min-height:32px;font-family:monospace;white-space:pre;overflow:hidden;');
    const note = creer('div', POLICE + 'display:block;font-size:12px;color:#5b616b;margin-bottom:8px;');
    const ok = creer('button', BOUTON + 'background:#257de0;color:#fff;border-color:#257de0;', T("OK (Enter)"));
    const non = creer('button', BOUTON, ignorer ? T("Not a data (Esc)") : T("Keep this name (Esc)"));
    cadre.append(creer('div', POLICE + 'display:block;font-weight:600;', titre), saisie, note, ok, non);
    boite = { cadre, texte: '', suggestion, garde: '', el, max: 40 };
    ok.addEventListener('cintest', () => boite.valider()); non.addEventListener('cintest', () => boite.ignorer());
    const probleme = () => {
      const nom = simplifier(boite.texte || suggestion);
      if (!nom || !/^[a-z]/.test(nom)) return T("The name must start with a letter.");
      if (etat.page !== 'login' && ['username', 'password'].includes(nom)) return T("This name is reserved for the login.");
      const d = etat.donnees.find(x => x.nom === nom);
      return d && d !== boite.renomme && !(sel && d.sel === sel) ? T('"{0}" is already used for "{1}".', nom, d.libelle || d.nom) : '';
    };
    boite.montrer = () => {
      const p = probleme(), nom = simplifier(boite.texte);
      saisie.textContent = (boite.texte || suggestion) + (boite.texte ? '|' : '');
      saisie.style.color = boite.texte ? '#191919' : '#8a8f98';
      note.textContent = p || (boite.texte && nom !== boite.texte ? T("Will be written: {0}", nom) : T("Type your name, or press Enter to keep the one proposed."));
      note.style.color = p ? '#b3261e' : '#5b616b';
      return !p;
    };
    boite.valider = () => { if (!boite.montrer()) return false; const b = boite, nom = simplifier(b.texte || suggestion); retirer(); accepter(nom); restituer(b); return true; };
    boite.ignorer = () => { const b = boite; retirer(); if (ignorer) ignorer(); else accepter(b.renomme ? b.renomme.nom : suggestion); restituer(b); };
    hote().append(cadre); devant(cadre); boite.montrer();
    situer(cadre, el);
  }
  function situer(cadre, el) {
    const r = el.getBoundingClientRect(), h = cadre.offsetHeight, bas = r.bottom + 8 + h < innerHeight;
    cadre.style.left = Math.max(8, Math.min(r.left, innerWidth - cadre.offsetWidth - 10)) + 'px';
    cadre.style.top = Math.max(8, Math.min(bas ? r.bottom + 8 : r.top - h - 8, innerHeight - h - 8)) + 'px';
  }
  const CADRE = POLICE + 'position:fixed;margin:0;z-index:2147483647;width:440px;background:#fff;border:2px solid #257de0;border-radius:6px;padding:10px 12px;box-shadow:0 4px 18px #0004;';

  // ---------- que vérifier sur cet élément ? ----------
  // Un élément désactivé n'envoie aucun clic : on laisse passer la souris au travers, puis on le retrouve par sa position.
  let coches = new Map();        // une case change d'état juste avant son clic : on garde l'état vu à l'appui
  const noter_coches = () => { coches = new Map([...document.querySelectorAll('input[type=checkbox],input[type=radio]')].map(x => [x, x.checked])); };
  const croix = document.createElement('style');
  croix.textContent = '* { cursor: crosshair !important } :disabled { pointer-events: none !important }';
  function mode_verifier(oui) { verifie = oui; if (oui) document.documentElement.append(croix); else croix.remove(); }
  function panneau(el) {
    fermer(true);
    const lu = el.matches('input[type=checkbox],input[type=radio]') ? '' : court(lire(el), 60), propre_ = el.type !== 'password', titre = court(etiquette(el), 40);
    const coche = el.closest('input[type=checkbox],input[type=radio],[role=checkbox],[role=switch]'), actif = el.closest('button,input,select,textarea,[role=button]');
    const ligne = el.closest('tbody tr,li,[role=row],[role=listitem],[role=option]');
    const choix = [[T("It is shown"), T("fixed text, always the same"), () => fixe(el)]];
    if (propre_ && !coche && lu) choix.push(
      [T("Its value is a variable"), T("the expected value will go into data/"), () => variable(el, 'value')],
      [T("Its value is a calculation"), T("example: quantity * price"), () => variable(el, 'calculation')],
      [T("Remember its value"), T("for a calculation or a later step"), () => variable(el, 'remember')]);
    if (ligne) choix.push([T("Number of rows: {0}", freres(ligne).length), T("the expected number will go into data/"), () => nombre(ligne)]);
    if (coche) { const c = coches.has(coche) ? coches.get(coche) : coche.checked ?? coche.getAttribute('aria-checked') === 'true'; choix.push([c ? T("It is checked") : T("It is unchecked"), T("current state"), () => en_etat(coche, c ? 'checked' : 'unchecked')]); }
    else if (actif) {
      const non = actif.disabled || actif.getAttribute('aria-disabled') === 'true';
      choix.push([non ? T("It is disabled") : T("It is enabled"), T("current state"), () => en_etat(actif, non ? 'disabled' : 'enabled')]);
      if (actif.matches('input,textarea')) choix.push([actif.value ? T("It is filled") : T("It is empty"), T("current state"), () => en_etat(actif, actif.value ? 'filled' : 'empty')]);
    }
    const cadre = creer('div', CADRE); cadre.setAttribute('data-cintest', 'verifier');
    cadre.append(creer('div', POLICE + 'display:block;font-weight:600;margin-bottom:6px;', T('What to check on "{0}"?', lu || titre)));
    const faire = k => { retirer(); choix[k][2](); };
    choix.forEach(([t, aide], k) => {
      const b = creer('button', BOUTON + 'display:block;width:100%;text-align:left;margin:0 0 5px;', `${k + 1}. ${t}`);
      b.append(creer('span', POLICE + 'cursor:pointer;font-size:12px;color:#5b616b;margin-left:8px;', aide));
      b.addEventListener('cintest', () => faire(k)); cadre.append(b);
    });
    const non = creer('button', BOUTON, T("Cancel (Esc)")); non.addEventListener('cintest', () => boite.ignorer()); cadre.append(non);
    boite = { cadre, el, texte: '', garde: '', max: 0, montrer: () => true, valider: () => false, ignorer: retirer,
      touche: e => { const k = Number(e.key) - 1; if (choix[k]) faire(k); } };
    hote().append(cadre); devant(cadre); situer(cadre, el);
  }
  const etiquette = el => { const v = voisins(el)[0]?.[0]; const debut = court(lire(el)).match(/^([^\d]{3,40}?)\s*[:=]?\s*[-−]?\d/)?.[1];
    return (el.matches('input,select,textarea') ? libelle(el) : el.getAttribute('aria-label') || debut || v || (vraie_id(el) ? el.id.replace(/[-_]/g, ' ') : '') || libelle(el)).replace(/[*:\s]+$/, ''); };
  const freres = l => [...l.parentElement.children].filter(x => x.tagName === l.tagName && x.getAttribute('role') === l.getAttribute('role') && visible(x));
  function fixe(el) {
    const t = court(el.innerText, 60) || libelle(el);
    envoyer({ geste: 'voir', sel: selecteur(el), libelle: t, resume: T('check "{0}"', t) }, el);
  }
  function en_etat(el, controle) { const t = el.matches('button,[role=button]') && (court(el.getAttribute('aria-label')) || court(el.innerText, 60)) || libelle(el); envoyer({ geste: 'voir', controle, sel: selecteur(el), libelle: t, resume: T("check {0}: {1}", t, controle) }, el); }
  function nombre(ligne) {
    const parent = ligne.parentElement, liste = ligne.closest('table') || parent, role = ligne.getAttribute('role');
    const [p] = repere(liste) || [brut(liste)[0]], n = freres(ligne).length;
    const enfant = ligne.matches('tr') ? 'tbody tr' : role ? `[role=${role}]` : ligne.tagName.toLowerCase();
    const lib = T("Number of {0}", (court(liste.getAttribute('aria-label') || liste.querySelector('caption')?.innerText, 30) || titre_de(liste.parentElement) || T("rows")));
    nommer_controle(liste, `${p}.locator(${py(enfant)})`, lib, nom => envoyer({ geste: 'voir', controle: 'count', nom, sel: `${p}.locator(${py(enfant)})`, libelle: lib, exemple: String(n), resume: T("count {0}", nom) }, liste));
  }
  function nommer_controle(el, sel, lib, suite) {
    const deja = etat.donnees.find(d => d.genre === 'verif' && d.sel === sel);
    if (deja) return suite(deja.nom);
    demander(el, T('Name of this value, "{0}"?', court(lib, 40)), suggerer(lib, el), sel, nom => {
      const d = { nom, genre: 'verif', sel, chemin: chemin(el), libelle: lib }; etat.donnees.push(d); window.__cintest_donnee(d); dessiner(); suite(nom); });
  }
  function variable(el, controle) {
    const [sel, fragile] = selecteur_valeur(el), lib = etiquette(el), exemple = court(lire(el));
    nommer_controle(el, sel, lib, nom => {
      const noter = formule => envoyer({ geste: 'voir', controle, nom, sel, fragile, libelle: lib, exemple, formule, resume: T({ value: 'check {0}', calculation: 'calculate {0}', remember: 'remember {0}' }[controle], nom) }, el);
      if (controle === 'calculation') formuler(el, nom, exemple, noter); else noter();
    });
  }
  const FONCTIONS = ['round', 'min', 'max', 'abs', 'sum', 'len'];
  function formuler(el, nom, exemple, accepter) {
    const noms = etat.donnees.map(d => d.nom).filter(n => n !== nom && !/password|passwd|pwd|mot_de_passe|mdp/.test(n));
    const cadre = creer('div', CADRE); cadre.setAttribute('data-cintest', 'formule');
    const saisie = creer('div', POLICE + 'display:block;border:1px solid #8a8f98;border-radius:4px;padding:5px 8px;margin:6px 0;min-height:32px;font-family:monospace;white-space:pre-wrap;');
    const note = creer('div', POLICE + 'display:block;font-size:12px;color:#5b616b;margin:4px 0 8px;'), bouton = (t, f, s = '') => { const b = creer('button', BOUTON + s, t); b.addEventListener('cintest', f); return b; };
    cadre.append(creer('div', POLICE + 'display:block;font-weight:600;', T('How to calculate "{0}" (shown: {1})?', nom, court(exemple, 30))), saisie);
    const ajouter = t => { boite.texte = (boite.texte + t).slice(0, 200); boite.montrer(); };
    for (const n of noms) cadre.append(bouton(n, () => ajouter(n), 'margin-bottom:4px;font-family:monospace;'));
    cadre.append(creer('br', ''));
    for (const o of ['+', '-', '*', '/', '(', ')']) cadre.append(bouton(o, () => ajouter(/[()]/.test(o) ? o : ` ${o} `), 'margin-bottom:4px;font-family:monospace;'));
    cadre.append(note, bouton(T("OK (Enter)"), () => boite.valider(), 'background:#257de0;color:#fff;border-color:#257de0;'), bouton(T("Write it later (Esc)"), () => boite.ignorer()));
    const probleme = () => {
      const t = boite.texte.trim(), inconnus = (t.match(/[A-Za-z_]\w*/g) || []).filter(x => !noms.includes(x) && !FONCTIONS.includes(x));
      if (!t) return T("Click the names and the signs, or type the formula.");
      if (/[^\w\s+\-*/().,%]/.test(t)) return T("Use only names, numbers and + - * / ( ).");
      if (inconnus.length) return T('Unknown name: {0}. For a price shown on the screen, first choose "Remember its value".', inconnus.join(', '));
      if ((t.match(/\(/g) || []).length !== (t.match(/\)/g) || []).length) return T("A parenthesis is missing.");
      return /[+\-*/(,.]$|^[*/),]|[\w)]\s+[\w(]/.test(t) ? T("The formula is not finished, or a sign is missing.") : '';
    };
    boite = { cadre, el, texte: '', garde: '', max: 200, ignorer: () => { retirer(); accepter(''); },
      montrer: () => { const p = probleme(); saisie.textContent = boite.texte + '|'; note.textContent = p || T("The formula is complete."); note.style.color = p && boite.texte ? '#b3261e' : '#5b616b'; return !p; },
      valider: () => { if (!boite.montrer()) return false; const t = boite.texte.trim(); retirer(); accepter(t); return true; } };
    hote().append(cadre); devant(cadre); boite.montrer(); situer(cadre, el);
  }
  // Couche la plus haute du navigateur : rien dans l'application ne peut passer devant.
  const devant = n => { try { n.popover = 'manual'; n.showPopover(); } catch (x) {} };
  const retirer = () => { boite?.cadre.remove(); boite = null; };
  const restituer = b => { if (b.garde && document.activeElement === b.el) document.execCommand('insertText', false, b.garde); };
  function fermer(auto) { if (boite && !(auto && boite.valider())) boite?.ignorer(); }

  const suggerer = (lib, el) => { const n = racourcir(lib), t = el && etat.donnees.some(d => d.nom === n) && titre_de(racine(el)); return libre(t ? `${n}_${racourcir(t)}` : n); };
  const racourcir = lib => (simplifier(lib).split('_').slice(0, 5).join('_').replace(/^(\d)/, 'n_$1') || 'donnee');
  const dans = el => { const t = titre_de(racine(el)); return t ? T(' (block "{0}")', court(t, 25)) : ''; };
  function nommer_champ(el, touche) {
    if (connue(el, 'champ') || boite?.el === el) return;
    const lib = libelle(el), sel = selecteur(el);
    // Même sélecteur ailleurs dans la page (deux champs « Rechercher une ville ») : on repart du déclencheur.
    const base = etat.donnees.some(d => d.sel === sel) && declencheur ? declencheur.libelle : lib;
    demander(el, T('Name of the data for "{0}"{1}?', court(lib, 40), dans(el)), suggerer(base, el), sel, nom => { ranger(el, 'champ', nom, lib); relire(el, true); });      // gardé même si le champ reste vide
    if (touche) boite.garde = touche;
  }

  // ---------- valeurs ----------
  const secret = el => el.type === 'password';
  function relire(el, nomme) {
    const v = el.isContentEditable ? el.innerText : el.value;
    if (!v && !nomme) return;
    const d = connue(el, 'champ');
    if (!d) return;      // sera noté dès que la donnée aura un nom
    envoyer({ geste: 'fill', sel: selecteur(el), nom: d?.nom, libelle: libelle(el), secret: secret(el), exemple: secret(el) ? '' : court(v),
              chemin: chemin(el), choix: [...(el.list?.options || [])].map(o => o.value), resume: T("type {0}", d?.nom || libelle(el)) }, el);
  }
  const propositions = el => {
    const role = el.getAttribute('role'), boite_ = role && el.closest('[role=listbox],[role=menu],[role=tree],ul,ol') || el.parentElement;
    const l = role ? [...boite_.querySelectorAll(`[role=${role}]`)] : [...boite_.children].filter(x => x.tagName === el.tagName);
    return [...new Set(l.map(x => court(x.innerText)).filter(Boolean))].slice(0, 1000);
  };
  function choix_liste(el, texte, generique, fixe) {
    const d0 = declencheur, ref = d0?.el || el;
    if (d0?.champ) {            // champ de recherche déjà nommé : on ne redemande rien
      const meme = simplifier(d0.champ.value || '') === simplifier(texte) || simplifier(d0.saisi || '') === simplifier(texte);
      const base = noeuds.get(d0.champ);
      if (base) {
        const nom = meme ? base.nom : (base.choix = base.choix || libre(base.nom + '_choix'));
        if (!meme && !etat.donnees.some(d => d.nom === nom)) { const d = { nom, genre: 'liste', sel: '', chemin: '', libelle: base.libelle }; etat.donnees.push(d); window.__cintest_donnee(d); }
        return envoyer({ geste: 'option', sel: generique, nom, libelle: base.libelle, exemple: texte, resume: T("choose {0}", nom) }, el);
      }
    }
    const choix = propositions(el);      // lu tout de suite : la liste se ferme juste après
    const noter = nom => envoyer({ geste: 'option', sel: generique, nom, libelle: d0?.libelle || '', exemple: texte, choix, resume: T("choose {0}", nom) }, el);
    const deja = connue(ref, 'liste');
    if (deja) return noter(deja.nom);
    const lib = d0?.libelle || 'liste';
    demander(el.isConnected && el.getClientRects().length ? el : ref, T('You chose "{0}"{1}. Name of this data?', court(texte, 40), ''), suggerer(lib, ref), '',
      nom => { ranger(ref, 'liste', nom, lib); noter(nom); }, fixe);
  }

  // ---------- écoute ----------
  for (const type of ['click', 'keydown', 'change', 'input']) window.addEventListener(type, e => { if (e.isTrusted && !boite && !chez_nous(e)) depart = maintenant(); }, true);
  const ecouter = (type, f) => window.addEventListener(type, e => { if (e.isTrusted) f(e); }, true);
  const bloquer = e => { e.preventDefault(); e.stopImmediatePropagation(); };

  // ---------- déplacer la barre ----------
  let prise = null;
  function placer(x, y) {
    x = Math.max(0, Math.min(x, innerWidth - barre.offsetWidth - 1)); y = Math.max(0, Math.min(y, innerHeight - barre.offsetHeight - 1));
    barre.style.left = x + 'px'; barre.style.top = y + 'px';
    return [x, y];
  }
  const replacer = () => { if (barre && !prise) placer(...(etat.position || [10, innerHeight - barre.offsetHeight - 10])); };
  window.addEventListener('resize', replacer);
  window.addEventListener('pointerdown', e => {
    if (!e.isTrusted || e.button || !barre || !e.composedPath().includes(barre) || e.composedPath().some(x => x.tagName === 'BUTTON')) return;
    const r = barre.getBoundingClientRect();
    prise = [e.clientX - r.left, e.clientY - r.top];
    barre.setPointerCapture(e.pointerId); barre.style.cursor = 'grabbing';
  }, true);
  window.addEventListener('pointermove', e => { if (prise) { e.stopImmediatePropagation(); etat.position = placer(e.clientX - prise[0], e.clientY - prise[1]); } }, true);
  for (const type of ['pointerup', 'pointercancel']) window.addEventListener(type, () => {
    if (!prise) return;
    prise = null; barre.style.cursor = 'grab';
    if (etat.position) window.__cintest_position(...etat.position);
  }, true);

  for (const type of ['pointerdown', 'mousedown', 'pointerup', 'mouseup', 'touchstart', 'touchend', 'dblclick', 'focusin'])
    ecouter(type, e => { if (verifie && type === 'pointerdown') noter_coches();
      if (type !== 'focusin' && (chez_nous(e) || verifie)) { e.stopImmediatePropagation(); if (type === 'mousedown') e.preventDefault(); }
      else if (type === 'pointerdown') { if (boite && !boite.cadre.contains(e.target)) fermer(true); photographier(); }
      else if (type === 'focusin' && !boite && !chez_nous(e) && performance.now() - photo > 300) photographier(); });

  ecouter('click', e => {
    const el = cible(e);
    if (chez_nous(e)) {         // nos boutons : l'application ne voit rien
      e.stopImmediatePropagation(); e.preventDefault();
      const b = e.composedPath().find(x => x.tagName === 'BUTTON');
      if (b) b.dispatchEvent(new CustomEvent('cintest'));
      return;
    }
    if (verifie) {
      bloquer(e); mode_verifier(false);
      const gele = [...document.querySelectorAll('button:disabled,input:disabled,select:disabled,textarea:disabled')].find(n => { const r = n.getBoundingClientRect(); return visible(n) && e.clientX >= r.left && e.clientX <= r.right && e.clientY >= r.top && e.clientY <= r.bottom; });
      const label = el.closest('label'), vise = gele || (label?.control && !el.closest('button,a') ? label.control : el);
      photographier(); panneau(vise.closest('button,select') || vise); return void dessiner();
    }
    if (el.matches('html,body')) return;
    if (el.matches('input[type=file]')) return void window.__cintest_geste({ geste: 'annuler', t: performance.timeOrigin + performance.now() });
    const label = el.closest('label');
    if (label && label.control && !label.control.contains(el) && !el.closest('button,a')) return;     // le navigateur clique ensuite le vrai champ
    const coche = el.closest('input[type=checkbox],input[type=radio],[role=checkbox],[role=switch],[role=radio]');
    if (coche) {
      const oui = 'checked' in coche ? coche.checked : coche.getAttribute('aria-checked') !== 'true';
      return void envoyer({ geste: oui || coche.type === 'radio' ? 'check' : 'uncheck', sel: selecteur(coche), libelle: libelle(coche), resume: T("tick {0}", libelle(coche)) }, coche);
    }
    const option = el.closest('[role=option],[role=menuitemradio],[role=treeitem]');
    if (option) {
      const role = option.getAttribute('role');
      return void choix_liste(option, court(option.innerText), `page.get_by_role("${role}")`, null);
    }
    const champ = el.closest(TEXTE);
    if (champ) {
      const ouvre = champ.readOnly || champ.matches('[role=combobox],[aria-haspopup],[aria-autocomplete]');
      if (ouvre) envoyer({ geste: 'ouvrir', sel: selecteur(champ), libelle: libelle(champ), chemin: chemin(champ), resume: T("open {0}", libelle(champ)) }, champ);
      if (!champ.readOnly && !ouvre) setTimeout(() => nommer_champ(champ));
      const avant = declencheur;
      declencheur = { el: champ, libelle: avant && !avant.champ && !ouvre && champ.matches('[type=search],[placeholder*=echerch]') ? avant.libelle : libelle(champ), champ: champ.readOnly ? null : champ };
      return;
    }
    if (el.closest('select')) return;       // le choix est lu dans « change »
    const actif = el.closest(ACTIF), texte = court(el.innerText);
    if (!actif && declencheur && texte && texte.length < 80 && !el.querySelector('input,button,div')) {
      const sel = selecteur(el), base = `page.locator("${el.tagName.toLowerCase()}:visible")`;
      return void choix_liste(el, texte, base, () => envoyer({ geste: 'click', sel, libelle: texte, resume: T('click "{0}"', texte) }, el));
    }
    if (!actif && getComputedStyle(el).cursor !== 'pointer') return;
    if (e.detail === 0 && performance.now() - entree < 60) return;      // Entrée a déjà validé le formulaire
    const b = actif || el, lib = court(b.getAttribute('aria-label')) || court(b.innerText, 60) || libelle(b);
    declencheur = { el: b, libelle: lib };
    envoyer({ geste: 'click', sel: selecteur(el), libelle: lib, resume: T('click "{0}"', lib) }, b);
  });

  let frappe = null;
  ecouter('keydown', e => {
    if (boite) {
      bloquer(e);
      if (boite.touche && e.key !== 'Escape') return void boite.touche(e);
      if (e.key === 'Enter') boite.valider();
      else if (e.key === 'Escape') boite.ignorer();
      else if (e.key === 'Tab') boite.valider();
      else if (e.key === 'Backspace') { boite.texte = boite.texte ? boite.texte.slice(0, -1) : ''; boite.montrer(); }
      else if (e.key.length === 1 && !e.ctrlKey && !e.metaKey) { boite.texte = (boite.texte + e.key).slice(0, boite.max); boite.montrer(); }
      return;
    }
    if (['Enter', ' '].includes(e.key) || e.key.length === 1 && cible(e) !== frappe) { photographier(); frappe = cible(e); }
    if (verifie && e.key === 'Escape') { mode_verifier(false); dessiner(); return bloquer(e); }
    const champ = cible(e).closest?.(TEXTE);
    if (!champ) return;
    if (e.key === 'Enter' && !champ.matches('textarea') && !champ.isContentEditable) {
      entree = performance.now(); relire(champ);
      return void envoyer({ geste: 'press', sel: selecteur(champ), nom: connue(champ, 'champ')?.nom, libelle: libelle(champ), resume: T("Enter in {0}", libelle(champ)) }, champ);
    }
    if (e.key.length === 1 && !e.ctrlKey && !e.metaKey && !e.altKey && !champ.readOnly && !connue(champ, 'champ')) {
      if (!declencheur?.champ) declencheur = { el: champ, libelle: declencheur?.libelle || libelle(champ), champ };
      bloquer(e); nommer_champ(champ, e.key);     // la touche est rendue au champ après le choix du nom
    }
  });
  for (const type of ['keypress', 'keyup', 'beforeinput']) ecouter(type, e => { if (boite) bloquer(e); });
  ecouter('paste', e => { if (boite) { bloquer(e); boite.texte = (boite.texte + (e.clipboardData?.getData('text') || '')).slice(0, boite.max); boite.montrer(); } });

  window.addEventListener('input', e => {       // un calendrier ou un remplissage automatique agit par script
    const champ = cible(e).closest?.(TEXTE);
    if (!champ || !(e.isTrusted || champ === document.activeElement)) return;
    if (declencheur?.champ === champ && (champ.value || '')) declencheur.saisi = champ.value;
    if (declencheur?.champ !== champ) declencheur = { el: champ, libelle: libelle(champ), champ, saisi: champ.value };
    relire(champ);
  }, true);
  window.addEventListener('change', e => {        // un choix fait par un calendrier n'est pas toujours « trusted »
    const el = cible(e);
    if (!boite) photographier();       // avant que l'application réagisse à ce choix
    if (el.matches?.('select')) {
      const sel = selecteur(el), lib = libelle(el), texte = court([...el.selectedOptions].map(o => o.label || o.text).join(', '));
      const noter = nom => envoyer({ geste: 'select_option', sel, nom, libelle: lib, exemple: texte, resume: T("choose {0}", nom),
        choix: [...el.options].filter(o => !o.disabled && (o.value || o.index > 0)).map(o => court(o.label || o.text)).filter(Boolean) }, el);
      const d = connue(el, 'champ');
      if (d) return void noter(d.nom);
      demander(el, T('You chose "{0}"{1}. Name of this data?', court(texte, 40), dans(el)), suggerer(lib, el), sel, nom => { ranger(el, 'champ', nom, lib); noter(nom); });
    } else if (el.matches?.('input[type=file]')) {
      const sel = selecteur(el), lib = libelle(el), texte = [...el.files].map(f => f.name).join(', ');
      if (!texte) return;
      const noter = nom => envoyer({ geste: 'set_input_files', sel, nom, libelle: lib, exemple: texte, resume: T("attach {0}", nom) }, el);
      const d = connue(el, 'champ');
      if (d) return void noter(d.nom);
      const visible = el.getClientRects().length ? el : el.labels?.[0] || declencheur?.el || document.body;
      demander(visible, T('Attachment "{0}". Name of this data?', court(texte, 40)), suggerer(lib, el), sel, nom => { ranger(el, 'champ', nom, lib); noter(nom); });
    } else if (el.matches?.(TEXTE)) {
      relire(el);
      if (el.value && !el.readOnly) nommer_champ(el);
    }
  }, true);

  // ---------- barre ----------
  function dessiner() {
    if (window !== top || !document.documentElement) return;
    if (!barre) {
      barre = creer('div', POLICE + 'position:fixed;z-index:2147483646;margin:0;cursor:grab;user-select:none;touch-action:none;max-width:95vw;background:#fff;border:2px solid #b3261e;border-radius:6px;padding:7px 10px;box-shadow:0 2px 10px #0003;');
      barre.setAttribute('data-cintest', 'barre');
      barre.texte = creer('span', POLICE + 'cursor:grab;display:inline-block;vertical-align:middle;width:300px;margin-right:10px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;'); barre.liste = creer('div', POLICE + 'display:none;padding-bottom:6px;max-width:700px;');
      const bouton = (t, f) => { const b = creer('button', BOUTON, t); b.addEventListener('cintest', f); return b; };
      barre.donnees = bouton(T('Data'), () => { barre.liste.style.display = barre.liste.style.display === 'none' ? 'block' : 'none'; dessiner(); });
      const poignee = creer('span', POLICE + 'cursor:grab;font-weight:600;margin-right:10px;', '✥ ' + T("Move"));
      poignee.title = T("Hold the mouse button and drag the bar where you want");
      barre.append(barre.liste, poignee, barre.texte, barre.donnees,
        bouton(T("Check an element"), () => { fermer(true); mode_verifier(true); dessiner(); }),
        bouton(T("Finish"), () => { fermer(true); photographier(); barre.texte.textContent = T("Saving…"); window.__cintest_fin(); }));
    }
    const h = hote();
    if (barre.parentNode !== h) { h.append(barre); devant(barre); if (boite?.cadre.isConnected) { boite.cadre.hidePopover?.(); devant(boite.cadre); } }
    barre.texte.textContent = verifie ? T("Click the element to check (or Esc)") : '● ' + T("Recording {0}", etat.page) + (dernier ? ` : ${court(dernier, 60)}` : '');
    barre.texte.title = barre.texte.textContent;
    barre.donnees.textContent = T("Data ({0})", etat.donnees.length);
    barre.liste.replaceChildren(creer('div', POLICE + 'display:block;font-size:12px;color:#5b616b;', etat.donnees.length ? T("Click a name to change it.") : T("No data yet.")),
      ...etat.donnees.map(d => { const b = creer('button', BOUTON + 'margin-top:4px;', d.nom); b.title = d.libelle || '';
        b.addEventListener('cintest', () => { demander(b, T('New name for "{0}"?', d.nom), d.nom, '', nom => { window.__cintest_renommer(d.nom, nom); d.nom = nom; dessiner(); }); boite.renomme = d; boite.montrer(); }); return b; }));
    replacer();
  }
  // « Voulez-vous supprimer ? » : la réponse de la personne est notée avec l'action qui a ouvert la fenêtre.
  const confirmer = window.confirm;
  window.confirm = function (...a) {
    const id = dernier_geste, r = confirmer.apply(window, a);
    if (id) window.__cintest_geste({ geste: 'dialogue', id, reponse: r ? 'yes' : 'no', t: performance.timeOrigin + performance.now() });
    return r;
  };
  window.__cintest_etat().then(x => { const ici = etat.donnees; x.position = etat.position || x.position; retrouver(x.memoire); etat = x; for (const d of ici) if (!etat.donnees.some(y => y.nom === d.nom)) etat.donnees.push(d); dessiner(); });
  setInterval(() => { if (!barre?.isConnected || barre.parentNode !== hote()) dessiner(); }, 500);
})();
