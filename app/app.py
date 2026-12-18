import socket
from flask import Flask

app = Flask(__name__) #stvaranje web app

@app.get("/whoami") #kada netko otvori adresu whoami, pokreće se funkcija ispod
def whoami():
    return socket.gethostname() + "\n" #vraca ime kontejnera, kasnije se po njemu vidi koja je od tri kopije odgovorila

#traefik ovo poziva svake 2 sekunde da provjeri je li kopija ziva
@app.get("/health")
def health():
    return {"status": "ok"}