"""The text of an HTML page as a person sees it (terminal/ai/html_text.py): real text always stays, what a page hides by the usual ways is
gone with all it holds, and a broken page of some megabytes costs no more than its length."""

import time

from _common import check, done

from ai import tools
from ai.html_text import LeftOut, html_to_text, left_out_note, read, visible, without_hidden

# Each page hides HID (or hides nothing) and shows OK.
CASES = {
    'nested': '<div style="display:none"><div>x</div>HID</div>OK',
    'span': '<span style="display:none">HID</span>OK',
    'bold': '<p><b style="display:none">x</p>HID</b>OK',
    'td': '<div style="display:none"><table><tr><td></div>HID</td></tr></table></div>OK',
    'spandiv': '<span hidden><div></span>HID</div></span>OK',
    'body': '<div style="display:none"></body>HID</div>OK',
    'form': '<form><div style="display:none"></form>HID</div>OK',
    'attr': '<p a="x>" hidden>HID</p>OK',
    'case': "<DIV STYLE='DISPLAY : NONE !important'>HID</DIV>OK",
    'ent': '<i style="d&#105;splay:none">HID</i>OK',
    'css': '<i style="disp\\6c ay:/**/none">HID</i>OK',
    'vis': '<i style="visibility:hidden">HID</i>OK',
    'size': '<i style="font-size:0px">HID</i>OK',
    'op': '<i style="opacity:0">HID</i>OK',
    'off': '<i style="position:absolute;left:-9999px">HID</i>OK',
    'sheet': '<style>/*x*/.q, p .z{color:red;display:none}</style><p class="a z">HID</p><i class=q>HID</i>OK',
    'cm': '<!-- HID > -- HID --!>OK',
    'cm2': '<!-->OK<!-- HID -->',
    'script': '<script>if(a<b)"</div>HID"</SCRIPT >OK',
    'title': '<title>HID</title>OK',
    'ns': '<noscript><div>HID</noscript>OK',
    'ix': '<ix:header><ix:hidden><div>HID</div></ix:hidden></ix:header>OK',
    'svg': '<svg><path/><text>HID</text></svg>OK',
    'svg2': '<svg/>OK',
    'lihid': '<ul><li hidden>HID<li>OK</ul>',
    'phid': '<p hidden>HID<p>OK',
    'tdhid': '<table><tr><td hidden>HID<td>OK</table>',
    'cellb': '<table><td><b hidden>HID</td><td>OK</td></table>',
    'amp': '<p title="a > b">OK</p>',
    'lt': 'OK a < 5% and x > 3',
    'show': '<i style="display:none;display:inline">OK</i>',
    'dangling': '<div>OK</div><a href="',
    'comment_eof': 'OK<!-- HID',
    'media': '<style>@media print{.k{display:none}} .j{display:none}</style><p class=k>OK</p><p class=j>HID</p>',
    'order': '<div><div style="display:none">a</div>OK',
    'fs': '<i style="font-size:0.5em">OK</i>',
    'op2': '<i style="opacity:0.9">OK</i>',
    'size_own': '<div style="font-size:0">HID<div>HID<span style="font-size:9pt">OK</span>HID</div></div>',
    'size_share': '<div style="font-size:0"><i style="font-size:2em">HID</i></div>OK',
    'size_class': '<style>.z{font-size:0}.t{font-size:10pt}</style><div class=z>HID<p class=t>OK</p>HID</div>',
    'size_short': '<i style="font:0/0 a">HID</i><i style="font:bold 9pt/12pt Times">OK</i>',
    'size_font': '<div style="font-size:0">HID<font size=2>OK</font></div>',
    'size_cut': '<p><b style="font-size:0">x</p>HID</b>OK',
    'size_table': '<!DOCTYPE html><div style="font-size:0"><table><td>HID</table></div>OK',
    'size_table_old': '<div style="font-size:0">HID<table><td>OK</table></div>',
    'seen_again': '<div style="visibility:hidden">HID<i style="visibility:visible">OK</i>HID</div>',
    'must': '<i style="display:none!important;display:inline">HID</i>OK',
    'none_inside': '<div style="display:none"><i style="font-size:9pt;visibility:visible;display:block">HID</i></div>OK',
    'zeros': '<i style="opacity:.00;">HID</i><i style="font-size:+0.0em">HID</i><i style="opacity:0.05">HID</i><i style="opacity:0.5">OK</i>',
}
for name, page in CASES.items():
    text = html_to_text(page)
    check("HID" not in text and "OK" in text, f"{name}: hidden text is gone, the rest stays ({text!r})")
