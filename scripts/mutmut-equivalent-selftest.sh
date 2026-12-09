#!/usr/bin/env bash
# scripts/mutmut_equivalent.py against canned `mutmut show` output: a listed
# equivalent leaves the survivor list and nothing else does, and a list or a
# show that cannot be trusted changes nothing.
#
#   bash scripts/mutmut-equivalent-selftest.sh      (seconds; KEEP=1 keeps the scratch dir)
#
# The real `mutmut show` is driven by the nightly's Survivors step; this checks
# the matching, where a wrong rule hides a real survivor every night.
set -uo pipefail
here=$(cd "$(dirname "$0")" && pwd)
script=$here/mutmut_equivalent.py
t=$(mktemp -d)
if [ "${KEEP:-0}" = 1 ]; then echo "scratch: $t"; else trap 'rm -rf "$t"' EXIT; fi
n=0
f=0
want() { # name want got
	n=$((n + 1))
	if [ "$2" = "$3" ]; then echo "ok   $1 ($3)"; else
		echo "FAIL $1: want '$2', got '$3'"
		f=$((f + 1))
	fi
}

# A `mutmut show` that prints $t/diffs/<name>, and fails for a name it has none for.
mkdir -p "$t/diffs"
cat >"$t/show" <<'SH'
#!/usr/bin/env bash
[ -f "$DIFFS/$1" ] || { echo "no mutant named $1" >&2; exit 3; }
echo "# $1: survived"
cat "$DIFFS/$1"
SH
chmod +x "$t/show"
export DIFFS=$t/diffs
mk() { # name removed-line [added-line]: a diff shaped like mutmut 3.8.1's
	{
		echo "--- src/pkg/mod.py"
		echo "+++ src/pkg/mod.py"
		echo "@@ -8,7 +8,6 @@"
		echo "         url,"
		echo "-$2"
		[ -n "${3:-}" ] && echo "+$3"
		echo "         shape=shape,"
	} >"$t/diffs/$1"
}
run() { # dir: the script on dir's equivalents file and survivors; prints its exit status
	(cd "$1" && python3 "$script" ledger.toml survivors.txt -- "$t/show") >"$1/log" 2>&1
	echo $?
}

mk pkg.mod.x_get__mutmut_15 "        timeout=DEFAULT_TIMEOUT,"
mk pkg.mod.x_get__mutmut_16 "        timeout=DEFAULT_TIMEOUT," "        timeout=None,"
mk pkg.mod.x_put__mutmut_3 "        timeout=DEFAULT_TIMEOUT,"
mk pkg.mod.x_get__mutmut_40 "        -- not a header," "        XX-- not a headerXX,"
survivors='    pkg.mod.x_get__mutmut_15: survived
    pkg.mod.x_get__mutmut_16: survived
    pkg.mod.x_put__mutmut_3: survived
    pkg.mod.x_get__mutmut_40: survived
    pkg.mod.x_get__mutmut_7: timeout
    pkg.mod.x_get__mutmut_8: not checked
'
ledger="[[mutant]]
function = \"pkg.mod.x_get\"
diff = '''
-        timeout=DEFAULT_TIMEOUT,
'''
why = \"equals the callee's default\"

[[mutant]]
function = \"pkg.mod.x_get\"
diff = '''
-        -- not a header,
+        XX-- not a headerXX,
'''
why = \"the text is never read\"

[[mutant]]
function = \"pkg.mod.x_gone\"
diff = '''
-    return 1
'''
why = \"was equivalent before a refactor\"
"
fresh() { # a scratch dir holding the default survivors and equivalents file
	local d
	d=$(mktemp -d "$t/case.XXXX")
	printf '%s' "$survivors" >"$d/survivors.txt"
	printf '%s' "$ledger" >"$d/ledger.toml"
	echo "$d"
}

