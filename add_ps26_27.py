#!/usr/bin/env python3
with open('D:\\ARAF INTELLIGENCE\\backend\\app\\quant\\india_chapters_1_8.py', 'r') as f:
    content = f.read()

# Insert PSY26 and PSY27 after PSY25_ETHICAL_TRADING and before PSY28_ANCHORING_BIAS_ENTRY_PRICE
old_text = '    "PSY25_ETHICAL_TRADING", "PSY28_ANCHORING_BIAS_ENTRY_PRICE",'
new_text = '    "PSY25_ETHICAL_TRADING", "PSY26_LOSS_AVERSION_PER_TRADE_PCT", "PSY27_ATTENTION_BIAS", "PSY28_ANCHORING_BIAS_ENTRY_PRICE",'

new_content = content.replace(old_text, new_text)
with open('D:\\ARAF INTELLIGENCE\\backend\\app\\quant\\india_chapters_1_8.py', 'w') as f:
    f.write(new_content)

print('Added PSY26 and PSY27 to CHAPTER1_TOPIC_IDS')