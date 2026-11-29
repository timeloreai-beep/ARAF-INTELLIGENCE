#!/usr/bin/env python3
import sys
sys.path.insert(0, r'D:\ARAF INTELLIGENCE\backend')

for key in list(sys.modules.keys()):
    if 'india_chapters' in key or 'india_310' in key:
        del sys.modules[key]

from backend.app.quant.india_chapters_1_8 import chapter1_logic
from backend.app.quant.india_310_logic import evaluate_chapter

sample_data = [
    {'open': 100 + i, 'high': 102 + i, 'low': 98 + i, 'close': 101 + i, 'volume': 1000000 + i * 1000}
    for i in range(50)
]

result = chapter1_logic(sample_data)
print(f'chapter1_logic returned: type={type(result)}, len={len(result) if result else \"N/A\"}')

result_eval = evaluate_chapter(1, sample_data)
print(f'evaluate_chapter(1) returned: chapter={result_eval.chapter_name}, topics={result_eval.total_topics}')
print(f'  passed={result_eval.passed}, failed={result_eval.failed}, unavailable={result_eval.unavailable}')