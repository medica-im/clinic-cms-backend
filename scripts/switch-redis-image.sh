#!/usr/bin/env bash
#
# Move Redis from redis:8.12.2 to the hardened dhi.io image, one host at a
# time: staging, the sandbox (annuaire.medica.im), production.
#
# dhi.io/redis runs as uid 65532 and Redis there needs a password, so the move
# is more than a new tag. For each host this script:
#   - puts REDIS_PASSWORD in .env and drops CELERY_RESULT_BACKEND (a hardcoded
#     URL that would bypass the password), keeping the first .env as
#     .env.before-redis-switch;
#   - stops redis and gives its redis_data volume to the new uid, or Redis
#     exits with "Permission denied" on dump.rdb. The deploy scripts cannot do
#     that: they recreate redis in the same `up -d` that starts it;
#   - runs deploy-staging.sh, which ships the compose file and the backend
#     image, then checks that Redis is healthy and answers with its password.
# Once, before the first host, it also pushes the branch and builds the backend
# image if they are not already there. The one thing it cannot do is
# `docker login dhi.io` on a host: that needs credentials.
#
# A host whose redis is already healthy on the new image is skipped. One that
# is on the new image but not healthy (deployed without the volume step) is
# repaired. If anything fails, redis is left running: the old container on the
# old uid if it still exists, else whatever the compose file starts.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BACKEND_REPO="$(cd "$HERE/.." && pwd)"
DEPLOY="$HERE/deploy-staging.sh"

NEW_IMAGE="${NEW_IMAGE:-dhi.io/redis:8.12.2-alpine3.24}"
NEW_UID="${NEW_UID:-65532}"
OLD_IMAGE="${OLD_IMAGE:-redis:8.12.2}"
OLD_UID="${OLD_UID:-999}"
BACKEND_IMAGE_REPO="${BACKEND_IMAGE_REPO:-ghcr.io/medica-im/clinic-cms-backend}"
COMPOSE_FILE="${COMPOSE_FILE:-docker-compose-production.yml}"
GIT_BRANCH="${GIT_BRANCH:-main}"
DEFAULT_TARGETS=(
    "staging:/opt/backend"
    "annuaire.medica.im:/opt/backend"
    "production:/opt/backend"
)

usage() {
    cat <<USAGE
Usage: $(basename "$0") [-h] [-n] [-y] [host|number[:directory] ...]

Switch Redis to $NEW_IMAGE on the hosts named, in the order given. With
none, it lists the hosts and asks which one. Do them one at a time:
1) staging, 2) annuaire.medica.im, 3) production.

Options:
  -h, --help    Show this help message and exit
  -n, --check   Only report what is missing and what would be done
  -y, --yes     Do not ask before each step

