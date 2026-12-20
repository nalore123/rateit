import json
import os
from datetime import datetime

from pymongo import ASCENDING, DESCENDING, MongoClient

# adresa baze dolazi iz docker-compose.yml, navedena su sva tri cvora
klijent = MongoClient(os.environ["MONGO_URI"])
baza = klijent["rateit"]


def ucitaj(ime):
    # svaki redak datoteke je jedan JSON dokument
    with open(f"/data/{ime}.json", encoding="utf-8") as f:
        return [json.loads(redak) for redak in f]


podaci = {ime: ucitaj(ime) for ime in ["filmovi", "korisnici", "recenzije"]}

# vrijeme je u datoteci spremljeno kao tekst, a u bazi treba biti pravi datum
for recenzija in podaci["recenzije"]:
    recenzija["vrijeme"] = datetime.fromisoformat(recenzija["vrijeme"])

for ime, dokumenti in podaci.items():
    # obrisi staro, pa se skripta moze pokrenuti vise puta bez duplikata
    baza[ime].drop()
    baza[ime].insert_many(dokumenti)
    print(f"{ime}: {baza[ime].count_documents({})}")

# jedan korisnik moze imati samo jednu recenziju za isti film
baza["recenzije"].create_index([("film_id", ASCENDING), ("korisnik", ASCENDING)], unique=True)
# najnovije recenzije jednog filma
baza["recenzije"].create_index([("film_id", ASCENDING), ("vrijeme", DESCENDING)])
# najbolje ocijenjeni filmovi
baza["filmovi"].create_index([("prosjek", DESCENDING)])
# filmovi po zanru
baza["filmovi"].create_index([("zanrovi", ASCENDING)])

print("indeksi:")
for ime in podaci:
    print(f"  {ime}: {', '.join(baza[ime].index_information())}")