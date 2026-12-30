#!/bin/bash
# Extracts the strings of each program into its template under locale/ and
# merges every catalog with it.
set -euo pipefail
shopt -s globstar
cd "$(dirname "$0")/.."

for program in big-recovery big-btrfs-snapshot big-free-space; do
	template=locale/$program/$program.pot
	extract() {
		xgettext --from-code=UTF-8 --add-location=file --add-comments=TRANSLATORS \
			--package-name="$program" --msgid-bugs-address=https://github.com/biglinux/big-recovery/issues \
			--join-existing --output="$template" "$@"
	}
	: >"$template"
	extract --language=Python --sort-by-file --keyword=_ --keyword=ngettext:1,2 "$program"/usr/share/**/*.py
	if [[ $program == big-btrfs-snapshot ]]; then
		extract --language=Shell --keyword --keyword=say --keyword=warn --keyword=fail --keyword=progress:2 \
			"$program/usr/bin/$program"
	fi
	extract "$program"/usr/**/*.policy.in
	extract --language=Desktop "$program"/usr/**/*.desktop.in
	[[ $program == big-recovery ]] || extract "$program"/usr/share/metainfo/*.metainfo.xml.in
	for catalog in "locale/$program"/*.po; do
		msgmerge --quiet --update --backup=none --no-fuzzy-matching --add-location=file "$catalog" "$template"
		msgattrib --no-obsolete -o "$catalog" "$catalog"
	done
done
