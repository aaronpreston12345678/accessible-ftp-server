#!/bin/bash
# usage: run.sh python outdir  - runs the independent test groups side by side
cd "$(dirname "$0")"; export PYTHONDONTWRITEBYTECODE=1
F=FtpTests.test_
# macOS has no timeout command.
command -v timeout > /dev/null || timeout() { perl -e 'alarm shift; exec @ARGV or exit 127' "$@"; }
go() { n=$1; shift; timeout 110 "$PY" -W ignore -m unittest "${@/#/test_server.}" > "$OUT/$n.txt" 2>&1; echo "$n exit $? $(grep '^Ran' "$OUT/$n.txt")"; }
PY=$1; OUT=$2
go ftp1 ${F}bad_logins & 
go ftp2 ${F}plain ${F}tls ${F}read_only ${F}cannot_escape &
go ftp3 ${F}kick ${F}kick_on_stop ${F}port_in_use_and_restart ${F}password_not_logged Robust RequireTls MaxConnections &
go sftp SftpTests &
wait
