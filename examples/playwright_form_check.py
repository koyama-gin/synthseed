"""Optional end-to-end demo: synthetic browser form only; no websites, no networking."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from synthseed import generate, LOCALES, EDGES
from playwright.sync_api import sync_playwright

HTML = """<!doctype html><html lang="en"><meta charset="utf-8"><title>SynthSeed fixture round-trip</title>
<style>body{font:16px system-ui;max-width:670px;margin:40px auto;padding:20px;color:#18364b;background:#f2f7f9}
form{background:white;padding:24px;border-radius:12px}label{display:block;margin:12px 0}input,textarea{display:block;width:100%;box-sizing:border-box;padding:10px;border:1px solid #aac3d0;border-radius:6px;font:inherit}button{background:#115e75;color:white;padding:10px 20px;border:0;border-radius:8px}pre{white-space:pre-wrap;background:#ecf9f2;padding:14px;border-radius:8px}</style>
<h1>SynthSeed</h1><p>Offline QA fixture form · synthetic data only</p>
<form id="form"><label>Display name<input name="display_name"></label><label>Email<input name="email" type="email"></label>
<label>Address<input name="address"></label><label>Unicode edge case<textarea name="note" rows="3"></textarea></label><button type="submit">Save fixture</button></form>
<pre id="result" aria-live="polite"></pre>
<script>document.getElementById("form").addEventListener("submit", e=>{e.preventDefault();const f=new FormData(e.target);document.getElementById("result").textContent=JSON.stringify(Object.fromEntries(f),null,2)})</script></html>"""

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--chromium", help="Optional installed Chromium executable")
    p.add_argument("--screenshot", type=Path, help="Save one screenshot of the synthetic form")
    a=p.parse_args()
    total=0; errors=[]; requests=[]
    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=a.chromium)
        page=browser.new_page(viewport={"width":800,"height":900})
        page.on("pageerror",lambda exc: errors.append(str(exc)))
        page.on("request",lambda req: requests.append(req.url))
        page.set_content(HTML)
        for locale in LOCALES:
            for record in generate(42, locale, len(EDGES), True):
                selected={k:record[k] for k in ("display_name","email","address","note")}
                for k,v in selected.items(): page.locator(f'[name="{k}"]').fill(v)
                page.get_by_role("button", name="Save fixture").click()
                actual=json.loads(page.locator("#result").inner_text())
                assert actual==selected, (locale, total, actual, selected)
                total+=1
        if a.screenshot:
            selected={k:v for k,v in next(iter(generate(42,"ja_JP",1,True))).items() if k in ("display_name","email","address","note")}
            for k,v in selected.items(): page.locator(f'[name="{k}"]').fill(v)
            page.get_by_role("button",name="Save fixture").click()
            page.screenshot(path=str(a.screenshot))
        browser.close()
    assert not requests, requests
    assert not errors, errors
    print(json.dumps({"fixture_count":total,"loc_count":len(LOCALES),"edge_count":len(EDGES),"requests":len(requests),"errors":len(errors),"ok":True}))

if __name__=="__main__":
    main()
