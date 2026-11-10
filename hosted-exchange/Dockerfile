# Hosted token exchange service for yoraito-sync
# Deploys the yoraito_core.exchange module as a standalone service
# Build: docker build -t yoraito-exchange -f hosted-exchange/Dockerfile .

FROM python:3.11-slim

WORKDIR /app

# Install dependencies
COPY pyproject.toml .
RUN pip install --no-cache-dir uvicorn fastapi cryptography

# Copy the exchange module
COPY src/yoraito_core/exchange/ /app/exchange/
COPY src/yoraito_core/__init__.py /app/yoraito_core/__init__.py

# Environment variables (set these at deploy time)
# QBO_CLIENT_ID=your_intuit_client_id
# QBO_CLIENT_SECRET=your_intuit_client_secret
# PORT=8000

EXPOSE 8000

CMD ["python", "-m", "uvicorn", "exchange.app:app", "--host", "0.0.0.0", "--port", "8000"]
