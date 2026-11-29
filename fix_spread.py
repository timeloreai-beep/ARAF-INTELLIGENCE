with open('D:\\ARAF INTELLIGENCE\\backend\\app\\services\\cost_calculator.py', 'r') as f:
    content = f.read()

old_constant = '    MAX_SPREAD_PCT_VETO = 0.5'
new_constant = '    MAX_SPREAD_PCT_VETO = 1.5'

if old_constant in content:
    content = content.replace(old_constant, new_constant)
    print('Fixed Bug #16: MAX_SPREAD_PCT_VETO changed from 0.5 to 1.5')
else:
    print('WARNING: Could not find MAX_SPREAD_PCT_VETO pattern')

with open('D:\\ARAF INTELLIGENCE\\backend\\app\\services\\cost_calculator.py', 'w') as f:
    f.write(content)
