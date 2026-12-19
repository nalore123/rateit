import json
import random
from datetime import datetime, timedelta, timezone

from faker import Faker

# koliko podataka zelimo
BROJ_FILMOVA = 1000
BROJ_KORISNIKA = 2000
BROJ_RECENZIJA = 50000

# isti seed = svaki put isti podaci, pa se mjerenja mogu usporediti
Faker.seed(42)
random.seed(42)
fake = Faker("en_US")

ZANROVI = ["Action", "Comedy", "Drama", "Horror", "Romance", "Sci-Fi", "Thriller", "Animation"]
PRIDJEVI = ["Silent", "Broken", "Golden", "Hidden", "Last", "Midnight", "Lost", "Crimson", "Frozen", "Wild"]
IMENICE = ["Harbor", "Promise", "City", "Shadow", "Garden", "Signal", "River", "Empire", "Secret", "Voyage"]

# dijelovi recenzija: dobre za visoke ocjene, lose za niske
DOBRO = ["brilliant", "touching", "exciting", "beautiful", "clever", "unforgettable"]
LOSE = ["boring", "confusing", "predictable", "slow", "disappointing", "noisy"]
DIJELOVI = ["story", "acting", "soundtrack", "ending", "dialogue", "camera work", "atmosphere", "plot twist"]


def napravi_film(id_filma):
    naslov = f"The {random.choice(PRIDJEVI)} {random.choice(IMENICE)}"
    return {
        "_id": id_filma,
        "naziv": f"{naslov} of {fake.city()}",
        "godina": random.randint(1970, 2026),
        "zanrovi": random.sample(ZANROVI, random.randint(1, 3)),
        "opis": f"{fake.first_name()} ({fake.job().split(',')[0].lower()}) discovers a secret in {fake.city()}.",
        "plakat": None,
        "prosjek": 0,
        "broj_ocjena": 0,
    }


def napravi_tekst(ocjena):
    rijeci = DOBRO if ocjena >= 6 else LOSE
    a, b = random.sample(DIJELOVI, 2)
    c, d = random.sample(rijeci, 2)
    return f"The {a} was {c} and the {b} felt {d}."


def spremi(ime, podaci):
    # jedan JSON dokument po retku
    with open(f"/data/{ime}.json", "w", encoding="utf-8") as f:
        for dokument in podaci:
            f.write(json.dumps(dokument, ensure_ascii=False) + "\n")
    print(f"{ime}: {len(podaci)}")


filmovi = [napravi_film(i) for i in range(1, BROJ_FILMOVA + 1)]
korisnici = [f"korisnik{i}" for i in range(1, BROJ_KORISNIKA + 1)]

# film 1 je najpopularniji, film 2 upola manje popularan, film 3 trecinu...
popularnost = [1 / film["_id"] for film in filmovi]
# svaki film ima svoju kvalitetu, oko koje se krecu ocjene
kvaliteta = {film["_id"]: random.uniform(3, 9) for film in filmovi}

sada = datetime(2026, 12, 19, tzinfo=timezone.utc)
recenzije = {}
while len(recenzije) < BROJ_RECENZIJA:
    film = random.choices(filmovi, weights=popularnost)[0] if random.random() < 0.5 else random.choice(filmovi)
    korisnik = random.choice(korisnici)
    ocjena = min(10, max(1, round(random.gauss(kvaliteta[film["_id"]], 1.5))))
    # kljuc je par film + korisnik, pa jedan korisnik ima jednu recenziju po filmu
    recenzije[(film["_id"], korisnik)] = {
        "film_id": film["_id"],
        "korisnik": korisnik,
        "ocjena": ocjena,
        "tekst": napravi_tekst(ocjena),
        "vrijeme": (sada - timedelta(minutes=random.randint(0, 525600))).isoformat(),
    }

# izracunaj prosjek i broj ocjena za svaki film
ocjene = {film["_id"]: [] for film in filmovi}
for recenzija in recenzije.values():
    ocjene[recenzija["film_id"]].append(recenzija["ocjena"])
for film in filmovi:
    lista = ocjene[film["_id"]]
    film["broj_ocjena"] = len(lista)
    film["prosjek"] = round(sum(lista) / len(lista), 2) if lista else 0

spremi("filmovi", filmovi)
spremi("korisnici", [{"_id": k} for k in korisnici])
spremi("recenzije", list(recenzije.values()))