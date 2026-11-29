#!/usr/bin/env python3
import sys
sys.path.insert(0, r'D:\ARAF INTELLIGENCE\backend')

for key in list(sys.modules.keys()):
    if 'backend' in key:
        del sys.modules[key]

from backend.app.quant.india_chapters_1_8 import chapter1_logic, CHAPTER1_TOPIC_IDS
from backend.app.quant.india_chapters_9_16 import chapter9_logic, CHAPTER9_TOPIC_IDS
from backend.app.quant.india_310_logic import evaluate_all_chapters, TOTAL_TOPICS, CHAPTER_METADATA, compute_araf_confluence, auto_indian_evaluate, manual_mother_evaluate

print('Core imports OK')
print(f'TOTAL_TOPICS: {TOTAL_TOPICS}')

sample_data = [{'open': 100+i, 'high': 102+i, 'low': 98+i, 'close': 101+i, 'volume': 1000000+i*1000} for i in range(50)]

# Test chapter 1
r1 = chapter1_logic(sample_data)
print(f'Chapter 1: {len(r1)} topics evaluated')

# Test chapter 9
r9 = chapter9_logic(sample_data)
print(f'Chapter 9: {len(r9)} topics evaluated')

# Test compute_araf_confluence
confluence = compute_araf_confluence(sample_data)
print(f'Confluence: {confluence["confluence_pct"]}%, dir: {confluence["direction"]}')

# Test auto_indian
auto_result = auto_indian_evaluate(sample_data, category='indian', base_side='BUY', ltp=101)
print(f'Auto Indian: eligible={auto_result["auto_trade_eligible"]}, score={auto_result["araf_score"]}%')

# Test manual mother
manual_result = manual_mother_evaluate(sample_data, custom_score=85, custom_direction='BUY')
print(f'Manual Mother: auto={manual_result["auto_confluence"]}%, adjusted={manual_result["adjusted_score"]}%, dir={manual_result["direction"]}')