FROM python:3.14-slim
WORKDIR /srv/vera
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 VERA_ENV=production VERA_HOST=0.0.0.0 VERA_COMPOSER=groq
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt && useradd --system --uid 10001 vera
COPY app ./app
COPY run.py ./
USER 10001
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=3s --start-period=10s --retries=3 CMD python -c "import os,urllib.request; urllib.request.urlopen('http://127.0.0.1:'+os.getenv('PORT',os.getenv('VERA_PORT','8000'))+'/v1/healthz',timeout=2).close()"
CMD ["python", "run.py"]