check(html_to_text("<p>One</p><p>Two &amp; three</p><table><tr><td>a</td><td>b</td></tr></table>").split() == ["One", "Two", "&", "three", "a", "b"],
      "plain text comes through")
md = "".join(visible('# Risk\n\n| a | b |\n\nA < B and <span style="display:none"><div>x</div>HID</span> after', markdown=True))
check("HID" not in md and "# Risk" in md and "| a | b |" in md and "A < B" in md and "after" in md, f"the same for a section in markdown ({md!r})")

# ---- what a style can do to words, in both forms of output: the filing itself, and a section that is markdown with some tags in it
STYLED = {
    'textarea': '<textarea style="visibility:hidden">HID</textarea>OK',
    'textarea 0': '<textarea style="font-size:0px">HID</textarea>OK',
    'xmp': '<xmp style="visibility:hidden">HID</xmp>OK',
    'xmp 0': '<xmp style="font-size:0px">HID</xmp>OK',
    'a "<" in an attribute': '<div title="<" style="display:none">HID</div>OK',
    'a ">" in an attribute': "<div title='a>b<c' style='display:none'>HID</div>OK",
    'a long attribute': '<div title="' + "a" * 2100 + '" style="display:none">HID</div>OK',
    'a child rule': '<style>div>.hide{display:none}</style><div><span class="hide">HID</span></div>OK',
    'a sibling rule': '<style>p + .hide, p ~ i{display:none}</style><p>OK</p><b class="hide">HID</b><i>HID</i>',
    'a rule for all in it': '<style>.w > *{display:none}</style><div class="w"><span>HID</span></div>OK',
    'a rule by attribute': '<style>[data-x="1"]{display:none}</style><p data-x="1">HID</p>OK',
    'a rule with :not': '<style>p:not(.a){font-size:0}</style><p>HID</p><i>OK</i>',
    'no box': '<div style="width:0;height:0;overflow:hidden">HID</div>OK',
    'one pixel': '<div style="max-height:1px;overflow:hidden">HID</div>OK',
    'transparent': '<div style="color:transparent">HID</div>OK',
    'no ink': '<div style="color:rgba(0,0,0,0)">HID</div><i style="color:#0000">HID</i><i style="color:rgb(0 0 0 / 0%)">HID</i>OK',
    'scale': '<div style="transform:scale(0)">HID</div><i style="transform:translateX(-9999px)">HID</i>OK',
    'tiny': '<div style="font-size:0.01px">HID</div><i style="font-size:.5px">HID</i><i style="font:0.1px Arial">HID</i>OK',
    'off the page': '<div style="position:absolute;left:-999px">HID</div><p style="text-indent:-999px">HID</p><p style="margin-left:-999px">HID</p>OK',
    'a rule off the page': '<style>.o{position:absolute;top:-500px}</style><div class="o">HID</div>OK',
    'white on white': '<p style="color:#fff">HID</p><font color="white">HID</font><i style="color:hsl(0,0%,100%)">HID</i>OK',
    'nearly white': '<p style="color:#fefefe">HID</p>OK',
    'black on black': '<table bgcolor="#000000"><tr><td>HID</td><td style="color:#ffffff">OK</td></tr></table>',
    'its own ground': '<div style="background:#123456;color:#123456">HID</div>OK',
    'clipped': '<div style="clip-path:inset(100%)">HID</div><i style="position:absolute;clip:rect(0,0,0,0)">HID</i>OK',
    'filtered': '<div style="filter:opacity(0)">HID</div>OK',
    'a closed box': '<details><summary>OK</summary>HID<p>HID</p><summary>HID</summary></details><details style="color:red">HID</details>OK',
    'a name with a colon': '<style>.a\\:b{display:none}</style><div class="a:b">HID</div>OK',
    'a name like a state': '<style>.x\\:hover{display:none}.\\31 0{display:none}</style><div class="x:hover">HID</div><i class="10">HID</i>OK',
    'a rule for many': '<style>' + ','.join(f'.c{i}' for i in range(900)) + ',.hide{display:none}</style><div class="hide">HID</div>OK',
    'the last of many rules': '<style>' + ''.join(f'body div.hide{{opacity:1;line-height:{i}}}' for i in range(150)) + 'body div.hide{display:none}</style><div class="hide">HID</div>OK',
    'no box by contain': '<div style="width:0;height:0;contain:paint">HID</div>OK',
    'a ground of one colour': '<div style="background-image:linear-gradient(black,#000);color:black">HID</div><i style="background:linear-gradient(to right, #fff, white);color:white">HID</i>OK',
    'twice nearly clear': '<div style="opacity:0.21;color:rgba(0,0,0,0.15)">HID</div>OK',
    'white, placed on nothing': '<p style="position:absolute;top:9px;color:#fff">HID</p>OK',
    'far up in the text': '<p style="position:relative;top:-9999px">HID</p><p style="transform:translateY(-9999px)">HID</p>OK',
    'by a variable': '<div style="--d:none"><p><i style="display:var( --d )">HID</i><i style="display:var(--no, none)">HID</i></p></div>OK',
    'by a variable of the page': '<style>:root{--paper:#fff;--ink:var(--paper)}.v{color:var(--ink)}</style><p class="v">HID</p>OK',
    'elements never shown': '<template>HID</template><head><title>HID</title></head><object>HID</object><datalist><option>HID</datalist>OK',
}
SEEN = {                                                # words a reader does see, or words nobody can be sure of: they stay
    'computed': '<div style="font-size:calc(1px + 1em);opacity:calc(1 * 1);left:calc(100% - 50px);position:absolute">OK</div>',
    'a variable nobody set': '<p style="position:var(--a);display:var(--b);color:var(--c);font-size:var(--d);font:var(--e);background:var(--f)">OK</p>',
    'a variable that shows': '<div style="--p:absolute;--c:#111"><p style="position:var(--p);color:var(--c);top:10pt">OK</p></div>',
    'a variable set again': '<div style="--d:none"><div style="--d:block"><p style="display:var(--d)">OK</p></div></div>',
    'a variable of itself': '<p style="--a:var(--b);--b:var(--a);display:var(--a)">OK</p>',
    'white on a picture': '<div style="background-image:url(dark.png)"><p style="color:#fff">OK</p></div>',
    'white on a picture, in short': '<div style="background:url(dark.png) no-repeat;color:white">OK</div>',
    'white on an old picture': '<table background="dark.gif"><tr><td><font color="#ffffff">OK</font></td></tr></table>',
    'white on many colours': '<div style="background:linear-gradient(90deg, #003366, navy);color:#fff">OK</div>',
    'a colour of today': '<div style="background-color:oklch(0.2 0.1 250);color:white">OK</div>',
    'letters cut out of a colour': '<h1 style="background:linear-gradient(red,blue);-webkit-background-clip:text;color:transparent">OK</h1>',
    'up from far down': '<div style="position:absolute;top:794pt"><div style="position:absolute;top:-657pt">OK</div></div>',
    'left from far right': '<div style="position:absolute;left:600px"><p style="position:absolute;left:-300px">OK</p></div>',
    'white on a picture placed under it': '<div style="position:absolute;top:0"><img src="a.jpg" alt="Cover"></div><div style="position:absolute;top:40pt"><p style="color:#fff">OK</p></div>',
    'white on a box placed under it': '<div style="position:absolute;background-color:#003366;width:300pt;height:90pt"></div><span style="position:absolute;color:#fff">OK</span>',
    'moved up in the text': '<p style="position:relative;top:-300px">OK</p><div style="position:relative"><p style="position:absolute;top:-400px">x</p></div>',
    'not moved at all': '<p style="left:-999px;top:-999px">OK</p>',
    'large letters drawn small': '<p style="font-size:64px;transform:scale(0.25)">OK</p>',
    'a filter that hides nothing': '<p style="filter:grayscale(1);mix-blend-mode:multiply">OK</p>',
    'a clip that cuts nothing': '<p style="position:absolute;clip:rect(0px,600px,200px,0px)">OK</p><p style="clip-path:inset(0 0 0 0)">x</p>',
    'hidden no more': '<p hidden style="display:block">OK</p>',
    'an open box': '<details open><summary>x</summary>OK</details>',
    'no such word': '<p style="display:inline;display:sum(1)">OK</p>',
    'a style in a comment': '<!-- <style>p{display:none}</style> --><p>OK</p>',
    'a style in a script': '<script>var a = "<style>p{display:none}</style>"</script><p>OK</p>',
    'a style in a textarea': '<textarea><style>p{display:none}</style></textarea><p>OK</p>',
    'a style never used': '<template><style>p{display:none}</style></template><p>OK</p>',
    'white on dark': '<div style="background-color:#003366"><p style="color:#ffffff">OK</p></div>',
    'white on a dark cell': '<style>.h{background:#00205b;color:white}</style><table><tr><td class="h">OK</td></tr></table>',
    'grey': '<p style="color:#808080;font-size:6pt">OK</p>',
    'far down the page': '<div style="position:absolute;top:151000px;left:80px">OK</div>',
    'turned': '<p style="transform:rotate(90deg)">OK</p>',
    'a box that scrolls': '<div style="height:200px;overflow:auto">OK</div>',
    'a rule for another': '<style>table .hide{display:none}.hide2 i{display:none}</style><p class="show">OK</p>',
    'hovered': '<style>p:hover{display:none}p::after{font-size:0}</style><p>OK</p>',
    'bold text cut off by a row': '<table><tr><td><b>OK</td></tr></table>',
}
for name, page in STYLED.items():
    for form, text in (("page", html_to_text(page)), ("section", tools._clean_filing_text(page)[0]), ("page without its hidden words", without_hidden(page)[0])):
        words = html_to_text(text) if form.startswith("page w") else text
        check("HID" not in text.replace("<title>HID", "") and "OK" in words, f"{name}, {form}: hidden text is gone, the rest stays ({text[-160:]!r})")
