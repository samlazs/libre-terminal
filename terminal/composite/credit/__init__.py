"""Structured credit views: who holds securitized and private credit, dealer inventories, the new-issue pipeline, a pool and
tranche pricer, and bank exposure to nonbank lenders and securitized pools. Keyless public sources, standard library only.

/x/credit_holders        holders.py   Fed Z.1 (bulk CSV ZIP) holder shares and levels; ECB FVC by originator
/x/dealer_securitized    dealers.py   NY Fed primary dealer weekly net positions in ABS, non-agency and agency MBS
/x/dealer_transactions   cycle_flows.py  NY Fed primary dealer weekly transactions in ABS, non-agency MBS, TBAs and dollar rolls
/x/credit_cycle          cycle_flows.py  Federal Reserve GZ corporate bond spread, excess bond premium, recession probability
/x/abs_pipeline          pipeline.py  SEC EDGAR Form ABS-15G filings (Rule 15Ga-2 due diligence, Rule 15Ga-1 repurchases)
/x/mbs_pricer            pricer.py    pass-through and two-tranche sequential-pay pricer (terminal/securitized_math.py)
/x/bank_ndfi_leaders     bank_ndfi.py FDIC BankFind: banks ranked by loans to nondepository financial institutions
/x/bdc_soi               bdc_soi.py   SEC BDC data sets and XBRL frames: BDC portfolio marks, lien mix, concentration, spread
/x/bank_ndfi_mix         bank_ndfi.py FFIEC call report (V5): one bank's NDFI loans by counterparty, drawn and undrawn
/x/bank_securitizations  bank_ndfi.py FDIC BankFind RC-S: securitized pools banks sold with servicing or recourse kept
"""

VIEWS = {
    "credit_holders": ("composite.credit.holders", "credit_holders"),
    "dealer_securitized": ("composite.credit.dealers", "dealer_securitized"),
    "dealer_transactions": ("composite.credit.cycle_flows", "dealer_transactions"),
    "credit_cycle": ("composite.credit.cycle_flows", "credit_cycle"),
    "abs_pipeline": ("composite.credit.pipeline", "abs_pipeline"),
    "mbs_pricer": ("composite.credit.pricer", "mbs_pricer"),
    "bank_ndfi_leaders": ("composite.credit.bank_ndfi", "bank_ndfi_leaders"),
    "bdc_soi": ("composite.credit.bdc_soi", "bdc_soi"),
    "bank_ndfi_mix": ("composite.credit.bank_ndfi", "bank_ndfi_mix"),
    "bank_securitizations": ("composite.credit.bank_ndfi", "bank_securitizations"),
}
