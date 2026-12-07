#!/bin/bash
# Extracts the strings into locale/big-recovery.pot, merges every catalog and
# compiles it into the install tree.
set -euo pipefail
shopt -s nullglob
cd "$(dirname "$0")/.."

# Merges each catalog in DIR with POT and compiles it into TREE as DOMAIN.
merge_catalogs() {
	local dir=$1 pot=$2 tree=$3 domain=$4 po lang
	for po in "$dir"/*.po; do
		lang=${po##*/}
		lang=${lang%.po}
		msgmerge --quiet --update --backup=none --no-fuzzy-matching --add-location=file "$po" "$pot"
		msgattrib --no-obsolete -o "$po" "$po"
		mkdir -p "$tree/locale/$lang/LC_MESSAGES"
		msgfmt --check -o "$tree/locale/$lang/LC_MESSAGES/$domain.mo" "$po"
	done
}

domain=big-recovery
tree=big-recovery/usr/share
xgettext --language=Python --from-code=UTF-8 --add-location=file --sort-by-file \
	--keyword=_ --keyword=ngettext:1,2 --package-name="$domain" \
	--msgid-bugs-address="https://github.com/biglinux/$domain" \
	--output="locale/$domain.pot" "$tree"/big-recovery/big_recovery/*.py
# The password prompt's texts, through gettext's polkit ITS rules, and the
# session's name on the login screen.
xgettext --from-code=UTF-8 --add-location=file --join-existing \
	--output="locale/$domain.pot" locale/br.com.biglinux.recovery.policy.in
xgettext --language=Desktop --from-code=UTF-8 --add-location=file --join-existing \
	--output="locale/$domain.pot" locale/big-recovery.desktop.in
merge_catalogs locale "locale/$domain.pot" "$tree" "$domain"

# big-btrfs-snapshot: its window and the messages of the tool itself.
snapshot=big-btrfs-snapshot
snapshot_tree=big-btrfs-snapshot/usr/share
xgettext --language=Python --from-code=UTF-8 --add-location=file --sort-by-file \
	--keyword=_ --keyword=ngettext:1,2 --add-comments=TRANSLATORS --package-name="$snapshot" \
	--output="locale/$snapshot/$snapshot.pot" "$snapshot_tree"/big-btrfs-snapshot/big_btrfs_snapshot/*.py
xgettext --language=Shell --from-code=UTF-8 --add-location=file --join-existing \
	--keyword --keyword=say --keyword=warn --keyword=fail --keyword=progress:2 \
	--output="locale/$snapshot/$snapshot.pot" big-btrfs-snapshot/usr/bin/big-btrfs-snapshot
xgettext --from-code=UTF-8 --add-location=file --join-existing \
	--output="locale/$snapshot/$snapshot.pot" "locale/$snapshot/br.com.biglinux.btrfs-snapshot.policy.in"
xgettext --language=Desktop --from-code=UTF-8 --add-location=file --join-existing \
	--output="locale/$snapshot/$snapshot.pot" "locale/$snapshot/br.com.biglinux.BtrfsSnapshot.desktop.in"
merge_catalogs "locale/$snapshot" "locale/$snapshot/$snapshot.pot" "$snapshot_tree" "$snapshot"

# big-free-space: its window, the password prompt and the menu entry.
free=big-free-space
free_tree=big-free-space/usr/share
xgettext --language=Python --from-code=UTF-8 --add-location=file --sort-by-file \
	--keyword=_ --keyword=ngettext:1,2 --add-comments=TRANSLATORS --package-name="$free" \
	--output="locale/$free/$free.pot" "$free_tree"/big-free-space/big_free_space/*.py
xgettext --from-code=UTF-8 --add-location=file --join-existing \
	--output="locale/$free/$free.pot" "locale/$free/br.com.biglinux.free-space.policy.in"
xgettext --language=Desktop --from-code=UTF-8 --add-location=file --join-existing \
	--output="locale/$free/$free.pot" "locale/$free/br.com.biglinux.FreeSpace.desktop.in"
merge_catalogs "locale/$free" "locale/$free/$free.pot" "$free_tree" "$free"

mkdir -p "$tree/polkit-1/actions" "$tree/wayland-sessions" \
	"$snapshot_tree/polkit-1/actions" "$snapshot_tree/applications" \
	"$free_tree/polkit-1/actions" "$free_tree/applications"
msgfmt --xml --template=locale/br.com.biglinux.recovery.policy.in -d locale \
	-o "$tree/polkit-1/actions/br.com.biglinux.recovery.policy"
msgfmt --desktop --template=locale/big-recovery.desktop.in -d locale \
	-o "$tree/wayland-sessions/big-recovery.desktop"
msgfmt --xml --template="locale/$snapshot/br.com.biglinux.btrfs-snapshot.policy.in" \
	-d "locale/$snapshot" -o "$snapshot_tree/polkit-1/actions/br.com.biglinux.btrfs-snapshot.policy"
msgfmt --desktop --template="locale/$snapshot/br.com.biglinux.BtrfsSnapshot.desktop.in" \
	-d "locale/$snapshot" -o "$snapshot_tree/applications/br.com.biglinux.BtrfsSnapshot.desktop"
msgfmt --xml --template="locale/$free/br.com.biglinux.free-space.policy.in" \
	-d "locale/$free" -o "$free_tree/polkit-1/actions/br.com.biglinux.free-space.policy"
msgfmt --desktop --template="locale/$free/br.com.biglinux.FreeSpace.desktop.in" \
	-d "locale/$free" -o "$free_tree/applications/br.com.biglinux.FreeSpace.desktop"
# msgfmt writes BCP 47 tags (pt-BR, zh-Hans-CN); polkit matches the locale's
# own name (pt_BR, zh_CN).
sed -i -E 's/xml:lang="([a-z]+)(-[A-Z][a-z]{3})?-([A-Z]+)"/xml:lang="\1_\3"/' \
	"$tree/polkit-1/actions/br.com.biglinux.recovery.policy" \
	"$snapshot_tree/polkit-1/actions/br.com.biglinux.btrfs-snapshot.policy" \
	"$free_tree/polkit-1/actions/br.com.biglinux.free-space.policy"
echo "updated: locale/$domain.pot, $(find locale -name '*.po' | wc -l) catalogs"
