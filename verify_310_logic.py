"""Verification script for Module 8A: Araf India 310 Logic (all 16 chapters)."""

import sys
import os

# Add backend to path
sys.path.insert(0, "D:\\ARAF INTELLIGENCE\\backend")

def test_imports():
    """Test that all module imports work cleanly."""
    print("Testing imports...")
    
    # Test chapter 1-8 imports
    from backend.app.quant.india_chapters_1_8 import chapter1_logic, CHAPTER1_TOPIC_IDS
    print(f"  Chapter 1-8 import OK: {len(CHAPTER1_TOPIC_IDS)} topics")
    
    # Test chapter 9-16 imports
    from backend.app.quant.india_chapters_9_16 import chapter9_logic, CHAPTER9_TOPIC_IDS
    print(f"  Chapter 9 import OK: {len(CHAPTER9_TOPIC_IDS)} topics")
    
    # Test master orchestrator
    from backend.app.quant.india_310_logic import (
        evaluate_all_chapters, compute_araf_confluence,
        auto_indian_evaluate, manual_mother_evaluate,
        TOTAL_TOPICS, CHAPTER_METADATA
    )
    print(f"  Master orchestrator import OK")
    print(f"  TOTAL_TOPICS: {TOTAL_TOPICS}")
    
    # Verify total = 310
    assert TOTAL_TOPICS == 310, f"Expected 310 topics, got {TOTAL_TOPICS}"
    print(f"  Total topics verified: {TOTAL_TOPICS} == 310 ✓")
    
    return True


def test_chapter1_loads():
    """Test Chapter 1 evaluates on sample data."""
    print("\nTesting Chapter 1 with sample OHLCV data...")
    
    from backend.app.quant.india_chapters_1_8 import chapter1_logic
    
    # Sample: 20 bars with an uptrend
    sample_data = [
        {"open": 100 + i, "high": 102 + i, "low": 98 + i, "close": 101 + i, "volume": 1000000 + i * 1000}
        for i in range(20)
    ]
    
    results = chapter1_logic(sample_data)
    
    # Should have 30 topic results
    assert len(results) == 30, f"Expected 30 topics, got {len(results)}"
    print(f"  Chapter 1: {len(results)} topics evaluated")
    
    # Check status distribution
    pass_count = sum(1 for r in results.values() if r.status == "PASS")
    fail_count = sum(1 for r in results.values() if r.status == "FAIL")
    unavailable_count = sum(1 for r in results.values() if r.status == "UNAVAILABLE")
    print(f"  PASS: {pass_count}, FAIL: {fail_count}, UNAVAILABLE: {unavailable_count}")
    
    # All scores should be numeric
    for tid, r in results.items():
        assert isinstance(r.score, (int, float)), f"Topic {tid} score not numeric: {type(r.score)}"
        assert isinstance(r.status, str), f"Topic {tid} status not string: {type(r.status)}"
        assert 0.0 <= r.confidence <= 1.0, f"Topic {tid} confidence out of range: {r.confidence}"
    
    print("  Chapter 1 validation PASSED ✓")
    return True


def test_chapter9_loads():
    """Test Chapter 9 evaluates on sample data."""
    print("\nTesting Chapter 9 with sample OHLCV data...")
    
    from backend.app.quant.india_chapters_9_16 import chapter9_logic
    
    sample_data = [
        {"open": 100 + i, "high": 102 + i, "low": 98 + i, "close": 101 + i, "volume": 1000000 + i * 1000}
        for i in range(30)
    ]
    
    results = chapter9_logic(sample_data)
    
    assert len(results) == 15, f"Expected 15 topics, got {len(results)}"
    print(f"  Chapter 9: {len(results)} topics evaluated")
    
    pass_count = sum(1 for r in results.values() if r.status == "PASS")
    fail_count = sum(1 for r in results.values() if r.status == "FAIL")
    unavailable_count = sum(1 for r in results.values() if r.status == "UNAVAILABLE")
    print(f"  PASS: {pass_count}, FAIL: {fail_count}, UNAVAILABLE: {unavailable_count}")
    
    for tid, r in results.items():
        assert isinstance(r.score, (int, float)), f"Topic {tid} score not numeric"
        assert isinstance(r.status, str), f"Topic {tid} status not string"
        assert 0.0 <= r.confidence <= 1.0, f"Topic {tid} confidence out of range: {r.confidence}"
    
    print("  Chapter 9 validation PASSED ✓")
    return True


