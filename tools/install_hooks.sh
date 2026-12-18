#!/usr/bin/env bash
set -euo pipefail

# install_hooks.sh — Install git pre-commit hook enforcing uv run guard
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
HOOK_FILE="${REPO_ROOT}/.git/hooks/pre-commit"

echo "Installing pre-commit guardrail hook to ${HOOK_FILE}..."

cat << 'EOF' > "${HOOK_FILE}"
#!/usr/bin/env bash
set -euo pipefail

# Find all staged Python files (Added, Copied, Modified)
STAGED_FILES=$(git diff --cached --name-only --diff-filter=ACM | grep '\.py$' || true)

if [ -z "${STAGED_FILES}" ]; then
    exit 0
fi

echo "🛡️  [Guardrail] Scanning staged Python files for anti-slop rules & CC <= 5..."
FAILED=0

for file in ${STAGED_FILES}; do
    # Skip test files and deleted files
    if [ -f "${file}" ]; then
        echo "   🔍 Verifying ${file}..."
        if ! uv run guard "${file}"; then
            echo "   ❌ ${file} failed guardrail verification!"
            FAILED=1
        fi
    fi
done

if [ "${FAILED}" -ne 0 ]; then
    echo "🚨 Git commit rejected: One or more staged files violated the guardrail."
    echo "   Run 'uv run guard <file>' locally to inspect and resolve findings."
    exit 1
fi

echo "✅ All staged Python files passed guardrail verification."
EOF

chmod +x "${HOOK_FILE}"
echo "✅ Git pre-commit hook installed and executable."
