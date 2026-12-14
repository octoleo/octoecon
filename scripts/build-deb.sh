#!/usr/bin/env bash
# One architecture-independent package for Ubuntu Noble and Resolute.
set -euo pipefail
umask 022
export LC_ALL=C
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."

version=$(<VERSION)
[[ $version =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || { echo 'Expected MAJOR.MINOR.PATCH in VERSION' >&2; exit 1; }
SOURCE_DATE_EPOCH=${SOURCE_DATE_EPOCH:-$(git log -1 --format=%ct 2>/dev/null || echo 0)}
export SOURCE_DATE_EPOCH
[[ $SOURCE_DATE_EPOCH =~ ^[0-9]+$ ]] || { echo 'Invalid SOURCE_DATE_EPOCH' >&2; exit 1; }

mkdir -p dist
work=$(mktemp -d dist/.octoecon-XXXXXXXX)
trap 'rm -rf -- "$work"' EXIT
root=$work/package
install -Dm755 bin/octoecon "$root/usr/bin/octoecon"
install -Dm644 VERSION "$root/usr/lib/octoecon/VERSION"
install -dm755 "$root/usr/lib/octoecon/octoecon"
install -m644 octoecon/*.py "$root/usr/lib/octoecon/octoecon/"
install -Dm644 data/octoecon.service "$root/usr/lib/systemd/user/octoecon.service"
install -dm755 "$root/usr/lib/systemd/user-preset"
echo 'disable octoecon.service' > "$root/usr/lib/systemd/user-preset/50-octoecon.preset"
install -Dm644 data/octoecon.bash "$root/usr/share/bash-completion/completions/octoecon"
install -dm755 "$root/usr/share/man/man1" "$root/usr/share/doc/octoecon"
gzip -n -9 -c data/octoecon.1 > "$root/usr/share/man/man1/octoecon.1.gz"
gzip -n -9 -c README.md > "$root/usr/share/doc/octoecon/README.md.gz"
cat LICENSE packaging/LICENSE > "$root/usr/share/doc/octoecon/copyright"

install -dm755 "$root/DEBIAN"
{
    printf 'Version: %s\n' "$version"
    printf 'Installed-Size: %s\n' "$(find "$root/usr" -printf '%y %s\n' | awk '{n += ($1 == "f" ? int(($2 + 1023) / 1024) : 1)} END {print n}')"
    cat packaging/debian/control
} > "$root/DEBIAN/control"
install -m755 packaging/debian/{postinst,prerm,postrm} "$root/DEBIAN"
(cd "$root" && find usr -type f -print0 | sort -z | xargs -0 md5sum) > "$root/DEBIAN/md5sums"
find "$root" -exec touch -h -d "@$SOURCE_DATE_EPOCH" {} +
target="dist/octoecon_${version}_all.deb"
dpkg-deb --root-owner-group -Zxz -z6 --threads-max=1 --build "$root" "$work/package.deb"
mv -- "$work/package.deb" "$target"
printf '%s\n' "$target"
