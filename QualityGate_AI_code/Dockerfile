# QualityGate AI - container image for the FastAPI service.
# OCI keys are never copied into the image; .dockerignore keeps database/, processed/,
# .env, setup_oci.sh, .oci/ and __pycache__/ out.
FROM python:3.11-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
EXPOSE 8080
CMD ["python", "run_api_service.py"]
