#!/usr/bin/env python3
import subprocess
result = subprocess.run(
    ['python3', '-m', 'pytest', 'tests/', '-q'],
    cwd='D:\\ARAF INTELLIGENCE',
    capture_output=True,
    text=True,
    timeout=180000
)
print(result.stdout)
print(result.stderr)
print(f'\nTotal: {result.stdout.count("PASSED")} passed, {result.stdout.count("FAILED")} failed')
