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
# 12-02: az alkotmány (faber_alkotmany.py — a faber_or és a műhely importálja) és a h4 parancs-padlója (padlo.py +
# atvett/hermes_agent/approval/, a homokozo.ellenoriz() hívja); a padló fájljai a h4-ággal érkeznek (egyesítés előtt
# a kép nélkülük nem épül)
COPY hopsz.py bizalom.py faber_or.py faber_github.py faber_alkotmany.py padlo.py /app/
COPY atvett/__init__.py /app/atvett/__init__.py
COPY atvett/hermes_agent/approval /app/atvett/hermes_agent/approval
COPY faber_felho /app/faber_felho
USER faber
ENV PYTHONUNBUFFERED=1 FABER_MUNKA=/home/faber/munka
CMD ["python", "-m", "faber_felho", "fut"]
