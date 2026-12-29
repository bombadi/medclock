FROM python:3.12-slim
WORKDIR /app
RUN pip install --no-cache-dir waitress==3.0.2 && mkdir /data && chown 10001:10001 /data
COPY app.py dashboard.py backups.py /app/
# Normalise checkout modes (e.g. a restrictive host umask); never copy .env.
RUN chmod 0755 /app && chmod 0644 /app/app.py /app/dashboard.py /app/backups.py
USER 10001:10001
ENV PYTHONUNBUFFERED=1
CMD ["python", "app.py"]
