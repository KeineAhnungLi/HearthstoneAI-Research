"""Offline local report smoke test with a fresh, temporary browser profile."""
from pathlib import Path
from playwright.sync_api import sync_playwright
import os
H=Path(__file__).resolve().parent
for k in ('TMPDIR','TEMP','TMP'):os.environ[k]=str(H.parent/'temp')
with sync_playwright() as p:
    b=p.chromium.launch(executable_path='C:/Program Files/Google/Chrome/Application/chrome.exe',headless=True)
    page=b.new_page(viewport={'width':1460,'height':1000})
    errors=[]
    page.on('pageerror',lambda e:errors.append(str(e)))
    page.goto((H/'构筑对比.html').as_uri())
    assert page.locator('#rows .row-button').count()==32
    page.locator('#filter').select_option('zero')
    assert page.locator('#rows .row-button').count()==10
    page.locator('#filter').select_option('all')
    page.locator('#search').fill('m05')
    assert page.locator('#rows .row-button').count()==1 and page.locator('#weights').get_attribute('href')=='weights/m05/best.pt'
    assert page.locator('#flips button').count()==4
    page.locator('#flip-title').click()
    page.locator('#flips button').last.click()
    assert page.locator('#tape tr.focus').count()==1
    page.locator('#search').fill('m19')
    assert page.locator('#deck-code code').text_content().startswith('AA')
    page.locator('#search').fill('')
    assert not errors,errors
    b.close()
print('Offline UI verified')
