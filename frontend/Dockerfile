FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app/frontend

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY . .

EXPOSE 8501
CMD ["bash", "-c", "mkdir -p /logs/console && exec > >(tee -a /logs/console/frontend.log) 2>&1 && exec streamlit run main.py --server.address 0.0.0.0 --server.port 8501 --server.headless true"]
