#!/bin/sh
set -eu
umask 077
PRESENTER_PASSWORD="$(cat /secrets/presenter/password)"
case "$PRESENTER_PASSWORD" in ''|*[!a-f0-9]*) exit 1 ;; esac
[ "${#PRESENTER_PASSWORD}" -eq 64 ]
export PRESENTER_PASSWORD
envsubst '${PRESENTER_PASSWORD}' < /etc/nginx/presentation.conf.in > /etc/nginx/conf.d/default.conf
unset PRESENTER_PASSWORD
