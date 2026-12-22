#!/bin/bash

echo "========================================================"
echo " Thinx - Human Trafficking Research Platform"
echo " (Data Science in Practice - Leiden University)"
echo "========================================================"
echo ""
echo " Documentation:"
echo "  - Quick Start: QUICK_START.md"
echo "  - Main Docs: README.md"
echo "  - All Docs: docs/README.md"
echo "  - Mock Data: Mock data/ folder"
echo ""
echo "========================================================"
echo ""

# Ali begin: Script setup: keeps a launched window open and works from the script's own folder
trap '[ -t 0 ] && [ -t 1 ] && read -r -p "Press Enter to close..." _' EXIT
cd "$(dirname "$0")" || exit 1

# Last value of a key in .env, without quotes or a carriage return
env_value() { grep -E "^$1=" .env | tail -n 1 | cut -d= -f2- | tr -d "\r\"'"; }
# Ali end: Script setup

# Check if Docker is installed
if ! command -v docker &> /dev/null; then
    echo "ERROR: Docker is not installed."
    echo "Please install Docker and try again."
    exit 1
fi

# Check if the Docker Compose plugin is installed (docker-compose v1 is retired)
if ! docker compose version &> /dev/null; then
    echo "ERROR: The Docker Compose plugin is not available."
    echo "Install Docker Engine with the compose plugin and try again."
    exit 1
fi

if [ ! -f .env ]; then
    # Ali begin: Missing .env: names the required keys and the guide that creates them
    echo "ERROR: .env is missing. Copy .env.example to .env and set SECRET_KEY,"
    echo "CONNECTION_ENCRYPTION_KEY and AGRAPH_SUPER_PASSWORD before starting"
    echo "(step 5 of thinx_deployment_Linux.md or thinx_deployment_MAC.md)."
    # Ali end: Missing .env
    exit 1
fi

# Every service belongs to a Compose profile, so a profile has to be selected or
# nothing starts at all (finding L1).
# Ali begin: Profile and keys: profile from the argument, the environment or .env; placeholder keys refused
PROFILE="${1:-${COMPOSE_PROFILES:-$(env_value COMPOSE_PROFILES)}}"
PROFILE="${PROFILE:-full}"

for key in SECRET_KEY CONNECTION_ENCRYPTION_KEY AGRAPH_SUPER_PASSWORD; do
    value="$(env_value "$key")"
    if [ -z "$value" ] || [ "${value#change-this}" != "$value" ]; then
        echo "ERROR: $key in .env is empty or still the placeholder of .env.example."
        echo "Step 5 of thinx_deployment_Linux.md or thinx_deployment_MAC.md generates it."
        exit 1
    fi
done
# Ali end: Profile and keys

echo "Docker is ready!"
echo ""
echo "Starting services with profile '$PROFILE' (this may take a few minutes on first run)..."
echo ""

# Ali begin: Start and addresses: comma-separated profiles allowed; the address is read from Caddy's published port
if ! COMPOSE_PROFILES="$PROFILE" docker compose up --build -d; then
    echo ""
    echo "ERROR: docker compose failed. See the messages above, or: docker compose logs --tail=50"
    exit 1
fi

DOMAIN="$(env_value THINX_DOMAIN)"
DOMAIN="${DOMAIN:-localhost}"
PORT="$(COMPOSE_PROFILES="$PROFILE" docker compose port caddy 443 2>/dev/null | sed 's/.*://')"
URL="https://$DOMAIN"
[ -n "$PORT" ] && [ "$PORT" != "443" ] && URL="$URL:$PORT"

echo ""
echo "Interface:  $URL"
echo "API:        $URL/api/health"
echo "Database and AI are reachable only inside Docker."
echo "The browser warns about the certificate until Caddy's local CA is trusted"
echo "(step 9 of the deployment guide)."
# Ali end: Start and addresses
echo ""
echo "First run: open the interface and register. The first account becomes the administrator."
