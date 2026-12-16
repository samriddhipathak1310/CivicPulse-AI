FROM python:3.11-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY requirements-mlops.txt .
RUN pip install --no-cache-dir -r requirements-mlops.txt
COPY mlops ./mlops
COPY tests ./tests
# train at build time so the image always ships a model matching its code + config
RUN python -m mlops.data_gen && python -m mlops.train --quick
EXPOSE 8000
HEALTHCHECK CMD python -c "import urllib.request as u; u.urlopen('http://localhost:8000/health')" || exit 1
CMD ["gunicorn", "-b", "0.0.0.0:8000", "mlops.serve:create_app()"]
