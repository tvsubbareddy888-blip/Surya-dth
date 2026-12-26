import os
import sys
import json
import urllib.request
from datetime import datetime, timedelta
from dotenv import load_dotenv

sys.path.insert(0, 'C:\\SuryaDTH')
load_dotenv('C:\\SuryaDTH\\.env')

from core.browser import BrowserManager
from core.website import Website
from utils.login import Login
from utils.selection import Selection
from modules.lco_dashboard import LCO_Dashboard
from modules.gobtn_click import GOBTN_Click

PHOENIX_USERNAME = os.getenv("PHOENIX_USERNAME") or "11036318"
PHOENIX_PASSWORD = os.getenv("PHOENIX_PASSWORD") or "Tvsreddy@2021"
RENDER_URL = 'https://surya-dth.onrender.com'
MIN_EXPECTED = 1000   # ఇంతకంటే తక్కువ records వస్తే scrape మళ్ళీ చేస్తుంది
MAX_ATTEMPTS = 3

async def select_all_records(page, operator):
    try:
        await page.select_option('#ddlPageSize', value='-1')
        await page.wait_for_timeout(1000)
        return True
    except:
        pass
    try:
        await page.evaluate("""
            () => {
                const sel = document.querySelector('#ddlPageSize');
                if(sel) {
                    sel.value = '-1';
                    sel.dispatchEvent(new Event('change', {bubbles: true}));
                }
            }
        """)
        await page.wait_for_timeout(1000)
        return True
    except:
        pass
    return False

async def scrape_renewal_dates(operator, page):
    results = []
    try:
        dashboard = LCO_Dashboard(page)
        await dashboard.open_lco_dashboard()
        await page.wait_for_timeout(2000)
        await select_all_records(page, operator)
        gobtn = GOBTN_Click(page)
        clicked = await gobtn.click_go_button()
        if clicked:
            await page.wait_for_timeout(3000)
            await page.wait_for_load_state("networkidle")
            await page.wait_for_timeout(5000)
            try:
                await page.wait_for_function(
                    "document.querySelectorAll('#divSubscribers table tbody tr').length > 10",
                    timeout=30000
                )
            except:
                pass
            # Rows పెరగడం ఆగే వరకు ఆగు (పాక్షికంగా load అయినప్పుడే చదవకూడదు)
            last_count, stable = -1, 0
            for _ in range(40):
                cnt = await page.evaluate("document.querySelectorAll('#divSubscribers table tbody tr').length")
                if cnt == last_count and cnt > 10:
                    stable += 1
                    if stable >= 3:
                        break
                else:
                    stable = 0
                last_count = cnt
                await page.wait_for_timeout(2000)
            print(f'[{operator}] Rows loaded: {last_count}')
            await page.wait_for_timeout(2000)
            try:
                await page.wait_for_selector("#divSubscribers table", timeout=60000)
            except:
                print(f'[{operator}] Table not found after 60s')
                return results
            table = page.locator("#divSubscribers table")
            records = await table.evaluate("""
            (table) => {
                const rows = [...table.querySelectorAll("tbody tr")];
                return rows.map(r => {
                    const td = r.querySelectorAll("td");
                    return {
                        vc: td[1] ? td[1].innerText.trim() : '',
                        status: td[3] ? td[3].innerText.trim() : '',
                        renewal: td[6] ? td[6].innerText.trim() : ''
                    };
                });
            }
            """)
            for r in records:
                vc = r.get('vc', '').strip()
                renewal = r.get('renewal', '').strip()
                status = r.get('status', '').strip()
                if vc and renewal:
                    results.append({
                        'vc': vc,
                        'renewal': renewal,
                        'status': status,
                        'operator': operator
                    })
            print(f'[{operator}] Total: {len(results)} records')
    except Exception as e:
        print(f'[{operator}] Error: {e}')
    return results

def save_to_firebase(results):
    try:
        payload = json.dumps({'renewals': results}).encode('utf-8')
        req = urllib.request.Request(
            f'{RENDER_URL}/renewalSync/save',
            data=payload,
            headers={'Content-Type': 'application/json'},
            method='POST'
        )
        with urllib.request.urlopen(req, timeout=300) as response:
            data = json.loads(response.read().decode())
            print(f'[FIREBASE] {data.get("saved",0)}/{data.get("total",0)} renewal dates saved!')
            return data
    except Exception as e:
        print(f'[FIREBASE] Error: {e}')
        return None

import asyncio

async def run_renewal_sync():
    print(f'[RENEWAL SYNC] Starting at {datetime.now().strftime("%Y-%m-%d %H:%M:%S")}')
    all_results = []

    print('\n[DISH TV] Starting...')
    browser = BrowserManager()
    try:
        page = await browser.start()
        await Website(page).open_site()
        await Login(page, PHOENIX_USERNAME, PHOENIX_PASSWORD).perform_login()
        await page.wait_for_timeout(3000)
        await Selection(page).choose_dishtv()
        await page.wait_for_timeout(3000)
        dish_results = []
        for attempt in range(1, MAX_ATTEMPTS + 1):
            dish_results = await scrape_renewal_dates("DISH", page)
            if len(dish_results) >= MIN_EXPECTED:
                break
            print(f'[DISH TV] Attempt {attempt}: {len(dish_results)} records (< {MIN_EXPECTED}) - retrying...')
            await page.wait_for_timeout(5000)
        all_results.extend(dish_results)
        print(f'[DISH TV] Done! {len(dish_results)} records')
    except Exception as e:
        print(f'[DISH TV] Error: {e}')
    finally:
        await browser.stop()

    print(f'\n[TOTAL] {len(all_results)} renewal dates scraped')
    if all_results:
        save_to_firebase(all_results)
    print(f'[RENEWAL SYNC] Done at {datetime.now().strftime("%Y-%m-%d %H:%M:%S")}')

def scheduler():
    import time
    print('[RENEWAL SCHEDULER] Started')
    print('[RENEWAL SCHEDULER] Runs daily at 6AM IST')

    while True:
        now = datetime.now()
        next_run = now.replace(hour=0, minute=30, second=0, microsecond=0)
        if next_run <= now:
            next_run += timedelta(days=1)
        wait_seconds = (next_run - now).total_seconds()
        hrs = int(wait_seconds // 3600)
        mins = int((wait_seconds % 3600) // 60)
        print(f'[RENEWAL SCHEDULER] Next run in {hrs}h {mins}m (IST 06:00 AM)')
        time.sleep(wait_seconds)
        asyncio.run(run_renewal_sync())

if __name__ == '__main__':
    if len(sys.argv) > 1 and sys.argv[1] == '--now':
        print('[TEST] Running immediately...')
        asyncio.run(run_renewal_sync())
    else:
        scheduler()