def test_araf_confluence():
    """Test Araf confluence computation."""
    print("\nTesting Araf confluence computation...")
    
    from backend.app.quant.india_310_logic import compute_araf_confluence
    
    sample_data = [
        {"open": 100 + i, "high": 102 + i, "low": 98 + i, "close": 101 + i, "volume": 1000000 + i * 1000}
        for i in range(30)
    ]
    
    result = compute_araf_confluence(sample_data)
    
    assert "confluence_pct" in result, "Missing confluence_pct"
    assert "direction" in result, "Missing direction"
    assert "entry" in result, "Missing entry"
    assert "stop_loss" in result, "Missing stop_loss"
    assert "take_profit" in result, "Missing take_profit"
    assert "trailing_stop_loss" in result, "Missing trailing_stop_loss"
    assert "chapter_breakdown" in result, "Missing chapter_breakdown"
    
    print(f"  Confluence: {result['confluence_pct']}%")
    print(f"  Direction: {result['direction']}")
    print(f"  Entry: {result['entry']}")
    print(f"  SL: {result['stop_loss']}, TP: {result['take_profit']}")
    print(f"  Chapters: {result['chapters_analyzed']}")
    
    assert 0 <= result["confluence_pct"] <= 100, f"Confluence out of range: {result['confluence_pct']}"
    assert result["direction"] in ("BUY", "SELL", "NEUTRAL"), f"Invalid direction: {result['direction']}"
    
    print("  Araf confluence validation PASSED ✓")
    return True


def test_auto_indian():
    """Test Auto Indian evaluation."""
    print("\nTesting Auto Indian evaluation...")
    
    from backend.app.quant.india_310_logic import auto_indian_evaluate
    
    sample_data = [
        {"open": 100 + i, "high": 102 + i, "low": 98 + i, "close": 101 + i, "volume": 1000000 + i * 1000}
        for i in range(30)
    ]
    
    result = auto_indian_evaluate(sample_data, category="indian", base_side="BUY", ltp=101)
    
    assert "auto_trade_eligible" in result, "Missing auto_trade_eligible"
    assert "confluence_pct" in result, "Missing confluence_pct"
    assert "direction" in result, "Missing direction"
    assert "entry" in result, "Missing entry"
    assert "sl" in result, "Missing sl"
    assert "tp" in result, "Missing tp"
    assert "tsl" in result, "Missing tsl"
    assert "araf_score" in result, "Missing araf_score"
    
    print(f"  Auto Indian: eligible={result['auto_trade_eligible']}, score={result['araf_score']}%")
    print("  Auto Indian validation PASSED ✓")
    return True


def test_manual_mother():
    """Test Manual Mother evaluation."""
    print("\nTesting Manual Mother evaluation...")
    
    from backend.app.quant.india_310_logic import manual_mother_evaluate
    
    sample_data = [
        {"open": 100 + i, "high": 102 + i, "low": 98 + i, "close": 101 + i, "volume": 1000000 + i * 1000}
        for i in range(30)
    ]
    
    result = manual_mother_evaluate(sample_data, custom_score=85, custom_direction="BUY")
    
    assert "manual_override" in result, "Missing manual_override"
    assert "custom_score" in result, "Missing custom_score"
    assert "auto_confluence" in result, "Missing auto_confluence"
    assert "adjusted_score" in result, "Missing adjusted_score"
    assert "direction" in result, "Missing direction"
    
    print(f"  Manual Mother: auto={result['auto_confluence']}%, adjusted={result['adjusted_score']}%, dir={result['direction']}")
    print("  Manual Mother validation PASSED ✓")
    return True


def test_pytest_compatibility():
    """Ensure the module has no syntax errors and is pytest-compatible."""
    print("\nTesting pytest compatibility...")
    
    # Just verify the module can be imported without errors
    # This is a syntax check
    import importlib
    
    modules = [
        "backend.app.quant.india_chapters_1_8",
        "backend.app.quant.india_chapters_9_16",
        "backend.app.quant.india_310_logic",
    ]
    
    for mod_name in modules:
        try:
            importlib.import_module(mod_name)
            print(f"  {mod_name}: OK")
        except Exception as e:
            print(f"  {mod_name}: ERROR - {e}")
            raise
    
    print("  pytest compatibility check PASSED ✓")
    return True


def main():
    """Run all verification tests."""
    print("=" * 60)
    print("MODULE 8A VERIFICATION: Araf India 310 Logic")
    print("=" * 60)
    
    tests = [
        test_imports,
        test_chapter1_loads,
        test_chapter9_loads,
        test_araf_confluence,
        test_auto_indian,
        test_manual_mother,
        test_pytest_compatibility,
    ]
    
    passed = 0
    failed = 0
    
    for test in tests:
        try:
            test()
            passed += 1
        except Exception as e:
            print(f"  FAILED: {test.__name__}: {e}")
            import traceback
            traceback.print_exc()
            failed += 1
    
    print("\n" + "=" * 60)
    print(f"RESULTS: {passed} passed, {failed} failed out of {len(tests)} tests")
    print("=" * 60)
    
    if failed > 0:
        sys.exit(1)
    else:
        print("ALL VERIFICATION TESTS PASSED ✓")
        sys.exit(0)


if __name__ == "__main__":
    main()