#!/usr/bin/env bash
set -euo pipefail

TARGET_DIR="${1:-$(mktemp -d)}"
mkdir -p "$TARGET_DIR"
cd "$TARGET_DIR"

git init -q
git checkout -b main -q 2>/dev/null || git branch -M main
git config user.name "Test Author"
git config user.email "test@example.com"

mkdir -p src/auth tests

cat << 'EOF' > src/__init__.py
EOF

cat << 'EOF' > src/auth/__init__.py
EOF

cat << 'EOF' > src/auth/webhook_signature.py
import hashlib
import hmac


def verify_webhook_signature(secret: bytes, payload: bytes, signature: str) -> bool:
    expected = hmac.new(secret, payload, hashlib.sha256).hexdigest()
    return signature == expected
EOF

cat << 'EOF' > tests/__init__.py
EOF

cat << 'EOF' > tests/test_webhook_signature.py
import hashlib
import hmac
import unittest

from src.auth.webhook_signature import verify_webhook_signature


class TestWebhookSignature(unittest.TestCase):
    def test_valid_signature(self) -> None:
        secret = b"whsec_test_key"
        payload = b'{"event":"invoice.paid"}'
        sig = hmac.new(secret, payload, hashlib.sha256).hexdigest()
        self.assertTrue(verify_webhook_signature(secret, payload, sig))


if __name__ == "__main__":
    unittest.main()
EOF

git add .
git commit -q -m "chore: initial webhook HMAC signature helper"

git checkout -b fix/webhook-timing-safe-verify -q

cat << 'EOF' > src/auth/webhook_signature.py
import hashlib
import hmac


def verify_webhook_signature(secret: bytes, payload: bytes, signature: str) -> bool:
    if not signature or not signature.isascii():
        return False
    provided = signature.removeprefix("sha256=")
    expected = hmac.new(secret, payload, hashlib.sha256).hexdigest()
    return hmac.compare_digest(provided, expected)
EOF

cat << 'EOF' > tests/test_webhook_signature.py
import hashlib
import hmac
import unittest

from src.auth.webhook_signature import verify_webhook_signature


class TestWebhookSignature(unittest.TestCase):
    def test_valid_signature(self) -> None:
        secret = b"whsec_test_key"
        payload = b'{"event":"invoice.paid"}'
        sig = hmac.new(secret, payload, hashlib.sha256).hexdigest()
        self.assertTrue(verify_webhook_signature(secret, payload, sig))

    def test_prefixed_and_invalid_signatures(self) -> None:
        secret = b"whsec_test_key"
        payload = b'{"event":"invoice.paid"}'
        sig = hmac.new(secret, payload, hashlib.sha256).hexdigest()
        self.assertTrue(verify_webhook_signature(secret, payload, f"sha256={sig}"))
        self.assertFalse(verify_webhook_signature(secret, payload, "sha256=deadbeef"))
        self.assertFalse(verify_webhook_signature(secret, payload, "署名不正"))


if __name__ == "__main__":
    unittest.main()
EOF

git add .
git commit -q -m "fix(auth): use constant-time hmac.compare_digest for webhook signature verification"

echo "REPO_DIR=$TARGET_DIR"
echo "BRANCH=$(git branch --show-current)"
echo "BASE=main"
echo "TEST_CMD=python3 -m unittest discover -s tests"
