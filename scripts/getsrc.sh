#!/bin/sh
# getsrc.sh dir: the NetBSD tree the patches are against, without its history
set -e
git config --global user.name ci
git config --global user.email ci@example.invalid
git init -q "$1"
cd "$1"
git fetch -q --depth 1 https://github.com/zakinko/NetBSD-src.git "$SRC"
git checkout -q FETCH_HEAD
