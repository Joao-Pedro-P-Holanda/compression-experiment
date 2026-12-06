#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
BASE_IMAGE="${BASE_IMAGE:-${PROJECT_DIR}/Arch-Linux-x86_64-basic-20261101.620452.qcow2}"
RUNTIME_DIR="${PROJECT_DIR}/.vm"
RESULTS_DIR="${PROJECT_DIR}/results"
OVERLAY_IMAGE="${RUNTIME_DIR}/disk.qcow2"
PRIVATE_KEY="${RUNTIME_DIR}/id_ed25519"
VM_MEMORY="${VM_MEMORY:-2G}"
VM_CPUS="${VM_CPUS:-2}"

for command in qemu-system-x86_64 qemu-img ssh-keygen; do
  if ! command -v "${command}" >/dev/null 2>&1; then
    printf 'Required command not found: %s\n' "${command}" >&2
    exit 1
  fi
done

if [[ ! -r /dev/kvm || ! -w /dev/kvm ]]; then
  printf 'KVM is not accessible. Check that /dev/kvm exists and your user has permission to use it.\n' >&2
  exit 1
fi

if [[ ! -f "${BASE_IMAGE}" ]]; then
  printf 'Arch Linux image not found: %s\n' "${BASE_IMAGE}" >&2
  printf 'Place the base image in the project directory or set BASE_IMAGE to its path.\n' >&2
  exit 1
fi

mkdir -p -- "${RUNTIME_DIR}" "${RESULTS_DIR}"
chmod 700 "${RUNTIME_DIR}"

if [[ ! -f "${PRIVATE_KEY}" ]]; then
  ssh-keygen -q -t ed25519 -N '' -C 'compression-experiment-vm' -f "${PRIVATE_KEY}"
fi

if [[ ! -f "${OVERLAY_IMAGE}" ]]; then
  qemu-img create -q -f qcow2 -F qcow2 -b "${BASE_IMAGE}" "${OVERLAY_IMAGE}"
fi

cat <<EOF
Starting the VM with KVM.
  SSH:       ssh -i .vm/id_ed25519 -p 2222 arch@127.0.0.1
  Results:   ${RESULTS_DIR}
  Console:   press Ctrl-a, then x, to stop QEMU

On the first boot, run these commands in another terminal:
  ./bootstrap-ssh.sh
  ansible-playbook playbook.yml
EOF

qemu-system-x86_64 \
  -enable-kvm \
  -machine q35 \
  -cpu host \
  -m "${VM_MEMORY}" \
  -smp "${VM_CPUS}" \
  -drive "file=${OVERLAY_IMAGE},if=virtio,format=qcow2" \
  -netdev "user,id=net0,hostfwd=tcp:127.0.0.1:2222-:22" \
  -device virtio-net-pci,netdev=net0 \
  -virtfs "local,path=${RESULTS_DIR},mount_tag=results,security_model=none" \
  -device virtio-rng-pci \
  -nographic
