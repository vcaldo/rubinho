FROM python:3.12-slim
WORKDIR /app
RUN mkdir /data && chown 10001:10001 /data
COPY web/ ./web/
COPY dashboard/ ./dashboard/
COPY shared/ ./shared/
COPY tracks/ ./tracks/
ENV RUBINHO_DB=/data/laps.sqlite3
USER 10001:10001
CMD ["python", "-Bu", "-m", "web.server"]
