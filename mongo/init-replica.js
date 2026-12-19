//spaja tri cvora u grupu rs0, pokrece se samo jednom
rs.initiate({
  _id: "rs0",
  //popis cvorova: ime servisa iz docker-compose.yml i port MongoDB-a
  members: [
    { _id: 0, host: "mongo1:27017" },
    { _id: 1, host: "mongo2:27017" },
    { _id: 2, host: "mongo3:27017" }
  ]
})