//upisuje jedan zapis, w: "majority" = upis potvrduje vecina cvorova
db.test.insertOne({ vrijeme: new Date() }, { writeConcern: { w: "majority" } })
//tko je sada glavni i koliko zapisa ima
print("glavni cvor:", db.hello().primary)
print("broj zapisa:", db.test.countDocuments())
