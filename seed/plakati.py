import io
import os
import textwrap
import time

from minio import Minio
from PIL import Image, ImageDraw, ImageFont
from pymongo import MongoClient

#adrese baze i MinIO-a te pristupni podaci dolaze iz docker-compose.yml
baza = MongoClient(os.environ["MONGO_URI"])["rateit"]
minio = Minio(
    os.environ["MINIO_ADRESA"],
    access_key=os.environ["MINIO_KORISNIK"],
    secret_key=os.environ["MINIO_LOZINKA"],
    #bez HTTPS-a, samo za razvoj
    secure=False,
)
SPREMNIK = "plakati"

#spremnik (bucket) se stvara samo prvi put
if not minio.bucket_exists(SPREMNIK):
    minio.make_bucket(SPREMNIK)

NASLOV = ImageFont.load_default(size=30)
SITNO = ImageFont.load_default(size=20)


#izraduje jednostavan plakat: obojena pozadina, naziv, godina i zanrovi
def nacrtaj(film):
    #boja ovisi o id-u filma, pa svaki film uvijek dobije isti plakat
    boja = ((film["_id"] * 47) % 200 + 30, (film["_id"] * 91) % 200 + 30, (film["_id"] * 137) % 200 + 30)
    slika = Image.new("RGB", (300, 450), boja)
    crtanje = ImageDraw.Draw(slika)
    y = 40
    for red in textwrap.wrap(film["naziv"], width=16):
        crtanje.text((20, y), red, font=NASLOV, fill="white")
        y += 38
    crtanje.text((20, 370), str(film["godina"]), font=SITNO, fill="white")
    crtanje.text((20, 400), ", ".join(film["zanrovi"]), font=SITNO, fill="white")
    datoteka = io.BytesIO()
    slika.save(datoteka, format="PNG")
    return datoteka.getvalue()


pocetak = time.perf_counter()
ukupno_bajtova = 0
for film in baza["filmovi"].find({}, {"naziv": 1, "godina": 1, "zanrovi": 1}):
    podaci = nacrtaj(film)
    ime = f"{film['_id']}.png"
    minio.put_object(SPREMNIK, ime, io.BytesIO(podaci), length=len(podaci), content_type="image/png")
    #u bazi se cuva samo ime datoteke u spremniku, a ne sama slika
    baza["filmovi"].update_one({"_id": film["_id"]}, {"$set": {"plakat": ime}})
    ukupno_bajtova += len(podaci)

broj = sum(1 for _ in minio.list_objects(SPREMNIK))
print(f"spremljeno plakata: {broj}, ukupno {ukupno_bajtova / 1024 / 1024:.1f} MB, trajanje {time.perf_counter() - pocetak:.1f} s")