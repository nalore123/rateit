# uzima gotov Linux s Pythonom
FROM python:3.12-slim
# određuje mapu u kojoj radimo
WORKDIR /app
# prvo popis biblioteka, pa njihova instalacija
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
# zatim naš kod
COPY . .
# pokreće aplikaciju: iz app.py uzmi varijablu app
CMD ["gunicorn", "--bind", "0.0.0.0:5000", "app:app"]