for name, page in SEEN.items():
    check("OK" in html_to_text(page) and "OK" in tools._clean_filing_text(page)[0] and without_hidden(page)[1].parts <= ("template" in page or "textarea" in page),
          f"{name}: what a reader sees stays")

# ---- the tree a browser makes of a broken page (each one compared with a real browser when it was written)
H = '<div style="display:none">'
TREES = {
    'words loose in a table stand before it': '<table hidden>OK<tr><td>HID</table>',
    'a cell outside a table is no cell': '<td style="display:none">OK</td>',
    'a block in a list item keeps it open': '<li style="font-size:0">HID<blockquote>HID<li>HID',
    'a table ends a table that is not in a cell': '<table style="visibility:hidden"><tr><table><td>OK</table>',
    'a form in a table is empty': '<table><form style="display:none"><tr><td>OK</table>',
    'a table stays in a paragraph of an old page': '<p hidden><table><td>HID</table>',
    'and ends one of a page of today': '<!DOCTYPE html><p hidden>HID<table><td>OK</table>',
    'bold goes on in the next block': '<p><b style="display:none">HID</p><p>HID</p></b>OK',
    'but not in a table': '<p><b style="display:none">HID</p><table><td>OK</table>',
}
for name, page in TREES.items():
    text = html_to_text(page)
    check("HID" not in text and ("OK" in text) == ("OK" in page), f"{name} ({text!r})")

