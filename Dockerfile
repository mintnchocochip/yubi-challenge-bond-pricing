FROM python:3.13-slim@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/app/src
WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .
# The image does not build unless every invariant and parity test passes.
RUN python -m pytest -q

CMD ["sh", "-c", "mkdir -p out && python -m bondpricer price data/sample_bonds.csv -o out/priced.csv && head -5 out/priced.csv && python -m bondpricer bench -n 5000"]
