FROM python:3.11-slim

WORKDIR /app
COPY analyzer /app/analyzer

ENTRYPOINT ["python3", "-m", "analyzer.cli", "--github-action"]
