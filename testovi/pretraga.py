import os
import statistics
import time

from elasticsearch import Elasticsearch
from pymongo import MongoClient

#adrese baze i Elasticsearcha dolaze iz docker-compose.yml
baza = MongoClient(os.environ["MONGO_URI"])["rateit"]
es = Elasticsearch(os.environ["ES_URL"])

#rijeci koje se traze u tekstu recenzija i koliko se puta svaki upit ponavlja
RIJECI = ["touching", "boring", "soundtrack", "predictable", "unforgettable"]
PONAVLJANJA = 20

#tekstualni indeks u MongoDB-u, za usporedbu s Elasticsearchom
pocetak = time.perf_counter()
baza["recenzije"].create_index([("tekst", "text")], default_language="english", name="tekst_text")
print(f"tekstualni indeks u MongoDB-u spreman za {time.perf_counter() - pocetak:.1f} s")


#MongoDB bez indeksa: regularni izraz mora pregledati tekst svake recenzije
def mongo_regex(rijec):
    upit = {"tekst": {"$regex": rijec, "$options": "i"}}
    broj = baza["recenzije"].count_documents(upit)
    list(baza["recenzije"].find(upit).limit(10))
    return broj


#MongoDB s tekstualnim indeksom
def mongo_text(rijec):
    upit = {"$text": {"$search": rijec}}
    broj = baza["recenzije"].count_documents(upit)
    list(
        baza["recenzije"]
        .find(upit, {"score": {"$meta": "textScore"}})
        .sort([("score", {"$meta": "textScore"})])
        .limit(10)
    )
    return broj


#Elasticsearch: ukupan broj pogodaka i 10 najrelevantnijih recenzija
def elasticsearch(rijec):
    odgovor = es.search(index="recenzije", query={"match": {"tekst": rijec}}, size=10, track_total_hits=True)
    return odgovor["hits"]["total"]["value"]


#prvo pokretanje se ne mjeri, a rezultat je medijan ponavljanja u milisekundama
def mjeri(nacin, rijec):
    broj = nacin(rijec)
    vremena = []
    for _ in range(PONAVLJANJA):
        pocetak = time.perf_counter()
        nacin(rijec)
        vremena.append((time.perf_counter() - pocetak) * 1000)
    return broj, statistics.median(vremena)


#koliko recenzija MongoDB pregleda za jedan upit
def pregledano(upit):
    return baza["recenzije"].find(upit).explain()["executionStats"]["totalDocsExamined"]


print(f"recenzija u MongoDB-u: {baza['recenzije'].count_documents({})}")
print(f"dokumenata u Elasticsearchu: {es.count(index='recenzije')['count']}")
print(f"{'rijec':<14}{'pogodaka':>10}{'regex ms':>10}{'text ms':>10}{'ES ms':>10}{'pregledano regex':>18}{'pregledano text':>17}")
for rijec in RIJECI:
    broj_r, vrijeme_r = mjeri(mongo_regex, rijec)
    broj_t, vrijeme_t = mjeri(mongo_text, rijec)
    broj_e, vrijeme_e = mjeri(elasticsearch, rijec)
    #ako se broj pogodaka razlikuje, ispisuju se sva tri
    pogodaka = str(broj_r) if broj_r == broj_t == broj_e else f"{broj_r}/{broj_t}/{broj_e}"
    p_regex = pregledano({"tekst": {"$regex": rijec, "$options": "i"}})
    p_text = pregledano({"$text": {"$search": rijec}})
    print(f"{rijec:<14}{pogodaka:>10}{vrijeme_r:>10.1f}{vrijeme_t:>10.1f}{vrijeme_e:>10.1f}{p_regex:>18}{p_text:>17}")