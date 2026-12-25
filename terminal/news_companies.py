"""Which listed companies a headline names, for the company chips on a news story (news.py).

A company's own card asks "is this story about X?" (news_entities.py). Here the question runs the other way, over every company
at once, so the rules are stricter: a missed company is better than a wrong one.
- NAMED: names the press uses for large companies, checked by hand, counted only as they are written ("Nvidia", never "nvidia").
- STRICT: names that are also ordinary words (Target, Visa, Block) count only before "'s", "shares", "CEO", "results"...
- any other U.S. filer: its name when it has two or more words (Hub Group), from the SEC's own list, or a written ticker
  ("(HUBG)", "$HUBG", "NASDAQ: HUBG"). A one-word small company is therefore not found by its name.
People, funds and exchanges are left out: "Trump" is not DJT and "Nasdaq slips" is the index.
"""

import re
import sys
import threading
import time

import composite as C
from composite.equity import sec_events
from news_entities import FIRST_WORDS, GENERIC_PREFIXES, NAME_SUFFIX, WORD_TICKERS, fold

# Yahoo symbol = names, the first one shown. A listing abroad is named where the U.S. line is thin or missing.
NAMED = """
AAPL=Apple|MSFT=Microsoft|NVDA=Nvidia,NVIDIA|GOOGL=Alphabet,Google,YouTube|AMZN=Amazon,AWS|META=Meta Platforms,Meta,Facebook,Instagram,WhatsApp|TSLA=Tesla
AVGO=Broadcom|TSM=TSMC,Taiwan Semiconductor|BRK-B=Berkshire Hathaway,Berkshire|LLY=Eli Lilly,Lilly|WMT=Walmart|JPM=JPMorgan,JPMorgan Chase,JP Morgan
XOM=ExxonMobil,Exxon Mobil,Exxon|ORCL=Oracle|MA=Mastercard|UNH=UnitedHealth|COST=Costco|HD=Home Depot|PG=Procter & Gamble,P&G|JNJ=Johnson & Johnson,J&J
NFLX=Netflix|BAC=Bank of America,BofA|ABBV=AbbVie|KO=Coca-Cola|CVX=Chevron|MRK=Merck & Co|AMD=AMD,Advanced Micro Devices|CRM=Salesforce|ADBE=Adobe|PEP=PepsiCo
CSCO=Cisco|TMO=Thermo Fisher|INTC=Intel|QCOM=Qualcomm|TXN=Texas Instruments|MU=Micron|AMAT=Applied Materials|LRCX=Lam Research|KLAC=KLA Corp|ADI=Analog Devices
ASML=ASML|ARM=Arm Holdings|SMCI=Super Micro,Supermicro|DELL=Dell Technologies,Dell|HPQ=HP Inc|HPE=Hewlett Packard Enterprise|IBM=IBM|NOW=ServiceNow|INTU=Intuit
PLTR=Palantir|SNOW=Snowflake Inc|AI=C3.ai|CRWD=CrowdStrike|PANW=Palo Alto Networks|FTNT=Fortinet|ZS=Zscaler|NET=Cloudflare|DDOG=Datadog|MDB=MongoDB|OKTA=Okta|TEAM=Atlassian
SHOP=Shopify|UBER=Uber|LYFT=Lyft|ABNB=Airbnb|BKNG=Booking Holdings,Booking.com|EXPE=Expedia|DASH=DoorDash|SPOT=Spotify|PINS=Pinterest|SNAP=Snap Inc,Snapchat|RDDT=Reddit
RBLX=Roblox|TTWO=Take-Two|COIN=Coinbase|HOOD=Robinhood|PYPL=PayPal|SOFI=SoFi|AFRM=Affirm Holdings|MSTR=MicroStrategy|CRWV=CoreWeave|CORZ=Core Scientific
CBRS=Cerebras|CRCL=Circle Internet|IONQ=IonQ|RGTI=Rigetti|QBTS=D-Wave|SNDK=Sandisk,SanDisk|WDC=Western Digital|STX=Seagate|MRVL=Marvell|ANET=Arista Networks,Arista
ON=ON Semiconductor,Onsemi,onsemi|MCHP=Microchip Technology|NXPI=NXP Semiconductors,NXP|GFS=GlobalFoundries|SWKS=Skyworks|CDNS=Cadence Design|SNPS=Synopsys|ADSK=Autodesk
WDAY=Workday Inc|TWLO=Twilio|DOCU=DocuSign,Docusign|ZM=Zoom Communications|COHR=Coherent Corp|LITE=Lumentum|CIEN=Ciena|GLW=Corning Inc|NOK=Nokia|ERIC=Ericsson|SONY=Sony
GS=Goldman Sachs,Goldman|MS=Morgan Stanley|WFC=Wells Fargo|C=Citigroup,Citi,Citibank|SCHW=Charles Schwab,Schwab|BLK=BlackRock|BX=Blackstone|KKR=KKR|APO=Apollo Global
CG=Carlyle Group|ARES=Ares Management|OWL=Blue Owl|AXP=American Express|COF=Capital One|USB=U.S. Bancorp|PNC=PNC Financial|TFC=Truist|STT=State Street|BNY=BNY Mellon,Bank of New York Mellon
SPGI=S&P Global|MCO=Moody's Corp|MSCI=MSCI Inc|CME=CME Group|ICE=Intercontinental Exchange|NDAQ=Nasdaq Inc|CBOE=Cboe Global|IBKR=Interactive Brokers|RJF=Raymond James
AIG=AIG|MET=MetLife|PRU=Prudential Financial|ALL=Allstate|PGR=Progressive Corp|TRV=Travelers Cos|CB=Chubb|AFL=Aflac|HIG=Hartford Insurance|JEF=Jefferies|LPLA=LPL Financial
FNMA=Fannie Mae|FMCC=Freddie Mac|RKT=Rocket Companies,Rocket Mortgage|NU=Nubank,Nu Holdings|SYF=Synchrony|ALLY=Ally Financial|FITB=Fifth Third|KEY=KeyCorp|HBAN=Huntington Bancshares
PFE=Pfizer|BMY=Bristol Myers,Bristol-Myers Squibb,Bristol Myers Squibb|AMGN=Amgen|GILD=Gilead|REGN=Regeneron|VRTX=Vertex Pharmaceuticals|BIIB=Biogen|MRNA=Moderna|BNTX=BioNTech
NVO=Novo Nordisk|NVS=Novartis|AZN=AstraZeneca|GSK=GSK|SNY=Sanofi|TAK=Takeda|TEVA=Teva|VTRS=Viatris|ZTS=Zoetis|ABT=Abbott Laboratories,Abbott Labs|MDT=Medtronic
BSX=Boston Scientific|SYK=Stryker|ISRG=Intuitive Surgical|DHR=Danaher|ILMN=Illumina|HIMS=Hims & Hers|CVS=CVS Health,CVS|CI=Cigna|ELV=Elevance|HUM=Humana|CNC=Centene
HCA=HCA Healthcare|MCK=McKesson|COR=Cencora|CAH=Cardinal Health|MOH=Molina Healthcare|DXCM=Dexcom|GEHC=GE HealthCare,GE Healthcare|BDX=Becton Dickinson|BAX=Baxter International
BA=Boeing|LMT=Lockheed Martin,Lockheed|RTX=RTX,Raytheon|NOC=Northrop Grumman|GD=General Dynamics|LHX=L3Harris|HII=Huntington Ingalls|GE=GE Aerospace|GEV=GE Vernova
HON=Honeywell|CAT=Caterpillar|DE=Deere & Co,John Deere|CMI=Cummins|MMM=3M|EMR=Emerson Electric|ETN=Eaton Corp|VRT=Vertiv|RKLB=Rocket Lab|KTOS=Kratos|AVAV=AeroVironment
ITW=Illinois Tool Works|PH=Parker-Hannifin,Parker Hannifin|JCI=Johnson Controls|CARR=Carrier Global|OTIS=Otis Worldwide|SWK=Stanley Black & Decker|WHR=Whirlpool Corp
UPS=UPS,United Parcel Service|FDX=FedEx|UNP=Union Pacific|CSX=CSX|NSC=Norfolk Southern|CNR.TO=CN Rail,Canadian National Railway|CP=Canadian Pacific|JBHT=J.B. Hunt|XPO=XPO Inc
DAL=Delta Air Lines|UAL=United Airlines|AAL=American Airlines|LUV=Southwest Airlines|ALK=Alaska Airlines,Alaska Air|JBLU=JetBlue|RYAAY=Ryanair|LHA.DE=Lufthansa|AF.PA=Air France-KLM,Air France
RCL=Royal Caribbean|CCL=Carnival Corp,Carnival Cruise|NCLH=Norwegian Cruise|MAR=Marriott|HLT=Hilton|H=Hyatt|LVS=Las Vegas Sands|MGM=MGM Resorts|WYNN=Wynn Resorts|DKNG=DraftKings|FLUT=Flutter Entertainment
GM=General Motors,GM|F=Ford Motor,Ford|STLA=Stellantis|RIVN=Rivian|LCID=Lucid Group,Lucid Motors|TM=Toyota|HMC=Honda|7201.T=Nissan|VOW3.DE=Volkswagen,VW|BMW.DE=BMW|MBG.DE=Mercedes-Benz
P911.DE=Porsche AG|RACE=Ferrari|RNO.PA=Renault|005380.KS=Hyundai Motor|1211.HK=BYD|NIO=Nio|XPEV=XPeng,Xpeng|LI=Li Auto|0175.HK=Geely|GT=Goodyear|CVNA=Carvana|KMX=CarMax|HTZ=Hertz|APTV=Aptiv
DIS=Disney|CMCSA=Comcast|FOXA=Fox Corp|NYT=New York Times Co|T=AT&T|VZ=Verizon|TMUS=T-Mobile|CHTR=Charter Communications|LYV=Live Nation|SIRI=SiriusXM,Sirius XM
MCD=McDonald's|SBUX=Starbucks|CMG=Chipotle|YUM=Yum Brands,Yum! Brands|QSR=Restaurant Brands|DPZ=Domino's|DRI=Darden Restaurants|WEN=Wendy's|NKE=Nike|LULU=Lululemon|ONON=On Holding|DECK=Deckers|ADS.DE=Adidas,adidas
LOW=Lowe's|TJX=TJX|ROST=Ross Stores|DG=Dollar General|DLTR=Dollar Tree|KR=Kroger|BBY=Best Buy|M=Macy's|KSS=Kohl's|ULTA=Ulta Beauty|ETSY=Etsy|EBAY=eBay|W=Wayfair|CHWY=Chewy Inc|GME=GameStop|AMC=AMC Entertainment|BBWI=Bath & Body Works
PM=Philip Morris|MO=Altria|BTI=British American Tobacco|KHC=Kraft Heinz|MDLZ=Mondelez|GIS=General Mills|HSY=Hershey|KDP=Keurig Dr Pepper|MNST=Monster Beverage|TSN=Tyson Foods|CPB=Campbell's|CAG=Conagra|KMB=Kimberly-Clark|CL=Colgate-Palmolive|EL=Estee Lauder,Estée Lauder|CLX=Clorox
TAP=Molson Coors|STZ=Constellation Brands|BUD=AB InBev,Anheuser-Busch|DEO=Diageo|HEIA.AS=Heineken|CARL-B.CO=Carlsberg|BG=Bunge|ADM=Archer-Daniels-Midland,Archer Daniels|SYY=Sysco|BYND=Beyond Meat
COP=ConocoPhillips|OXY=Occidental Petroleum,Occidental|EOG=EOG Resources|DVN=Devon Energy|FANG=Diamondback Energy|SLB=SLB,Schlumberger|HAL=Halliburton|BKR=Baker Hughes|MPC=Marathon Petroleum|PSX=Phillips 66|VLO=Valero|KMI=Kinder Morgan|WMB=Williams Cos|ET=Energy Transfer LP|LNG=Cheniere|VG=Venture Global|EQT=EQT Corp
BP=BP|SHEL=Shell|TTE=TotalEnergies|EQNR=Equinor|REP.MC=Repsol|PBR=Petrobras|2222.SR=Saudi Aramco,Aramco|CNQ=Canadian Natural Resources|SU=Suncor|IMO=Imperial Oil|CVE=Cenovus|ENB=Enbridge|TRP=TC Energy|PBA=Pembina
NEE=NextEra Energy,NextEra|DUK=Duke Energy|SO=Southern Co|D=Dominion Energy|AEP=American Electric Power|EXC=Exelon|CEG=Constellation Energy|VST=Vistra|TLN=Talen Energy|PCG=PG&E|EIX=Edison International|NRG=NRG Energy|OKLO=Oklo|SMR=NuScale|CCJ=Cameco|BE=Bloom Energy|FSLR=First Solar|ENPH=Enphase|RUN=Sunrun|PLUG=Plug Power
ENR.DE=Siemens Energy|SIE.DE=Siemens AG|RWE.DE=RWE|EOAN.DE=E.ON|IBE.MC=Iberdrola|ENEL.MI=Enel|ORSTED.CO=Orsted,Ørsted|VWS.CO=Vestas|ENGI.PA=Engie
FCX=Freeport-McMoRan,Freeport|NEM=Newmont|B=Barrick Mining,Barrick Gold,Barrick|AEM=Agnico Eagle|BHP=BHP|RIO=Rio Tinto|VALE=Vale SA|GLEN.L=Glencore|AAL.L=Anglo American|TECK=Teck Resources|SCCO=Southern Copper|MP=MP Materials|USAR=USA Rare Earth|ALB=Albemarle|LAC=Lithium Americas|IVN.TO=Ivanhoe Mines|FM.TO=First Quantum|K.TO=Kinross
NUE=Nucor|STLD=Steel Dynamics|CLF=Cleveland-Cliffs|MT=ArcelorMittal|AA=Alcoa|TKA.DE=Thyssenkrupp,ThyssenKrupp|5401.T=Nippon Steel|DOW=Dow Inc|DD=DuPont|BAS.DE=BASF|LIN=Linde|SHW=Sherwin-Williams|BAYN.DE=Bayer AG,Bayer|MRK.DE=Merck KGaA
AMT=American Tower|PLD=Prologis|EQIX=Equinix|DLR=Digital Realty|SPG=Simon Property|O=Realty Income|WELL=Welltower|Z=Zillow|OPEN=Opendoor|CBRE=CBRE|LEN=Lennar|DHI=D.R. Horton|TOL=Toll Brothers|PHM=PulteGroup|KBH=KB Home
SAP.DE=SAP|ALV.DE=Allianz|DBK.DE=Deutsche Bank|CBK.DE=Commerzbank|MUV2.DE=Munich Re|DTE.DE=Deutsche Telekom|RHM.DE=Rheinmetall|AIR.PA=Airbus|IFX.DE=Infineon|DHL.DE=DHL|CON.DE=Continental AG|ZAL.DE=Zalando|DHER.DE=Delivery Hero|HAG.DE=Hensoldt|DTG.DE=Daimler Truck
MC.PA=LVMH|KER.PA=Kering|RMS.PA=Hermès|OR.PA=L'Oréal,L'Oreal|BNP.PA=BNP Paribas|GLE.PA=Société Générale,Societe Generale,SocGen|ACA.PA=Crédit Agricole,Credit Agricole|CS.PA=Axa,AXA|SAF.PA=Safran|HO.PA=Thales|DSY.PA=Dassault Systèmes,Dassault Systemes|SU.PA=Schneider Electric|CAP.PA=Capgemini|BN.PA=Danone|CA.PA=Carrefour|ALO.PA=Alstom|ML.PA=Michelin|RI.PA=Pernod Ricard|ORA.PA=Orange SA
HSBA.L=HSBC|BARC.L=Barclays|LLOY.L=Lloyds|NWG.L=NatWest|STAN.L=Standard Chartered|BA.L=BAE Systems|RR.L=Rolls-Royce|ULVR.L=Unilever|TSCO.L=Tesco|SBRY.L=Sainsbury's|MKS.L=Marks & Spencer|VOD.L=Vodafone|BT-A.L=BT Group|IMB.L=Imperial Brands|RKT.L=Reckitt|WPP.L=WPP|IAG.L=IAG|EZJ.L=EasyJet,easyJet|BRBY.L=Burberry|PRU.L=Prudential Plc,Prudential plc|LSEG.L=LSEG,London Stock Exchange Group|NG.L=National Grid|SSE.L=SSE Plc|CNA.L=Centrica|REL.L=RELX|JD.L=JD Sports
NESN.SW=Nestlé,Nestle|ROP.SW=Roche|UBSG.SW=UBS|ABBN.SW=ABB|CFR.SW=Richemont|ZURN.SW=Zurich Insurance|SREN.SW=Swiss Re|HOLN.SW=Holcim|LOGN.SW=Logitech|LONN.SW=Lonza
ENI.MI=Eni|UCG.MI=UniCredit|ISP.MI=Intesa Sanpaolo,Intesa|BMPS.MI=Monte dei Paschi|LDO.MI=Leonardo SpA|G.MI=Generali|SAN.MC=Santander|BBVA.MC=BBVA|ITX.MC=Inditex|TEF.MC=Telefónica,Telefonica|INGA.AS=ING Groep|PHIA.AS=Philips NV|ADYEN.AS=Adyen|ASM.AS=ASM International|PRX.AS=Prosus
MAERSK-B.CO=Maersk|DSV.CO=DSV|DANSKE.CO=Danske Bank|VOLV-B.ST=Volvo Group|VOLCAR-B.ST=Volvo Cars|HM-B.ST=H&M|SAAB-B.ST=Saab AB,Saab|NDA-SE.ST=Nordea|DNB.OL=DNB Bank|TEL.OL=Telenor|KOG.OL=Kongsberg
RY.TO=Royal Bank of Canada,RBC|TD.TO=TD Bank,Toronto-Dominion|BNS.TO=Scotiabank,Bank of Nova Scotia|BMO.TO=Bank of Montreal,BMO|CM.TO=CIBC|NA.TO=National Bank of Canada|MFC.TO=Manulife|SLF.TO=Sun Life Financial|BN.TO=Brookfield Corp|BAM.TO=Brookfield Asset Management|BCE.TO=BCE Inc,Bell Canada|T.TO=Telus|RCI-B.TO=Rogers Communications|ATD.TO=Alimentation Couche-Tard,Couche-Tard|L.TO=Loblaw|MRU.TO=Metro Inc|EMP-A.TO=Empire Co|CTC-A.TO=Canadian Tire|DOL.TO=Dollarama|AC.TO=Air Canada|BBD-B.TO=Bombardier|MG.TO=Magna International|NTR.TO=Nutrien|CSU.TO=Constellation Software|BB.TO=BlackBerry|WCN.TO=Waste Connections|CAE.TO=CAE Inc|POW.TO=Power Corp|H.TO=Hydro One|FTS.TO=Fortis Inc|GIL.TO=Gildan
9984.T=SoftBank|8306.T=MUFG|8316.T=Sumitomo Mitsui|8411.T=Mizuho|7974.T=Nintendo|6501.T=Hitachi|6861.T=Keyence|8035.T=Tokyo Electron|6857.T=Advantest|7011.T=Mitsubishi Heavy|6702.T=Fujitsu|6752.T=Panasonic|9983.T=Fast Retailing,Uniqlo|2914.T=Japan Tobacco|3382.T=Seven & i|285A.T=Kioxia|8604.T=Nomura Holdings,Nomura|6981.T=Murata Manufacturing|6723.T=Renesas
005930.KS=Samsung Electronics,Samsung|000660.KS=SK Hynix,SK hynix|373220.KS=LG Energy Solution|035420.KS=Naver Corp|2317.TW=Foxconn,Hon Hai|2454.TW=MediaTek
BABA=Alibaba|0700.HK=Tencent|BIDU=Baidu|JD=JD.com|PDD=PDD Holdings,Temu,Pinduoduo|3690.HK=Meituan|1810.HK=Xiaomi|0981.HK=SMIC|NTES=NetEase|1299.HK=AIA Group|0388.HK=HKEX,Hong Kong Exchanges|0941.HK=China Mobile|0857.HK=PetroChina|0386.HK=Sinopec|0883.HK=CNOOC|300750.SZ=CATL|2007.HK=Country Garden|2202.HK=China Vanke,Vanke|0992.HK=Lenovo|600519.SS=Kweichow Moutai|0293.HK=Cathay Pacific|TCOM=Trip.com|GRAB=Grab Holdings|SE=Sea Ltd|CPNG=Coupang
RELIANCE.NS=Reliance Industries|TCS.NS=Tata Consultancy,TCS|INFY=Infosys|WIT=Wipro|HDB=HDFC Bank|IBN=ICICI Bank|SBIN.NS=State Bank of India|TMPV.NS=Tata Motors|TATASTEEL.NS=Tata Steel|ADANIENT.NS=Adani Enterprises|BHARTIARTL.NS=Bharti Airtel|ITC.NS=ITC Ltd|LT.NS=Larsen & Toubro|M&M.NS=Mahindra & Mahindra|MARUTI.NS=Maruti Suzuki
CBA.AX=Commonwealth Bank of Australia,CommBank|WBC.AX=Westpac|NAB.AX=National Australia Bank|ANZ.AX=ANZ Group|MQG.AX=Macquarie|WOW.AX=Woolworths Group|WES.AX=Wesfarmers|FMG.AX=Fortescue|WDS.AX=Woodside|QAN.AX=Qantas|CSL.AX=CSL Ltd|TLS.AX=Telstra
MELI=MercadoLibre|ITUB=Itaú,Itau Unibanco|AMX=America Movil,América Móvil|CX=Cemex|WALMEX.MX=Walmex|CHKP=Check Point Software|WIX=Wix.com|EMBJ=Embraer
FICO=Fair Isaac|EFX=Equifax|TRU=TransUnion|VRSK=Verisk|FIS=Fidelity National Information|FISV=Fiserv|GPN=Global Payments|ADP=ADP|PAYX=Paychex|ACN=Accenture|CTSH=Cognizant|BAH=Booz Allen|LDOS=Leidos|SAIC=SAIC|IT=Gartner|SNX=TD Synnex|URI=United Rentals|WM=Waste Management Inc|RSG=Republic Services|FAST=Fastenal|GWW=Grainger|IP=International Paper|BALL=Ball Corp|FLEX=Flex Ltd|JBL=Jabil|APH=Amphenol|TEL=TE Connectivity|KEYS=Keysight|TER=Teradyne|GRMN=Garmin|SONO=Sonos|PTON=Peloton|MAT=Mattel|HAS=Hasbro|HOG=Harley-Davidson|HRB=H&R Block|VFC=VF Corp|PVH=PVH Corp|RL=Ralph Lauren|TPR=Tapestry Inc|LEVI=Levi Strauss|CROX=Crocs Inc|UAA=Under Armour|BROS=Dutch Bros|CAVA=Cava Group|SG=Sweetgreen|SHAK=Shake Shack|DJT=Trump Media
"""
# ordinary words: only where the next word makes it the company
STRICT = {"V": "Visa", "TGT": "Target", "GAP": "Gap", "XYZ": "Block", "DAL": "Delta", "SNOW": "Snowflake", "CCL": "Carnival", "FOXA": "Fox", "GLW": "Corning",
          "SIE.DE": "Siemens", "BN.TO": "Brookfield", "MCO": "Moody's", "CPB": "Campbell", "HAL": "Halliburton", "MRK": "Merck", "ENPH": "Enphase", "U": "Unity", "TOST": "Toast",
          "CART": "Instacart", "PGR": "Progressive", "WDAY": "Workday", "LCID": "Lucid", "AFRM": "Affirm", "ETN": "Eaton", "DE": "Deere"}
