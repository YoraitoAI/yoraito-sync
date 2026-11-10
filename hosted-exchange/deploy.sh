#!/bin/bash
# Deploy yoraito-exchange to a VPS
# Usage: ./deploy.sh <domain> <qbo_client_id> <qbo_client_secret>

set -e

DOMAIN=$1
QBO_CLIENT_ID=$2
QBO_CLIENT_SECRET=$3

if [ -z "$DOMAIN" ] || [ -z "$QBO_CLIENT_ID" ] || [ -z "$QBO_CLIENT_SECRET" ]; then
    echo "Usage: ./deploy.sh <domain> <qbo_client_id> <qbo_client_secret>"
    exit 1
fi

echo "=== Deploying yoraito-exchange to $DOMAIN ==="

# Build Docker image
docker build -t yoraito-exchange -f hosted-exchange/Dockerfile .

# Create .env file
cat > .env << ENV
QBO_CLIENT_ID=$QBO_CLIENT_ID
QBO_CLIENT_SECRET=$QBO_CLIENT_SECRET
PORT=8000
ENV

# Start with docker-compose
docker compose -f hosted-exchange/docker-compose.yml up -d

# Set up nginx
cp hosted-exchange/nginx.conf /etc/nginx/sites-available/yoraito-exchange
sed -i "s/exchange.yoraito.ai/$DOMAIN/g" /etc/nginx/sites-available/yoraito-exchange
ln -sf /etc/nginx/sites-available/yoraito-exchange /etc/nginx/sites-enabled/
nginx -t && systemctl reload nginx

# Set up SSL with Let's Encrypt
certbot --nginx -d $DOMAIN --non-interactive --agree-tos -m admin@$DOMAIN

echo "=== Deployment complete ==="
echo "Exchange service running at https://$DOMAIN"
echo "Register redirect URI in Intuit: https://$DOMAIN/qbo/callback"
