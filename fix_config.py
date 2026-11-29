with open('D:\ARAF INTELLIGENCE\backend\app\config.py', 'r') as f:
    content = f.read()
content = content.replace('shoonya_relay_url: str = ""', '    shoonya_relay_url: str = ""')
with open('D:\ARAF INTELLIGENCE\backend\app\config.py', 'w') as f:
    f.write(content)
print('Fixed')