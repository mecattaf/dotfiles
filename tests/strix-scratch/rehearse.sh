#!/usr/bin/env bash
# Rehearse the Strix reinstall in a VM, with the exact closure and the exact
# disko script that would go to the machine. Run it on the Strix:
#
#   rehearse.sh install TOPLEVEL DISKO_SCRIPT   empty disk, disko, seed, nixos-install
#   rehearse.sh boot                            boot that disk; stays in the foreground
#   kill "$(cat /tmp/refresh-strix-disk-vm/pid)"   end it
#
# The installer is the kernel and initrd that nixos-anywhere would kexec into.
# Then rehearse-check.sh from the NAS, whose key the closure trusts. The guest
# has no way out (restrict=on): it runs the real configuration, addresses
# included, and must not reach the real NAS. Not through runtime-test: its user
# namespace makes ssh reject /etc/ssh/ssh_config, and nothing here touches
# /run/user.
set -euo pipefail
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
dir=${REHEARSAL_DIR:-/tmp/refresh-strix-disk-vm}
mkdir -p "$dir"
cd "$dir"

image=https://github.com/nix-community/nixos-images/releases/download/nixos-26.11/nixos-kexec-installer-noninteractive-x86_64-linux.tar.gz

tools() {
  [ -f key ] || ssh-keygen -q -t ed25519 -N "" -C rehearsal -f key
  nixpkgs=$(nix eval --raw --impure --expr "(builtins.getFlake \"path:$here/../..\").inputs.nixpkgs.outPath")
  nix build -o tools --impure --expr "with import $nixpkgs { };
    linkFarm \"strix-rehearsal-tools\" { qemu = qemu_kvm; ovmf = OVMF.fd; inherit nixos-anywhere cpio; }"
  [ -d kexec ] || curl -sSfL "$image" | tar xz
  # What kexec/run appends to the initrd: our key, the running machine's
  # /etc/ssh/ssh_host_*, its machine-id and its network (none here). Without a
  # host key the installer's initrd stops in emergency mode (seen here twice).
  # The Strix keeps its keys in /persist/etc/ssh, so before a real kexec:
  #   sudo cp /persist/etc/ssh/ssh_host_* /etc/ssh/
  rm -rf seed
  mkdir -p seed/ssh
  cp key.pub seed/ssh/authorized_keys
  ssh-keygen -q -t ed25519 -N "" -C installer -f seed/ssh/ssh_host_ed25519_key
  for f in addrs routes-v4 routes-v6; do echo '[]' > "seed/$f.json"; done
  tr -d - < /proc/sys/kernel/random/uuid > seed/machine-id
  cp kexec/initrd initrd
  chmod u+w initrd
  (cd seed && find . | ../tools/cpio/bin/cpio -o -H newc -R 0:0 | gzip -9) >> initrd
  cmdline=$(sed -n 's/^init="\(.*\)"$/init=\1/p; s/^kernelParams="\(.*\)"$/\1/p' kexec/run | tr '\n' ' ')
}

# The NIC sits behind a root port on a second host bridge, so that it gets
# PCI bus 191 and the name enp191s0, as on the board.
machine() { # NETDEV_OPTIONS [QEMU ARGS...]
  local net=$1
  shift
  tools/qemu/bin/qemu-system-x86_64 -machine q35,accel=kvm -cpu host -smp 12 -m 24G \
    -drive "if=pflash,format=raw,readonly=on,file=tools/ovmf/FV/OVMF_CODE.fd" \
    -drive "if=pflash,format=raw,file=vars.fd" \
    -drive "if=none,id=nvme,format=raw,discard=unmap,file=disk.raw" \
    -device nvme,serial=25140U804698,drive=nvme,bus=pcie.0 \
    -device pxb-pcie,id=pxb,bus_nr=190,bus=pcie.0 \
    -device pcie-root-port,id=rp,bus=pxb,chassis=9,slot=0,hotplug=off \
    -netdev "user,id=net,restrict=on,$net" \
    -device virtio-net-pci,bus=rp,netdev=net,romfile= \
    -device virtio-rng-pci,bus=pcie.0 -display none -vga none -device VGA,bus=pcie.0 \
    -pidfile "$dir/pid" -monitor "unix:$dir/monitor,server,nowait" "$@"
}

case "${1:-}" in
install)
  toplevel=$(realpath "$2") disko=$(realpath "$3")
  tools
  rm -rf disk.raw vars.fd extra
  truncate -s 1000204886016 disk.raw
  install -m 0644 tools/ovmf/FV/OVMF_VARS.fd vars.fd

  # The files the main session brings to the real machine, with dummy content.
  mkdir -p extra/persist/etc/{ssh,impermanence}
  chmod 0755 extra extra/persist extra/persist/etc extra/persist/etc/ssh
  chmod 0700 extra/persist/etc/impermanence
  tr -d - < /proc/sys/kernel/random/uuid > extra/persist/etc/machine-id
  ssh-keygen -q -t ed25519 -N "" -C rehearsal -f extra/persist/etc/ssh/ssh_host_ed25519_key
  ssh-keygen -q -t rsa -b 4096 -N "" -C rehearsal -f extra/persist/etc/ssh/ssh_host_rsa_key
  (umask 077 && echo '$6$rehearsal$notapassword' > extra/persist/etc/impermanence/tom.hash)

  machine "hostfwd=tcp:127.0.0.1:2298-:22" -no-reboot \
    -kernel kexec/bzImage -initrd initrd -append "$cmdline" \
    -serial "file:$dir/install-console.log" &
  qemu=$!
  trap 'kill $qemu 2>/dev/null || true' EXIT
  opts=(-i "$dir/key" -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o LogLevel=ERROR)
  for _ in $(seq 120); do
    ssh "${opts[@]}" -p 2298 -o ConnectTimeout=2 root@127.0.0.1 true 2>/dev/null && break
    kill -0 "$qemu"
    sleep 1
  done
  # The virtual disk gets the by-id name of the real one, so the disko script
  # runs unchanged.
  ssh "${opts[@]}" -p 2298 root@127.0.0.1 'uname -r; ip -br link
    ln -s ../../nvme0n1 /dev/disk/by-id/nvme-WD_BLACK_SN7100_1TB_25140U804698
    ls -l /dev/disk/by-id/'
  tools/nixos-anywhere/bin/nixos-anywhere --phases disko,install \
    --store-paths "$disko" "$toplevel" --extra-files "$dir/extra" \
    -i "$dir/key" --ssh-port 2298 root@127.0.0.1
  ssh "${opts[@]}" -p 2298 root@127.0.0.1 \
    'findmnt -R /mnt; ls -la /mnt/persist /mnt/persist/etc; umount -R /mnt; sync; poweroff' || true
  wait "$qemu"
  ;;
boot)
  machine "net=10.42.0.0/24,host=10.42.0.3,dns=10.42.0.4,hostfwd=tcp:127.0.0.1:2299-10.42.0.2:22" \
    -serial "file:$dir/boot-console.log"
  ;;
*)
  sed -n '2,17s/^# \{0,1\}//p' "$0"
  exit 2
  ;;
esac
