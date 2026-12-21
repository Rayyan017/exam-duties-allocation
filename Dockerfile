FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Install the packages first, so Docker can reuse this layer when only the code changes.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Run as a normal user, and keep the database in /data (a volume in docker-compose).
RUN useradd --create-home app \
    && mkdir /data \
    && chown app:app /data
USER app

ENV SQLITE_PATH=/data/db.sqlite3
EXPOSE 8000

# Create or update the tables, then start Daphne (the ASGI server that handles WebSockets).
CMD ["sh", "-c", "python manage.py migrate --noinput && daphne -b 0.0.0.0 -p 8000 config.asgi:application"]