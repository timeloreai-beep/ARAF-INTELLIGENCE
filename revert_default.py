with open('D:\\ARAF INTELLIGENCE\\backend\\app\\config.py', 'r') as f:
    content = f.read()

# Revert DEFAULT_MAX_DAILY_TRADES back to 3 (original value)
# The .env file has MAX_DAILY_TRADES=20 which overrides defaults
old_default = 'DEFAULT_MAX_DAILY_TRADES = APEX_MAX_DAILY_SETUPS'
new_default = 'DEFAULT_MAX_DAILY_TRADES = 3'

if old_default in content:
    content = content.replace(old_default, new_default)
    print('Reverted DEFAULT_MAX_DAILY_TRADES back to 3')
else:
    print('WARNING: Could not find pattern to revert')

with open('D:\\ARAF INTELLIGENCE\\backend\\app\\config.py', 'w') as f:
    f.write(content)

print('Config reverted')
