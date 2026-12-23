"""One readable form for the names filers sign with at the SEC: 'STATE STREET CORP' -> 'State Street Corp', 'Su Lisa T' -> 'Lisa T. Su'.
For display only: tables keep the filed name in its field (matching, links, filters, exports) and carry the readable one in "_text".
Only words written in capitals change, and where a word could be an acronym, or an order of names is not clear, the filed form stays."""

from __future__ import annotations

import re

_SPELLED = {w.lower(): w for w in """JPMorgan BlackRock AllianceBernstein WorldQuant ClearBridge RhumbLine GmbH ETFs MacDonald MacGregor MacArthur MacLeod MacLean MacDougall MacIntyre MacInnes MacPherson
    MacKinnon MacNeil MacFarlane DeAngelis DiCaprio VanEck AdvisorShares ProShares WisdomTree PNC PLC LLC LLP LLLP HSBC BNP UBS FMR TIAA USAA MUFG CIBC PIMCO NVIDIA EMEA ETF USA CPP CDPQ BBVA AXA KKR TPG NEOS
    ICONIQ CACTI CALPERS CALSTRS TCW ADR SPDR AIG BMO RBC KLP GAMCO SSGA""".split()}
_SPELLED.update(calpers="CalPERS", calstrs="CalSTRS")
_MINOR = set("of and the for in at by to on de du des del der den von y et al as with".split())
_SHORT = set("co inc ltd new one two van eck la le les el san los las sun bay key oak cox man old red big sky sea top art its st jr sr mr ms dr trt trs bros".split())      # short words that are no acronyms
_PLAIN = set("""advisers advisor advisors advisory asset assets associates association bank capital company corp corporation counsel equity estate family financial foundation fund funds
    global group growth holding holdings income index insurance international invest investment investments investors life limited management manager managers master money national opportunities
    opportunity partner partners partnership pension plan portfolio portfolios private research retirement securities series services shares state strategic strategies system systems technologies
    technology trust trustee trustees ventures wealth world americas american institutional information select sector street bond stock market total""".split())
_ORG = re.compile(r"(?i)\b(?:l\.?l\.?c|l\.?l\.?p|l\.?l\.?l\.?p|l\.? ?p|inc|corp|ltd|plc|co|gmbh|s\.?a|n\.?v|ag|company|corporation|limited|partnership|funds?|capital|partners?|management|group|trust|trustees?|ttee|holdings?|"
                  r"advis[eo]rs?|investors?|investments?|bank|associates|financial|international|estate|foundation|ventures?|assets?|securities|equity|global|family|master|enterprises|gp|plan|pension|insurance|"
                  r"sciences|therapeutics|pharma|technologies|systems?|university|board|retirement|opportunit(?:y|ies)|joint filers?|anstalt)\b|[&\d]")
