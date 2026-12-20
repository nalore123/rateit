import os
import socket

from flask import Flask, abort, redirect, render_template, request, session
from pymongo import DESCENDING, MongoClient
from pymongo.errors import DuplicateKeyError
from werkzeug.security import check_password_hash, generate_password_hash

app = Flask(__name__)

#tajni kljuc za potpisivanje kolacica, isti na sve tri kopije
app.secret_key = os.environ["SECRET_KEY"]

#veza s bazom, adresa dolazi iz docker-compose.yml
baza = MongoClient(os.environ["MONGO_URI"])["rateit"]

#koliko filmova prikazujemo na jednoj stranici
PO_STRANICI = 20


#popis filmova, najbolje ocijenjeni prvi
@app.get("/")
def popis():
    #broj stranice dolazi iz adrese, npr. /?stranica=2
    stranica = max(1, request.args.get("stranica", 1, type=int))
    filmovi = list(
        baza["filmovi"]
        .find()
        .sort("prosjek", DESCENDING)
        .skip((stranica - 1) * PO_STRANICI)
        #trazimo jedan film vise, da znamo postoji li sljedeca stranica
        .limit(PO_STRANICI + 1)
    )
    return render_template(
        "popis.html",
        filmovi=filmovi[:PO_STRANICI],
        stranica=stranica,
        ima_sljedecu=len(filmovi) > PO_STRANICI,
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
    return render_template("film.html", film=film, recenzije=recenzije)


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