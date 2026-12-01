#!/usr/bin/env bash
# Install the simplified-technical-english skill for Claude Code.
#
#   ./install.sh              install for the current user (~/.claude/skills)
#   ./install.sh --project    install for this project (./.claude/skills)
#   ./install.sh --link       symlink instead of copy, so git pull updates it
#   ./install.sh --uninstall  remove the installed skill

set -euo pipefail

SKILL_NAME="simplified-technical-english"
SOURCE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

target_root="$HOME/.claude/skills"
mode="copy"
action="install"

for arg in "$@"; do
    case "$arg" in
        --project) target_root=".claude/skills" ;;
        --user) target_root="$HOME/.claude/skills" ;;
        --link) mode="link" ;;
        --uninstall) action="uninstall" ;;
        -h|--help) sed -n '2,8p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
        *) echo "install.sh: unknown option $arg" >&2; exit 2 ;;
    esac
done

target="$target_root/$SKILL_NAME"

if [ "$action" = "uninstall" ]; then
    if [ -e "$target" ] || [ -L "$target" ]; then
        rm -rf "$target"
        echo "removed $target"
    else
        echo "nothing to remove at $target"
    fi
    exit 0
fi

if [ ! -f "$SOURCE/SKILL.md" ]; then
    echo "install.sh: SKILL.md is not in $SOURCE" >&2
    exit 1
fi

mkdir -p "$target_root"
rm -rf "$target"

if [ "$mode" = "link" ]; then
    ln -s "$SOURCE" "$target"
    echo "linked $target -> $SOURCE"
else
    cp -R "$SOURCE" "$target"
    echo "copied $SOURCE -> $target"
fi

python3 - "$target/SKILL.md" <<'PY'
import sys
path = sys.argv[1]
with open(path, encoding="utf-8") as handle:
    head = handle.read(400)
if not head.startswith("---"):
    sys.exit("install.sh: SKILL.md has no frontmatter")
print("checked the frontmatter of SKILL.md")
PY

echo
echo "Next: start Claude Code and ask it to review a README."
echo "Check the linter with:"
echo "  python3 $target/scripts/ste_lint.py --list-rules"
