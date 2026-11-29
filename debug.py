with open('D:\\ARAF INTELLIGENCE\\backend\\app\\brokers\\shoonya.py', 'r') as f:
    lines = f.readlines()

# Find the login method - look for async def login
for i, line in enumerate(lines):
    if 'async def login(self, *, force: bool = False)' in line:
        print(f"Found login at line {i+1}")
        # Print lines 139-145 (0-indexed: i+49 to i+55)
        for j in range(i, min(i+10, len(lines))):
            print(f"{j+1}: {lines[j].rstrip()}")
        break