AFTER = (r"(?=(?:'s|,? Inc\b|,? Corp\b|,? Co\b\.?|,? plc\b| Plc\b| AG\b)| (?i:shares?|stock|CEO|CFO|chief|earnings|results|profits?|revenues?|sales|stores|quarterly|"
         r"investors|shareholders|dividend|buyback|bonds?|unit|workers|executives?|layoffs|to (?:buy|acquire|cut|sell|report|raise|close|lay|pay|invest)|raises|cuts|posts|reports|beats|misses|"
         r"agrees|acquires|buys|sells|sues|sued)\b)")
# Block and Visa are also a verb and a permit ("to Block Sales", "Visa Bond Requirement", "Democrats Block Dividend Tax"): fewer words tell
VERBS = {"XYZ", "V"}
AFTER_VERB = (r"(?=(?:'s|,? Inc\b\.?)| (?i:shares|CEO|CFO|earnings|results|profits?|revenues?|quarterly|shareholders|layoffs|to (?:buy|acquire|cut|sell|report|lay|pay|invest)|raises|posts|reports|"
              r"beats|misses|agrees|acquires|buys|sells|sues|sued|stock(?=$|[,:;]| (?:is|was|rises|rose|falls|fell|jumps|jumped|drops|dropped|slides|slid|climbs|gains|slips|surges|sinks|soars|plunges|tumbles|"
              r"rallies|hits|dips|pops|up|down|after|as|on|at)\b))\b)")
