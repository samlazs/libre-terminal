"""The text of an HTML page as a person sees it (terminal/ai/html_text.py): what a page hides is gone with all it holds, and a broken
page of some megabytes costs no more than its length."""

import time

from _common import check, done

from ai import tools
from ai.html_text import html_to_text, left_out_note, read, visible, without_hidden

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
    'computed': '<div style="font-size:calc(1px - 1px)">HID</div>OK',
    'elements never shown': '<template>HID</template><head><title>HID</title></head><object>HID</object><datalist><option>HID</datalist>OK',
}
SEEN = {                                                # words a reader does see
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
    check("OK" in html_to_text(page) and "OK" in tools._clean_filing_text(page)[0] and without_hidden(page)[1] <= ("template" in page or "textarea" in page),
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
check(read(page).left_out == 2 and without_hidden(page)[1] == 2, "a run of hidden words is one part; title, style and script are none")
check(without_hidden(page)[0] == page.replace("a <b>b</b> c", " <b></b> ".strip()).replace("<p hidden>d", "<p hidden>"), "only the hidden words are cut, every tag stays")
check(without_hidden("<p>a &amp; b < c</p>") == ("<p>a &amp; b < c</p>", 0) and without_hidden("") == ("", 0), "a page that hides nothing stays as it is")
check(left_out_note(0) == [] and left_out_note(1)[0].startswith("1 hidden part left out") and left_out_note(3)[0].startswith("3 hidden parts left out"), "the note")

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
    'fonts3': lambda n: '<div style="font-size:0"><p><b style="font-size:0">' * (40000 // n) + '</p>' * (40000 // n),
}


def took(page) -> float:
    best = 9e9
    for _ in range(2):
        t = time.perf_counter()
        html_to_text(page)
        best = min(best, time.perf_counter() - t)
    return best


for name, make in BROKEN.items():                       # an eighth of the page takes an eighth of the time, not a sixty-fourth
    small, large = took(make(16)), took(make(2))
    check(large < 24 * small + 0.5 and large < 5, f"{name}: time grows with the length ({small:.3f} s, {large:.3f} s for eight times as much)")
done("test_html_text")