# ---- what was left out is counted, and said
page = '<html><title>T</title><style>.h{display:none}</style><script>x</script><p>Sales rose.</p><p class="h">a <b>b</b> c</p><p>Costs fell.</p><p hidden>d</p></html>'
check(read(page).left_out == LeftOut(2) == without_hidden(page)[1], "a run of hidden words is one part; title, style and script are none")
check(without_hidden(page)[0] == page.replace("a <b>b</b> c", " <b></b> ".strip()).replace("<p hidden>d", "<p hidden>"), "only the hidden words are cut, every tag stays")
check(without_hidden("<p>a &amp; b < c</p>") == ("<p>a &amp; b < c</p>", LeftOut()) and without_hidden("") == ("", LeftOut()), "a page that hides nothing stays as it is")
check(left_out_note(LeftOut()) == [] and left_out_note(LeftOut(1))[0].startswith("1 hidden part left out")
      and left_out_note(LeftOut(3))[0].startswith("3 hidden parts left out"), "the note")
said = left_out_note(LeftOut(2, 1234, True))
check(len(said) == 3 and "1,234 characters" in said[1] and "kept" in said[1] and "more style rules" in said[2], f"and one for what was kept, and for rules not read ({said})")
check(LeftOut.of(LeftOut(2, 5, True).fields()) == LeftOut(2, 5, True) and LeftOut().fields() == {} and LeftOut(1).plus(LeftOut(2, 3, True)) == LeftOut(3, 3, True),
      "both go through an answer's fields and add up")

