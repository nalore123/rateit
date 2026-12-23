import os
import random
import statistics
import time
from concurrent.futures import ThreadPoolExecutor

import requests
from pymongo import MongoClient

#adresa aplikacije dolazi iz docker-compose.yml
APP_URL = os.environ.get("APP_URL", "http://traefik")
KORISNIKA = 20
OCJENA_PO_KORISNIKU = 50


#registrira (ako vec ne postoji) i prijavljuje testnog korisnika
def prijavi(i):
    sesija = requests.Session()
    podaci = {"ime": f"mjerenje{i}", "lozinka": "mjerenje123"}
    sesija.post(f"{APP_URL}/registracija", data=podaci)
    sesija.post(f"{APP_URL}/prijava", data=podaci)
    #probna ocjena: prijavljenog korisnika aplikacija vraca na stranicu filma
    probni = sesija.post(f"{APP_URL}/film/1/recenzija", data={"ocjena": 5, "tekst": "mjerenje"}, allow_redirects=False)
    if not probni.headers.get("Location", "").endswith("/film/1"):
        raise SystemExit(f"prijava korisnika mjerenje{i} nije uspjela (odgovor {probni.status_code})")
    return sesija


#jedan korisnik salje ocjene i biljezi koliko je cekao na svaki odgovor
def posalji_ocjene(i, sesija, broj):
    #isti seed znaci iste filmove i ocjene u oba nacina rada
    rnd = random.Random(i)
    vremena, greske = [], 0
    for _ in range(broj):
        film = rnd.randint(1, 1000)
        podaci = {"ocjena": rnd.randint(1, 10), "tekst": "mjerenje"}
        pocetak = time.perf_counter()
        #allow_redirects=False: mjeri se samo spremanje, ne i ucitavanje stranice filma
        odgovor = sesija.post(f"{APP_URL}/film/{film}/recenzija", data=podaci, allow_redirects=False)
        vremena.append((time.perf_counter() - pocetak) * 1000)
        if odgovor.status_code != 302:
            greske += 1
    return vremena, greske


sesije = [prijavi(i) for i in range(KORISNIKA)]

#zagrijavanje: prve ocjene otvaraju veze prema bazi i RabbitMQ-u, pa se ne mjere
with ThreadPoolExecutor(KORISNIKA) as izvrsitelj:
    list(izvrsitelj.map(lambda i: posalji_ocjene(1000 + i, sesije[i], 5), range(KORISNIKA)))

pocetak = time.perf_counter()
with ThreadPoolExecutor(KORISNIKA) as izvrsitelj:
    rezultati = list(izvrsitelj.map(lambda i: posalji_ocjene(i, sesije[i], OCJENA_PO_KORISNIKU), range(KORISNIKA)))
trajanje = time.perf_counter() - pocetak

vremena = [v for r in rezultati for v in r[0]]
greske = sum(r[1] for r in rezultati)
postoci = statistics.quantiles(vremena, n=100)

print(f"nacin rada: ASINKRONO={os.environ.get('ASINKRONO', '?')}")
print(f"ocjena: {len(vremena)}, gresaka: {greske}")
print(f"ocjena u sekundi: {len(vremena) / trajanje:.0f}")
print(f"prosjecno vrijeme: {statistics.mean(vremena):.1f} ms")
print(f"medijan (50%): {postoci[49]:.1f} ms")
print(f"95%: {postoci[94]:.1f} ms")
print(f"99%: {postoci[98]:.1f} ms")

#vrati bazu u stanje prije mjerenja: obrisi testne recenzije i korisnike
baza = MongoClient(os.environ["MONGO_URI"])["rateit"]
SAMO_MJERENJE = {"$regex": "^mjerenje"}
filmovi = baza["recenzije"].distinct("film_id", {"korisnik": SAMO_MJERENJE})
baza["recenzije"].delete_many({"korisnik": SAMO_MJERENJE})
baza["korisnici"].delete_many({"_id": SAMO_MJERENJE})
#ponovno izracunaj prosjek filmova koje su testni korisnici ocijenili
for film_id in filmovi:
    rezultat = list(baza["recenzije"].aggregate([
        {"$match": {"film_id": film_id}},
        {"$group": {"_id": None, "prosjek": {"$avg": "$ocjena"}, "broj": {"$sum": 1}}},
    ]))
    prosjek, broj = (round(rezultat[0]["prosjek"], 2), rezultat[0]["broj"]) if rezultat and rezultat[0]["prosjek"] is not None else (0, 0)
    baza["filmovi"].update_one({"_id": film_id}, {"$set": {"prosjek": prosjek, "broj_ocjena": broj}})
print(f"testni podaci su obrisani, prosjek ponovno izracunat za {len(filmovi)} filmova")