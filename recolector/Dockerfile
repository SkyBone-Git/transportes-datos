# Recolector de retrasos para la Raspberry. Se construye desde la raíz del repositorio:
#   docker build -t casa/transportes -f recolector/Dockerfile .
FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONIOENCODING=utf-8 PYTHONDONTWRITEBYTECODE=1
RUN pip install --no-cache-dir tzdata
WORKDIR /app
COPY preparar/__init__.py preparar/binario.py preparar/fuentes.py preparar/
COPY recolector recolector
USER 1000
CMD ["python", "-m", "recolector.recoger", "--datos", "/datos"]
