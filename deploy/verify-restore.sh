#!/usr/bin/env bash
# Only for trusted dumps from this project, on a dedicated local Docker host.
# No host volumes, network, external database credentials or published ports.
set -euo pipefail
if [[ $# != 1 || ! -f "$1" || ! -r "$1" ]]; then
  echo 'Usage: bash deploy/verify-restore.sh path/to/backup.dump' >&2
  exit 2
fi

container=$(docker run --pull=never -d --rm --network none \
  -e POSTGRES_HOST_AUTH_METHOD=trust postgres:16-alpine)
trap 'docker stop -t 5 "$container" >/dev/null' EXIT
for attempt in {1..60}; do
  # The entrypoint starts a temporary server on the Unix socket during init.
  if docker exec "$container" pg_isready -h 127.0.0.1 -U postgres >/dev/null; then
    break
  fi
  sleep 1
done
docker exec "$container" pg_isready -h 127.0.0.1 -U postgres
docker exec "$container" createdb -U postgres restored
docker exec -i "$container" pg_restore -U postgres --no-owner --no-acl \
  --single-transaction --exit-on-error -d restored < "$1"
docker exec -i "$container" psql -X -U postgres -d restored -v ON_ERROR_STOP=1 <<'SQL'
SELECT (SELECT count(*) FROM django_migrations) AS migrations,
       (SELECT count(*) FROM accounts_user) AS users,
       (SELECT count(*) FROM accounts_phoneconsent) AS consents,
       (SELECT count(*) FROM catalog_service) AS services,
       (SELECT count(*) FROM booking_booking) AS bookings;
SQL
