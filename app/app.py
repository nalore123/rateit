import os
import re
from urllib.parse import urlencode
import socket
from datetime import datetime, timezone
import json
import pika
import time

from prometheus_client import Counter, Histogram, generate_latest, CONTENT_TYPE_LATEST
from flask import Flask, Response, abort, g, redirect, render_template, request, session
from pymongo import DESCENDING, MongoClient
from pymongo.errors import DuplicateKeyError
from werkzeug.security import check_password_hash, generate_password_hash
from pika.exceptions import AMQPError
from elasticsearch import Elasticsearch
from markupsafe import escape
from minio import Minio
from minio.error import S3Error

app = Flask(__name__)
#broj zahtjeva po adresi, metodi i statusnom kodu
ZAHTJEVI = Counter("rateit_zahtjevi", "Broj obradenih HTTP zahtjeva", ["adresa", "metoda", "status"])
#trajanje obrade zahtjeva u sekundama, rasporedeno u razrede
TRAJANJE = Histogram("rateit_trajanje_zahtjeva_sekunde", "Trajanje obrade HTTP zahtjeva", ["adresa"],
                     buckets=(0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5))
#broj spremljenih recenzija po nacinu obrade
RECENZIJE = Counter("rateit_recenzije", "Broj spremljenih recenzija", ["nacin"])


#prije svakog zahtjeva pamti se vrijeme pocetka
@app.before_request
def pocetak_mjerenja():
    g.pocetak = time.perf_counter()


#nakon svakog zahtjeva biljezi se adresa, status i trajanje
@app.after_request
def zabiljezi_zahtjev(odgovor):
    #biljezi se pravilo adrese (npr. /film/<int:film_id>), a ne stvarna adresa, da broj oznaka ostane malen
    adresa = request.url_rule.rule if request.url_rule else "nepoznata"
    #/health poziva Traefik svake dvije sekunde, a /metrics Prometheus, pa se ne broje
    if adresa not in ("/health", "/metrics") and hasattr(g, "pocetak"):
        ZAHTJEVI.labels(adresa, request.method, odgovor.status_code).inc()
        TRAJANJE.labels(adresa).observe(time.perf_counter() - g.pocetak)
    return odgovor


#adresa s koje Prometheus cita metrike
@app.route("/metrics")
def metrike():
    return generate_latest(), 200, {"Content-Type": CONTENT_TYPE_LATEST}
#tajni kljuc za potpisivanje kolacica, isti na sve tri kopije
app.secret_key = os.environ["SECRET_KEY"]

#veza s bazom, adresa dolazi iz docker-compose.yml
baza = MongoClient(os.environ["MONGO_URI"])["rateit"]

#adresa RabbitMQ-a i nacin izracuna prosjeka dolaze iz docker-compose.yml
RABBITMQ_URL = os.environ["RABBITMQ_URL"]
#1 = prosjek racuna worker u pozadini, 0 = aplikacija ga racuna odmah
ASINKRONO = os.environ.get("ASINKRONO", "1") == "1"

#veza s Elasticsearchom za pretrazivanje recenzija, adresa dolazi iz docker-compose.yml
es = Elasticsearch(os.environ["ES_URL"], request_timeout=5)

#veza s MinIO-om, u kojem se cuvaju plakati filmova
minio = Minio(
    os.environ["MINIO_ADRESA"],
    access_key=os.environ["MINIO_KORISNIK"],
    secret_key=os.environ["MINIO_LOZINKA"],
    #bez HTTPS-a, samo za razvoj
    secure=False,
)

#otvorena veza s RabbitMQ-om, jedna po procesu aplikacije
_kanal = None


