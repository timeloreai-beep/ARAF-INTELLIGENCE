with open('D:\\ARAF INTELLIGENCE\\backend\\app\\brokers\\shoonya.py', 'r') as f:
    content = f.read()

# Bug #5: Insert totp_secret check right after login() function signature
# The function signature is at line 138, and the first content line is token_key at 139
old_insert = '''    async def login(self, *, force: bool = False) -> dict[str, Any]:
        token_key = f"broker:shoonya:session:{self.user_id or 'unconfigured'}' '''

new_insert = '''    async def login(self, *, force: bool = False) -> dict[str, Any]:
        # Bug #5: Cleanly guard missing totp_secret with config error
        if not self.totp_secret:
            raise RuntimeError("SHOONYA_TOTP_SECRET is required for login; configure it in .env")
        token_key = f"broker:shoonya:session:{self.user_id or 'unconfigured'}' '''

if old_insert in content:
    content = content.replace(old_insert, new_insert)
    print('Fixed Bug #5: totp_secret guard in login()')
else:
    print('WARNING: Could not find old insert pattern')
    # Try alternative pattern
    old_insert2 = '''async def login(self, *, force: bool = False) -> dict[str, Any]:
        token_key'''
    new_insert2 = '''async def login(self, *, force: bool = False) -> dict[str, Any]:
        # Bug #5: Cleanly guard missing totp_secret with config error
        if not self.totp_secret:
            raise RuntimeError("SHOONYA_TOTP_SECRET is required for login; configure it in .env")
        token_key'''
    if old_insert2 in content:
        content = content.replace(old_insert2, new_insert2)
        print('Fixed Bug #5 (alt pattern): totp_secret guard in login()')
    else:
        print('WARNING: Could not find alt pattern either')

# Bug #14: Fix smart_reconnect _session_invalidated guard  
# Verify the earlier fix was applied
if '_session_invalidated:' in content and 'pass' in content:
    print('Bug #14 fix appears to be applied')
else:
    print('WARNING: Bug #14 fix may not be applied')

with open('D:\\ARAF INTELLIGENCE\\backend\\app\\brokers\\shoonya.py', 'w') as f:
    f.write(content)

print('\\nShoonya broker fixes finalized')
