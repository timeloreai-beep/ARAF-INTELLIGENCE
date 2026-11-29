with open('D:\\ARAF INTELLIGENCE\\backend\\app\\quant\\india_chapters_1_8.py', 'r') as f:
    content = f.read()

# Add _safe_div after the imports
old = "from typing import Any, Dict, List"
new = """from typing import Any, Dict, List


def _safe_div(num: float, den: float, eps: float = 0.001) -> float:
    \"\"\"Safe division with epsilon to avoid zero division.\"\"\"
    if abs(den) < eps:
        return 0.0
    return num / den"""

if old in content:
    content = content.replace(old, new, 1)
    with open('D:\\ARAF INTELLIGENCE\\backend\\app\\quant\\india_chapters_1_8.py', 'w') as f:
        f.write(content)
    print("SUCCESS: _safe_div added")
else:
    print("ERROR: Could not find target string")
    lines = content.split('\n')
    for i in range(min(7, len(lines))):
        print(f"{i+1}: {lines[i]}")