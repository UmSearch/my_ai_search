#!/bin/bash
cd /c/VSCODE/my_ai_search
for i in $(seq 1 30); do
  echo "=== attempt $i $(date +%H:%M:%S) ==="
  if DOCKER_BUILDKIT=0 docker build -t my_ai_search_backend:latest ./backend >> build_backend.log 2>&1; then
    echo "BUILD OK $(date +%H:%M:%S), recreating app container..."
    docker-compose up -d app >> build_backend.log 2>&1 && echo "APP RECREATED" || echo "APP RECREATE FAILED"
    echo "DONE"
    exit 0
  fi
  echo "attempt $i failed, retry in 90s"
  sleep 90
done
echo "GIVE UP after 30 attempts"
