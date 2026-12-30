"""The search behind the FRED series boxes: an exact ID first, never a security, and still useful without a FRED key."""

from unittest.mock import patch

from _common import check, done

import composite as C

FRED = [{"series_id": "DGS2MO", "title": "2-Month", "frequency": "Daily", "units_short": "%"}, {"series_id": "WGS2YR", "title": "2-Year, weekly", "frequency": "Weekly", "units_short": "%"},
        {"series_id": "DGS2", "title": "Market Yield at 2-Year Constant Maturity", "frequency": "Daily", "units_short": "%"}]


def ask(query, answer):
    asked = []

    def api(base, path, **params):
        asked.append((path, params["query"], params["provider"]))
        if isinstance(answer, Exception):
            raise answer
        return answer
    C.reset_runtime_caches()
    with patch.object(C, "api", api):
        return C.dispatch("series_search", {"query": query}), asked


out, asked = ask("dgs2", FRED)
check([r["symbol"] for r in out["results"]] == ["DGS2", "DGS2MO", "WGS2YR"] and asked == [("economy/fred_search", "dgs2", "fred")],
      f"the exact ID, then IDs that start with it, then FRED's order: {out['results']} {asked}")
check(out["results"][0] == {"symbol": "DGS2", "name": "Market Yield at 2-Year Constant Maturity", "type_label": "Daily", "exchange": "%"}
      and out["sources"][0]["name"] == "FRED" and out["as_of_na"] and "notes" not in out, f"a row says what the series is: {out}")
out, asked = ask("2-year treasury", FRED[:2])
check(asked[0][1] == "2;year;treasury" and [r["symbol"] for r in out["results"]][:2] == ["DGS2MO", "WGS2YR"] and "DGS2" in [r["symbol"] for r in out["results"]],
      f"words go to FRED as they are, and the terminal's own series join: {out['results']} {asked}")
out, _ = ask("DGS2", C.CompositeError("FRED key is not set", kind="upstream"))
check(out["results"][0]["symbol"] == "DGS2" and "2-year" in out["results"][0]["name"] and "FRED key" in out["notes"][0], f"no key: the series the terminal charts, and a note: {out}")
out, asked = ask("  ", FRED)
check(out["results"] == [] and not asked, "nothing typed, nothing asked")

done("test_series_search")
