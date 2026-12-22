import asyncio
from patchright.async_api import async_playwright
async def main():
    async with async_playwright() as p:
        for headless in [True, False]:
            try:
                b = await p.chromium.launch(headless=headless)
                pg = await b.new_page()
                await pg.goto("https://tv.c14.co.il/", timeout=60000)
                await pg.wait_for_timeout(15000)
                t = await pg.evaluate("""async()=>{const r=await fetch('/api/products/lives/programmes?liveId[]=935227&since=2026-12-22T00%3A00%2B0000&till=2026-12-23T00%3A00%2B0000&tenantUid=n14w&lang=HEB&platform=BROWSER');return r.status+' '+(await r.text()).slice(0,300)}""")
                print("RESULT BROWSER headless=%s:" % headless, t)
                await b.close()
            except Exception as e:
                print("RESULT BROWSER headless=%s ERR" % headless, str(e)[:200])
asyncio.run(main())
