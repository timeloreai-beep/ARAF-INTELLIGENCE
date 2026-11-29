with open('D:\\ARAF INTELLIGENCE\\backend\\app\\services\\intraday_exit.py', 'r') as f:
    content = f.read()

# Bug #18 & #19: Fix _is_index_symbol to handle varying symbol formats
# Current: symbol.split("-")[0].upper() - fails if no "-" separator or format varies
# Fix: Check base symbol against INDEX_SYMBOLS set directly, handling various formats

old_is_index = '''    def _is_index_symbol(self, symbol: str) -> bool:
        base = symbol.split("-")[0].upper()
        return base in INDEX_SYMBOLS'''

new_is_index = '''    def _is_index_symbol(self, symbol: str) -> bool:
        # Bug #18 & #19: Handle index symbols consistently even if expiry metadata format varies
        # Try splitting by "-" first, then check raw symbol, then check without suffix
        base = None
        if "-" in symbol:
            base = symbol.split("-")[0].upper()
        if base is None and symbol.upper() in INDEX_SYMBOLS:
            base = symbol.upper()
        if base is None:
            # Check if symbol ends with index name (e.g., "NIFTY50", "BANKNIFTY24DEC")
            for idx_sym in INDEX_SYMBOLS:
                if symbol.upper().startswith(idx_sym):
                    base = idx_sym
                    break
        return base in INDEX_SYMBOLS'''

if old_is_index in content:
    content = content.replace(old_is_index, new_is_index)
    print('Fixed Bug #18/19: _is_index_symbol handles varying symbol formats')
else:
    print('WARNING: Could not find _is_index_symbol pattern')
    # Show actual content
    import re
    idx = content.find('def _is_index_symbol')
    if idx >= 0:
        print(f"Found at position {idx}: {content[idx:idx+80]}")

# Bug #18 & #19: Fix _has_expiry_remaining to handle varying expiry formats with clear logging
old_has_expiry = '''    def _has_expiry_remaining(self, position: Any, now_ist: datetime) -> bool:
        expiry_str = getattr(position, "expiry", None) or (position.payload or {}).get("expiry") if hasattr(position, "payload") else None
        if not expiry_str:
            return False
        try:
            expiry_date = date.fromisoformat(expiry_str)
            days_left = (expiry_date - now_ist.date()).days
            return days_left > EXPIRY_BUFFER_DAYS
        except Exception:
            return False'''

new_has_expiry = '''    def _has_expiry_remaining(self, position: Any, now_ist: datetime) -> bool:
        # Bug #18 & #19: Handle expiry metadata format variations with clear logging
        expiry_str = getattr(position, "expiry", None) or (position.payload or {}).get("expiry") if hasattr(position, "payload") else None
        if not expiry_str:
            logger.debug("No expiry string found on position %s", getattr(position, "id", "unknown"))
            return False
        # Try multiple date formats
        parsed = None
        for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%Y/%m/%d", "%d/%m/%Y"):
            try:
                expiry_date = datetime.strptime(expiry_str, fmt).date()
                parsed = expiry_date
                break
            except ValueError:
                continue
        if parsed is None:
            try:
                parsed = date.fromisoformat(expiry_str)
            except ValueError as exc:
                logger.warning("Could not parse expiry date '%s' for position %s: %s", expiry_str, getattr(position, "id", "unknown"), exc)
                return False
        days_left = (parsed - now_ist.date()).days
        result = days_left > EXPIRY_BUFFER_DAYS
        logger.debug("Position %s: expiry=%s days_left=%d buffer=%d result=%s", 
                     getattr(position, "id", "unknown"), expiry_str, days_left, EXPIRY_BUFFER_DAYS, result)
        return result'''

if old_has_expiry in content:
    content = content.replace(old_has_expiry, new_has_expiry)
    print('Fixed Bug #18/19: _has_expiry_remaining handles format variations')
else:
    print('WARNING: Could not find _has_expiry_remaining pattern')

# Bug #18 & #19: Fix confidence evaluation in main exit logic - handle exceptions gracefully
# The _evaluate_index_next_day_confidence already has try/except, but the main logic
# could add better logging when confidence is 0 due to evaluation failure

old_exit_logic = '''                if is_index and has_expiry and not tp_hit and carry_eligible:
                    confidence = await self._evaluate_index_next_day_confidence(
                        position.symbol,
                        position.exchange,
                        position.side,
                        float(position.entry_price),
                        float(position.stop_loss),
                        float(position.take_profit),
                    )
                    
                    if confidence >= INDEX_CONFIDENCE_THRESHOLD:
                        logger.info(
                            "INDEX HOLD: %s %s confidence=%d%% >= %d%%, skipping 15:20 exit",
                            position.symbol, position.side, confidence, INDEX_CONFIDENCE_THRESHOLD
                        )
                        results["held"] += 1
                        results["details"].append({
                            "symbol": position.symbol,
                            "exchange": position.exchange,
                            "action": "held_overnight",
                            "reason": f"index_confidence_{confidence}%",
                            "confidence": confidence,
                            "live_price": live_price,
                        })
                        continue
                    else:
                        logger.info(
                            "INDEX EXIT: %s %s confidence=%d%% < %d%%, exiting at 15:20",
                            position.symbol, position.side, confidence, INDEX_CONFIDENCE_THRESHOLD
                        )'''

new_exit_logic = '''                if is_index and has_expiry and not tp_hit and carry_eligible:
                    try:
                        confidence = await self._evaluate_index_next_day_confidence(
                            position.symbol,
                            position.exchange,
                            position.side,
                            float(position.entry_price),
                            float(position.stop_loss),
                            float(position.take_profit),
                        )
                    except Exception as exc:
                        logger.error("Index confidence evaluation failed for %s: %s", position.symbol, exc)
                        confidence = 0
                    
                    if confidence >= INDEX_CONFIDENCE_THRESHOLD:
                        logger.info(
                            "INDEX HOLD: %s %s confidence=%d%% >= %d%%, skipping 15:20 exit",
                            position.symbol, position.side, confidence, INDEX_CONFIDENCE_THRESHOLD
                        )
                        results["held"] += 1
                        results["details"].append({
                            "symbol": position.symbol,
                            "exchange": position.exchange,
                            "action": "held_overnight",
                            "reason": f"index_confidence_{confidence}%",
                            "confidence": confidence,
                            "live_price": live_price,
                        })
                        continue
                    elif confidence == 0:
                        logger.warning("Index confidence was 0 for %s (%s%% < %d%%), exiting at 15:20 due to evaluation failure",
                                       position.symbol, confidence, INDEX_CONFIDENCE_THRESHOLD)
                    else:
                        logger.info(
                            "INDEX EXIT: %s %s confidence=%d%% < %d%%, exiting at 15:20",
                            position.symbol, position.side, confidence, INDEX_CONFIDENCE_THRESHOLD
                        )'''

if old_exit_logic in content:
    content = content.replace(old_exit_logic, new_exit_logic)
    print('Fixed Bug #18/19: Main exit logic handles confidence exceptions gracefully')
else:
    print('WARNING: Could not find exit logic pattern')
    # Show the actual exit logic content
    import re
    idx = content.find('if is_index and has_expiry')
    if idx >= 0:
        print(f"Found at position {idx}: {content[idx:idx+300]}")

with open('D:\\ARAF INTELLIGENCE\\backend\\app\\services\\intraday_exit.py', 'w') as f:
    f.write(content)

print('\\nIntraday exit fixes applied')
