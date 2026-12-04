#!/usr/bin/env python3
"""Collecteur du marché Aion 2 pour un site statique (GitHub Pages).

Lancé toutes les 30 min par GitHub Actions (ou à la main pour un aperçu local) :
  1. lit les prix du marché sur aion2.exchange (API publique, lecture seule) ;
  2. ajoute le relevé à l'historique horaire (30 jours) relu depuis le site déjà publié ;
  3. complète les noms français manquants (titre officiel de la fiche MetaBot.GG) ;
  4. écrit le site statique complet dans --out (index.html + data/).

Bibliothèque standard uniquement (Python 3.9+).
"""
import argparse
import concurrent.futures
import html
import json
import os
import re
import shutil
import statistics
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

ICI = os.path.dirname(os.path.abspath(__file__))
RACINE = os.path.dirname(ICI)
UA = "MarcheAion2-SiteCommunautaire/2.0 (site statique de fans; relevé toutes les 30 min)"
GARDE_HEURES = 30 * 24
VERSION_DONNEES = 2
SECTIONS_FR = {}  # traduites côté page


def log(msg):
    print(time.strftime("[%H:%M:%S] ") + msg, flush=True)


def iso_maintenant():
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def heure_de(ts):
    if not ts:
        return None
    try:
        t = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    except ValueError:
        return None
    if t.tzinfo is None:
        t = t.replace(tzinfo=timezone.utc)
    return int(t.timestamp() // 3600)


# ───────────────────────── Réseau ─────────────────────────

class Hote:
    """Requêtes vers un site, espacées et avec quelques nouvelles tentatives."""

    def __init__(self, base, espacement):
        self.base = base.rstrip("/")
        self.espacement = espacement
        self.verrou = threading.Lock()
        self.derniere = 0.0

    def _attendre(self):
        with self.verrou:
            attente = self.derniere + self.espacement - time.time()
            if attente > 0:
                time.sleep(attente)
            self.derniere = time.time()

    def get(self, chemin, params=None, essais=4, brut=False, lire_jusqua=None):
        url = chemin if chemin.startswith("http") else self.base + chemin
        if params:
            url += ("&" if "?" in url else "?") + urllib.parse.urlencode({k: v for k, v in params.items() if v is not None})
        erreur = None
        for essai in range(essais):
            self._attendre()
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json, text/html;q=0.8"})
            try:
                with urllib.request.urlopen(req, timeout=40) as r:
                    if lire_jusqua:
                        morceaux, total = [], 0
                        while total < 600_000:
                            bloc = r.read(16384)
                            if not bloc:
                                break
                            morceaux.append(bloc)
                            total += len(bloc)
                            if lire_jusqua in bloc or lire_jusqua in b"".join(morceaux[-2:]):
                                break
                        return b"".join(morceaux)
                    corps = r.read()
                    return corps if brut else json.loads(corps.decode("utf-8"))
            except urllib.error.HTTPError as e:
                if e.code == 404:
                    return None
                erreur = e
                if e.code in (401, 403):
                    raise
                ra = e.headers.get("Retry-After") if e.headers else None
                pause = int(ra) if ra and ra.isdigit() else (5 * 2 ** essai if e.code in (429, 500, 502, 503, 504) else 2 ** essai)
                time.sleep(min(pause, 90))
            except (urllib.error.URLError, TimeoutError, OSError, ValueError) as e:
                erreur = e
                time.sleep(min(3 * 2 ** essai, 30))
        raise RuntimeError("%s : %s" % (url, erreur))


def lire_precedent(precedent, chemin_relatif):
    """Relit un fichier du site déjà publié (URL) ou d'un dossier local. None si absent."""
    if not precedent:
        return None
    try:
        if re.match(r"^https?://", precedent):
            url = precedent.rstrip("/") + "/" + chemin_relatif + "?v=" + str(int(time.time()))
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Cache-Control": "no-cache"})
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.loads(r.read().decode("utf-8"))
        chemin = os.path.join(precedent, *chemin_relatif.split("/"))
        if os.path.isfile(chemin):
            with open(chemin, "r", encoding="utf-8") as f:
                return json.load(f)
    except Exception as e:  # première publication, site en panne… on repart de zéro pour ce fichier
        log("précédent indisponible (%s) : %s" % (chemin_relatif, e))
    return None


# ───────────────────────── Historique horaire ─────────────────────────

class Historique:
    """items[cle] = {"p": [prix...], "l": [annonces...]}, p[i] = heure h0 + i ; None = pas de relevé."""

    def __init__(self, doc=None):
        doc = doc if isinstance(doc, dict) and doc.get("v") == VERSION_DONNEES else {}
        self.h0 = doc.get("h0")
        self.items = doc.get("items") or {}

    def _serie(self, cle, heure):
        if self.h0 is None:
            self.h0 = heure
        if heure < self.h0:
            d = self.h0 - heure
            for s in self.items.values():
                s["p"] = [None] * d + s["p"]
                s["l"] = [None] * d + s["l"]
            self.h0 = heure
        s = self.items.setdefault(cle, {"p": [], "l": []})
        besoin = heure - self.h0 + 1
        if len(s["p"]) < besoin:
            s["p"] += [None] * (besoin - len(s["p"]))
            s["l"] += [None] * (besoin - len(s["l"]))
        return s

    def mettre(self, cle, heure, prix, annonces, sans_ecraser=False):
        if prix is None or prix <= 0 or heure is None:
            return
        s = self._serie(cle, heure)
        i = heure - self.h0
        if sans_ecraser and s["p"][i] is not None:
            return
        s["p"][i] = round(prix)
        s["l"][i] = annonces

    def nb_points(self, cle):
        s = self.items.get(cle)
        return sum(1 for v in s["p"] if v is not None) if s else 0

    def couper(self, heure_actuelle):
        if self.h0 is None:
            return
        fin = heure_actuelle + 1
        for s in self.items.values():
            n = fin - self.h0
            s["p"] = (s["p"] + [None] * max(0, n - len(s["p"])))[:n]
            s["l"] = (s["l"] + [None] * max(0, n - len(s["l"])))[:n]
        debut = heure_actuelle - GARDE_HEURES + 1
        if debut > self.h0:
            d = debut - self.h0
            for s in self.items.values():
                s["p"], s["l"] = s["p"][d:], s["l"][d:]
            self.h0 = debut
        for cle in [c for c, s in self.items.items() if all(v is None for v in s["p"])]:
            del self.items[cle]

    def doc(self):
        return {"v": VERSION_DONNEES, "h0": self.h0, "items": self.items}


def mediane_7j(p):
    vals = [v for v in p[-168:] if v is not None]
    return (round(statistics.median(vals)), len(vals)) if vals else (None, 0)


def mini_courbe(p):
    """7 jours en 42 points (minimum de chaque tranche de 4 h)."""
    fin = p[-168:]
    fin = [None] * (168 - len(fin)) + fin
    out = []
    for i in range(0, 168, 4):
        vals = [v for v in fin[i:i + 4] if v is not None]
        out.append(min(vals) if vals else None)
    return out


# ───────────────────────── Noms français ─────────────────────────

def slug(nom):
    s = nom.lower().replace("'", "").replace("’", "")
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")


RE_TITRE = re.compile(rb"<title>(.*?)</title>", re.S)


def nom_fr_metabot(metabot, nom_en):
    """Nom officiel français depuis le titre de la fiche MetaBot (« Nom – Type | AION 2 »)."""
    s = slug(nom_en)
    corps = metabot.get("/fr_FR/aion-2/items/" + s, essais=2, lire_jusqua=b"</title>")
    if corps is None:
        return None, s
    m = RE_TITRE.search(corps)
    if not m:
        return None, s
    return nom_depuis_titre(html.unescape(m.group(1).decode("utf-8", "replace"))), s


def nom_depuis_titre(titre):
    """« Pierre de percée (unique) – Butin | AION 2 » ou « Aria : comment l'obtenir… | AION 2 »."""
    t = re.sub(r"\s*\|\s*AION 2\s*$", "", (titre or "").strip())
    if t == titre.strip():
        return None  # pas une fiche d'objet (page d'erreur, accueil…)
    if " – " in t:
        return t.rsplit(" – ", 1)[0].strip() or None
    m = re.match(r"^(.*) : comment\b", t)
    return m.group(1).strip() if m else None


def completer_noms(noms, a_traduire, metabot, budget, paralleles=3, secondes=480):
    """noms[cle] = {"fr", "en", "slug", "vu"}. Traduit au plus `budget` items, 3 à la fois, en `secondes` au plus."""
    maintenant = int(time.time())
    limite = time.time() + secondes
    todo = []
    for cle, en in a_traduire.items():
        e = noms.get(cle)
        if e and e.get("en") == en and (e.get("fr") or maintenant - e.get("vu", 0) < 7 * 86400):
            continue  # déjà traduit, ou introuvable il y a moins de 7 jours
        todo.append((cle, en))
    todo = todo[:budget]
    if not todo:
        return 0
    log("noms français : %d à chercher sur MetaBot.GG" % len(todo))
    trouves = 0
    bloque = threading.Event()

    def un(cle_en):
        cle, en = cle_en
        if bloque.is_set() or time.time() > limite:
            return
        try:
            fr, s = nom_fr_metabot(metabot, en)
        except urllib.error.HTTPError as e:
            if e.code in (401, 403, 429):
                bloque.set()
            return
        except Exception as e:
            log("  %s : %s" % (en, e))
            return
        noms[cle] = {"fr": fr, "en": en, "slug": s, "vu": maintenant}
        return fr

    with concurrent.futures.ThreadPoolExecutor(max_workers=paralleles) as ex:
        for res in ex.map(un, todo):
            if res:
                trouves += 1
    if bloque.is_set():
        log("MetaBot.GG refuse les requêtes pour l'instant : on réessaiera au prochain passage")
    log("noms français : %d trouvés" % trouves)
    return trouves


# ───────────────────────── Collecte d'un serveur ─────────────────────────

def lignes_du_serveur(source, sid):
    lignes, offset = [], 0
    while True:
        d = source.get("/api/items", {"server": sid, "limit": 1000, "offset": offset, "window": "24h"}) or {}
        page = d.get("items") or []
        lignes += page
        offset += len(page)
        if not page or len(page) < 1000 or offset >= (d.get("total") or 0):
            return lignes


def remplir_historique(source, sid, cle, hist):
    d = source.get("/api/items/%s/prices" % cle, {"server": sid, "range": "30d", "bucket": "1h"}) or {}
    for pt in d.get("points") or []:
        prix = pt.get("close") if pt.get("close") is not None else pt.get("low")
        hist.mettre(cle, heure_de(pt.get("ts")), prix, pt.get("listings"), sans_ecraser=True)


def collecter_serveur(source, serveur, out, precedent, budget):
    sid = serveur["server_id"]
    dossier = os.path.join(out, "data", "s", str(sid))
    os.makedirs(os.path.join(dossier, "i"), exist_ok=True)
    hist = Historique(lire_precedent(precedent, "data/s/%s/hist.json" % sid))
    lignes = lignes_du_serveur(source, sid)
    if not lignes:
        raise RuntimeError("aucun item reçu pour %s" % serveur.get("name"))
    maintenant = int(time.time() // 3600)
    capture = ""
    for r in lignes:
        if r.get("listed") and r.get("price"):
            hist.mettre(str(r["item_key"]), heure_de(r.get("captured_at")) or maintenant, r.get("price"), r.get("listings"))
            capture = max(capture, r.get("captured_at") or "")

    # Historique manquant : on le reprend sur 30 jours (en priorité les items en vente et les plus vendus).
    # La source peut être lente (plusieurs secondes par item) : on s'arrête au bout du temps alloué,
    # les passages suivants continuent là où celui-ci s'est arrêté.
    a_remplir = [r for r in lignes if hist.nb_points(str(r["item_key"])) < 24 and (r.get("listed") or r.get("last_price"))]
    a_remplir.sort(key=lambda r: (not r.get("listed"), -(r.get("units_sold") or 0)))
    if a_remplir and budget["secondes"] > 0:
        log("%s : historique à reprendre pour %d items (au plus %d min pour ce passage)"
            % (serveur.get("name"), len(a_remplir), budget["secondes"] // 60))
    debut = time.time()
    faits = 0
    for r in a_remplir:
        if time.time() - debut >= budget["secondes"]:
            log("  temps écoulé : %d items repris, %d restent pour les prochains passages" % (faits, len(a_remplir) - faits))
            break
        try:
            remplir_historique(source, sid, str(r["item_key"]), hist)
        except Exception as e:
            log("  historique %s : %s" % (r.get("item_key"), e))
        faits += 1
        if faits % 10 == 0 or faits == len(a_remplir):
            moy = (time.time() - debut) / faits
            reste = len(a_remplir) - faits
            log("  … %d / %d  (%.1f s par item, reste ~%d min)" % (faits, len(a_remplir), moy, round(reste * moy / 60)))
    budget["secondes"] = max(0, budget["secondes"] - int(time.time() - debut))
    hist.couper(maintenant)
    return hist, lignes, capture


def ecrire_serveur(out, serveur, hist, lignes, capture, noms):
    sid = serveur["server_id"]
    dossier = os.path.join(out, "data", "s", str(sid))
    items = []
    for r in lignes:
        cle = str(r["item_key"])
        cat = r.get("category") or {}
        s = hist.items.get(cle)
        med7, n7 = mediane_7j(s["p"]) if s else (None, 0)
        n = noms.get(cle) or {}
        items.append({
            "k": r["item_key"], "en": r.get("name"), "fr": n.get("fr"), "sl": n.get("slug") or (slug(r["name"]) if r.get("name") else None),
            "c": cat.get("name"), "s": cat.get("section_name"),
            "p": r.get("price") if r.get("listed") else None, "l": r.get("listings") if r.get("listed") else 0,
            "lp": r.get("last_price"), "ch": r.get("change_pct"), "us": r.get("units_sold"), "sa": r.get("sold_avg_price"),
            "t": r.get("captured_at"), "m7": med7, "n7": n7, "sp": mini_courbe(s["p"]) if s else None,
        })
        if s:
            with open(os.path.join(dossier, "i", cle + ".json"), "w", encoding="utf-8") as f:
                json.dump({"h0": hist.h0, "p": s["p"], "l": s["l"]}, f, separators=(",", ":"))
    with open(os.path.join(dossier, "items.json"), "w", encoding="utf-8") as f:
        json.dump({"v": VERSION_DONNEES, "generated_at": iso_maintenant(), "captured_at": capture or None,
                   "server": serveur, "items": items}, f, ensure_ascii=False, separators=(",", ":"))
    with open(os.path.join(dossier, "hist.json"), "w", encoding="utf-8") as f:
        json.dump(hist.doc(), f, separators=(",", ":"))
    log("%s (%s) : %d items, %d avec historique" % (serveur.get("name"), sid, len(items), len(hist.items)))


def icones(source, cles):
    try:
        d = source.get("/item-icons/index.json", essais=2) or {}
    except Exception as e:
        log("icônes indisponibles : %s" % e)
        return None
    fichiers, raretes, entrees = d.get("files") or [], d.get("rarities") or [], d.get("items") or {}
    out = {}
    for cle in cles:
        e = entrees.get(str(cle))
        if not e:
            continue
        f = fichiers[e[0]] if isinstance(fichiers, list) and e[0] < len(fichiers) else (fichiers.get(str(e[0])) if isinstance(fichiers, dict) else None)
        r = raretes[e[1]] if len(e) > 1 and isinstance(e[1], int) and e[1] < len(raretes) else {}
        if f:
            out[str(cle)] = [f, r.get("color"), r.get("name")]
    return out


# ───────────────────────── Programme ─────────────────────────

def main():
    ap = argparse.ArgumentParser(description="Collecte le marché Aion 2 et écrit le site statique.")
    ap.add_argument("--out", default="_site", help="dossier du site à écrire")
    ap.add_argument("--precedent", default=None, help="URL du site déjà publié (ou dossier local) pour relire l'historique")
    ap.add_argument("--config", default=os.path.join(ICI, "config.json"))
    ap.add_argument("--source", default="https://aion2.exchange")
    ap.add_argument("--metabot", default="https://metabot.gg")
    ap.add_argument("--rapide", action="store_true", help="aperçu local : historique limité, pas de nouveaux noms")
    a = ap.parse_args()

    with open(a.config, "r", encoding="utf-8") as f:
        config = json.load(f)
    source = Hote(a.source, float(config.get("espacement_secondes", 0.35)))
    metabot = Hote(a.metabot, 0.4)
    out = a.out
    precedent = a.precedent
    if precedent and os.path.isdir(precedent) and os.path.abspath(precedent) == os.path.abspath(out):
        # aperçu local : on relit l'ancien contenu avant d'écraser le dossier
        tmp = out.rstrip("/\\") + "_precedent"
        shutil.rmtree(tmp, ignore_errors=True)
        shutil.copytree(out, tmp)
        precedent = tmp
    shutil.rmtree(out, ignore_errors=True)
    os.makedirs(os.path.join(out, "data"), exist_ok=True)

    liste = (source.get("/api/servers") or {}).get("servers") or []
    voulus = [str(n).lower() for n in config.get("serveurs", ["Kromede"])]
    serveurs = [{k: s.get(k) for k in ("server_id", "name", "region", "region_name", "faction")}
                for s in liste if str(s.get("name", "")).lower() in voulus]
    if not serveurs:
        log("Aucun serveur trouvé parmi %s" % voulus)
        return 1

    # Noms français : dépôt (graine) + version publiée (plus complète), la plus récente l'emporte.
    noms = {}
    for doc in (lire_precedent(RACINE, "site/noms-fr.json"), lire_precedent(precedent, "data/noms-fr.json")):
        if isinstance(doc, dict):
            noms.update(doc.get("items") or {})

    minutes = 2 if a.rapide else float(config.get("reprise_historique_minutes", 15))
    budget = {"secondes": int(minutes * 60)}
    faits, a_traduire, toutes_cles = [], {}, set()
    for s in serveurs:
        try:
            hist, lignes, capture = collecter_serveur(source, s, out, precedent, budget)
        except Exception as e:
            log("ÉCHEC %s : %s" % (s.get("name"), e))
            continue
        for r in lignes:
            if r.get("name"):
                a_traduire[str(r["item_key"])] = r["name"]
            toutes_cles.add(r["item_key"])
        faits.append((s, hist, lignes, capture))
    if not faits:
        log("Aucune donnée : le site publié reste tel quel.")
        return 1

    if not a.rapide:
        completer_noms(noms, a_traduire, metabot, int(config.get("noms_max_par_passage", 250)),
                       secondes=int(float(config.get("noms_minutes", 8)) * 60))

    for s, hist, lignes, capture in faits:
        ecrire_serveur(out, s, hist, lignes, capture, noms)

    # Icônes : l'index d'aion2.exchange n'est relu qu'une fois par jour, ou quand un nouvel item apparaît.
    ic_prec = lire_precedent(precedent, "data/icones.json") or {}
    ic, ic_date, vus = ic_prec.get("i") or {}, ic_prec.get("t") or 0, set(ic_prec.get("vus") or [])
    if time.time() - ic_date > 86400 or any(k not in vus for k in toutes_cles):
        frais = icones(source, toutes_cles)
        if frais is not None:
            ic, ic_date, vus = frais, int(time.time()), set(toutes_cles)
    with open(os.path.join(out, "data", "icones.json"), "w", encoding="utf-8") as f:
        json.dump({"base": a.source.rstrip("/") + "/item-icons/", "t": ic_date, "vus": sorted(vus), "i": ic}, f, separators=(",", ":"))
    with open(os.path.join(out, "data", "noms-fr.json"), "w", encoding="utf-8") as f:
        json.dump({"source": "MetaBot.GG (https://metabot.gg)", "items": noms}, f, ensure_ascii=False, separators=(",", ":"))
    with open(os.path.join(out, "data", "index.json"), "w", encoding="utf-8") as f:
        json.dump({"v": VERSION_DONNEES, "generated_at": iso_maintenant(), "source": a.source,
                   "serveurs": [dict(s, captured_at=c or None, items=len(l)) for s, _, l, c in faits]},
                  f, ensure_ascii=False, separators=(",", ":"))
    for nom in ("index.html",):
        shutil.copy(os.path.join(RACINE, "site", nom), os.path.join(out, nom))
    with open(os.path.join(out, ".nojekyll"), "w") as f:
        f.write("")
    nb_fr = sum(1 for v in noms.values() if v.get("fr"))
    log("Site écrit dans %s (%d noms français connus)" % (out, nb_fr))
    if precedent and precedent.endswith("_precedent"):
        shutil.rmtree(precedent, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