# "Trump Visa Cuts Target Students": they cut something only where the name opens the headline or a part of it, and what is cut comes next
CUTS = (r"(?= (?i:cuts) (?i:(?:(?:its|about|around|nearly|over|more than|up to) )?(?:[$€£]?\d+(?:mn|bn|m|b)?|hundreds|thousands|half|(?:(?:interchange|revenue|profit|sales|earnings|annual|full-year|swipe) )?"
        r"(?:jobs|staff|workforce|headcount|roles|positions|costs|spending|fees|prices|forecasts?|guidance|outlook|dividend))\b|its\b))")
OPENS = {"V": r"(?:^|(?<=[:;,|] ))", "XYZ": r"(?:^|(?<=[:;,|] )|(?<='s ))"}
# what follows the name of something else: the river, the fruit, a shell company, the study
NOT_AFTER = {"AMZN": r"(?! (?i:rain ?forest|river|basin|jungle|deforestation|fires|region|countries)\b)", "AAPL": r"(?! (?i:pie|cider|juice|orchards?|growers?|picking|trees?|harvest)\b)",
             "SHEL": r"(?!-| (?i:compan(?:y|ies)|games?|casings?|shock|corporations?|firms?|entit(?:y|ies)|script)\b)", "META": r"(?!-| (?i:analys\w+|description|tags?)\b)",
             "ORCL": r"(?! (?i:of|bones?)\b)", "BP": r"(?! (?i:increase|rise|cut|hike|move)\b)", "ML.PA": r"(?![- ](?i:stars?|starred|guide)\b)", "LLOY.L": r"(?! (?i:metals|of london|list)\b)",
             "ADP": r"(?! (?i:private|payrolls?|employment|jobs|data|weekly|report|national|says)\b)", "SPGI": r"(?! (?i:flash|PMI|manufacturing|services|composite|ratings|market intelligence|mobility)\b)",
             "MMM": r"(?! (?i:Euribor|Treasury|average|yield|SOFR|term|bill)\b|-)", "RDDT": r"(?! (?i:thread|post|users?|forum)\b)", "FCX": r"(?!-McMoRan)(?! (?i:LNG|terminal|plant|Texas|Bahamas|port|residents?|police|mayor)\b)(?!, (?:Texas|TX|Tex|Maine|Bahamas|Grand Bahama|N\.Y|New York|Ill)\b)",
             "INTC": r"(?! (?i:committees?|agenc(?:y|ies)|officers?|officials?|panel|community|sharing|briefings?|leaks?|sources?|assessments?|head|ranking|democrats?|republicans?|director(?! lip-bu)|vice[ -]chair(?:man|woman)?|chair(?:man|woman)?(?! (?:frank|yeary|of the board))|chief(?! (?:executive|financial|lip-bu|tan)))\b)"}
