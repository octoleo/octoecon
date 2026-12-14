#!/usr/bin/env bash
# Exercise APT and a real user service on a clean, disposable Ubuntu runner.
set -Eeuo pipefail
die() { printf 'Package test: %s\n' "$*" >&2; exit 1; }
[[ $# == 1 && $EUID == 0 ]] || die "Usage: sudo $0 path/to/octoecon.deb"
[[ $(cat /proc/1/comm) == systemd ]] || die 'Use a VM booted with systemd.'
deb=$(realpath "$1")
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
version=$(<VERSION)
[[ $(dpkg-deb -f "$deb" Package) == octoecon && $(dpkg-deb -f "$deb" Version) == "$version" &&
   $(dpkg-deb -f "$deb" Architecture) == all ]] || die 'Unexpected package identity.'
[[ -z $(dpkg-query -W -f='${db:Status-Abbrev}' octoecon 2>/dev/null) ]] || die 'OctoECon is already installed.'

user=octoecon-test
home=/home/$user
[[ ! -e $home ]] && ! id "$user" >/dev/null 2>&1 || die "Test user $user already exists."
export DEBIAN_FRONTEND=noninteractive
useradd -m -s /bin/bash "$user"
uid=$(id -u "$user")
as_user() {
    runuser -u "$user" -- env HOME="$home" XDG_RUNTIME_DIR="/run/user/$uid" \
        XDG_CONFIG_HOME="$home/.config" XDG_CACHE_HOME="$home/.cache" \
        DBUS_SESSION_BUS_ADDRESS="unix:path=/run/user/$uid/bus" "$@"
}
ctl() { as_user systemctl --user "$@"; }
cleanup() {
    local rc=$?
    trap - EXIT ERR
    set +e
    cd /
    if (( rc )); then journalctl -b --no-pager "_UID=$uid" -n 60; fi
    if (( rc )); then apt-get -qy purge octoecon >/dev/null 2>&1; fi
    loginctl disable-linger "$user"
    loginctl terminate-user "$user"
    systemctl stop "user@$uid.service"
    userdel -r "$user"
    exit "$rc"
}
trap cleanup EXIT
trap 'echo "Package test failed at line $LINENO" >&2' ERR

apt-get -qy install "$deb" man-db bash-completion
[[ $(dpkg-query -W -f='${Version}' octoecon) == "$version" ]]
cd "$home"
[[ $(as_user sh -c 'command -v octoecon') == /usr/bin/octoecon ]]
[[ $(as_user octoecon --version) == "OctoECon $version" ]]
as_user octoecon --help | grep -F 'configure'
as_user env MANPAGER=cat MANWIDTH=100 man octoecon | grep -F 'configure'
as_user bash -ec 'source /usr/share/bash-completion/completions/octoecon; complete -p octoecon'

loginctl enable-linger "$user"
systemctl start "user@$uid.service"
for ((i=0; i<50; i++)); do ctl show-environment >/dev/null 2>&1 && break; sleep 0.2; done
# The runner exports its own XDG directories to systemd. Use the test account for both clients.
ctl set-environment HOME="$home" XDG_RUNTIME_DIR="/run/user/$uid" XDG_CONFIG_HOME="$home/.config" \
    XDG_CACHE_HOME="$home/.cache" XDG_STATE_HOME="$home/.local/state" DBUS_SESSION_BUS_ADDRESS="unix:path=/run/user/$uid/bus"
unit=octoecon.service
[[ $(realpath "$(ctl show -p FragmentPath --value "$unit")") == "/usr/lib/systemd/user/$unit" ]]
[[ $(ctl is-enabled "$unit" || :) == disabled && $(ctl is-active "$unit" || :) == inactive ]]

# Use the installed entrypoint both in the foreground and via the packaged unit.
as_user mkdir gateway
echo '{"common_list":[{"id":"0x15","val":"321.5 W/m2"}]}' | as_user tee gateway/get_livedata_info >/dev/null
as_user systemd-run --user --unit=ecowitt-fixture /usr/bin/python3 -m http.server \
    18561 --bind 127.0.0.1 --directory "$home/gateway"
for ((i=0; i<50; i++)); do
    curl --noproxy '*' -fs http://127.0.0.1:18561/get_livedata_info >/dev/null && break
    sleep 0.2
done
as_user octoecon configure --host 127.0.0.1 --port 18561 --interval 1 --timeout 1
as_user octoecon run --once
cache=$home/.cache/octoecon
as_user /usr/bin/python3 -c 'import json, sys
assert json.load(sys.stdin)["dashboard"]["solar"]["radiation_w_m2"] == 321.5' < "$cache/status.json"
as_user rm "$cache/status.json" "$cache/conky.txt"
as_user octoecon enable --now
ctl is-enabled --quiet "$unit"
ctl is-active --quiet "$unit"
for ((i=0; i<50; i++)); do
    [[ -s $cache/status.json && -s $cache/conky.txt ]] && break
    sleep 0.2
done
as_user grep -F 'solar_radiation_w_m2=321.5' "$cache/conky.txt"
as_user octoecon disable --now
[[ $(ctl is-enabled "$unit" || :) == disabled && $(ctl is-active "$unit" || :) == inactive ]]

as_user octoecon start
ctl is-active --quiet "$unit"
apt-get -qy remove octoecon
if ctl is-active --quiet "$unit"; then die 'Removal left the user service active.'; fi
[[ ! -e /usr/bin/octoecon && ! -e /usr/lib/octoecon ]]
[[ ! -e /usr/lib/systemd/user/$unit && ! -e /usr/lib/systemd/user-preset/50-octoecon.preset ]]
[[ ! -e /usr/share/man/man1/octoecon.1.gz && ! -e /usr/share/bash-completion/completions/octoecon ]]
apt-get -qy purge octoecon
[[ -s $home/.config/octoecon/config.json && -s $cache/status.json ]]
printf 'Package lifecycle passed for OctoECon %s.\n' "$version"
