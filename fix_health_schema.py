with open('D:\\ARAF INTELLIGENCE\\backend\\app\\schemas.py', 'r') as f:
    content = f.read()

# Add binance_ws_connected field to HealthResponse
old_health_response = '''class HealthResponse(BaseModel):
    status: Literal["ok", "degraded"] = "ok"
    environment: str
    live_trading_enabled: bool'''

new_health_response = '''class HealthResponse(BaseModel):
    status: Literal["ok", "degraded"] = "ok"
    environment: str
    live_trading_enabled: bool
    binance_ws_connected: bool = False'''

if old_health_response in content:
    content = content.replace(old_health_response, new_health_response)
    print('Added binance_ws_connected to HealthResponse')
else:
    print('WARNING: Could not find HealthResponse pattern')

with open('D:\\ARAF INTELLIGENCE\\backend\\app\\schemas.py', 'w') as f:
    f.write(content)

print('HealthResponse fix applied')
