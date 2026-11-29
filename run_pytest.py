import subprocess
result = subprocess.run(
    ['python3', '-m', 'pytest', 'tests/', '-v', '--tb=short'],
    cwd='D:\\ARAF INTELLIGENCE',
    capture_output=True,
    text=True,
    timeout=180000
)
print('STDOUT:')
print(result.stdout)
print('STDERR:')
print(result.stderr)
print('Return code:', result.returncode)