Before it starts: \`docker login dhi.io\` on each host, and \`docker login
ghcr.io\` here if the backend image has to be built.

Environment variables:
  NEW_IMAGE     Image to move to (default: $NEW_IMAGE)
  NEW_UID       Owner the image runs as (default: $NEW_UID)
  OLD_IMAGE     Image to chown with when none runs (default: $OLD_IMAGE)
  OLD_UID       Owner the old image runs as (default: $OLD_UID)
  COMPOSE_FILE  Compose file (default: $COMPOSE_FILE)
  GIT_BRANCH    Branch the compose file comes from (default: $GIT_BRANCH)
USAGE
}

CHECK_ONLY=0
ASSUME_YES=0
TARGETS=()
while [[ $# -gt 0 ]]; do
    case "$1" in
        -h|--help) usage; exit 0 ;;
        -n|--check) CHECK_ONLY=1; shift ;;
        -y|--yes) ASSUME_YES=1; shift ;;
        -*) echo "Unknown option: $1" >&2; usage >&2; exit 1 ;;
        *) TARGETS+=("$1"); shift ;;
    esac
done
host_of() { echo "${1%%:*}"; }
dir_of() { [[ "$1" == *:* ]] && echo "${1#*:}" || echo "/opt/backend"; }

if [[ ${#TARGETS[@]} -eq 0 ]]; then
    if [[ ! -t 0 ]]; then
        echo "error: name a host or number, or run from a terminal to pick one." >&2
        usage >&2
        exit 1
    fi
    echo "Switch Redis on which host?"
    for i in "${!DEFAULT_TARGETS[@]}"; do
        printf '  %d) %s\n' "$((i + 1))" "$(host_of "${DEFAULT_TARGETS[$i]}")"
    done
    read -r -p "Number or hostname: " choice
    TARGETS=("$choice")
fi

for i in "${!TARGETS[@]}"; do
    if [[ "${TARGETS[$i]}" =~ ^[0-9]+$ ]]; then
        index=$((TARGETS[i] - 1))
        if [[ $index -lt 0 || $index -ge ${#DEFAULT_TARGETS[@]} ]]; then
            echo "error: no host numbered ${TARGETS[$i]}." >&2
            exit 1
        fi
        TARGETS[i]="${DEFAULT_TARGETS[$index]}"
    fi
done

confirm() {
    [[ $ASSUME_YES -eq 1 ]] && return 0
    if [[ ! -t 0 ]]; then
        echo "error: no terminal to confirm on; pass --yes to run unattended." >&2
        exit 1
    fi
    local reply
    read -r -p "$1 [y/N] " reply
    [[ "$reply" =~ ^[yY]([eE][sS])?$ ]]
}

[[ -x "$DEPLOY" ]] || { echo "error: $DEPLOY is missing or not executable" >&2; exit 1; }

git_repo() { git -C "$BACKEND_REPO" "$@"; }
problems=0

# The deploy scripts copy the compose file from origin, not from this checkout.
ensure_pushed() {
    echo "==> origin/$GIT_BRANCH has the new compose file?"
    git_repo fetch -q origin
    if git_repo show "origin/$GIT_BRANCH:$COMPOSE_FILE" | grep -F "$NEW_IMAGE" >/dev/null; then
        echo "  ok   origin/$GIT_BRANCH:$COMPOSE_FILE uses $NEW_IMAGE"
    elif ! git_repo show "$GIT_BRANCH:$COMPOSE_FILE" | grep -F "$NEW_IMAGE" >/dev/null; then
        echo "  FAIL $GIT_BRANCH:$COMPOSE_FILE does not use $NEW_IMAGE yet" >&2
        problems=1
    elif [[ $CHECK_ONLY -eq 1 ]]; then
        echo "  FAIL $GIT_BRANCH is not pushed (would ask to push it)" >&2
        problems=1
    else
        git_repo log --oneline "origin/$GIT_BRANCH..$GIT_BRANCH"
        if confirm "Push these commits of $GIT_BRANCH to origin?"; then
            git_repo push origin "$GIT_BRANCH"
        else
            problems=1
        fi
    fi
}

# Named as scripts/build-push-prod.sh names it: the last commit that changed
# what the image is built from.
ensure_backend_image() {
    echo "==> The backend image is on GHCR?"
    local inputs sha tag
    mapfile -t inputs < <(grep -Ev '^[[:space:]]*(#|$)' "$HERE/image-inputs")
    sha="$(git_repo rev-list -1 HEAD -- "${inputs[@]}")"
    tag="${sha:0:7}"
    if docker manifest inspect "$BACKEND_IMAGE_REPO:$tag" >/dev/null 2>&1; then
        echo "  ok   $BACKEND_IMAGE_REPO:$tag"
    elif [[ $CHECK_ONLY -eq 1 ]]; then
        echo "  FAIL $BACKEND_IMAGE_REPO:$tag not found (would ask to build and push it)" >&2
        problems=1
    elif confirm "$BACKEND_IMAGE_REPO:$tag is not on GHCR. Build and push it now?"; then
        "$HERE/build-push-prod.sh"
    else
        problems=1
    fi
}

# Prints "ok"/"FAIL" lines on stderr and KEY=value lines on stdout; fails
# when a check that cannot be fixed by the switch fails. Touches nothing but
# the local image cache.
remote_check() {
    ssh "$1" bash -s -- "$2" "$COMPOSE_FILE" "$NEW_IMAGE" <<'REMOTE'
dir=$1; compose=$2; new=$3
fail=0
good() { echo "  ok   $*" >&2; }
bad() { echo "  FAIL $*" >&2; fail=1; }

cd "$dir" 2>/dev/null || { echo "  FAIL no directory $dir" >&2; exit 1; }
[[ -f $compose ]] && good "$compose present" || bad "$compose missing"
[[ -e .git ]] && bad "$dir is a git clone: its compose file ships by git pull, not by the deploy script"
grep -q '^REDIS_PASSWORD=.' .env && good "REDIS_PASSWORD set in .env" || good "REDIS_PASSWORD will be generated"
grep -q '^CELERY_RESULT_BACKEND=' .env && good "CELERY_RESULT_BACKEND will be removed from .env"
docker pull -q "$new" >/dev/null 2>&1 && good "pulled $new" || bad "cannot pull $new: run docker login dhi.io on this host"

cid=$(docker compose -f "$compose" ps -aq redis 2>/dev/null)
if [[ -z $cid ]]; then
    bad "no redis container: start it with docker compose -f $compose up -d redis"
else
    image=$(docker inspect -f '{{.Config.Image}}' "$cid")
    running=$(docker inspect -f '{{.State.Running}}' "$cid")
    health=$(docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{end}}' "$cid")
    volume=$(docker inspect -f '{{range .Mounts}}{{if eq .Destination "/data"}}{{.Name}}{{end}}{{end}}' "$cid")
    good "redis: image $image, running=$running, health=${health:-none}"
    [[ -n $volume ]] && good "redis data volume $volume" || bad "redis has no volume at /data"
    echo "CID=$cid"
    echo "IMAGE=$image"
    echo "VOLUME=$volume"
    echo "HEALTH=$health"
    if [[ $image != "$new" && -n $volume ]]; then
        owner=$(docker run --rm -v "$volume":/data --entrypoint stat "$image" -c %u:%g /data 2>/dev/null)
        [[ -n $owner ]] && good "volume owned by $owner" || bad "cannot read the owner of $volume"
        echo "OWNER=$owner"
    fi
fi
exit $fail
REMOTE
}

declare -A CID IMAGE VOLUME OWNER HEALTH STATE

# Leaves redis running: nothing if it already is; else the old container, with
# the volume given back to the user it was written by (the old image cannot
# read files owned by the new one); else whatever the compose file starts.
recover_redis() {
    local host="$1" dir="$2"
    ssh "$host" bash -s -- "$dir" "$COMPOSE_FILE" "${CID[$host]}" "${OWNER[$host]:-$OLD_UID:$OLD_UID}" \
        "${VOLUME[$host]}" "${IMAGE[$host]}" "$NEW_IMAGE" <<'REMOTE'
cd "$1"
running=$(docker compose -f "$2" ps -q redis | xargs -r docker inspect -f '{{.State.Running}}')
if [[ $running == true ]]; then
    echo "  redis is running"
elif [[ $6 != "$7" ]] && docker inspect "$3" >/dev/null 2>&1; then
    echo "  starting the old redis again..."
    docker run --rm -v "$5":/data --entrypoint chown "$6" -R "$4" /data && docker start "$3"
else
    echo "  starting redis from the compose file..."
    docker compose -f "$2" up -d redis
fi
REMOTE
}

ensure_pushed
ensure_backend_image

for target in "${TARGETS[@]}"; do
    host="$(host_of "$target")"; dir="$(dir_of "$target")"
    echo
    echo "==> Checking $host ($dir)"
    if out=$(remote_check "$host" "$dir"); then
        while IFS='=' read -r key value; do
            case "$key" in
                CID) CID[$host]="$value" ;;
                IMAGE) IMAGE[$host]="$value" ;;
                VOLUME) VOLUME[$host]="$value" ;;
                OWNER) OWNER[$host]="$value" ;;
                HEALTH) HEALTH[$host]="$value" ;;
            esac
        done <<<"$out"
        if [[ "${IMAGE[$host]}" != "$NEW_IMAGE" ]]; then
            STATE[$host]=switch
        elif [[ "${HEALTH[$host]}" == healthy ]]; then
            STATE[$host]=finished
            echo "  skip $host already runs $NEW_IMAGE, healthy"
        else
            STATE[$host]=repair
            echo "  note $host is on $NEW_IMAGE but redis is not healthy: it will be repaired"
        fi
    else
        problems=1
    fi
done
if [[ $problems -ne 0 ]]; then
    echo >&2
    echo "error: fix the failures above; nothing was changed on any host." >&2
    exit 1
fi
if [[ $CHECK_ONLY -eq 1 ]]; then
    echo
    echo "Ready."
    exit 0
fi

for target in "${TARGETS[@]}"; do
    host="$(host_of "$target")"; dir="$(dir_of "$target")"
    [[ "${STATE[$host]}" != finished ]] || continue
    echo
    echo "======> $host (${STATE[$host]})"
    confirm "Update .env, stop redis, fix its volume and deploy on $host?" || { echo "Aborted."; exit 1; }

    helper="${IMAGE[$host]}"
    [[ "$helper" != "$NEW_IMAGE" ]] || helper="$OLD_IMAGE"

    echo "==> .env, then stopping redis and giving its volume to uid $NEW_UID..."
    if ! ssh "$host" bash -s -- "$dir" "$COMPOSE_FILE" "${VOLUME[$host]}" "$helper" "$NEW_UID" <<'REMOTE'
set -euo pipefail
cd "$1"
if ! grep -q '^REDIS_PASSWORD=.' .env || grep -q '^CELERY_RESULT_BACKEND=' .env; then
    [[ -e .env.before-redis-switch ]] || cp -p .env .env.before-redis-switch
    [[ -z $(tail -c1 .env) ]] || echo >> .env
    if ! grep -q '^REDIS_PASSWORD=.' .env; then
        sed -i '/^REDIS_PASSWORD=$/d' .env
        password=$(od -An -N32 -tx1 /dev/urandom | tr -d ' \n')
        if grep -q '^REDIS_DATABASE_ID=' .env; then
            sed -i "/^REDIS_DATABASE_ID=/a REDIS_PASSWORD=$password" .env
        else
            echo "REDIS_PASSWORD=$password" >> .env
        fi
        echo "  REDIS_PASSWORD added to .env"
    fi
    if grep -q '^CELERY_RESULT_BACKEND=' .env; then
        sed -i '/^CELERY_RESULT_BACKEND=/d' .env
        echo "  CELERY_RESULT_BACKEND removed from .env"
    fi
fi
docker compose -f "$2" stop redis
docker run --rm -v "$3":/data --entrypoint chown "$4" -R "$5:$5" /data
REMOTE
    then
        echo "error: could not prepare $host." >&2
        recover_redis "$host" "$dir"
        exit 1
    fi

    echo "==> Deploying..."
    if ! HOST="$host" PROJECT_DIR="$dir" COMPOSE_FILE="$COMPOSE_FILE" GIT_BRANCH="$GIT_BRANCH" "$DEPLOY"; then
        echo "error: the deploy to $host failed; making sure redis runs..." >&2
        recover_redis "$host" "$dir"
        exit 1
    fi

    echo "==> Checking redis on $host..."
    if ! ssh "$host" bash -s -- "$dir" "$COMPOSE_FILE" "$NEW_IMAGE" <<'REMOTE'
set -euo pipefail
cd "$1"
cid=$(docker compose -f "$2" ps -q redis)
for _ in $(seq 30); do
    [[ $(docker inspect -f '{{.State.Health.Status}}' "$cid") == healthy ]] && break
    sleep 2
done
status=$(docker inspect -f '{{.State.Health.Status}}' "$cid")
image=$(docker inspect -f '{{.Config.Image}}' "$cid")
echo "  image  $image"
echo "  health $status"
[[ $image == "$3" && $status == healthy ]]
docker compose -f "$2" exec -T redis redis-cli ping | grep -qx PONG
echo "  redis-cli ping with the password: PONG"
REMOTE
    then
        echo "error: redis on $host is not healthy on $NEW_IMAGE." >&2
        recover_redis "$host" "$dir"
        exit 1
    fi
done

echo
echo "Redis runs $NEW_IMAGE on: $(printf '%s ' "${TARGETS[@]}")"
