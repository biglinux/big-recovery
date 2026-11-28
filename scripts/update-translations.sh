#!/bin/bash
# Extracts the strings into locale/big-recovery.pot, merges every catalog and
# compiles it into the install tree.
set -euo pipefail
shopt -s nullglob
cd "$(dirname "$0")/.."
domain=big-recovery
tree=big-recovery/usr/share
xgettext --language=Python --from-code=UTF-8 --add-location=file --sort-by-file \
	--keyword=_ --keyword=ngettext:1,2 --package-name="$domain" \
	--msgid-bugs-address="https://github.com/biglinux/$domain" \
	--output="locale/$domain.pot" "$tree"/big-recovery/big_recovery/*.py
# The password prompt's texts, through gettext's polkit ITS rules.
xgettext --from-code=UTF-8 --add-location=file --join-existing \
	--output="locale/$domain.pot" locale/br.com.biglinux.recovery.policy.in
for po in locale/*.po; do
	lang=${po##*/}
	lang=${lang%.po}
	msgmerge --quiet --update --backup=none --no-fuzzy-matching --add-location=file "$po" "locale/$domain.pot"
	msgattrib --no-obsolete -o "$po" "$po"
	mkdir -p "$tree/locale/$lang/LC_MESSAGES"
	msgfmt --check -o "$tree/locale/$lang/LC_MESSAGES/$domain.mo" "$po"
done

# big-btrfs-snapshot: its window and the messages of the tool itself.
snapshot=big-btrfs-snapshot
snapshot_tree=big-btrfs-snapshot/usr/share
xgettext --language=Python --from-code=UTF-8 --add-location=file --sort-by-file \
	--keyword=_ --keyword=ngettext:1,2 --add-comments=TRANSLATORS --package-name="$snapshot" \
	--output="locale/$snapshot/$snapshot.pot" "$snapshot_tree"/big-btrfs-snapshot/big_btrfs_snapshot/*.py
xgettext --language=Shell --from-code=UTF-8 --add-location=file --join-existing \
	--keyword --keyword=say --keyword=warn --keyword=fail \
	--output="locale/$snapshot/$snapshot.pot" big-btrfs-snapshot/usr/bin/big-btrfs-snapshot
for po in locale/"$snapshot"/*.po; do
	lang=${po##*/}
	lang=${lang%.po}
	msgmerge --quiet --update --backup=none --no-fuzzy-matching --add-location=file "$po" "locale/$snapshot/$snapshot.pot"
	msgattrib --no-obsolete -o "$po" "$po"
	mkdir -p "$snapshot_tree/locale/$lang/LC_MESSAGES"
	msgfmt --check -o "$snapshot_tree/locale/$lang/LC_MESSAGES/$snapshot.mo" "$po"
done

mkdir -p "$tree/polkit-1/actions"
msgfmt --xml --template=locale/br.com.biglinux.recovery.policy.in -d locale \
	-o "$tree/polkit-1/actions/br.com.biglinux.recovery.policy"
echo "updated: locale/$domain.pot, $(find locale -name '*.po' | wc -l) catalogs"
