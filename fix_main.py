with open('D:\\ARAF INTELLIGENCE\\backend\\app\\main.py', 'r') as f:
    content = f.read()

# Bug #9: Wrap price_feed_manager.start in try/except
old_line = '    await price_feed_manager.start(symbols_config)'
new_lines = '''    try:
        await price_feed_manager.start(symbols_config)
    except Exception as exc:
        logger.warning("Price feed manager start failed (continuing without quotes): %s", exc)'''

if old_line in content:
    content = content.replace(old_line, new_lines)
    with open('D:\\ARAF INTELLIGENCE\\backend\\app\\main.py', 'w') as f:
        f.write(content)
    print('Bug #9 fixed: price_feed_manager.start wrapped in try/except')
else:
    print('ERROR: Could not find old line for Bug #9')

# Bug #25: Changed _news_poll_worker interval from 5s to 30s - already done earlier

# Bugs #8, #10, #11: Fix startup gates in lifespan
# Need to fix the shoonya_login_task, automation_task, and intraday_exit_task
# to not require app_env == "production" AND all keys present.

# Let's also fix the lifespan startup gates
# Read the current lifespan
print("Current lifespan section...")
