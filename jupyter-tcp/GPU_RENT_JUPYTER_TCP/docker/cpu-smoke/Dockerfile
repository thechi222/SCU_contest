FROM python:3.12-slim
WORKDIR /app
COPY health_server.py /app/health_server.py
USER 65532:65532
ENTRYPOINT ["python", "/app/health_server.py"]
