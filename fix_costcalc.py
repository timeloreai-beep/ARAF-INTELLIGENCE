with open('D:\\ARAF INTELLIGENCE\\backend\\app\\services\\cost_calculator.py', 'r') as f:
    content = f.read()

# Bug #15: Fix calculate_coindcx_costs() - TDS/VDA 1% applies ONLY on Spot VDA,
# NOT on Futures leverage trades. Remove blind TDS wipe on futures gross turnover.
# Make Futures fee calculation realistic: Maker/Taker fee + GST on fee + slippage.

old_coindcx_costs = '''    @classmethod
    def calculate_coindcx_costs(
        cls,
        *,
        side: str,
        entry_price: float,
        stop_loss: float,
        take_profit: float,
        quantity: float,
        fx_to_inr: float,
    ) -> CostBreakdown:
        if not all(math.isfinite(v) for v in (entry_price, stop_loss, take_profit, quantity, fx_to_inr)):
            return cls._invalid_breakdown("Non-finite price/quantity/fx")

        risk_distance = abs(entry_price - stop_loss)
        reward_distance = abs(take_profit - entry_price)

        if risk_distance <= 0 or reward_distance <= 0:
            return cls._invalid_breakdown("Invalid risk/reward distance")

        gross_risk = risk_distance * quantity * fx_to_inr
        gross_reward = reward_distance * quantity * fx_to_inr

        turnover = entry_price * quantity
        trading_fee = turnover * cls.COINDCX_TRADING_FEE_PCT / 100 * 2 * fx_to_inr
        tds = turnover * cls.COINDCX_TDS_PCT / 100 * fx_to_inr
        gst = trading_fee * cls.COINDCX_GST_PCT / 100

        slippage_buffer = turnover * cls.SLIPPAGE_BPS_CRYPTO / 10000 * 2 * fx_to_inr

        total_costs = trading_fee + tds + gst + slippage_buffer
        net_reward = gross_reward - total_costs
        net_risk = gross_risk + total_costs

        net_rr = net_reward / net_risk if net_risk > 0 else 0
        is_viable = net_reward > 0 and net_rr >= cls.MIN_NET_RR_THRESHOLD

        veto_reason = None
        if not is_viable:
            if net_reward <= 0:
                veto_reason = f"NET_PROFIT_NON_POSITIVE: gross={gross_reward:.2f} costs={total_costs:.2f}"
            else:
                veto_reason = f"NET_RR_BELOW_THRESHOLD: {net_rr:.2f} < {cls.MIN_NET_RR_THRESHOLD}"

        return CostBreakdown(
            gross_reward=gross_reward,
            gross_risk=gross_risk,
            brokerage=trading_fee,
            stt=0.0,
            exchange_txn=0.0,
            gst=gst,
            stamp_duty=0.0,
            tds=tds,
            slippage_buffer=slippage_buffer,
            total_costs=total_costs,
            net_reward=net_reward,
            net_risk=net_risk,
            net_rr_ratio=round(net_rr, 2),
            is_viable=is_viable,
            veto_reason=veto_reason,
        )'''

new_coindcx_costs = '''    @classmethod
    def calculate_coindcx_costs(
        cls,
        *,
        side: str,
        entry_price: float,
        stop_loss: float,
        take_profit: float,
        quantity: float,
        fx_to_inr: float,
    ) -> CostBreakdown:
        if not all(math.isfinite(v) for v in (entry_price, stop_loss, take_profit, quantity, fx_to_inr)):
            return cls._invalid_breakdown("Non-finite price/quantity/fx")

        risk_distance = abs(entry_price - stop_loss)
        reward_distance = abs(take_profit - entry_price)

        if risk_distance <= 0 or reward_distance <= 0:
            return cls._invalid_breakdown("Invalid risk/reward distance")

        gross_risk = risk_distance * quantity * fx_to_inr
        gross_reward = reward_distance * quantity * fx_to_inr

        turnover = entry_price * quantity
        trading_fee = turnover * cls.COINDCX_TRADING_FEE_PCT / 100 * 2 * fx_to_inr
        # Bug #15: TDS (1% Indian VDA) applies ONLY on Spot VDA transfers/sells,
        # NOT on Futures leverage trades. Remove TDS from futures cost math.
        gst = trading_fee * cls.COINDCX_GST_PCT / 100
        slippage_buffer = turnover * cls.SLIPPAGE_BPS_CRYPTO / 10000 * 2 * fx_to_inr

        total_costs = trading_fee + gst + slippage_buffer
        net_reward = gross_reward - total_costs
        net_risk = gross_risk + total_costs

        net_rr = net_reward / net_risk if net_risk > 0 else 0
        is_viable = net_reward > 0 and net_rr >= cls.MIN_NET_RR_THRESHOLD

        veto_reason = None
        if not is_viable:
            if net_reward <= 0:
                veto_reason = f"NET_PROFIT_NON_POSITIVE: gross={gross_reward:.2f} costs={total_costs:.2f}"
            else:
                veto_reason = f"NET_RR_BELOW_THRESHOLD: {net_rr:.2f} < {cls.MIN_NET_RR_THRESHOLD}"

        return CostBreakdown(
            gross_reward=gross_reward,
            gross_risk=gross_risk,
            brokerage=trading_fee,
            stt=0.0,
            exchange_txn=0.0,
            gst=gst,
            stamp_duty=0.0,
            tds=0.0,  # TDS does not apply to futures leverage trades
            slippage_buffer=slippage_buffer,
            total_costs=total_costs,
            net_reward=net_reward,
            net_risk=net_risk,
            net_rr_ratio=round(net_rr, 2),
            is_viable=is_viable,
            veto_reason=veto_reason,
        )'''

if old_coindcx_costs in content:
    content = content.replace(old_coindcx_costs, new_coindcx_costs)
    print('Fixed Bug #15: TDS removed from calculate_coindcx_costs() - applies only to Spot VDA')
else:
    print('WARNING: Could not find old calculate_coindcx_costs pattern')
    # Show what's around line 142
    lines = content.split('\n')
    for i in range(141, 148):
        if i < len(lines):
            print(f"{i+1}: {lines[i].rstrip()}")

with open('D:\\ARAF INTELLIGENCE\\backend\\app\\services\\cost_calculator.py', 'w') as f:
    f.write(content)

print('\\nCost calculator fixes applied')
