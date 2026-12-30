#!/bin/bash
# usage: run_client.sh python outdir - client test groups side by side
cd "$(dirname "$0")"; export PYTHONDONTWRITEBYTECODE=1
# macOS has no timeout command.
command -v timeout > /dev/null || timeout() { perl -e 'alarm shift; exec @ARGV or exit 127' "$@"; }
go() { n=$1; shift; timeout 70 "$PY" -W ignore -m unittest "${@/#/test_client.}" > "$OUT/$n.txt" 2>&1; echo "$n exit $? $(grep '^Ran' "$OUT/$n.txt")"; }
PY=$1; OUT=$2; F=FtpClient.test_
go c1 ${F}tls & go c5 ${F}plain & go c2 ${F}errors_and_storage ${F}encryption_is_required & go c6 ${F}cancel ${F}rename_connection ${F}failed_edit_keeps_old Plain Unattended &
go c3 SftpClient & go c4 WebDavClient HostileServer & wait