def kanal():
    #veza se otvara samo prvi put ili ako je prekinuta
    global _kanal
    if _kanal is None or _kanal.is_closed:
        veza = pika.BlockingConnection(pika.URLParameters(RABBITMQ_URL))
        _kanal = veza.channel()
        #exchange salje svaku poruku u sve redove koji su na njega vezani
        _kanal.exchange_declare("recenzije", exchange_type="fanout", durable=True)
        #red iz kojeg worker uzima poruke za izracun prosjeka
        _kanal.queue_declare("prosjek", durable=True)
        _kanal.queue_bind("prosjek", "recenzije")
        #red iz kojeg se recenzije dodaju u Elasticsearch
        _kanal.queue_declare("pretraga", durable=True)
        _kanal.queue_bind("pretraga", "recenzije")
        #RabbitMQ potvrduje svaku poruku, pa znamo da je stvarno primljena
        _kanal.confirm_delivery()
    return _kanal


def objavi(poruka):
    #ako je veza u medjuvremenu prekinuta, pokusaj jos jednom s novom
    global _kanal
    for pokusaj in range(2):
        try:
            kanal().basic_publish(
                exchange="recenzije",
                routing_key="",
                body=json.dumps(poruka),
                #delivery_mode=2: poruka se sprema na disk i prezivi ponovno pokretanje
                properties=pika.BasicProperties(delivery_mode=2, content_type="application/json"),
            )
            return
        #AMQPError su greske RabbitMQ-a, a OSError mrezne greske, npr. kad se ime rabbitmq ne moze pronaci
        except (AMQPError, OSError):
            _kanal = None
    raise RuntimeError("RabbitMQ nije dostupan")


#koliko filmova prikazujemo na jednoj stranici
PO_STRANICI = 20


#popis filmova, najbolje ocijenjeni prvi, uz filtriranje po nazivu, zanru, godini i prosjeku
@app.get("/")
def popis():
    #broj stranice dolazi iz adrese, npr. /?stranica=2
    stranica = max(1, request.args.get("stranica", 1, type=int))
    #vrijednosti filtara dolaze iz obrasca na stranici, prazno polje znaci bez filtra
    naziv = request.args.get("naziv", "").strip()
    zanr = request.args.get("zanr", "")
    godina_od = request.args.get("od", type=int)
    godina_do = request.args.get("do", type=int)
    min_prosjek = request.args.get("min", type=float)

    #uvjeti se dodaju samo za popunjena polja
    uvjeti = {}
    if naziv:
        #re.escape: znakovi poput ( ili * traze se kao obicni znakovi
        uvjeti["naziv"] = {"$regex": re.escape(naziv), "$options": "i"}
    if zanr:
        uvjeti["zanrovi"] = zanr
    if godina_od is not None or godina_do is not None:
        uvjeti["godina"] = {}
        if godina_od is not None:
            uvjeti["godina"]["$gte"] = godina_od
        if godina_do is not None:
            uvjeti["godina"]["$lte"] = godina_do
    if min_prosjek is not None:
        uvjeti["prosjek"] = {"$gte": min_prosjek}

    filmovi = list(
        baza["filmovi"]
        .find(uvjeti)
        .sort("prosjek", DESCENDING)
        .skip((stranica - 1) * PO_STRANICI)
        #trazimo jedan film vise, da znamo postoji li sljedeca stranica
        .limit(PO_STRANICI + 1)
    )
    #filtri se cuvaju u poveznicama na prethodnu i sljedecu stranicu
    filtri = urlencode({k: v for k, v in request.args.items() if k != "stranica" and v})
    return render_template(
        "popis.html",
        filmovi=filmovi[:PO_STRANICI],
        stranica=stranica,
        ima_sljedecu=len(filmovi) > PO_STRANICI,
        #popis svih zanrova za padajuci izbornik
        zanrovi=sorted(baza["filmovi"].distinct("zanrovi")),
        filtri=filtri,
        odabrano=request.args,
    )


#detalji jednog filma i njegovih 10 najnovijih recenzija
@app.get("/film/<int:film_id>")
def film(film_id):
    film = baza["filmovi"].find_one({"_id": film_id})
    #ako film ne postoji, vrati gresku 404
    if film is None:
        abort(404)
    recenzije = list(
        baza["recenzije"].find({"film_id": film_id}).sort("vrijeme", DESCENDING).limit(10)
    )
    #ako je korisnik prijavljen, pronadi njegovu recenziju da je moze urediti
    moja = None
    if "korisnik" in session:
        moja = baza["recenzije"].find_one({"film_id": film_id, "korisnik": session["korisnik"]})
    return render_template("film.html", film=film, recenzije=recenzije, moja=moja)


