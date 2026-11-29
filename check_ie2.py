with open('D:\\ARAF INTELLIGENCE\\backend\\app\\services\\intraday_exit.py', 'r') as f:
    lines = f.readlines()
# Show key areas: _is_index_symbol, _has_expiry_remaining, _is_carry_forward_eligible
# and the main exit logic around lines 290-330
for i in range(35, 45):
    if i < len(lines):
        print(f'{i+1}: {lines[i].rstrip()}')
print('...')
for i in range(127, 142):
    if i < len(lines):
        print(f'{i+1}: {lines[i].rstrip()}')
print('...')
# Show the main exit logic index handling
for i in range(290, 335):
    if i < len(lines):
        print(f'{i+1}: {lines[i].rstrip()}')
