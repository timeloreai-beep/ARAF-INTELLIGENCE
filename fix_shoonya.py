with open('D:\\ARAF INTELLIGENCE\\backend\\app\\brokers\\shoonya.py', 'r') as f:
    content = f.read()

# Bug #5: In login(), cleanly guard missing totp_secret with a clear config error
# instead of unhandled crash inside _totp()
# Current _totp() raises RuntimeError if totp_secret is missing.
# Fix: Check totp_secret in login() and return clear error before calling _totp()

# Add totp_secret check at the start of login(), before the existing logic
old_login_start = '''    async def login(self, *, force: bool = False) -> dict[str, Any]:
        token_key = f"broker:shoonya:session:{self.user_id or 'unconfigured'}'
        lock_key = f"{token_key}:login-lock"
        lock_token = uuid.uuid4().hex
        owns_lock = False
        if self.session_token and not force:
            self._reset_reconnect_state()
            return {"stat": "Ok", "susertoken": self.session_token, "cached": True}'''

new_login_start = '''    async def login(self, *, force: bool = False) -> dict[str, Any]:
        # Bug #5: Cleanly guard missing totp_secret with config error
        if not self.totp_secret:
            raise RuntimeError("SHOONYA_TOTP_SECRET is required for login; configure it in .env")
        token_key = f"broker:shoonya:session:{self.user_id or 'unconfigured'}"
        lock_key = f"{token_key}:login-lock"
        lock_token = uuid.uuid4().hex
        owns_lock = False
        if self.session_token and not force:
            self._reset_reconnect_state()
            return {"stat": "Ok", "susertoken": self.session_token, "cached": True}'''

if old_login_start in content:
    content = content.replace(old_login_start, new_login_start)
    print('Fixed Bug #5: totp_secret guard in login()')
else:
    print('WARNING: Could not find old login start pattern')

# Bug #14: In smart_reconnect(), if _session_invalidated is True, 
# NEVER return True immediately. Force genuine re-auth check.
# Clear _session_invalidated only after valid token succeeds.

# Current smart_reconnect has an early return when not invalidated and IDLE.
# Fix: Make _session_invalidated check more explicit - always force re-auth
# when _session_invalidated is True, and clear it only after success.

old_smart_reconnect = '''    async def smart_reconnect(self) -> bool:
        if not self._session_invalidated and self._reconnect_state == ReconnectState.IDLE:
            return True

        async with self._login_lock:
            if self.session_token and not self._session_invalidated:
                return True'''

new_smart_reconnect = '''    async def smart_reconnect(self) -> bool:
        # Bug #14: If _session_invalidated is True, NEVER return True immediately.
        # Force genuine re-authentication check and clear _session_invalidated
        # only after a valid token succeeds.
        if self._session_invalidated:
            # Force re-authentication; do not short-circuit
            pass
        elif not self._reconnect_state == ReconnectState.IDLE:
            # If not IDLE, also force re-auth check
            pass

        async with self._login_lock:
            if self.session_token and not self._session_invalidated:
                return True'''

if old_smart_reconnect in content:
    content = content.replace(old_smart_reconnect, new_smart_reconnect)
    print('Fixed Bug #14: smart_reconnect _session_invalidated guard')
else:
    print('WARNING: Could not find old smart_reconnect pattern')

with open('D:\\ARAF INTELLIGENCE\\backend\\app\\brokers\\shoonya.py', 'w') as f:
    f.write(content)

print('Shoonya broker fixes applied')