import json
import os
import time

import pika
from pika.exceptions import AMQPConnectionError
from pymongo import MongoClient

#adrese baze i RabbitMQ-a dolaze iz docker-compose.yml
baza = MongoClient(os.environ["MONGO_URI"])["rateit"]
RABBITMQ_URL = os.environ["RABBITMQ_URL"]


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
    return prosjek, broj


#poziva se za svaku poruku iz reda
def obradi(kanal, metoda, svojstva, tijelo):
    poruka = json.loads(tijelo)
    try:
        prosjek, broj = izracunaj_prosjek(poruka["film_id"])
    except Exception as greska:
        #baza trenutno ne radi: vrati poruku u red i pokusaj kasnije
        print(f"greska za film {poruka['film_id']}: {greska}", flush=True)
        time.sleep(2)
        kanal.basic_nack(metoda.delivery_tag, requeue=True)
        return
    #potvrda tek nakon spremanja, pa se poruka ne gubi ako worker padne usred obrade
    kanal.basic_ack(metoda.delivery_tag)
    print(f"film {poruka['film_id']}: prosjek {prosjek}, broj ocjena {broj}", flush=True)


def pokreni():
    veza = pika.BlockingConnection(pika.URLParameters(RABBITMQ_URL))
    kanal = veza.channel()
    #isti exchange i red kao u aplikaciji, pa redoslijed pokretanja nije vazan
    kanal.exchange_declare("recenzije", exchange_type="fanout", durable=True)
    kanal.queue_declare("prosjek", durable=True)
    kanal.queue_bind("prosjek", "recenzije")
    #worker uzima jednu po jednu poruku
    kanal.basic_qos(prefetch_count=1)
    kanal.basic_consume("prosjek", on_message_callback=obradi)
    print("worker ceka poruke iz reda prosjek", flush=True)
    kanal.start_consuming()


#ako RabbitMQ jos nije spreman ili se veza prekine, pokusaj ponovno
while True:
    try:
        pokreni()
    except AMQPConnectionError:
        print("RabbitMQ nije dostupan, novi pokusaj za 5 sekundi", flush=True)
        time.sleep(5)

