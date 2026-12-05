FROM python:3.12-slim
WORKDIR /srv/sirius
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app app
COPY delivery_contract delivery_contract
COPY delivery_service delivery_service
COPY alembic alembic
COPY alembic.ini .
COPY scripts scripts
