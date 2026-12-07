FROM python:3.12-slim
WORKDIR /app
# Texterkennung fuer Fahrzeugschein-Fotos/Scans
RUN apt-get update && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-deu && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY *.py .
COPY templates templates
COPY static static
ENV KFZ_DB=/data/kfz.db
VOLUME /data
EXPOSE 8080
# Ein Worker mit mehreren Threads reicht fuer die Werkstatt (SQLite)
CMD ["gunicorn", "-w", "1", "--threads", "4", "--timeout", "300", "-b", "0.0.0.0:8080", "app:app"]
