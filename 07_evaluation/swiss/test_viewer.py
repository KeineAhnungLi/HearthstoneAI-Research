from pathlib import Path
import sys,os
from playwright.sync_api import sync_playwright
home=Path(__file__).resolve().parent
for k in ('TMP','TEMP','TMPDIR'):os.environ[k]=str(home/'temp')
preview='--sample'in sys.argv
url=(home/('temp/preview.html' if preview else '瑞士轮战报.html')).as_uri()
with sync_playwright() as pw:
    browser=pw.chromium.launch(executable_path='C:/Program Files/Google/Chrome/Application/chrome.exe',headless=True)
    tab=browser.new_page(viewport={'width':1450,'height':960})
    errors=[];tab.on('pageerror',lambda e:errors.append(str(e)))
    tab.goto(url);tab.wait_for_selector('#ranks tr',timeout=30000)
    assert tab.locator('#ranks tr').count()==140
    first=tab.locator('#detail h2').inner_text()
    assert tab.locator('.slot').count()==(4 if preview else 10)
    tab.click('#dh');assert tab.locator('#ranks tr').count()==15
    tab.click('#sn');assert tab.locator('#ranks tr').count()==9
    tab.locator('.slot button.flip').first.click()
    assert tab.locator('#modal[open] .dual').count()==1
    assert tab.locator('#modal .mark').count()==1
    tab.click('#end');tab.click('#jump');tab.click('#close')
    tab.click('#all');tab.select_option('#hero','mage')
    assert tab.locator('#ranks tr').count()==50
    tab.fill('#q','m01');assert tab.locator('#ranks tr').count()==4
    tab.locator('#ranks tr').last.click()
    tab.locator('.slot button').first.click()
    assert tab.locator('#modal[open] .step').count()>3
    tab.click('#close')
    tab.set_viewport_size({'width':390,'height':810});assert tab.evaluate('document.documentElement.scrollWidth<=innerWidth+2')
    assert not errors,errors
    print(first,'offline viewer passed')
    browser.close()
