#!/usr/bin/env python3
with open('D:\\ARAF INTELLIGENCE\\backend\\app\\quant\\india_chapters_1_8.py', 'r') as f:
    content = f.read()

# Replace the end of CHAPTER1_TOPIC_IDS list to add PSY26 and PSY27
old_text = '    "PSY24_DECISION_FATIGUE", "PSY25_ETHICAL_TRADING",\n]'
new_text = '    "PSY24_DECISION_FATIGUE", "PSY25_ETHICAL_TRADING", "PSY26_LOSS_AVERSION_PER_TRADE_PCT", "PSY27_ATTENTION_BIAS",\n]'

new_content = content.replace(old_text, new_text)
with open('D:\\ARAF INTELLIGENCE\\backend\\app\\quant\\india_chapters_1_8.py', 'w') as f:
    f.write(new_content)

print('Added PSY26 and PSY27 to CHAPTER1_TOPIC_IDS')