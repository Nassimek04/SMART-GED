#!/bin/bash
set -euo pipefail
install -o mongodb -g mongodb -m 600 /run/secrets/replica_key /tmp/replica.key
exec /usr/local/bin/docker-entrypoint.sh mongod --replSet rs0 --keyFile /tmp/replica.key --bind_ip_all