#racuna prosjek i broj ocjena iz svih recenzija filma i sprema ih uz film
def izracunaj_prosjek(film_id):
    rezultat = list(
        baza["recenzije"].aggregate([
            {"$match": {"film_id": film_id}},
            {"$group": {"_id": None, "prosjek": {"$avg": "$ocjena"}, "broj": {"$sum": 1}}},
        ])
    )
    #ako film nema recenzija, prosjek je 0
    prosjek, broj = (round(rezultat[0]["prosjek"], 2), rezultat[0]["broj"]) if rezultat else (0, 0)
    baza["filmovi"].update_one({"_id": film_id}, {"$set": {"prosjek": prosjek, "broj_ocjena": broj}})

#sinkroni nacin: prosjek i dodavanje u Elasticsearch obavljaju se prije odgovora korisniku
def obradi_odmah(poruka):
    izracunaj_prosjek(poruka["film_id"])
    try:
        es.index(index="recenzije", id=f"{poruka['film_id']}-{poruka['korisnik']}", document=poruka)
    except Exception as greska:
        #recenzija je vec spremljena u MongoDB, a indeks se moze ponovno izgraditi skriptom indeks.py
        print(f"recenzija nije dodana u Elasticsearch: {greska}", flush=True)

#plakat filma: aplikacija ga dohvaca iz MinIO-a i salje pregledniku
@app.get("/plakat/<int:film_id>")
def plakat(film_id):
    film = baza["filmovi"].find_one({"_id": film_id}, {"plakat": 1})
    if film is None or not film.get("plakat"):
        abort(404)
    try:
        odgovor = minio.get_object("plakati", film["plakat"])
        podaci = odgovor.read()
        odgovor.close()
        odgovor.release_conn()
    except (S3Error, OSError):
        #ako plakat ne postoji ili MinIO ne radi, stranica filma prikazuje se bez njega
        abort(404)
    #preglednik plakat cuva dan, pa ga ne trazi pri svakom otvaranju stranice
    return Response(podaci, mimetype="image/png", headers={"Cache-Control": "max-age=86400"})

#sprema novu recenziju ili mijenja postojecu
@app.post("/film/<int:film_id>/recenzija")
def spremi_recenziju(film_id):
    if "korisnik" not in session:
        return redirect("/prijava")
    #baza sama ne provjerava postoji li film, pa to radi aplikacija
    if baza["filmovi"].find_one({"_id": film_id}) is None:
        abort(404)
    ocjena = request.form.get("ocjena", type=int)
    if ocjena is None or not 1 <= ocjena <= 10:
        abort(400, "Ocjena mora biti cijeli broj od 1 do 10.")
    baza["recenzije"].update_one(
        {"film_id": film_id, "korisnik": session["korisnik"]},
        {"$set": {
            "ocjena": ocjena,
            #tekst nije obavezan, cuvamo najvise 1000 znakova
            "tekst": request.form.get("tekst", "").strip()[:1000],
            "vrijeme": datetime.now(timezone.utc),
        }},
        #upsert: ako recenzija ne postoji, dodaj je, inace promijeni postojecu
        upsert=True,
    )

    recenzija = baza["recenzije"].find_one({"film_id": film_id, "korisnik": session["korisnik"]})
    #poruka sadrzi cijelu recenziju, jer je treba i Elasticsearch
    poruka = {
        "film_id": film_id,
        "korisnik": recenzija["korisnik"],
        "ocjena": recenzija["ocjena"],
        "tekst": recenzija["tekst"],
        "vrijeme": recenzija["vrijeme"].isoformat(),
    }
    if ASINKRONO:
        try:
            objavi(poruka)
            RECENZIJE.labels("asinkrono").inc()
        except RuntimeError:
            #ako RabbitMQ ne radi, oba posla obavljamo odmah, da ne ostanu neobavljena
            obradi_odmah(poruka)
            RECENZIJE.labels("rezervno").inc()
    else:
        obradi_odmah(poruka)
        RECENZIJE.labels("sinkrono").inc()
    return redirect(f"/film/{film_id}")

