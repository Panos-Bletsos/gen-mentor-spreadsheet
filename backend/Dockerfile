FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    HF_HOME=/opt/hf-cache

WORKDIR /app/backend

# CPU-only torch first, so requirements don't pull multi-GB CUDA wheels on x86_64.
RUN pip install --index-url https://download.pytorch.org/whl/cpu torch torchvision

COPY requirements.txt .
# uvicorn, PyPDF2, python-dotenv, openpyxl (needed by formulas) are used by the app but missing from requirements.txt.
RUN pip install -r requirements.txt "uvicorn[standard]" PyPDF2 python-dotenv openpyxl

# Pre-download the embedding model into HF_HOME (same path at runtime).
RUN python -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('sentence-transformers/all-mpnet-base-v2')"

COPY . .

EXPOSE 5000
# Output goes to stdout (docker compose logs) and to the console log file.
# exec keeps uvicorn as PID 1: it gets SIGTERM and its exit code is the container's.
CMD ["bash", "-c", "mkdir -p /logs/console && exec > >(tee -a /logs/console/backend.log) 2>&1 && exec uvicorn main:app --host 0.0.0.0 --port 5000"]
