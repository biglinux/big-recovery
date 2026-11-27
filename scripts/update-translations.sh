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
for po in locale/*.po; do
	lang=${po##*/}
	lang=${lang%.po}
	msgmerge --quiet --update --backup=none --no-fuzzy-matching --add-location=file "$po" "locale/$domain.pot"
	mkdir -p "$tree/locale/$lang/LC_MESSAGES"
	msgfmt --check -o "$tree/locale/$lang/LC_MESSAGES/$domain.mo" "$po"
done
echo "updated: locale/$domain.pot, $(find locale -name '*.po' | wc -l) catalogs"
