import json
import os
import time

import pika
from elasticsearch import Elasticsearch
from pika.exceptions import AMQPConnectionError

#adrese Elasticsearcha i RabbitMQ-a dolaze iz docker-compose.yml
es = Elasticsearch(os.environ["ES_URL"])
RABBITMQ_URL = os.environ["RABBITMQ_URL"]
INDEKS = "recenzije"

#opis polja u indeksu: tekst se rastavlja na rijeci, ostala polja spremaju se kao vrijednosti
POLJA = {
    "properties": {
        "film_id": {"type": "integer"},
        "korisnik": {"type": "keyword"},
        "ocjena": {"type": "integer"},
        #english: rijeci se svode na osnovni oblik, npr. touching -> touch
        "tekst": {"type": "text", "analyzer": "english"},
        "vrijeme": {"type": "date"},
    }
}


def pripremi_indeks():
    #Elasticsearch se pokrece sporije od workera, pa ga cekamo
    while not es.ping():
        print("Elasticsearch nije dostupan, novi pokusaj za 5 sekundi", flush=True)
        time.sleep(5)
    #indeks se stvara samo prvi put
    if not es.indices.exists(index=INDEKS):
        es.indices.create(index=INDEKS, mappings=POLJA)
        print(f"stvoren indeks {INDEKS}", flush=True)


#poziva se za svaku poruku iz reda
def obradi(kanal, metoda, svojstva, tijelo):
    poruka = json.loads(tijelo)
    #id je par film + korisnik, pa izmijenjena recenzija zamjenjuje staru, kao u MongoDB-u
    id_recenzije = f"{poruka['film_id']}-{poruka['korisnik']}"
    try:
        es.index(index=INDEKS, id=id_recenzije, document=poruka)
    except Exception as greska:
        #Elasticsearch trenutno ne radi: vrati poruku u red i pokusaj kasnije
        print(f"greska za recenziju {id_recenzije}: {greska}", flush=True)
        time.sleep(2)
        kanal.basic_nack(metoda.delivery_tag, requeue=True)
        return
    #potvrda tek nakon spremanja u indeks
    kanal.basic_ack(metoda.delivery_tag)
    print(f"recenzija {id_recenzije} dodana u indeks", flush=True)


def pokreni():
    veza = pika.BlockingConnection(pika.URLParameters(RABBITMQ_URL))
    kanal = veza.channel()
    #isti exchange kao u aplikaciji, ali vlastiti red pretraga
    kanal.exchange_declare("recenzije", exchange_type="fanout", durable=True)
    kanal.queue_declare("pretraga", durable=True)
    kanal.queue_bind("pretraga", "recenzije")
    kanal.basic_qos(prefetch_count=1)
    kanal.basic_consume("pretraga", on_message_callback=obradi)
    print("indeksiranje ceka poruke iz reda pretraga", flush=True)
    kanal.start_consuming()


pripremi_indeks()
#ako RabbitMQ jos nije spreman ili se veza prekine, pokusaj ponovno
while True:
    try:
        pokreni()
    except AMQPConnectionError:
        print("RabbitMQ nije dostupan, novi pokusaj za 5 sekundi", flush=True)
        time.sleep(5)