_SUFFIX = {"jr": "Jr.", "sr": "Sr.", "ii": "II", "iii": "III", "iv": "IV", "md": "M.D.", "phd": "Ph.D.", "esq": "Esq.", "cpa": "CPA"}
_PARTICLE = set("de la le van von der den del della di da dos das du st st. ten ter el al bin".split())
_GIVEN = set("""aaron abhijit abigail adam aerin adolfo adrian ajay ajit akhil alain alan albert alejandro alesia alex alexander alexandra alexandre alexis alfred ali alice alicia alison allan allen allison alyssa amanda
    amar amie amit amy ana anand anat andre andrea andreas andrew andy angela anil anita ann anna annabelle anne anthony antoine antonio anurag april ari arnaud arthur arturo arun arvind ashley ashok asif
    audrey ava barbara barry beatriz becky ben benjamin bernard beth betsy betty bill bob bonnie brad bradley brandon brannin brenda brendan brent bret brett brian bridget bruce bruno bryan caleb cameron
    candace carl carla carlos carol carole caroline carolyn carrie catherine cathy cecilia chad charlene charles charlotte chelsea cheryl chris christa christian christiana christina christine christoph
    christopher chuck cindy claire clara claudia clay clifford colette colin colleen connie constance corey courtney craig crystal curtis cynthia daisy dale damien dan dana daniel daniela danielle
    darrell darren darryl dave david dawn dean deborah debra deirdre denis denise dennis derek deven diana diane diego dina dirk dominic don donald donna doreen dorothy doug douglas duane duncan dustin dylan ed eddie
    edgar eduardo edward edwin eileen elaine eleanor elena eli elizabeth ellen elliott emily emma enrique eric erica erik erin ernest ernesto esther ethan eugene eva evan evelyn fabrice faye felix fernando florence
    forrest frances francesca francesco francis francisco franck frank franz fred frederic frederick gabriel gail gareth gary gavin gene geoffrey george gerald gerard gina giovanni glen glenn gokul greg gregg gregory
    guillaume gustavo guy hans harold harry harvey heather hector heidi heinz helen helena hendrik henri herbert hock holly howard hugh hugo ian igor indra ingrid irene iris isaac isabel ivan jack jackie jacob
    jacqueline jacques jaime jake james jamie jan jane janet janice jared jason javier jay jean jeanne jeff jeffery jeffrey jen jennifer jens jeremy jerome jerry jesse jessica jill jim joan joanna joanne joe joel johanna
    john johnny jon jonathan jordan jorge jorgen jose josef joseph josh joshua joyce juan judith judy julia julian julie jun june jurgen justin karen karim karin karl kate katharine katherine kathleen kathryn kathy katie
    keith kelly ken kenneth kent kerry kevan kevin kim kimberly klaus kristen kristin kristina kristine kurt kyle lakshmi larry lars laura lauren laurence laurent laurie lawrence leah lee leo leon leonard leslie lewis
    li liam lidia lillian linda lindsay lindsey lip lisa liz lloyd lois lori lorraine lou louis louise lucas lucy luis luke lynn madeline mandy manuel marc marcel marcelo marcia marco marcos margaret maria marianne marie
    marilyn mario marion marissa marjorie mark marsha marsida martha martin martina marvin mary mason mathew matt matteo matthew maureen maurice max megan mehdi mel melanie melinda melissa mercedes meredith meridith michael michel
    michele michelle miguel mike mitchell mohamed mohammad mohit molly monica monique morgan muhammad murray nancy nandakumar naomi natalie natasha nathan neal ned neil nelson nicholas nicolas nicole nigel nikesh nina nitin noah nora
    norman olga oliver olivia orin oscar owen pam pamela pat patricia patrick paul paula pauline pavel pedro peggy penny peter phebe phil philip philipp philippe phillip phyllis pierre priya rachel rafael rahul raj rajeev rajesh
    ralph ram ramon randall randy rashida ravi ray raymond rebecca regina renee rex ricardo rich richard rick rita rob robert roberta roberto robin rod roderick rodney rodolfo roger roland romain ronald ronnie rosa rose ross
    roy ruben russell ruth ryan sabih sachin sally salvatore sam samantha samir samuel sandeep sandra sanjay sanjiv santiago saqib sara sarah satya scott sean sebastian sergey sergio seth shannon sharon shaun shawn sheila shelley
    sheri sherry shirley sheryl sid simon sofia sonia sophie srinivas stacey stacy stan stanley stefan stephane stephanie stephen steve steven stewart stuart sue sundar sunil suresh susan suzanne sven sylvia tamara tammy
    tanya tara ted teresa terrence terry thasunda theodore theresa thierry thomas tiffany tim timothy tina tobias todd tom tommy toni tony tracey traci tracy travis trevor tricia troy tyler ulrich ursula valerie vanessa
    venkatesh vera vernon veronica vicki victor victoria vijay vikram vincent virginia vivek vivian wade walter wanda warren wayne wendy werner wes wesley wilfredo will william winston xavier yolanda yves yvonne zachary""".split())


def _word(w, caps, first):
    """One word of capitals (no spaces) as it would be printed; any other word as it is. caps: the whole name is in capitals."""
    m = re.fullmatch(r"([^A-Za-z]*)([A-Z][A-Z'\u2019.-]*?)([^A-Za-z]*)", w)
    if not m:
        return w
    pre, core, post = m.groups()
    low = core.lower()
    if low in _SPELLED:
        return pre + _SPELLED[low] + post
    if len(core) < 2 or "." in core:
        return w
    if "-" in core:
        return pre + "-".join(_word(x, caps, True) for x in core.split("-")) + post
    if low in _MINOR:
        return pre + (low if not first and not pre else low.capitalize()) + post
    m = re.fullmatch(r"([a-z])(['\u2019])([a-z]{2,})", low)
    if m:
        return pre + m[1].upper() + m[2] + m[3].capitalize() + post
    if low in _PLAIN or low in _SHORT:
        return pre + low.capitalize() + post
    if len(core) < (4 if caps else 7) or not re.search(r"[AEIOUY]", core):      # ARK, UBS, AQR: an acronym, or it could be one
        return w
    return pre + ("Mc" + low[2:].capitalize() if low.startswith("mc") and len(low) > 4 else low.capitalize()) + post


