#!/bin/sh
set -eu
if [ ! -f /home/onecbridge/.ssh/authorized_keys ] || [ ! -s /home/onecbridge/.ssh/authorized_keys ]; then
    echo 'Missing onec-tunnel authorized_keys file' >&2
    exit 1
fi
if [ ! -f /etc/ssh/hostkeys/ssh_host_ed25519_key ]; then
    ssh-keygen -q -t ed25519 -N '' -f /etc/ssh/hostkeys/ssh_host_ed25519_key
fi
/usr/sbin/sshd -t
exec /usr/sbin/sshd -D -e