NOT_BEFORE = {"F": r"(?<!Doug )(?<!Rob )(?<!Harrison )(?<!Gerald )(?<!Betty )(?<!Premier )(?<!Tom )", "HLT": r"(?<!Paris )", "SCHW": r"(?<!Klaus )", "INTC": r"(?<!Senate )(?<!House )(?<!Military )(?:(?<!U\.S\. )(?<!US )|(?=Intel (?i:stake|shares|stock|deal|investment|holding|chips?|fabs?|plants?|CEO)\b))(?<!Russian )(?<!Israeli )(?<!Ukrainian )",
              "XYZ": r"(?<![Tt]o )(?<!Not )(?<!Will )(?<!Could )(?<!Would )(?<!Can )(?<!May )(?<!Might )(?<!Must )(?<!Should )(?<!Judges )(?<!Lawmakers )(?<!Senators )(?<!Democrats )(?<!Republicans )(?<!Courts )(?<!Regulators )(?<!States )", "V": r"(?<!H-1B )(?<!Work )(?<!Student )(?<!Travel )(?<!Tourist )(?<!U\.S\. )(?<!US )"}
EXPLICIT_TICKER = re.compile(
    r"(?:\$([A-Z]{1,5}(?:[.-][A-Z])?)(?![\w%])"
    r"|\(\s*(?:NYSE|NASDAQ|Nasdaq|AMEX|NYSE American|TSX|LSE):\s*([A-Z]{1,5}(?:[.-][A-Z])?)\s*\)"
    r"|\b(?:NYSE|NASDAQ|Nasdaq|AMEX|NYSE American|TSX|LSE):\s*([A-Z]{1,5}(?:[.-][A-Z])?)(?![\w%]))"
)
# Bare parenthesized tickers like "(HUBG)" must close with ")" and exclude short/generic words and macro acronyms.
PAREN_TICKER = re.compile(r"(?<!\w)\(([A-Z]{1,5}(?:[.-][A-Z])?)\)")
PAREN_SKIP = WORD_TICKERS | set("""
    ABS AGI API AUD AUM BEA BIS BLS BOC BOE BOJ BRL BTC CAD CBO CDO CDS CFO CFTC CHF CIO CLO CMO CNY COO CPI CPU
    CTO DCF DHS DOD DOE DOJ EBA ECB EIA EPA EPS ESG ETF ETH EUR FAA FBI FCC FDA FDIC FED FIN FINRA FOMC FSB FTC
    GAAP GAO GBP GDP GPU HKD IEA IFRS IMF INR IPO IRR IRS ISM JPY KRW LBO LLM LNG MBS MOM MXN NASA NATO NAV
    NHTSA NOAA NPV NSA NYC OCC OECD ONS OPEC PBOC PCE PMI PPI RBA RBNZ REIT RMB ROA ROE ROI SDK SEC SNB SOFR
    SPAC TIPS UAE USA USD USDA WHO WTI WTO YTD YOY
""".split())
_WORD = re.compile(r"[^\W_][^\W_]*")
SAME = {"GOOG": "GOOGL", "BRK-A": "BRK-B", "FOX": "FOXA"}      # a second share class of the same company
NOT_NAMES = {("financial", "institutions"), ("w", "p", "carey")}      # filers named like an ordinary phrase or a person
THINGS = {("critical", "metals")}         # and one named like a thing: only where the next word makes it the company
THING_BEFORE = re.compile(r"(?:^|(?<![\w'-])[a-z][\w'-]* |[^\w\s.] |\b(?:Why|Is|Are|How|Will|Can|Should|What|When|And|With|On|In|Of|For|As|After|Eyes) )$")      # not "Core Critical Metals Corp."
THING_AFTER = re.compile(r"'s\b|,? Corp\b| (?i:shares|stock|CEO)\b| \((?i:NASDAQ|CRML)")
# banks and brokers are often only the voice of a story ("Jefferies raises its target"): the other companies come first
VOICES = set("GS MS JPM BAC C WFC JEF 8604.T UBSG.SW DBK.DE BARC.L HSBA.L RJF BMO.TO RY.TO CM.TO NA.TO BNS.TO TD.TO MQG.AX 8306.T INGA.AS".split())
MOST = 6                                  # a headline that names more is a list of movers; the first ones are shown


