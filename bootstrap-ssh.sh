#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
RUNTIME_DIR="${PROJECT_DIR}/.vm"
PRIVATE_KEY="${RUNTIME_DIR}/id_ed25519"
ASKPASS_SCRIPT="${RUNTIME_DIR}/askpass.sh"
SSH_OPTIONS=(
  -p 2222
  -o ConnectTimeout=10
  -o IdentitiesOnly=yes
  -o StrictHostKeyChecking=no
  -o UserKnownHostsFile=/dev/null
)

if [[ ! -f "${PRIVATE_KEY}" || ! -f "${PRIVATE_KEY}.pub" ]]; then
  printf 'SSH key not found. Start ./run-vm.sh first.\n' >&2
  exit 1
fi

if ssh -i "${PRIVATE_KEY}" "${SSH_OPTIONS[@]}" -o BatchMode=yes arch@127.0.0.1 true 2>/dev/null; then
  printf 'SSH key is already authorized.\n'
  exit 0
fi

cat >"${ASKPASS_SCRIPT}" <<'EOF'
#!/bin/sh
printf '%s\n' 'arch'
EOF
chmod 700 "${ASKPASS_SCRIPT}"
trap 'rm -f -- "${ASKPASS_SCRIPT}"' EXIT INT TERM

printf 'Authorizing the project SSH key with the basic image'\''s default arch/arch credentials.\n'
for attempt in {1..60}; do
  if cat "${PRIVATE_KEY}.pub" | \
    DISPLAY=:0 \
    SSH_ASKPASS="${ASKPASS_SCRIPT}" \
    SSH_ASKPASS_REQUIRE=force \
    setsid -w ssh \
      "${SSH_OPTIONS[@]}" \
      -o PreferredAuthentications=password \
      -o PubkeyAuthentication=no \
      arch@127.0.0.1 \
      'umask 077; mkdir -p ~/.ssh; cat >> ~/.ssh/authorized_keys' 2>/dev/null; then
    printf 'SSH key authorized. You can now run ansible-playbook playbook.yml.\n'
    exit 0
  fi

  if (( attempt < 60 )); then
    printf 'Waiting for the VM SSH service... (%d/60)\n' "${attempt}"
    sleep 5
  fi
done

printf 'Could not authorize the SSH key after five minutes.\n' >&2
exit 1