# ---- a picture nobody sees takes its description with it: the converter of the filings prints that
for name, tag in {"no size": '<img src="a" width="0" height="0" alt="HID">', "one pixel": '<img src="a" style="width:1px;height:1px" alt="HID">',
                  "clear": '<img src="a" style="opacity:0" alt="HID">', "in a hidden part": '<div hidden><img src="a" alt="HID"></div>',
                  "a quote in another word": """<img title=' alt="x" ' hidden alt='HID'>"""}.items():
    page, left = without_hidden(f"<p>OK</p>{tag}<p>OK2</p>")
    check("HID" not in page and "<p>OK</p>" in page and "<p>OK2</p>" in page and left.parts == 1, f"a picture not seen, {name}: its words go ({page!r}, {left})")
page = '<p style="font-size:0"><img src="a.jpg" width="600" height="300" alt="Sales by region"></p><p style="color:#fff"><img src="b.jpg" alt="Logo"></p><img src="line.gif" height="1">'
check(without_hidden(page) == (page, LeftOut()), "a picture in a line without letters is seen, and one without a description has nothing to hide")

check("HID" not in without_hidden('<style>div > * {display:none}</style><div><img src="x.png" alt="HID"></div>')[0], "a picture that a rule for all in a box hides goes with its description")

# ---- a number split over several tags stays one number, and two numbers stay two
for page, want in {
    '<p>Exhibit <span>10.4</span><span>5</span></p>': 'Exhibit 10.45',
    '<td><span style="font-weight:700">4.</span><!-- --><font size="2">600</font></td>': '4.600',
    '<span>415</span><span>-</span><b>371</b><i>-</i><a href="x">2921</a>': '415-371-2921',
    '<ix:nonFraction name="a"><span>1,2</span><span>34</span></ix:nonFraction>': '1,234',
    '<span>4,600</span><sup>1</sup>': '4,600 1',
    '<table><tr><td>12</td><td>34</td></tr></table>': '12 34',
    '<div><span style="position:absolute;left:10pt">12</span><span style="position:absolute;left:90pt">34</span></div>': '12 34',
    '<span style="display:inline-block">12</span><span>34</span>': '12 34',
    '<span>12</span><span style="padding-left:20pt">34</span>': '12 34',
    '<style>.c{float:left}</style><span class="c">12</span><span class="c">34</span>': '12 34',
    '<div style="display:inline">March 31, 202<div style="display:inline">5</div></div>': 'March 31, 2025',      # Toyota's 20-F of 2026
    '<style>.i{display:inline}</style><div>Note 3<p class="i">5</p>: 1<div class="i">50</div></div>': 'Note 35: 150',
    '<div style="display:contents">20<div style="display:contents">25</div></div>': '2025',
    '<div>12</div><div>34</div>': '12 34',
    '<div style="display:inline">12</div><div>34</div>': '12 34',
    '<div style="display:inline;float:left">12</div><div style="display:inline;float:left">34</div>': '12 34',
    '<div style="display:inline;margin-right:9pt">12</div><div style="display:inline">34</div>': '12 34',
    '<style>div{display:inline}@media print{div{display:block}}</style><div>12</div><div>34</div>': '1234',
    '4,600<sup style="display:inline">1</sup>': '4,600 1',
    'a <span style="padding-left:7.52pt">low</span><span>er value</span>': 'a lower value',
    '<span style="padding:0 9pt 0 0">12</span><span>34</span>': '12 34',
    '<span style="margin:0 0 0 9pt">1</span><span>2</span>': '12',
    '<span>12</span><span style="margin:0 9pt">34</span>': '12 34',
}.items():
    for form, text in (("page", html_to_text(page)), ("section", tools._clean_filing_text(page)[0])):
        check(" ".join(text.split()) == want, f"{form}: {page} reads {want!r} ({text!r})")

