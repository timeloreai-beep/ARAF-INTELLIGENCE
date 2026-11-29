#!/usr/bin/env python3
import sys
sys.path.insert(0, r'D:\ARAF INTELLIGENCE\backend')

for key in list(sys.modules.keys()):
    if 'backend' in key:
        del sys.modules[key]

from backend.app.quant.india_chapters_1_8 import chapter1_logic, CHAPTER1_TOPIC_IDS
from backend.app.quant.india_chapters_9_16 import chapter9_logic, CHAPTER9_TOPIC_IDS
from backend.app.quant.india_310_logic import evaluate_all_chapters, TOTAL_TOPICS, CHAPTER_METADATA, compute_araf_confluence

print(f'TOTAL_TOPICS: {TOTAL_TOPICS}')
print(f'CHAPTER1_TOPIC_IDS: {len(CHAPTER1_TOPIC_IDS)} topics')
print(f'CHAPTER9_TOPIC_IDS: {len(CHAPTER9_TOPIC_IDS)} topics')

sample_data = [{'open': 100+i, 'high': 102+i, 'low': 98+i, 'close': 101+i, 'volume': 1000000+i*1000} for i in range(50)]

result1 = chapter1_logic(sample_data)
print(f'Chapter 1: {len(result1)} topics evaluated')

result9 = chapter9_logic(sample_data)
print(f'Chapter 9: {len(result9)} topics evaluated')

all_results = evaluate_all_chapters(sample_data)
print(f'All chapters: {len(all_results)}')
for ch, cov in all_results.items():
    print(f'  Ch {ch}: {cov.chapter_name} - {cov.total_topics} topics, passed={cov.passed}')

confluence = compute_araf_confluence(sample_data)
print(f'Confluence: {confluence["confluence_pct"]}%, Direction: {confluence["direction"]}')