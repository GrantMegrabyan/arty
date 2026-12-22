#!/bin/sh
set -eu

cd "$(dirname "$0")/.."
name=arty-test-$$
folder=$(mktemp -d)
printf 'services:\n  app:\n    image: %s\n' "$name" > "$folder/compose.yml"
export COMPOSE_PROJECT_NAME="$name" COMPOSE_FILE="compose.yml:$folder/compose.yml" PORT=0
export BASE_URL=http://localhost:8080
trap 'docker compose down --volumes --rmi all --timeout 1 >/dev/null 2>&1; rm -r "$folder"' EXIT

fail() {
    echo "FAILED: $1" >&2
    docker compose logs >&2
    exit 1
}

start() {
    docker compose up -d --wait "$@"
    site=http://$(docker compose port app 8080)
    [ "$(curl -sS "$site/health")" = '{"ok":true}' ] || fail "no health"
}

owner() {
    printf 'Sam\n%s\n%s\n' "$1" "$1" | docker compose exec -T app arty owner 2>/dev/null
}

sign_in() {
    curl -sS -o /dev/null -c "$folder/cookies" -w '%{http_code}' -H "Origin: $BASE_URL" \
        --json "{\"password\": \"$1\"}" "$site/api/v1/session"
}

agent() {
    curl -sS -H "Authorization: Bearer $token" "$@"
}

documents() {
    agent "$site/api/v1/docs" | jq -r '[.docs[].id] | sort | join(" ")'
}

publish() {
    jq -n --arg title "$1" '{$title, markdown: ("Some text. " * 60000), base: 0}' |
        agent -X PUT --json @- "$site/api/v1/docs/$1" | jq -e '.version == 1'
}

docker compose build
start
[ "$(docker compose exec -T app id -u)" = 10001 ] || fail "not an ordinary user"
docker compose exec -T app sh -c '! touch /app/x' 2>/dev/null || fail "the program can be changed"

owner "an example password"
[ "$(sign_in "an example password")" = 204 ] || fail "no sign-in"
token=$(curl -sS -b "$folder/cookies" -H "Origin: $BASE_URL" --json '{"agent": "builder"}' \
    "$site/api/v1/tokens" | jq -r .token)
publish before

token=$(docker compose exec -T app arty token helper 2>/dev/null)
[ "$(agent "$site/api/v1/me" | jq -r .name)" = helper ] || fail "a token from the command line"
docker compose exec -T app arty tokens | grep -q ' helper$' || fail "the token is not listed"
docker compose exec -T app arty revoke 2
[ "$(agent -o /dev/null -w '%{http_code}' "$site/api/v1/me")" = 401 ] || fail "a revoked token works"
token=$(docker compose exec -T app arty token builder 2>/dev/null)

docker compose exec -T app arty backup /data/arty-backup.db
docker compose cp app:/data/arty-backup.db "$folder/arty-backup.db"
publish after
if docker compose exec -T app arty restore /data/arty-backup.db; then
    fail "restored under a running server"
fi

docker compose stop
[ "$(docker inspect -f '{{.State.ExitCode}}' "$(docker compose ps -aq app)")" = 0 ] ||
    fail "the stop signal did not stop the server"

docker compose run --rm -T app sh -c 'cat > /data/arty-backup.db' < "$folder/arty-backup.db"
docker compose run --rm -T app arty restore /data/arty-backup.db
start
[ "$(documents)" = before ] || fail "not what was backed up"

publish later
start --force-recreate
[ "$(documents)" = "before later" ] || fail "a new container lost documents"

owner "another example password"
[ "$(sign_in "an example password")" = 401 ] || fail "the old password still works"
[ "$(sign_in "another example password")" = 204 ] || fail "the new password does not work"
[ "$(documents)" = "before later" ] || fail "a new password stopped the agent"

echo "The image works."
