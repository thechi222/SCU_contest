# CPU 流程驗證任務(README §1.2 的 sum):不需要 GPU、CUDA 或模型權重
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY workers/sum_worker.py /opt/relay/sum_worker.py
USER 1000:1000
ENTRYPOINT ["python3", "/opt/relay/sum_worker.py"]