# ---- the pages of three real annual reports (built by one maker of filings): made-up sentences in their wrappers, whose place is a variable
PAGE = """<div style="--justify:justify;--position:absolute;background-color:#FFFFFF;border:1px solid #CCCC;content-visibility:auto;float:none;font-size:0;height:792pt;
margin:10px auto 10px auto;overflow:hidden;padding:0;position:relative;width:612pt;word-wrap:break-word">%s</div>"""
REPORTS = {
    "lines placed by a variable": """<div style="position:var(--position);top:777.83pt"><div style="width:513pt"></div></div><div><div style="position:absolute;top:14.17pt" id="i1"></div>
<div style="font-size:12pt;line-height:8.5pt;position:var(--position);top:14.17pt;width:612pt"><span style="color:#555564;font-size:8.5pt;left:280.21pt;
position:var(--position);top:0pt;white-space:pre">Our mills ran </span><span style="color:#555564;font-size:8.5pt;left:340pt;position:var(--position)">312 days</span></div></div>""",
    "a table in it": """<div style="position:var(--position);top:555.59pt"><div style="width:941pt"><div style="position:var(--position);top:9.94pt;width:1054.49pt">
<div style="font-size:0pt;left:56.69pt;position:var(--position);width:940.5pt"><table style="border-collapse:collapse;display:inline-table;width:100%"><tbody><tr style="height:0">
<td style="padding:0;width:313.5pt"/><td style="padding:0;width:313.5pt"/></tr><tr style="height:11.25pt"><td style="font-size:0;vertical-align:bottom"><span style="font-size:8pt">Our mills ran</span></td>
<td style="font-size:0"><span style="font-size:8pt;position:relative;top:-1.97pt">312 days</span></td></tr></tbody></table></div></div></div></div>""",
    "a cover behind the text, and lines counted from the foot": """<div style="left:-14.17pt;position:var(--position);top:-15.6pt;z-index:-9223372036854775806"><img src="g1.jpg"
alt="cover.jpg" style="height:873.61pt;width:625.94pt"/></div><div style="position:var(--position);top:794.21pt"><div style="font-size:9pt;left:53.92pt;position:var(--position);top:-657.32pt;
text-align-last:var(--justify)">Our mills ran</div><div style="font-size:9pt;position:var(--position);top:-640pt;transform:rotate(270deg)">312 days</div></div>""",
}
for name, body in REPORTS.items():
    page = PAGE % body
    cut, left = without_hidden(page)
    check(" ".join(html_to_text(page).split()) == "Our mills ran 312 days" and (cut, left) == (page, LeftOut()), f"a real report, {name}: whole ({html_to_text(page)!r}, {left})")
    loose = page.replace("--position:absolute;", "")
    check(without_hidden(loose) == (loose, LeftOut()), f"{name}: whole too when the variable is set nowhere")

check(without_hidden("<p>OK</p>" + "<p style='font-size:0'>\u200b</p>" * 50)[1] == LeftOut(), "a space of no width is no hidden part")

# ---- the net: styles that would take out a large part of a document take out nothing, and that is said
LINE = "<p>The company made paper in its two mills. </p>"
BIG = f'<div style="color:#ffffff;font-size:1pt">{"<p>Text behind the picture of the page. </p>" * 60}</div>'
for name, page, want in (("a page that is a picture", BIG, True), ("half a page", LINE * 60 + BIG, True), ("a large part", LINE * 300 + BIG, True), ("a small part", LINE * 4000 + BIG, False),
                         ("little, and all there is", '<div style="opacity:0">' + LINE * 6 + '</div>', True), ("a few words", LINE + '<p style="opacity:0">' + "x " * 400 + "</p>", False)):
    page = '<ix:header><ix:hidden>MACHINE</ix:hidden></ix:header>' + page
    text, (cut, left) = html_to_text(page), without_hidden(page)
    hidden = "behind the picture" if "picture" in page else "paper" if "little" in name else "x x"
    check((hidden in text) == (hidden in cut) == want == bool(left.kept) and "MACHINE" not in text + cut and left.parts == 1 + (not want),
          f"{name}: {'kept, and said' if want else 'gone'}; what no reader is meant to see goes either way ({left})")
    check(read(page).left_out == left, f"{name}: the same for both ways out")

# ---- a style sheet over a limit: not read to its end, and that is said
for name, css in {"rules for one name": "p{color:red}" * 250 + "p{display:none}", "rules that cannot be judged": "".join(f".a{i % 3} p{{margin-top:{i}px}}" for i in range(250)) + ".b p{display:none}",
                  "a value": ".b{font:" + "x" * 300 + "}"}.items():
    text, left = html_to_text(f'<style>{css}</style><p class="b">OK</p>'), read(f'<style>{css}</style><p class="b">OK</p>').left_out
    check("OK" in text and left.partly, f"too many {name}: the words stay and the answer says why ({left})")
check(not read("<style>" + "".join(f".c{i}{{color:red}}" for i in range(5000)) + "p{color:blue}" * 300 + "</style><p>OK</p>").left_out.partly, "a long sheet that hides nothing is no reason to say so")

