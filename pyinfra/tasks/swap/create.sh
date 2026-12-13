#!/bin/sh
set -eu

path=$1
size_mb=$2
umask 077
tmp=$(mktemp -- "$path.homelab.XXXXXX")
trap 'rm -f -- "$tmp"' EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM

# Publish only a complete swap file, and never replace an existing path.
fallocate -l "${size_mb}MiB" -- "$tmp"
mkswap "$tmp"
ln -T -- "$tmp" "$path"
