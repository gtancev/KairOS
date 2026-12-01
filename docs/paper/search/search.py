"""Systematic search for scheduling models of aseptic fill-finish (OpenAlex, title and abstract).

Usage: python search.py   -> hits.json (all hits, deduplicated) and a summary per query on stdout.
Rerunnable; OpenAlex results change as the index grows, so the date of the run is recorded."""
import json, time, urllib.parse, urllib.request
from datetime import date

PRODUCT = ('"fill finish" OR "fill-finish" OR "aseptic filling" OR "aseptic processing" OR "sterile drug product" '
           'OR "parenteral manufacturing" OR "injectable manufacturing" OR "lyophilization" OR "lyophilisation" '
           'OR "freeze-drying" OR "freeze drying" OR "vial filling" OR "drug product manufacturing"')
SCHED = '"scheduling" OR "rescheduling" OR "production planning"'
HOLD = ('"hold time" OR "holding time" OR "time lag" OR "time lags" OR "waiting time" OR "time window" OR "zero-wait" '
        'OR "storage" OR "shelf life"')
PHARMA = '"pharmaceutical" OR "biopharmaceutical"'
QUERIES = {
    "Q1 product AND scheduling": f"({PRODUCT}) AND ({SCHED})",
    "Q2 pharma AND scheduling AND hold/time lag": f"({PHARMA}) AND ({SCHED}) AND ({HOLD})",
    "Q3 pharma AND constraint programming AND scheduling": f'({PHARMA}) AND ("constraint programming" OR "CP-SAT" OR "CP Optimizer") AND ({SCHED})',
}
MAIL = "kairos-search@example.org"  # generic client identification, no personal data


def fetch(q):
    """All hits of one query (page numbers; anonymous cursor paging is refused)."""
    out, page, total = [], 1, None
    while total is None or len(out) < min(total, 2000):
        url = ("https://api.openalex.org/works?per-page=200&page=" + str(page)
               + "&filter=" + urllib.parse.quote(f"title_and_abstract.search:{q}")
               + "&select=id,doi,title,publication_year,primary_location,abstract_inverted_index,type"
               + "&mailto=" + MAIL)
        for attempt in range(5):
            try:
                d = json.load(urllib.request.urlopen(url, timeout=60)); break
            except Exception as e:
                print("  retry:", type(e).__name__, str(e)[:120]); time.sleep(3 * 2 ** attempt)
        else:
            raise RuntimeError(f"OpenAlex failed for {q[:60]}")
        total = d["meta"]["count"]
        if not d["results"]:
            break
        out += d["results"]; page += 1; time.sleep(1)
    return total, out


def abstract(inv):
    if not inv:
        return ""
    pos = sorted((p, w) for w, ps in inv.items() for p in ps)
    return " ".join(w for _, w in pos)


if __name__ == "__main__":
    hits = {}
    for name, q in QUERIES.items():
        total, res = fetch(q)
        print(f"{name}: {total} hits (fetched {len(res)})")
        for r in res:
            h = hits.setdefault(r["id"], {"id": r["id"], "doi": r.get("doi"), "title": r.get("title"),
                                          "year": r.get("publication_year"), "type": r.get("type"),
                                          "venue": ((r.get("primary_location") or {}).get("source") or {}).get("display_name"),
                                          "abstract": abstract(r.get("abstract_inverted_index")), "queries": []})
            h["queries"].append(name.split()[0])
    json.dump({"date": date.today().isoformat(), "queries": QUERIES, "hits": list(hits.values())},
              open("hits.json", "w"), indent=1)
    print(len(hits), "unique hits")
