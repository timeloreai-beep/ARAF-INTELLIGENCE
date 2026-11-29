with open('D:\\ARAF INTELLIGENCE\\backend\\app\\brokers\\coindcx.py', 'r') as f:
    content = f.read()

# Bug #45: In get_balance(), handle Spot vs Futures wallet calls independently
# with explicit futures_error / status flag so partial failures never silently hide real errors.
# Current code: if spot call fails, futures call never runs; if futures call fails, function crashes.
# Fix: Wrap each wallet call in try/except independently, return results with error flags.

old_get_balance = '''    async def get_balance(self) -> dict[str, Any]:
        """Get CoinDCX wallet balances (both spot and futures)."""
        if not self.api_key or not self.api_secret:
            raise RuntimeError("CoinDCX credentials are incomplete")
        await self.ensure_connected()
        
        # 1. Get Spot + INR balances from /exchange/v1/users/balances
        spot_balance = 0.0
        inr_balance = 0.0
        payload = {"timestamp": int(time.time() * 1000)}
        signature = self._signature(payload)
        async with httpx.AsyncClient(timeout=12, transport=self.transport) as client:
            response = await client.post(
                f"{self.BASE_URL}/exchange/v1/users/balances",
                json=payload,
                headers={
                    "X-AUTH-APIKEY": self.api_key,
                    "X-AUTH-SIGNATURE": signature,
                },
            )
        response.raise_for_status()
        data = response.json()
        
        if isinstance(data, dict):
            balances = data.get("balances", data.get("data", []))
            if isinstance(balances, list):
                for balance in balances:
                    if not isinstance(balance, dict):
                        continue
                    currency = balance.get("currency", "").upper()
                    available = float(balance.get("available_balance", balance.get("available", 0)) or 0)
                    locked = float(balance.get("locked_balance", balance.get("locked", 0)) or 0)
                    total = available + locked
                    
                    if currency == "USDT":
                        spot_balance += total
                    elif currency == "INR":
                        inr_balance += total
        
        # 2. Get Futures wallet balance from /exchange/v1/derivatives/futures/wallets
        futures_balance = 0.0
        payload = {"timestamp": int(time.time() * 1000)}
        signature = self._signature(payload)
        async with httpx.AsyncClient(timeout=12, transport=self.transport) as client:
            response = await client.post(
                f"{self.BASE_URL}/exchange/v1/derivatives/futures/wallets",
                json=payload,
                headers={
                    "X-AUTH-APIKEY": self.api_key,
                    "X-AUTH-SIGNATURE": signature,
                },
            )
        response.raise_for_status()
        futures_data = response.json()
        
        if isinstance(futures_data, dict):
            wallets = futures_data.get("wallets", futures_data.get("data", []))
            if isinstance(wallets, list):
                for wallet in wallets:
                    if not isinstance(wallet, dict):
                        continue
                    currency = wallet.get("currency", "").upper()
                    available = float(wallet.get("available_balance", wallet.get("available", 0)) or 0)
                    locked = float(wallet.get("locked_balance", wallet.get("locked", 0)) or 0)
                    total = available + locked
                    if currency == "USDT":
                        futures_balance += total
        
        return {
            "spot_wallet_usdt": spot_balance,
            "futures_wallet_usdt": futures_balance,
            "inr_deposit": inr_balance,
            "linked": True,
            "status": "LIVE",
        }'''

new_get_balance = '''    async def get_balance(self) -> dict[str, Any]:
        """Get CoinDCX wallet balances (both spot and futures)."""
        if not self.api_key or not self.api_secret:
            raise RuntimeError("CoinDCX credentials are incomplete")
        await self.ensure_connected()
        
        # 1. Get Spot + INR balances from /exchange/v1/users/balances
        spot_balance = 0.0
        inr_balance = 0.0
        spot_error = None
        payload = {"timestamp": int(time.time() * 1000)}
        signature = self._signature(payload)
        async with httpx.AsyncClient(timeout=12, transport=self.transport) as client:
            try:
                response = await client.post(
                    f"{self.BASE_URL}/exchange/v1/users/balances",
                    json=payload,
                    headers={
                        "X-AUTH-APIKEY": self.api_key,
                        "X-AUTH-SIGNATURE": signature,
                    },
                )
                response.raise_for_status()
                data = response.json()
                
                if isinstance(data, dict):
                    balances = data.get("balances", data.get("data", []))
                    if isinstance(balances, list):
                        for balance in balances:
                            if not isinstance(balance, dict):
                                continue
                            currency = balance.get("currency", "").upper()
                            available = float(balance.get("available_balance", balance.get("available", 0)) or 0)
                            locked = float(balance.get("locked_balance", balance.get("locked", 0)) or 0)
                            total = available + locked
                            
                            if currency == "USDT":
                                spot_balance += total
                            elif currency == "INR":
                                inr_balance += total
            except (httpx.HTTPError, OSError) as exc:
                spot_error = str(exc)
        
        # 2. Get Futures wallet balance from /exchange/v1/derivatives/futures/wallets
        futures_balance = 0.0
        futures_error = None
        payload = {"timestamp": int(time.time() * 1000)}
        signature = self._signature(payload)
        async with httpx.AsyncClient(timeout=12, transport=self.transport) as client:
            try:
                response = await client.post(
                    f"{self.BASE_URL}/exchange/v1/derivatives/futures/wallets",
                    json=payload,
                    headers={
                        "X-AUTH-APIKEY": self.api_key,
                        "X-AUTH-SIGNATURE": signature,
                    },
                )
                response.raise_for_status()
                futures_data = response.json()
                
                if isinstance(futures_data, dict):
                    wallets = futures_data.get("wallets", futures_data.get("data", []))
                    if isinstance(wallets, list):
                        for wallet in wallets:
                            if not isinstance(wallet, dict):
                                continue
                            currency = wallet.get("currency", "").upper()
                            available = float(wallet.get("available_balance", wallet.get("available", 0)) or 0)
                            locked = float(wallet.get("locked_balance", wallet.get("locked", 0)) or 0)
                            total = available + locked
                            if currency == "USDT":
                                futures_balance += total
            except (httpx.HTTPError, OSError) as exc:
                futures_error = str(exc)
        
        result = {
            "spot_wallet_usdt": spot_balance,
            "futures_wallet_usdt": futures_balance,
            "inr_deposit": inr_balance,
            "linked": True,
            "status": "LIVE",
        }
        if spot_error:
            result["spot_error"] = spot_error
        if futures_error:
            result["futures_error"] = futures_error
        return result'''

if old_get_balance in content:
    content = content.replace(old_get_balance, new_get_balance)
    print('Fixed Bug #45: get_balance() independent Spot/Futures error handling')
else:
    print('WARNING: Could not find old get_balance pattern')
    # Try to find and print the get_balance method
    lines = content.split('\n')
    for i, line in enumerate(lines):
        if 'async def get_balance' in line:
            print(f"Found get_balance at line {i+1}")
            for j in range(i, min(i+40, len(lines))):
                print(f"{j+1}: {lines[j].rstrip()[:100]}")
            break

with open('D:\\ARAF INTELLIGENCE\\backend\\app\\brokers\\coindcx.py', 'w') as f:
    f.write(content)

print('\\nCoinDCX broker fixes applied')
