from pathlib import Path
from playwright.sync_api import sync_playwright
import os
root=Path(__file__).resolve().parent.parent
for k in ('TEMP','TMP','TMPDIR'):os.environ[k]=str(root/'temp')
with sync_playwright() as pw:
    b=pw.chromium.launch(executable_path='C:/Program Files/Google/Chrome/Application/chrome.exe',headless=True)
    p=b.new_page(viewport={'width':1410,'height':950})
    errors=[];p.on('pageerror',lambda e:errors.append(str(e)))
    p.goto((root/'Astra与法师复盘.html').as_uri())
    assert p.locator('#tabs button').count()==6
    for mode in ('api','codex'):
        p.click(f'button[data-v={mode}]')
        print(mode,p.inner_text('#record'),p.inner_text('#summary'))
        for j in range(6):
            p.locator('#tabs button').nth(j).click()
            p.locator('#end').click()
            p.locator('#next').click()
            assert p.locator('#options p.chosen').count()==1 and int(p.locator('#slider').input_value())>2
            assert p.locator('#state div').count()==2
    p.click('button[data-v=lethal]')
    assert p.locator('#cases article').count()==16
    p.set_viewport_size({'width':390,'height':800})
    for mode in ('lethal','api'):
        p.click(f'button[data-v={mode}]')
        assert p.evaluate('document.documentElement.scrollWidth<=innerWidth+2')
    assert not errors,errors
    b.close()
    print('OK')
