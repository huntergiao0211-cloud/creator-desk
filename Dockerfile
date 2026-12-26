FROM python:3.11-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt \
    && groupadd --gid 10001 erp \
    && useradd --uid 10001 --gid erp --no-create-home erp \
    && mkdir -p /data /backups \
    && chown erp:erp /data /backups \
    && chmod 700 /data /backups
COPY app ./app
COPY static ./static
COPY templates ./templates
COPY scripts ./scripts
RUN chmod 755 scripts/backup_db.sh
USER 10001:10001
EXPOSE 8000
CMD ["sh", "-c", "umask 077; exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1 --no-access-log"]

