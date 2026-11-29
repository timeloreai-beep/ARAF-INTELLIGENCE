import re

with open('D:\\ARAF INTELLIGENCE\\backend\\app\\brokers\\shoonya.py', 'r') as f:
    content = f.read()

# Bug #5: Add totp_secret check at the start of login()
# The login method starts with certain checks. We need to add a totp_secret check
# before the existing logic.

# Find the login method and add the check
# Look for: "async def login(self, *, force: bool = False) -> dict[str, Any]:"
# and add the totp_secret guard right after the docstring/first line

# We'll insert the check after the function signature and before token_key
old_pattern = '''    async def login(self, *, force: bool = False) -> dict[str, Any]:
        token_key = f"broker:shoonya:session:{self.user_id or 'unconfigured'}' '''

new_pattern = '''    async def login(self, *, force: bool = False) -> dict[str, Any]:
        # Bug #5: Cleanly guard missing totp_secret with config error
        if not self.totp_secret:
            raise RuntimeError("SHOONYA_TOTP_SECRET is required for login; configure it in .env")
        token_key = f"broker:shoonya:session:{self.user_id or 'unconfigured'}' '''

if old_pattern in content:
    content = content.replace(old_pattern, new_pattern)
    print('Fixed Bug #5: totp_secret guard in login()')
else:
    print('WARNING: Could not find old login pattern for Bug #5')
    # Show what's around line 139
    lines = content.split('\n')
    for i in range(138, 145):
        if i < len(lines):
            print(f"{i+1}: {lines[i]}")

# Bug #14: Fix smart_reconnect _session_invalidated guard
# The fix was already applied. Let me verify.

with open('D:\\ARAF INTELLIGENCE\\backend\\app\\brokers\\shoonya.py', 'w') as f:
    f.write(content)

print('\\nShoonya broker fixes applied')