def _named():
    """({symbol: shown name}, one pattern of every hand-checked name)."""
    shown, parts, owner = {}, [], {}
    for entry in re.split(r"[|\n]", NAMED.strip()):
        sym, _, names = entry.partition("=")
        for name in filter(None, names.split(",")):
            shown.setdefault(sym, name)
            owner.setdefault(fold(name), sym)
    for name in sorted(owner, key=len, reverse=True):
        sym = owner[name]
        parts.append(NOT_BEFORE.get(sym, "") + re.escape(name) + r"(?!\w|&\w|-(?:led|style)\b)" + NOT_AFTER.get(sym, ""))
    for sym, name in STRICT.items():
        shown.setdefault(sym, name)
        owner.setdefault(name, sym)
        parts.append(NOT_BEFORE.get(sym, "") + re.escape(name) + (AFTER_VERB if sym in VERBS else AFTER))
        if sym in VERBS:
            parts.append(OPENS[sym] + re.escape(name) + CUTS)
    return shown, owner, re.compile(r"(?<![\w&$.-])(" + "|".join(parts) + ")")


SHOWN, _OWNER, _RX = _named()


def _filers():
    """{ticker: SEC name}, the largest first, from the SEC's daily company list."""
    def run():
        got = sec_events._get(sec_events.TICKERS_URL, parse="json") or {}
        return {str(v.get("ticker") or "").upper(): str(v.get("title") or "") for v in (got.values() if isinstance(got, dict) else [])}
    return C.cached_disk("sec_company_names", 86400, run)


