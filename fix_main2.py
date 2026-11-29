with open('D:\\ARAF INTELLIGENCE\\backend\\app\\main.py', 'r') as f:
    content = f.read()

# Bugs #8, #10, #11: Fix overly strict startup gates in lifespan()
# The current code requires app_env == "production" AND all keys present for
# shoonya_login_task, automation_task, and intraday_exit_task.
# Fix: Remove the app_env == "production" requirement, allow workers to start
# whenever their enabling flag is set and minimal keys exist.

# Old shoonya_login_task (lines 318-330):
# shoonya_login_task = (
#     asyncio.create_task(_shoonya_login_worker(app))
#     if get_settings().shoonya_daily_login_enabled
#     and get_settings().app_env.lower() == "production"
#     and app.state.redis.enabled
#     and all((
#         get_settings().shoonya_api_key,
#         get_settings().shoonya_user_id,
#         get_settings().shoonya_password,
#         get_settings().shoonya_totp_secret,
#     ))
#     else None
# )

# New shoonya_login_task: remove app_env == "production" requirement
old_shoonya_login = '''    shoonya_login_task = (
        asyncio.create_task(_shoonya_login_worker(app))
        if get_settings().shoonya_daily_login_enabled
        and get_settings().app_env.lower() == "production"
        and app.state.redis.enabled
        and all((
            get_settings().shoonya_api_key,
            get_settings().shoonya_user_id,
            get_settings().shoonya_password,
            get_settings().shoonya_totp_secret,
        ))
        else None
    )'''

new_shoonya_login = '''    shoonya_login_task = (
        asyncio.create_task(_shoonya_login_worker(app))
        if get_settings().shoonya_daily_login_enabled
        and app.state.redis.enabled
        and all((
            get_settings().shoonya_api_key,
            get_settings().shoonya_user_id,
            get_settings().shoonya_password,
            get_settings().shoonya_totp_secret,
        ))
        else None
    )'''

if old_shoonya_login in content:
    content = content.replace(old_shoonya_login, new_shoonya_login)
    print('Fixed shoonya_login_task startup gate')
else:
    print('WARNING: Could not find old shoonya_login_task pattern')

# Old automation_task (lines 311-317):
# automation_task = (
#     asyncio.create_task(_automation_scan_worker(app))
#     if get_settings().background_scanning_enabled
#     and get_settings().app_env.lower() == "production"
#     and app.state.database.enabled
#     else None
# )
# 
# New automation_task: remove app_env == "production" requirement
old_automation = '''    automation_task = (
        asyncio.create_task(_automation_scan_worker(app))
        if get_settings().background_scanning_enabled
        and get_settings().app_env.lower() == "production"
        and app.state.database.enabled
        else None
    )'''

new_automation = '''    automation_task = (
        asyncio.create_task(_automation_scan_worker(app))
        if get_settings().background_scanning_enabled
        and app.state.database.enabled
        else None
    )'''

if old_automation in content:
    content = content.replace(old_automation, new_automation)
    print('Fixed automation_task startup gate')
else:
    print('WARNING: Could not find old automation_task pattern')

# Old intraday_exit_task (lines 338-346):
# intraday_exit_task = (
#     asyncio.create_task(_intraday_exit_worker(app))
#     if get_settings().app_env.lower() == "production"
#     and app.state.database.enabled
#     and app.state.redis.enabled
#     and get_settings().shoonya_api_key
#     and get_settings().shoonya_user_id
#     else None
# )
#
# New intraday_exit_task: remove app_env == "production" requirement
old_intraday_exit = '''    intraday_exit_task = (
        asyncio.create_task(_intraday_exit_worker(app))
        if get_settings().app_env.lower() == "production"
        and app.state.database.enabled
        and app.state.redis.enabled
        and get_settings().shoonya_api_key
        and get_settings().shoonya_user_id
        else None
    )'''

new_intraday_exit = '''    intraday_exit_task = (
        asyncio.create_task(_intraday_exit_worker(app))
        if get_settings().app_env.lower() != "development"
        and app.state.database.enabled
        and app.state.redis.enabled
        and get_settings().shoonya_api_key
        and get_settings().shoonya_user_id
        else None
    )'''

if old_intraday_exit in content:
    content = content.replace(old_intraday_exit, new_intraday_exit)
    print('Fixed intraday_exit_task startup gate')
else:
    print('WARNING: Could not find old intraday_exit_task pattern')

with open('D:\\ARAF INTELLIGENCE\\backend\\app\\main.py', 'w') as f:
    f.write(content)

print('\\nMain.py lifespan fixes applied')