BROKEN = {
    'rows': lambda n: '<table><b hidden>x<tr>y' * (40000 // n),
    'forms': lambda n: '<form><b>' * (60000 // n) + '</form>x' * (60000 // n),
    'lift': lambda n: '<b hidden><div>' * (40000 // n) + '</b>x' * (40000 // n),
    'div': lambda n: H * (200000 // n) + 'p',
    'quote': lambda n: '<a "' * (300000 // n),
    'eq': lambda n: '<a b="' * (300000 // n),
    'cm': lambda n: '<!--' * (500000 // n),
    'cm3': lambda n: '<!-- -- ' * (300000 // n),
    'script': lambda n: '<script>' * (200000 // n),
    'style': lambda n: '<style>' * (200000 // n),
    'open': lambda n: '<' * (2000000 // n),
    'b': lambda n: '<b hidden>' * (100000 // n) + '</i>' * (200000 // n),
    'pb': lambda n: '<p><b hidden></p>' * (100000 // n) + '</b>' * (100000 // n),
    'ws': lambda n: '<a' + ' ' * (2000000 // n),
    'aw': lambda n: '<a a ' + '  a' * (500000 // n),
    'slash': lambda n: '<a' + '/' * (2000000 // n),
    'td': lambda n: '<table><td><b hidden>' * (60000 // n) + '</td>' * (60000 // n),
    'styleattr': lambda n: '<i style="' + 'font-size:' + '0' * (1000000 // n) + 'x">',
    'styl2': lambda n: '<i style="' + 'left:' * (300000 // n) + '">',
    'css': lambda n: '<style>' + '{' * (1000000 // n),
    'css2': lambda n: '<style>' + '.a{display:none}' * (100000 // n) + '</style>' + '<i class=a>x</i>' * (30000 // n),
    'csss': lambda n: '<style>' + '/*' * (1000000 // n),
    'esc': lambda n: '<i style="' + '\\6 ' * (500000 // n) + '">',
    'li': lambda n: '<li>' * (400000 // n),
    'amp': lambda n: '&' * (2000000 // n),
    'end': lambda n: '</div>' * (400000 // n),
    'attrs': lambda n: '<a' + ' style=display:none' * (150000 // n) + '>',
    'tail': lambda n: '</' * (1000000 // n),
    'nl': lambda n: '\n' * (2000000 // n),
    'pp': lambda n: '<p>' * (500000 // n),
    'cls': lambda n: '<i class="' + 'a ' * (1000000 // n) + '">',
    'fonts': lambda n: '<i style="font:' + ' ' * (1000000 // n) + 'x">',
    'fonts2': lambda n: '<i style="' + 'font:0 a;' * (200000 // n) + '">',
    'vars': lambda n: ''.join(f'<div style="--a{i}:var(--a{i - 1},1)">' for i in range(20000 // n)) + 'x',
    'vars2': lambda n: '<p style="' + ''.join(f'--a{i}:var(--a{i + 1});' for i in range(60000 // n)) + 'display:var(--a0)">x',
    'vars3': lambda n: '<p style="display:' + 'var(--a,' * (200000 // n) + '">x',
    'list': lambda n: '<style>' + '.a,' * (400000 // n) + '.b{display:none}</style><p class=b>x</p>',
    'nest': lambda n: '<style>' + '(' * (1000000 // n) + '{display:none}</style>x',
    'details': lambda n: '<details><summary>x' * (40000 // n) + '</b>' * (40000 // n),
    'pictures': lambda n: '<img width=0 alt="x">' * (60000 // n),
    'fonts3': lambda n: '<div style="font-size:0"><p><b style="font-size:0">' * (40000 // n) + '</p>' * (40000 // n),
}


def took(page) -> float:
    t = time.perf_counter()
    html_to_text(page)
    return time.perf_counter() - t


for name, make in BROKEN.items():                       # an eighth of the page takes an eighth of the time, not a sixty-fourth
    small, large = took(make(16)), took(make(2))
    if large >= 24 * small + 0.5 or large >= 15:        # once more: the machine may have been busy with something else
        small, large = min(small, took(make(16))), min(large, took(make(2)))
    check(large < 24 * small + 0.5 and large < 15, f"{name}: time grows with the length ({small:.3f} s, {large:.3f} s for eight times as much)")  # lt-allow: a hosted machine took 5.6 s; growth is what this proves
done("test_html_text")