FUND = re.compile(r"\b(?:fund|trust|etf|portfolio|municipal|income|pimco|nuveen|blackrock|acquisition|spac|bancorp|capital corp)\b", re.I)


def index(filers):
    """{first word: [(words, ticker)]} of the names of two or more words that hold at least one word of their own."""
    out, seen = {}, set()
    for ticker, name in filers.items():
        if ticker in SHOWN or FUND.search(name):
            continue
        prev, n = None, re.sub(r"\s*/.*$|\s*\(.*\)$|^The (?=\S)", "", name).strip()
        while n and n != prev:                                          # "HUB GROUP, INC." is Hub Group: only the legal form goes
            prev, n = n, re.sub(r"[,.]?\s+(?:inc|incorporated|corp|corporation|co|company|ltd|limited|plc|ag|se|sa|nv|n\.v|s\.a|lp|l\.p|llc)\.?$", "", n, flags=re.I).strip(" ,.")
        words = tuple(w.casefold() for w in _WORD.findall(fold(n)))
        if len(words) < 2 or words in seen or words in NOT_NAMES or all(len(w) < 3 for w in words):
            continue
        if all(w in FIRST_WORDS or w in GENERIC_PREFIXES or NAME_SUFFIX.fullmatch(" " + w) for w in words) and not (len(words) == 2 and words[1] == "group"):
            continue                                                    # Digital Realty would be read in "digital realty tokens"
        seen.add(words)
        out.setdefault(words[0], []).append((words, ticker))
    return out


