with open('D:\\ARAF INTELLIGENCE\\tests\\test_automation.py', 'r') as f:
    lines = f.readlines()
for i, line in enumerate(lines):
    if 'test_daily_trade_limit_is_user_configurable_above_three' in line:
        # Print 30 lines starting from this one
        for j in range(i, min(i+30, len(lines))):
            print(f"{j+1}: {lines[j].rstrip()}")
        break
