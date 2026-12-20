import os
import socket
from flask import Flask, abort, render_template, request
from pymongo import DESCENDING, MongoClient

app = Flask(__name__) #stvaranje web app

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

@app.get("/whoami") #kada netko otvori adresu whoami, pokreće se funkcija ispod
def whoami():
    return socket.gethostname() + "\n" #vraca ime kontejnera, kasnije se po njemu vidi koja je od tri kopije odgovorila

#traefik ovo poziva svake 2 sekunde da provjeri je li kopija ziva
@app.get("/health")
def health():
    return {"status": "ok"}