_INDEX = {"at": {}, "names": {}}
_LOADED = [0.0, 0.0]                      # monotonic time of the last load and of the last try
_lock = threading.Lock()


def warm():
    """Load the SEC's list beside the request, once a day. Until it is here (or with the SEC down) the hand-checked names work alone."""
    now = time.monotonic()
    with _lock:
        if (_LOADED[0] and now - _LOADED[0] < 86400) or (_LOADED[1] and now - _LOADED[1] < 600):
            return
        _LOADED[1] = now
    threading.Thread(target=load, name="news-companies", daemon=True).start()


def load():
    try:
        filers = _filers()
    except C.CompositeError as e:
        print(f"[news] company names: {type(e).__name__}", file=sys.stderr)
        return
    if filers:
        _INDEX.update(at=index(filers), names=filers)
        _LOADED[0] = time.monotonic()


def company_name(sym):
    """A company's name as the press writes it, or the SEC's; '' for a symbol neither knows."""
    return SHOWN.get(sym) or re.sub(r"\s*/.*$", "", _INDEX["names"].get(sym) or "").title()


def named(title, extra=()):
    """[symbol] of the companies a headline names, in the order it names them. extra: symbols already known to be meant."""
    text = fold(title)
    found = {m.start(): _OWNER.get(m.group(1)) for m in _RX.finditer(text)}
    idx = _INDEX
    for m in EXPLICIT_TICKER.finditer(text):
        raw = m.group(1) or m.group(2) or m.group(3)
        sym = raw.replace(".", "-")
        if sym in idx["names"] or sym in SHOWN:
            found.setdefault(m.start(), SAME.get(sym, sym))
    for m in PAREN_TICKER.finditer(text):
        sym = m.group(1).replace(".", "-")
        if len(sym) >= 3 and sym not in PAREN_SKIP and (sym in idx["names"] or sym in SHOWN):
            found.setdefault(m.start(), SAME.get(sym, sym))
    words = [(m.group(), m.start()) for m in _WORD.finditer(text)]
    shouted = text == text.upper()
    inside = 0                             # a name within a longer one (Energy Fuels in Clean Energy Fuels) is not another company
    for i, (word, at) in enumerate(words):
        if at < inside:
            continue
        for name, sym in sorted(idx["at"].get(word.casefold(), ()), key=lambda x: -len(x[0])):
            run = words[i:i + len(name)]
            # as a name is written: every word with a capital or a digit first ("on holding" and "hub group" are not names)
            if (not shouted and len(run) == len(name) and all(w.casefold() == n and not w[0].islower() for (w, _), n in zip(run, name, strict=True))
                    and re.fullmatch(r"[\w&.,'\- ]*", text[at:run[-1][1]]) and at not in found
                    and (name not in THINGS or THING_BEFORE.search(text[:at]) and THING_AFTER.match(text, run[-1][1] + len(run[-1][0])))):
                found[at] = sym
                inside = run[-1][1] + 1
                break
    out = [SAME.get(s, s) for s in dict.fromkeys([*extra, *(found[k] for k in sorted(found) if found[k])])]
    return sorted(dict.fromkeys(out), key=lambda s: s in VOICES)[:MOST]
