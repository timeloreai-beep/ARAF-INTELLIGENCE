with open('D:\\ARAF INTELLIGENCE\\backend\\app\\services\\intraday_exit.py', 'r') as f:
    lines = f.readlines()
for i in range(35, 42):
    if i < len(lines):
        print(f'{i+1}: {lines[i].rstrip()}')
