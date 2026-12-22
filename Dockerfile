FROM python:3.12-slim
WORKDIR /app
RUN mkdir /data && chown 10001:10001 /data
COPY web/ ./
ENV RUBINHO_DB=/data/laps.sqlite3
USER 10001:10001
CMD ["python", "-Bu", "server.py"]
