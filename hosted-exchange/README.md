# Hosted Token Exchange Service

This deploys the yoraito_core.exchange module as a standalone HTTPS service.

## What it does
- Holds Yoraito's Intuit client secret
- Swaps authorization codes for tokens
- Seals tokens to the daemon's public key (P-256 ECDH + AES-256-GCM)
- Never sees ledger data
- Runs with access logs off

## Deployment
1. Set QBO_CLIENT_ID and QBO_CLIENT_SECRET environment variables
2. Deploy with docker-compose: `docker compose up -d`
3. Put behind a reverse proxy (Caddy/Nginx) for HTTPS
4. Register the redirect URI in Intuit developer portal: `https://your-domain.com/qbo/callback`

## Requirements
- Intuit developer account with app assessment completed
- HTTPS domain
- Docker + docker-compose