#pretrazivanje recenzija po tekstu u Elasticsearchu
@app.get("/pretraga")
def pretraga():
    upit = request.args.get("q", "").strip()
    rezultati, ukupno, greska = [], 0, None
    if upit:
        try:
            odgovor = es.search(
                index="recenzije",
                query={"match": {"tekst": upit}},
                size=20,
                #tocan broj pogodaka i kad ih je vise od 10 000
                track_total_hits=True,
                #pronadene rijeci oznacavaju se s <em>, a encoder html pretvara HTML iz teksta recenzije u obican tekst
                highlight={"encoder": "html", "fields": {"tekst": {"number_of_fragments": 0}}},
            )
        except Exception:
            #ako Elasticsearch ne radi, ostatak aplikacije radi i dalje
            greska = "Pretraživanje trenutno nije dostupno."
        else:
            ukupno = odgovor["hits"]["total"]["value"]
            pogoci = odgovor["hits"]["hits"]
            #nazive filmova dohvacamo iz MongoDB-a jednim upitom za sve pogotke
            film_ids = list({pogodak["_source"]["film_id"] for pogodak in pogoci})
            nazivi = {f["_id"]: f["naziv"] for f in baza["filmovi"].find({"_id": {"$in": film_ids}}, {"naziv": 1})}
            for pogodak in pogoci:
                recenzija = pogodak["_source"]
                #tekst s oznacenim rijecima, a ako ga nema, obican tekst pretvoren u siguran HTML
                isticanje = pogodak.get("highlight", {}).get("tekst", [str(escape(recenzija["tekst"]))])[0]
                rezultati.append({**recenzija, "naziv": nazivi.get(recenzija["film_id"], "?"), "isticanje": isticanje})
    return render_template("pretraga.html", upit=upit, rezultati=rezultati, ukupno=ukupno, greska=greska)

#registracija novog korisnika
@app.route("/registracija", methods=["GET", "POST"])
def registracija():
    greska = None
    if request.method == "POST":
        ime = request.form.get("ime", "").strip()
        lozinka = request.form.get("lozinka", "")
        if len(ime) < 3 or len(lozinka) < 4:
            greska = "Ime mora imati barem 3 znaka, a lozinka barem 4."
        else:
            try:
                #u bazu ide samo hash, nikad prava lozinka
                baza["korisnici"].insert_one({"_id": ime, "lozinka": generate_password_hash(lozinka)})
                session["korisnik"] = ime
                return redirect("/")
            except DuplicateKeyError:
                #_id je jedinstven, pa baza odbija ime koje vec postoji
                greska = "Korisničko ime je zauzeto."
    return render_template("prijava.html", naslov="Registracija", greska=greska)


#prijava postojeceg korisnika
@app.route("/prijava", methods=["GET", "POST"])
def prijava():
    greska = None
    if request.method == "POST":
        ime = request.form.get("ime", "").strip()
        lozinka = request.form.get("lozinka", "")
        korisnik = baza["korisnici"].find_one({"_id": ime})
        #testni korisnici nemaju lozinku, pa se ne mogu prijaviti
        if korisnik and "lozinka" in korisnik and check_password_hash(korisnik["lozinka"], lozinka):
            session["korisnik"] = ime
            return redirect("/")
        greska = "Pogrešno korisničko ime ili lozinka."
    return render_template("prijava.html", naslov="Prijava", greska=greska)


#odjava brise podatke iz kolacica
@app.post("/odjava")
def odjava():
    session.clear()
    return redirect("/")


#vraca ime kontejnera, po njemu vidimo koja je kopija odgovorila
@app.get("/whoami")
def whoami():
    return socket.gethostname() + "\n"


#traefik ovo poziva svake 2 sekunde da provjeri je li kopija ziva
@app.get("/health")
def health():
    return {"status": "ok"}