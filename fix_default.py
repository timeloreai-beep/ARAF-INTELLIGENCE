with open('D:\\ARAF INTELLIGENCE\\backend\\app\\config.py', 'r') as f:
    content = f.read()

# Bug #42: Align DEFAULT_MAX_DAILY_TRADES - currently 3, should match APEX_MAX_DAILY_SETUPS = 1000
# to avoid confusing unused variable vs 1000 default.
old_default = 'DEFAULT_MAX_DAILY_TRADES = 3'
new_default = 'DEFAULT_MAX_DAILY_TRADES = APEX_MAX_DAILY_SETUPS'

if old_default in content:
    content = content.replace(old_default, new_default)
    print('Fixed Bug #42: DEFAULT_MAX_DAILY_TRADES aligned to APEX_MAX_DAILY_SETUPS')
else:
    print('WARNING: Could not find DEFAULT_MAX_DAILY_TRADES pattern')

with open('D:\\ARAF INTELLIGENCE\\backend\\app\\config.py', 'w') as f:
    f.write(content)

print('\\nConfig fixes applied')
