#!/usr/bin/env python3
import sys
sys.path.insert(0, r'D:\ARAF INTELLIGENCE\backend')

# Import chapter modules directly
from backend.app.quant.india_chapters_1_8 import chapter1_logic, CHAPTER1_TOPIC_IDS
from backend.app.quant.india_chapters_9_16 import chapter9_logic, CHAPTER9_TOPIC_IDS

# Also import the chapter logic functions we added
from backend.app.quant.india_chapters_1_8 import (
    chapter2_logic, chapter3_logic, chapter4_logic, 
    chapter5_logic, chapter6_logic, chapter7_logic, chapter8_logic
)

print("All chapter logic functions imported successfully")

# Test with sample data
sample_data = [
    {"open": 100 + i, "high": 102 + i, "low": 98 + i, "close": 101 + i, "volume": 1000000 + i * 1000}
    for i in range(50)
]

# Test chapters 1-9
for ch in range(1, 10):
    from backend.app.quant.india_310_logic import evaluate_chapter
    result = evaluate_chapter(ch, sample_data)
    print(f"Chapter {ch}: {result.chapter_name} - {result.total_topics} topics, passed={result.passed}")

# Test compute_araf_confluence
from backend.app.quant.india_310_logic import compute_araf_confluence
result = compute_araf_confluence(sample_data)
print(f"\nAraf Confluence: {result['confluence_pct']}%")
print(f"Direction: {result['direction']}")
print(f"Regime: {result.get('regime', 'N/A')}")
print(f"Entry: {result['entry']}")
print(f"Topics available: {result['topics_available']}")
print(f"Topics total: {result['topics_total']}")