def firm(name):
    """A company's, fund's or trust's name."""
    head, sep, tail = str(name or "").strip().partition(" (+")
    head = re.sub(r"\s*/\s?[A-Z]{2,3}/?$", "", head)        # EDGAR's state of registration: '/DE/'
    head = re.sub(r"\b([LSN]) ([PAV])$", r"\1\2", head)
    if re.fullmatch(r"(?i)price t rowe associates inc", head):
        return "T. Rowe Price Associates Inc" + sep + tail
    words = head.split()
    caps = not re.search(r"[a-z]", re.sub(r"\b(?:Inc|Ltd|Corp|Co|plc|Plc|Al)\b", "", head))
    done = " ".join(_word(w, caps, not i or words[i - 1].endswith(",")) for i, w in enumerate(words))
    return re.sub(r"(?i)\bet al(\.?)$", r"et al\1", done) + sep + tail


def _part(w):
    """A word of a person's name."""
    if re.fullmatch(r"[A-Za-z]", w):
        return w.upper() + "."
    if re.fullmatch(r"[A-Z]{2}|(?=.*[AEIOUY])[A-Z]{3}", w) and w.lower() not in _SPELLED:              # LI, LEE, NG: a name, not an acronym
        return w.capitalize()
    return _word(w, True, True)


def person(name, surname_first=False):
    """A person's name, given name first; a firm's goes to firm(). surname_first: the source writes names that way (Forms 3, 4 and 5), else the name itself must show it."""
    text = str(name or "").strip()
    head, sep, tail = text.partition(" (+")
    if _ORG.search(head) or " " not in head:
        return firm(text)
    m = re.fullmatch(r"([^,]+), (([^,\s]+)[^,]*)", head)
    if m and m[3].lower() in _GIVEN:                         # 'GILES, EDWARD M.'
        return " ".join(map(_part, (m[2] + " " + m[1]).split())) + sep + tail
    words, end = head.split(), []
    while len(words) > 2 and words[-1].lower().replace(".", "").strip(",") in _SUFFIX:
        end.insert(0, _SUFFIX[words.pop().lower().replace(".", "").strip(",")])
    comma = "," if end and words[-1].endswith(",") else ""
    words = [w.rstrip(",") for w in words] if end else words
    done = " ".join([_part(w) for w in words]) + comma + "".join(" " + e for e in end) + sep + tail
    if not 2 <= len(words) <= 5 or any("," in w for w in words):
        return done
    low = [w.lower().strip(".") for w in words]
    n = 1
    while n < len(words) - 1 and all(w in _PARTICLE for w in low[:n]):
        n += 1
    rest = low[n:]
    natural = len(low[0]) == 1 or n == 1 and low[0] in _GIVEN and not (rest[0] in _GIVEN or len(rest[0]) == 1 and len(rest) > 1 and rest[1] in _GIVEN)
    if natural:
        return done                                          # 'Sergey Brin', 'D. Victor Perlroth'
    initial = len(rest) > 1 and len(rest[-1]) == 1
    known = rest[0] in _GIVEN or len(rest[0]) == 1 and len(rest) > 1 and rest[1] in _GIVEN
    if surname_first:
        clear = known or initial and len(rest) == 2 or len(rest) == 1        # else a surname of two words, or a given name not known here: 'Hertzmark Hudis Jane'
    else:
        clear = known and (low[0] not in _GIVEN or initial)
    if not clear:
        return done
    return " ".join([_part(w) for w in words[n:]] + [_part(w) if i or low[0] not in _PARTICLE else w if not w.isupper() else w.capitalize() for i, w in enumerate(words[:n])] + end) + sep + tail


def shown(row, **fields):
    """The row with the readable form of the fields named, where it differs from the filed one: {"_text": {field: text}}."""
    text = {k: v for k, v in fields.items() if v and v != row.get(k)}
    return dict(row, _text=text) if text else row
