#!/bin/bash
cd /c/VSCODE/my_ai_search
for i in $(seq 1 30); do
  echo "=== attempt $i $(date +%H:%M:%S) ==="
  if curl -sI -m 8 https://registry.npmjs.org 2>/dev/null | head -1 | grep -q "200"; then
    echo "npm registry OK, trying pulls..."
    if docker pull node:22-alpine >> build_frontend.log 2>&1 && docker pull nginx:1.27-alpine >> build_frontend.log 2>&1; then
      if DOCKER_BUILDKIT=0 docker build -t my_ai_search_frontend:latest ./frontend >> build_frontend.log 2>&1; then
        echo "FRONTEND BUILD OK $(date +%H:%M:%S)"
        docker-compose up -d frontend >> build_frontend.log 2>&1 && echo "FRONTEND RECREATED" || echo "FRONTEND RECREATE FAILED"
        echo "DONE"
        exit 0
      fi
    fi
    echo "attempt $i failed, retry in 90s"
  else
    echo "npm registry unreachable, waiting"
  fi
  sleep 90
done
echo "GIVE UP after 30 attempts"
