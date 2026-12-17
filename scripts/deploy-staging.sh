#!/usr/bin/env bash
set -euo pipefail

usage() {
    cat <<USAGE
Usage: $(basename "$0") [-h] [-v]

Deploy the backend to the staging server: copies the latest compose file
there with infra's push-backend-compose.sh, pulls the latest production
image from GHCR, and restarts the docker compose stack over SSH. Does not
build the backend image. A server's directory holds the compose file and
the .env, never a git clone.

The database image is only rebuilt when the postgres:14 base image
has actually been updated upstream, so unchanged deploys leave every
container running untouched. If the database container does get
recreated, the app services are restarted so they drop the database
connections that recreation invalidated.

Options:
  -h, --help       Show this help message and exit
  -v, --verbose    Show Compose's full pull and restart progress. Without it
                   the deploy ends with a summary: each service's image,
                   health, and whether this deploy recreated it (a database
                   recreated here is flagged: it skipped postgres-image-update).

Environment variables:
  HOST          SSH destination: an alias from ~/.ssh/config, or user@address
                (default: staging). Whichever machine runs this script needs
                the alias defined and a key that reaches it.
  PROJECT_DIR   Remote project directory (default: /opt/backend)
  COMPOSE_FILE  Compose file to use (default: docker-compose-production.yml)
  GIT_BRANCH    Branch to take the compose file from (default: main)
  INFRA_DIR     The infra repository (default: ../../infra from this script)
USAGE
}

VERBOSE=0

while [[ $# -gt 0 ]]; do
    case "$1" in
        -h|--help)
            usage
            exit 0
            ;;
        -v|--verbose)
            VERBOSE=1
            shift
            ;;
        *)
            echo "Unknown option: $1" >&2
            usage >&2
            exit 1
            ;;
    esac
done

HOST="${HOST:-staging}"
# /opt/backend since the August 2026 move to a new staging server. The old path
# was /opt/dev.medica.im/backend, named after a host that had not been called
# dev.medica.im for years; the new server puts each deploy directory at
# /opt/<what it is>.
PROJECT_DIR="${PROJECT_DIR:-/opt/backend}"
COMPOSE_FILE="${COMPOSE_FILE:-docker-compose-production.yml}"
GIT_BRANCH="${GIT_BRANCH:-main}"

SECONDS=0

# A server holds a copy of the compose file, which a change here reaches only
# if it is copied: the pins of redis, neo4j and rabbitmq sat in this repository
# for a day without arriving. infra's script shows the difference, keeps the old
# file, and has Compose check the new one against the server's .env before it
# stays; it copies nothing that is equal, and refuses a directory that is a git
# clone.
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
INFRA_DIR="${INFRA_DIR:-$HERE/../../infra}"
push="$INFRA_DIR/scripts/push-backend-compose.sh"
if [[ ! -x "$push" ]]; then
    echo "error: $push not found; set INFRA_DIR to the infra repository" >&2
    exit 1
fi
echo "==> Copying the compose file ($GIT_BRANCH)..."
BACKEND_REPO="$HERE/.." BACKEND_DIR="$PROJECT_DIR" "$push" -y "$HOST" "$GIT_BRANCH"

# The summary at the end says what this deploy did: the host's clock, since
# containers are dated by it.
summary="$INFRA_DIR/scripts/image-versions.py"
if [[ ! -x "$summary" ]]; then
    echo "error: $summary not found; set INFRA_DIR to the infra repository" >&2
    exit 1
fi
started_at=$(ssh "$HOST" date +%s)

# Without -v, Compose's per-container progress is left out: the summary below
# shows what ran and what was recreated. Errors are still printed.
PULL_QUIET_FLAG="--quiet"
UP_PROGRESS="--progress quiet"
if [[ "$VERBOSE" -eq 1 ]]; then
    PULL_QUIET_FLAG=""
    UP_PROGRESS=""
fi

ssh "$HOST" bash -s <<EOF
set -euo pipefail
cd "$PROJECT_DIR"

echo "==> Pulling latest image..."
# Not the database: infra's postgres-image-update timer pulls that one, with a
# dump and a scan, and \`up -d\` below would recreate it on a new image unasked.
docker compose -f "$COMPOSE_FILE" $UP_PROGRESS pull --ignore-buildable $PULL_QUIET_FLAG \$(docker compose -f "$COMPOSE_FILE" config --services | grep -vx database)

echo "==> Restarting..."
docker compose -f "$COMPOSE_FILE" $UP_PROGRESS up -d

# A restarted database drops every open connection, and the app services keep
# reusing the dead pooled ones ("the connection is closed"). depends_on only
# orders startup, so restart any app service older than the database itself.
# Comparing start times catches this whoever caused it, not just this run.
db_started=\$(docker inspect backend-database-1 --format '{{.State.StartedAt}}' 2>/dev/null || true)
stale=""

for svc in django fastapi celery; do
    svc_started=\$(docker inspect "backend-\${svc}-1" --format '{{.State.StartedAt}}' 2>/dev/null || true)
    if [[ -n "\$db_started" && -n "\$svc_started" && "\$svc_started" < "\$db_started" ]]; then
        stale="\$stale \$svc"
    fi
done

if [[ -n "\$stale" ]]; then
    echo "==> Database is newer, restarting stale services:\$stale"
    docker compose -f "$COMPOSE_FILE" restart \$stale
fi
EOF

duration=$SECONDS
echo "==> Backend deployed in $((duration / 60))m $((duration % 60))s"

# Waits for every healthcheck to have run since the deploy started, then lists
# each service's image, health and whether this deploy recreated it. Fails when
# a service is not healthy, so a deploy to several hosts reports which one.
echo
echo "==> Summary"
"$summary" summary "$HOST" "$PROJECT_DIR" "$COMPOSE_FILE" --since "$started_at"
