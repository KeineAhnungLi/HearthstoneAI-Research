"""Read-only browser smoke test for offline comparison pages."""
from pathlib import Path
from playwright.sync_api import sync_playwright
import sys,os
H=Path(__file__).resolve().parent
for k in ('TMP','TEMP','TMPDIR'):os.environ[k]=str(H.parent/'temp')
preview='--sample'in sys.argv
with sync_playwright() as p:
    browser=p.chromium.launch(executable_path='C:/Program Files/Google/Chrome/Application/chrome.exe',headless=True)
    page=browser.new_page(viewport={'width':1450,'height':1010})
    errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
    url=(H/('preview.html'if preview else '策略对照.html')).as_uri()
    page.goto(url);page.wait_for_selector('.pick',timeout=14000)
    assert page.locator('#exp option').count()==(1 if preview else 4)
    assert page.locator('.metric').count()==4 and page.locator('.row.focus').count()==1
    for i in range(page.locator('#exp option').count()):
        page.select_option('#exp',str(i));page.select_option('#flips','all')
        assert page.locator('.pick').count()==384
        page.select_option('#opp','dh');assert page.locator('.pick').count()==128
        page.select_option('#deck','m05');assert page.locator('.pick').count()==4
        page.locator('.pick').last.click()
        page.select_option('#opp','');page.select_option('#deck','')
        page.select_option('#flips','down');assert page.locator('.pick').count()>0
        page.locator('#next').click();page.locator('#prev').click()
    if not preview:
        page.goto(url+'?round=3&seed=91700901&seat=2&step=48')
        page.wait_for_selector('.row.focus')
        assert '激寒急流' in page.locator('.row.focus').inner_text()
        assert '结束回合' in page.locator('.row.focus').inner_text()
        page.set_viewport_size({'width':390,'height':800})
        assert page.evaluate('document.body.scrollWidth<=innerWidth+2')
    assert not errors,errors
    browser.close()
print('Offline page OK')
