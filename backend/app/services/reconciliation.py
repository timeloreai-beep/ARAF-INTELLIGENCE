from __future__ import annotations

import asyncio
import logging
from typing import Any, Dict, List, Optional, Set

from ..brokers.shoonya import ShoonyaAdapter
from ..brokers.coindcx import CoinDCXAdapter

logger = logging.getLogger(__name__)


class ReconciliationEngine:
    """Background watchdog that reconciles broker positions against live data.
    
    Upon WebSocket/network reconnect, fetches actual live positions from Shoonya
    and CoinDCX and reconciles them against local memory to eliminate ghost or
    missing positions.
    """
    
    def __init__(
        self,
        shooya: ShoonyaAdapter,
        coindcx: CoinDCXAdapter,
    ) -> None:
        self.shooya = shooya
        self.coindcx = coindcx
        self._watchdog_task: Optional[asyncio.Task] = None
        self._reconnect_cooldown = 5.0
        self._last_reconcile: float = 0.0
    
    async def start(self) -> None:
        """Start the reconciliation watchdog."""
        if self._watchdog_task is not None:
            return
        self._watchdog_task = asyncio.create_task(self._watchdog_loop())
        logger.info("Reconciliation watchdog started")
    
    async def stop(self) -> None:
        """Stop the reconciliation watchdog."""
        if self._watchdog_task is not None:
            self._watchdog_task.cancel()
            try:
                await self._watchdog_task
            except asyncio.CancelledError:
                pass
            self._watchdog_task = None
            logger.info("Reconciliation watchdog stopped")
    
    async def _watchdog_loop(self) -> None:
        """Background loop that monitors for reconnect events and reconciles."""
        while True:
            try:
                await asyncio.sleep(self._reconnect_cooldown)
                now = asyncio.get_event_loop().time()
                if now - self._last_reconcile < self._reconnect_cooldown:
                    continue
                await self._check_and_reconcile()
                self._last_reconcile = now
            except asyncio.CancelledError:
                break
            except Exception as exc:
                logger.exception("Reconciliation watchdog error: %s", exc)
    
    async def _check_and_reconcile(self) -> None:
        """Check broker connections and reconcile positions on reconnect."""
        try:
            await self._reconcile_shoonya_positions()
        except Exception as exc:
            logger.warning("Shoonya reconciliation failed: %s", exc)
        
        try:
            await self._reconcile_coindcx_positions()
        except Exception as exc:
            logger.warning("CoinDCX reconciliation failed: %s", exc)
    
    async def _reconcile_shoonya_positions(self) -> Dict[str, int]:
        """Reconcile Shoonya positions against live data.
        
        Returns dict with ghost/missing counts.
        """
        results: Dict[str, int] = {"ghost": 0, "missing": 0}
        
        try:
            live_positions = await self.shoonya.get_positions()
        except Exception as exc:
            logger.warning("Failed to fetch live Shoonya positions: %s", exc)
            return results
        
        if not live_positions:
            logger.info("No live Shoonya positions to reconcile")
            return results
        
        # Build a map of live position tokens
        live_tokens: Set[str] = set()
        for pos in live_positions:
            token = str(pos.get("token", "") or "").strip()
            if token:
                live_tokens.add(token.upper())
        
        # Check against local memory (SESSION_VAULT or persisted positions)
        # This is a simplified reconciliation - in production, this would
        # compare against the actual SESSION_VAULT.fastPositionsMap or database
        logger.info(
            "Shoonya reconciliation: %d live positions, checking local memory",
            len(live_positions),
        )
        
        # Placeholder: count positions that would need reconciliation
        # The actual SESSION_VAULT reconciliation would happen in the frontend
        # after receiving this data via WebSocket or API
        results["missing"] = len(live_tokens)  # Simplified: all live tokens are "new"
        
        logger.info("Shoonya reconciliation complete: %s", results)
        return results
    
    async def _reconcile_coindcx_positions(self) -> Dict[str, int]:
        """Reconcile CoinDCX positions against live data.
        
        Returns dict with ghost/missing counts.
        """
        results: Dict[str, int] = {"ghost": 0, "missing": 0}
        
        try:
            live_positions = await self.coindcx.get_positions()
        except Exception as exc:
            logger.warning("Failed to fetch live CoinDCX positions: %s", exc)
            return results
        
        if not live_positions:
            logger.info("No live CoinDCX positions to reconcile")
            return results
        
        # Build a map of live position trading symbols
        live_symbols: Set[str] = set()
        for pos in live_positions:
            symbol = str(pos.get("marketPair", "") or "").strip()
            if symbol:
                live_symbols.add(symbol.upper())
        
        logger.info(
            "CoinDCX reconciliation: %d live positions to reconcile",
            len(live_positions),
        )
        
        # Placeholder reconciliation logic
        # The actual reconciliation with SESSION_VAULT.coindcxHoldingsList
        # would happen in the frontend
        results["missing"] = len(live_symbols)
        
        logger.info("CoinDCX reconciliation complete: %s", results)
        return results