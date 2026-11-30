# A felhős Faber képe (Opus-prompt 09). Külön Railway-szolgáltatás a Bridge mellett, NEM a Bridge folyamata.
# A Railway-szolgáltatás beállítása: Config file path = faber_felho/railway.json (az ezt a fájlt jelöli ki).
FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates \
    && rm -rf /var/lib/apt/lists/*
RUN useradd --create-home --uid 10001 faber
WORKDIR /app
COPY faber_felho/requirements.txt /tmp/faber-req.txt
RUN pip install --no-cache-dir -r /tmp/faber-req.txt
# csak amit a futtató importál — a Bridge többi kódja és adata nem kerül a képbe
COPY hopsz.py bizalom.py faber_or.py faber_github.py /app/
COPY faber_felho /app/faber_felho
USER faber
ENV PYTHONUNBUFFERED=1 FABER_MUNKA=/home/faber/munka
CMD ["python", "-m", "faber_felho", "fut"]
