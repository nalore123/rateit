import os
import random
import time
from concurrent.futures import ThreadPoolExecutor

import requests
from pymongo import MongoClient

ADRESA = os.environ["APP_URL"]
baza = MongoClient(os.environ["MONGO_URI"])["rateit"]

# film koji se ocjenjuje, broj korisnika, koliko ih salje u isto vrijeme i broj ponavljanja
FILM = 1
KORISNIKA = 100
ISTOVREMENO = 30
KRUGOVA = 20

# svi testni podaci pocinju s test_, pa ih na kraju lako obrisemo
SAMO_TEST = {"$regex": "^test_"}


def obrisi_recenzije():
    baza["recenzije"].delete_many({"korisnik": SAMO_TEST})


def registriraj(ime):
    # Session cuva kolacic, pa korisnik ostaje prijavljen
    s = requests.Session()
    s.post(f"{ADRESA}/registracija", data={"ime": ime, "lozinka": "test1234"}, allow_redirects=False)
    return s


def ocijeni(s):
    odgovor = s.post(
        f"{ADRESA}/film/{FILM}/recenzija", data={"ocjena": random.randint(1, 10)}, allow_redirects=False
    )
    # uspjeh je preusmjeravanje natrag na film
    return odgovor.status_code == 302 and odgovor.headers["Location"] == f"/film/{FILM}"


def stvarno_stanje():
    # prosjek i broj izracunati izravno iz svih recenzija
    ocjene = [r["ocjena"] for r in baza["recenzije"].find({"film_id": FILM}, {"ocjena": 1})]
    return round(sum(ocjene) / len(ocjene), 2), len(ocjene)


def spremljeno_stanje():
    film = baza["filmovi"].find_one({"_id": FILM})
    return film["prosjek"], film["broj_ocjena"]

def pricekaj_prosjek(stvarno):
    #u asinkronom nacinu prosjek racuna worker s malim zakasnjenjem, pa ga cekamo najvise 10 sekundi
    pocetak = time.perf_counter()
    while spremljeno_stanje() != stvarno and time.perf_counter() - pocetak < 10:
        time.sleep(0.1)
    return spremljeno_stanje(), time.perf_counter() - pocetak


obrisi_recenzije()
baza["korisnici"].delete_many({"_id": SAMO_TEST})
pocetni_prosjek, pocetni_broj = stvarno_stanje()

try:
    korisnici = [registriraj(f"test_{i}") for i in range(KORISNIKA)]

    with ThreadPoolExecutor(ISTOVREMENO) as radnici:
        print(f"TEST 1: {KORISNIKA} korisnika ocjenjuje isti film, {KRUGOVA} krugova")
        neuspjeli = izgubljene = pogresan_prosjek = 0
        najdulje_cekanje = 0
        for krug in range(1, KRUGOVA + 1):
            obrisi_recenzije()
            rezultati = list(radnici.map(ocijeni, korisnici))
            neuspjeli += rezultati.count(False)
            stvarno = stvarno_stanje()
            spremljeno, cekanje = pricekaj_prosjek(stvarno)
            najdulje_cekanje = max(najdulje_cekanje, cekanje)
            izgubljene += pocetni_broj + rezultati.count(True) - stvarno[1]
            if stvarno != spremljeno:
                pogresan_prosjek += 1
                print(f"  krug {krug}: stvarno {stvarno}, spremljeno {spremljeno}")
        print(f"  neuspjeli zahtjevi: {neuspjeli}")
        print(f"  izgubljene recenzije: {izgubljene}")
        print(f"  krugova s pogresnim prosjekom: {pogresan_prosjek} od {KRUGOVA}")
        print(f"  najdulje cekanje na tocan prosjek: {najdulje_cekanje:.2f} s")

        print("TEST 2: isti korisnik salje 50 ocjena za isti film")
        obrisi_recenzije()
        rezultati = list(radnici.map(ocijeni, [korisnici[0]] * 50))
        broj = baza["recenzije"].count_documents({"film_id": FILM, "korisnik": "test_0"})
        print(f"  neuspjeli zahtjevi: {rezultati.count(False)}")
        print(f"  recenzija u bazi: {broj} (ocekivano 1)")
finally:
    # vrati bazu u stanje prije testa
    obrisi_recenzije()
    baza["korisnici"].delete_many({"_id": SAMO_TEST})
    baza["filmovi"].update_one(
        {"_id": FILM}, {"$set": {"prosjek": pocetni_prosjek, "broj_ocjena": pocetni_broj}}
    )
    print("testni podaci su obrisani")