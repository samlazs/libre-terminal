"""The text of an HTML page as a person sees it (terminal/ai/html_text.py): what a page hides is gone with all it holds, and a broken
page of some megabytes costs no more than its length."""

import time

from _common import check, done

from ai.html_text import html_to_text, visible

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
}
for name, page in CASES.items():
    text = html_to_text(page)
    check("HID" not in text and "OK" in text, f"{name}: hidden text is gone, the rest stays ({text!r})")
check(html_to_text("<p>One</p><p>Two &amp; three</p><table><tr><td>a</td><td>b</td></tr></table>").split() == ["One", "Two", "&", "three", "a", "b"],
      "plain text comes through")
md = "".join(visible('# Risk\n\n| a | b |\n\nA < B and <span style="display:none"><div>x</div>HID</span> after', markdown=True))
check("HID" not in md and "# Risk" in md and "| a | b |" in md and "A < B" in md and "after" in md, f"the same for a section in markdown ({md!r})")

H = '<div style="display:none">'
BROKEN = {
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
