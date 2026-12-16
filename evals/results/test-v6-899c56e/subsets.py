import json, sys
from pathlib import Path
S = Path("../bi-trilho-sealed-v6/cases.jsonl")
R = Path(sys.argv[1])
cases = {c["caseId"]: c for c in map(json.loads, S.read_text().splitlines()) if c["split"] == "test"}
key = lambda e: (str(e.get("document")), str(e.get("version")), str(e.get("section")))
req = {cid: {key(e) for e in c["requiredEvidence"] if e["type"] == "POLICY"} for cid, c in cases.items()}
req = {k: v for k, v in req.items() if v}
pol = sorted(k for k in req if cases[k]["expectedIntent"] == "POLICY_INQUIRY")
dec = sorted(k for k in req if k not in pol)
out = {"denominators": {"all": len(req), "searchPolicyInquiry": len(pol), "decision": len(dec)}, "policyInquiryCases": pol, "runs": {}}
for name, f in [("A", "ab/test_variant_A.jsonl"), ("B", "ab/test_variant_B.jsonl"), ("C1", "c1/test_variant_C.jsonl"), ("C2", "c2/test_variant_C.jsonl"), ("C3", "c3/test_variant_C.jsonl")]:
    preds = {p["caseId"]: p for p in map(json.loads, (R / f).read_text().splitlines())}
    def hit(ids, field, top=None):
        n = 0; miss = []
        for i in ids:
            items = preds[i].get(field) or []
            items = items[:top] if top else items
            if {key(x) for x in items} & req[i]: n += 1
            else: miss.append(i)
        return {"hits": n, "of": len(ids), "pct": round(100 * n / len(ids), 1) if ids else None, "misses": miss}
    out["runs"][name] = {
        "hitAt3_all": hit(sorted(req), "retrievedTop3", 3),
        "hitAt3_policyInquiry": hit(pol, "retrievedTop3", 3),
        "hitAt3_decision": hit(dec, "retrievedTop3", 3),
        "emittedCoverage_all": hit(sorted(req), "citations"),
        "emittedCoverage_policyInquiry": hit(pol, "citations"),
        "modes": {m: sum(1 for p in preds.values() if p.get("mode") == m) for m in {p.get("mode") for p in preds.values()}},
        "contingency": sum(1 for p in preds.values() if p.get("contingency", {}).get("triggered")),
    }
(R / "subsets.json").write_text(json.dumps(out, indent=2, ensure_ascii=False) + "\n")
for n, r in out["runs"].items():
    print(n, {k: (v["hits"], v["of"], v["misses"]) if isinstance(v, dict) and "hits" in v else v for k, v in r.items()})