# 1. matching: function AND changed lines, never the number
d=$(fresh)
want "a ledger that applies: exit 0" 0 "$(run "$d")"
want "  ... the listed removal leaves the list" 0 "$(grep -c 'x_get__mutmut_15:' "$d/survivors.txt")"
want "  ... a line that reads '-- ' is a changed line, not a header" 0 "$(grep -c 'x_get__mutmut_40:' "$d/survivors.txt")"
want "  ... the same line replaced, not removed, stays" 1 "$(grep -c 'x_get__mutmut_16: survived' "$d/survivors.txt")"
want "  ... the same removal in another function stays" 1 "$(grep -c 'x_put__mutmut_3: survived' "$d/survivors.txt")"
want "  ... other statuses stay" 2 "$(grep -cE 'x_get__mutmut_(7|8):' "$d/survivors.txt")"
want "  ... each match is named with its reason" "pkg.mod.x_get__mutmut_15	equals the callee's default|pkg.mod.x_get__mutmut_40	the text is never read" "$(sort "$d/equivalent.txt" | paste -sd'|')"
want "  ... the entry nothing matched is reported" "pkg.mod.x_gone	-return 1" "$(cat "$d/equivalent-unmatched.txt")"

# 2. the number does not matter: code above changed and renumbered the mutant
d=$(fresh)
mv "$t/diffs/pkg.mod.x_get__mutmut_15" "$t/diffs/pkg.mod.x_get__mutmut_9"
sed -i 's/x_get__mutmut_15/x_get__mutmut_9/' "$d/survivors.txt"
want "renumbered: still matched" "0:0:pkg.mod.x_get__mutmut_9" "$(run "$d"):$(grep -c 'mutmut_9:' "$d/survivors.txt"):$(cut -f1 "$d/equivalent.txt" | grep -x pkg.mod.x_get__mutmut_9)"
mv "$t/diffs/pkg.mod.x_get__mutmut_9" "$t/diffs/pkg.mod.x_get__mutmut_15"

# 3. no equivalents file: nothing changes
d=$(fresh)
rm "$d/ledger.toml"
want "no ledger: exit 0" 0 "$(run "$d")"
want "  ... survivors untouched, both outputs empty" "same:0:0" "$(cmp -s "$d/survivors.txt" <(printf '%s' "$survivors") && echo same):$(wc -c <"$d/equivalent.txt"):$(wc -c <"$d/equivalent-unmatched.txt")"

# 4. an equivalents file that cannot be trusted: exit 2, the entry named, nothing written
bad() { # name expected-stderr-fragment file-text
	local d
	d=$(fresh)
	printf '%s' "$3" >"$d/ledger.toml"
	want "$1: exit 2" 2 "$(run "$d")"
	want "  ... says why" 1 "$(grep -c -- "$2" "$d/log")"
	want "  ... survivors untouched, no outputs" "same:no" "$(cmp -s "$d/survivors.txt" <(printf '%s' "$survivors") && echo same):$([ -e "$d/equivalent.txt" ] && echo yes || echo no)"
}
bad "not TOML" "not TOML" "[[mutant]"
bad "a reason missing" "keys must be exactly" "$(printf '%s' "$ledger" | sed '0,/^why = /{/^why = /d}')"
bad "a mutant number for a function" "not one mutant" "$(printf '%s' "$ledger" | sed '0,/x_get"/s/x_get"/x_get__mutmut_15"/')"
bad "a diff line with no sign" "-/+ lines only" "$(printf '%s' "$ledger" | sed '0,/^-        timeout/s/^-        timeout/        timeout/')"
bad "an entry listed twice" "listed twice" "$ledger$(printf '%s' "$ledger" | sed -n '1,7p')"
bad "a single table, not an array" "array of tables" "$(printf '[mutant]\nfunction = "a"\n')"

# 5. a show that fails: exit 1, nothing written
d=$(fresh)
rm "$t/diffs/pkg.mod.x_get__mutmut_16"
want "show fails: exit 1" 1 "$(run "$d")"
want "  ... names the mutant" 1 "$(grep -c 'x_get__mutmut_16. exited 3' "$d/log")"
want "  ... survivors untouched, no outputs" "same:no" "$(cmp -s "$d/survivors.txt" <(printf '%s' "$survivors") && echo same):$([ -e "$d/equivalent.txt" ] && echo yes || echo no)"

echo "$((n - f))/$n passed"
[ "$f" -eq 0 ]
