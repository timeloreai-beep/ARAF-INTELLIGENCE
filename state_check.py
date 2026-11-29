#!/usr/bin/env python3
import sys
sys.path.insert(0, r'D:\ARAF INTELLIGENCE\backend')

for key in list(sys.modules.keys()):
    if 'india_chapters' in key or 'india_310' in key:
        del sys.modules[key]

from backend.app.quant.india_chapters_1_8 import chapter1_logic, CHAPTER1_TOPIC_IDS
from backend.app.quant.india_chapters_9_16 import chapter9_logic, CHAPTER9_TOPIC_IDS
from backend.app.quant.india_310_logic import evaluate_all_chapters, TOTAL_TOPICS, CHAPTER_METADATA, compute_araf_confluence

print('chapter1_logic: OK')
print('chapter9_logic: OK')
print('india_310_logic imports: OK')
print(f'TOTAL_TOPICS: {TOTAL_TOPICS}')

sample_data = [{'open': 100+i, 'high': 102+i, 'low': 98+i, 'close': 101+i, 'volume': 1000000+i*1000} for i in range(30)]

try:
    result = compute_araf_confluence(sample_data)
    print(f'compute_araf_confluence: OK - confluence={result["confluence_pct"]}%, direction={result["direction"]}')
except Exception as e:
    import traceback
    print(f'compute_araf_confluence: FAIL - {e}')
    traceback.print_exc()