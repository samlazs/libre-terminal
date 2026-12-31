"""Real keys, clicks, saved rows and offline chat through the loopback app."""
import json
import sys
from pathlib import Path

from _browser import find_browser
from _common import check, done

if not find_browser():
    print("test_ai_panel: skipped: Microsoft Edge / Chrome not found")
    print("test_ai_panel: 0 checks passed")
    sys.exit(0)  # lt-allow: browser is optional outside the strict suite

from _cdp import Page  # noqa: E402
from _routes import serve  # noqa: E402
from ai import providers, service, workspaces  # noqa: E402

pictures = Path(sys.argv[sys.argv.index("--pictures") + 1]) if "--pictures" in sys.argv else None
config = dict(providers.DEFAULTS, mode="local", local_model="Offline", allowed_providers=["local:ollama"])
providers.load_config = lambda: config
received = []


def answer(turn, message, *_):
    received.append((message, turn.context, turn.history))
    return {"text": "A short reply.", "notices": ["Earlier messages were shortened. Your question is unchanged."]}


service.RUNNER = answer
ws = workspaces.create("Operating results")
workspaces.add_chat(ws["id"], "assistant", "Archive before row evidence.")
filing = "https://www.sec.gov/Archives/edgar/data/50863/000005086325000009/intc-20241228.htm"
row = dict(view="financials", entity="INTC", period="FY2024", basis="Reported", field="revenue", label="Revenue", unit="USD", scale=1000000,
           value=53101, as_of="2024-12-28", filing_url=filing, sources=[{"name": "SEC", "detail": "10-K"}],
           dataset="t1", row=3, context={"name": "Intel Corp", "period_ending": "2024-12-28"})
foreign = dict(row, entity="SHOP.TO", context={"name": "Canadian example"}, unit="CAD", value=8530,
               filing_url=None, sources=[{"name": "Example", "url": "https://example.org/report"}])
calc = dict(row, view="calc", field="gross_margin", label="Gross margin", expression="gross / sales * 100", value=34.8, unit="%", scale=1,
            inputs={"gross": dict(row, field="gross_profit", label="Gross profit", value=18479), "sales": row}, sources=[], filing_url=None)
text = "## Year in review\nIllustrative figures for FY2024.\n"
figures = []


def figure(prefix, raw, state="Named", fact=row, **extra):
    global text
    text += prefix
    start = len(text.encode("utf-16-le")) // 2
    figures.append(dict(raw=raw, start=start, end=start+len(raw), state=state, fact=fact, **extra))
    text += raw


figure("\n📊 Intel recorded **", "$53.1B")
figure("** in revenue. Gross margin was ", "34.8%", "Calculated", calc)
figure(". Compare that with the Canadian example at ", "CAD 8.53B", fact=foreign)
figure(".\n\n- Net income of ", "$18.756B", "Conflict", dict(row, field="net_income", label="Net income", scope="attributable", value=-18756), why=["sign"])
figure(" needs a second look.\n- The forecast of ", "$61.7B", "Not found", None, why=["absent"])
figure(" has no supporting row.\n- The basis for ", "$1.23", "Unclear", None, why=["ambiguous"],
       candidates=[dict(row, field="eps", label="EPS", basis=k, value=1.23, unit="USD/share", scale=1) for k in ("basic", "diluted")])
text += " is missing.\n\n### Revenue by quarter\n| Period | Revenue |\n|---|---:|"
for year in range(2022, 2025):
    for i in range(1, 5):
        period = f"Q{i} FY{year}"
        amount = 12 + i / 2
        figure(f"\n| {period} | ", f"${amount}B", fact=dict(row, row=len(figures), period=period, value=amount*1000, context={}, filing_url=None))
        text += " |"
text += "\n\n### Reading the results\nSeasonality matters when comparing quarters. See the entries above for the underlying amounts and reporting dates."
workspaces.add_chat(ws["id"], "assistant", text, {"evidence": figures, "allowed_urls": ["https://example.org/report"]})
server, url = serve()
page = Page(url + "#/markets/overview", 2560, 1440)
js = page.js


def picture(name):
    if pictures:
        pictures.mkdir(exist_ok=True)
        page.picture(pictures / (name + ".png"))


