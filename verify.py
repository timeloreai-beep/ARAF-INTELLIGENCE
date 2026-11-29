with open('D:\\ARAF INTELLIGENCE\\backend\\app\\brokers\\shoonya.py', 'r') as f:
    lines = f.readlines()
for i in range(137, 150):
    if i < len(lines):
        print(f"{i+1}: {lines[i].rstrip()}")
