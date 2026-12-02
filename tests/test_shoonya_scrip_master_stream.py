import asyncio
import io
import zipfile

import httpx

from backend.app.brokers.shoonya import ShoonyaAdapter


def test_scrip_master_rows_are_delivered_in_bounded_batches():
    csv_rows = ["Exchange,Token,Symbol,TradingSymbol"]
    csv_rows.extend(
        f"NSE,{index},EQ{index},EQ{index}"
        for index in range(2050)
    )
    archive_buffer = io.BytesIO()
    with zipfile.ZipFile(archive_buffer, "w") as archive:
        archive.writestr("NSE_symbols.txt", "\n".join(csv_rows))

    async def handler(_request):
        return httpx.Response(200, content=archive_buffer.getvalue())

    adapter = ShoonyaAdapter(transport=httpx.MockTransport(handler))

    async def collect_batch_sizes():
        return [
            len(batch)
            async for batch in adapter.iter_scrip_master_batches(
                "NSE",
                batch_size=1000,
            )
        ]

    assert asyncio.run(collect_batch_sizes()) == [1000, 1000, 50]