def click(selector):
    js(f"document.querySelector({json.dumps(selector)}).scrollIntoView({{block:'nearest'}})")
    page.click(selector)


try:
    page.until("!!window.T?.S?.booted", "application ready")
    page.click("#btn-ai")
    page.until("document.body.innerText.includes('Year in review')", "saved answer")
    js("window.q = s => document.querySelector(s); window.read = () => q('.ai-evidence').innerText; 1")
    check(js("q('.ai-log').innerText.includes('No figure evidence')"), "old answer says it lacks evidence")
    check(js("document.querySelectorAll('.ai-figure').length") == len(figures), "precise offsets in bold and tables after an emoji")
    for style in ("pro", "glass", "standard"):
        look = "" if style == "standard" else style
        js(f"T.appearance.choose({json.dumps(look)}, false); 1")
        check(js("q('.style-switch button[aria-pressed=true]').dataset.look") == look, "selected style " + style)
        if style == "standard":
            page.size(1024, 768)
        js("q('.ai-log').scrollTop=0")
        check(js("q('.ai-proof-summary').innerText.includes('1 conflict, 1 not found, 1 unclear of 18 figures')"), "problems first")
        picture(style + "-answer")
        x, y = js("(() => {const r=q('.ai-figure').getBoundingClientRect();return [r.left+3,r.top+4]})()")
        page.move(x, y)
        expected = "Intel Corp · fiscal year 2024 · Revenue · Reported · 53.101 billion USD"
        check(js("q('.ai-cell-hint')?.textContent") == expected, "hover names the cell")
        page.move(1, 1)
        js("q('.ai-figure').blur(); q('.ai-figure').focus()")
        check(js("q('.ai-cell-hint')?.textContent") == expected, "focus names the cell")
        picture(style + "-hint")
        click(".ai-figure")
        check(js("q('.ai-proof-body').firstChild.textContent") == expected, "same identity first in panel")
        check(js("read().includes('53,101') && read().includes('USD') && read().includes('million') && read().includes('Intel Corp')"), style + " source row")
        check(js("q('.ai-evidence a').href") == filing, "direct filing")
        page.press("ArrowRight")
        check(js("['gross / sales * 100','18,479','53,101','Reported','FY2024','2024-12-28'].every(x=>read().includes(x))"), "both operands")
        check(js("read().split('FY2024').length===2 && !read().includes('gross_margin') && read().includes('Financial statements')"),
              "shared identity once with readable row labels")
        picture(style + "-calculation")
        page.press("ArrowRight")
        check(js("read().includes('SHOP.TO') && read().includes('CAD') && q('.ai-evidence a').href==='https://example.org/report'"), "non-US row")
        page.press("ArrowRight")
        check(js("read().includes('Conflict') && read().includes('-18,756')"), "opposite sign preserved")
        page.press("ArrowRight")
        check(js("read().includes('Not found') && !q('.ai-evidence a')"), "no invented link")
        page.press("ArrowRight")
        check(js("read().includes('Unclear') && read().includes('basic') && read().includes('diluted')"), "alternatives")
        page.press("Escape")
        check(js("document.activeElement===q('.ai-figure')"), "focus restored")
        page.press("Enter")
        check(js("!!q('.ai-evidence')"), "opens from keyboard")
        page.press("Escape")
    js("Object.defineProperty(navigator,'clipboard',{value:{writeText:async s=>window.copied=s}}); 1")
    click(".ai-msg.bot:last-child .ai-copy-btn")
    check(filing in js("copied") and "gross / sales * 100" in js("copied") and "SHOP.TO" in js("copied"), "cited copy")
    check("$12.5B[7]" in js("copied") and "$12.5B[11]" in js("copied") and "[11] $12.5B" in js("copied"), "same amount, different references")
    check(js("""(() => {
        const box=T.ai._test.messageNode({role:'assistant', final:{text:'A partial response.', stopped:'refusal', denied:['tool']}});
        return box.textContent.includes('rephrasing') && box.textContent.includes('already shown');
    })()"""), "refusal and stopped reply have next steps")
    check(js("""(() => {
        const md=T.ai.renderMarkdownSafe('100 100', {figures:[
          {raw:'100',state:'Conflict',start:4,end:7}, {raw:'999',state:'Calculated',start:0,end:3}]});
        return md.querySelectorAll('.ai-figure').length===1 && md.firstChild.firstChild.textContent==='100 ';
    })()"""), "never guess an offset from the displayed amount")
    check(js("""(() => {
        const md=T.ai.renderMarkdownSafe('100 200 300', {figures:[
          {raw:'100',state:'Uncited',start:0,end:3}, {raw:'200',state:'Unclear',why:['uncited'],start:4,end:7},
          {raw:'300',state:'Uncited',start:8,end:11}]});
        return !md.querySelector('button') && md.evidence.summary.textContent==='3 figures without a source' &&
          md.evidence.cited()==='100 200 300';
    })()"""), "uncited numbers are plain text in chat and copy, including saved replies")
    page.size(2560, 1440)
    js("T.appearance.choose('pro', false); 1")
    click(".ai-ctx-pill")
    click(".ai-input")
    page.type("Review this selection")
    click(".ai-review")
    page.until("!!q('.ai-share')", "preview")
    check(not received and js("q('.ai-share').innerText.includes('Ollama on this computer') && !q('.ai-share').innerText.includes('screen_context')"),
          "selection preview before provider call")
    check(js("q('.ai-share').textContent.includes('screen_context') && document.querySelectorAll('.ai-share-cards input').length>1"),
          "individual cards with exact text behind a fold")
    click(".ai-share-cards input")
    page.until("!q('.ai-share .primary').disabled", "one card removed")
    check(js("!q('.ai-share-cards input').checked && !q('.ai-share details:nth-last-child(3)').textContent.includes(q('.ai-share-cards label').innerText.trim())"),
          "excluded card absent from projection")
    picture("pro-sharing")
    click(".ai-share-screen")
    page.until("!q('.ai-share .primary').disabled", "preview without screen")
    check(js("!q('.ai-share').innerText.includes('screen_context')"), "selection removed")
    click(".ai-share .primary")
    page.until("!T.ai._test.state().turn && q('.ai-log').innerText.includes('A short reply')", "first reply")
    check(len(received) == 1 and received[0][1] is None, "omitted context stayed local")
    check(js("q('.ai-log').innerText.includes('Repeat any essential details')"), "shortening with next step")
    click(".ai-input")
    config["local_model"] = "Another local model"
    page.type("Follow up")
    page.press("Enter")
    page.until("document.querySelectorAll('.ai-model-note').length>=2 && !T.ai._test.state().turn", "second reply without review")
    check(len(received) == 2 and len(received[-1][2]) == 1, "loopback skips review and new model cannot read earlier messages")
    js("T.appearance.choose('glass', false); 1")
    click(".ai-input")
    page.type("Only this question")
    click(".ai-review")
    page.until("!!q('.ai-share details')", "manual review")
    click(".ai-share-held")
    page.until("!q('.ai-share .primary').disabled", "explicit earlier chat preview")
    click(".ai-share summary")
    check(js("q('.ai-share').innerText.includes('Review this selection')"), "exact earlier messages")
    picture("glass-sharing")
    click(".ai-share-history")
    page.until("!q('.ai-share .primary').disabled", "preview without history")
    click(".ai-share .primary")
    page.until("document.querySelectorAll('.ai-model-note').length>=3 && !T.ai._test.state().turn", "no history")
    check(len(received) == 3 and len(received[-1][2]) == 1, "no earlier turns delivered")
    config["local_endpoint"] = "http://192.168.1.23:1234"
    click(".ai-input")
    page.type("New destination")
    page.press("Enter")
    page.until("q('.ai-share')?.textContent.includes('192.168.1.23:1234')", "new destination shown")
    check(len(received) == 3 and not js("q('.ai-share-history').checked"), "new destination waits and history remains off")
    page.press("Escape")
    check(js("q('.ai-input').value==='New destination' && !q('.ai-share')"), "dismissal keeps draft")
    page.press("Enter")
    page.until("!!q('.ai-share')", "review again")
    config["local_model"] = "Another"
    click(".ai-share .primary")
    page.until("!!q('.ai-error')", "changed model refused")
    check(len(received) == 3 and js("q('.ai-error').innerText.includes('changed')"), "stale ID rejected before dispatch")
finally:
    page.close()
    server.shutdown()
done("test_ai_panel")
