import os
import time

from elasticsearch import Elasticsearch, helpers
from pymongo import MongoClient

#adrese baze i Elasticsearcha dolaze iz docker-compose.yml
baza = MongoClient(os.environ["MONGO_URI"])["rateit"]
es = Elasticsearch(os.environ["ES_URL"])
INDEKS = "recenzije"

#isti opis polja kao u indeksiranje/indeksiraj.py
POLJA = {
    "properties": {
        "film_id": {"type": "integer"},
        "korisnik": {"type": "keyword"},
        "ocjena": {"type": "integer"},
        "tekst": {"type": "text", "analyzer": "english"},
        "vrijeme": {"type": "date"},
    }
}

#indeks je izveden iz MongoDB-a, pa se brise i gradi ispocetka
es.indices.delete(index=INDEKS, ignore_unavailable=True)
es.indices.create(index=INDEKS, mappings=POLJA)


#svaka recenzija iz MongoDB-a postaje jedan dokument u indeksu
def dokumenti():
    for recenzija in baza["recenzije"].find({}, {"_id": 0}):
        yield {
            "_index": INDEKS,
            #isti id kao u workeru, pa kasnija izmjena recenzije zamjenjuje ovaj dokument
            "_id": f"{recenzija['film_id']}-{recenzija['korisnik']}",
            "_source": {
                "film_id": recenzija["film_id"],
                "korisnik": recenzija["korisnik"],
                "ocjena": recenzija["ocjena"],
                "tekst": recenzija.get("tekst", ""),
                "vrijeme": recenzija["vrijeme"].isoformat(),
            },
        }


pocetak = time.perf_counter()
#bulk salje dokumente u skupinama od 2000, umjesto jedan po jedan
uspjelo, greske = helpers.bulk(es, dokumenti(), chunk_size=2000, raise_on_error=False)
#refresh: novi dokumenti odmah postaju vidljivi pretrazivanju
es.indices.refresh(index=INDEKS)
trajanje = time.perf_counter() - pocetak

print(f"dodano u indeks: {uspjelo}, gresaka: {len(greske)}, trajanje: {trajanje:.1f} s")
print(f"recenzija u MongoDB-u: {baza['recenzije'].count_documents({})}")
print(f"dokumenata u Elasticsearchu: {es.count(index=INDEKS)['count']}")