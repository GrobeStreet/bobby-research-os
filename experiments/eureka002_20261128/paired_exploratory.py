#!/usr/bin/env python3
"""EUREKA-002 source-defined, descriptive paired UC marker pilot.
RESEARCH ONLY. Panels fixed in source before analysis; no classifier fitting.
"""
import csv, gzip, hashlib, io, json, math, statistics, time, urllib.parse, urllib.request
from collections import defaultdict
from pathlib import Path

ROOT=Path(".")
COMMIT="9b21a86c3a6cfbe577dcbfa126861e46ab6109ca"
URL="https://raw.githubusercontent.com/microbialman/IBDTherapyResponsePaper/"+COMMIT+"/Module_Analyses/Data/Input/"
SOURCES={
"expr":("Arijs_2009_cleaned_expr_dat.tsv.gz",20091660,"9513de840c38bba5dc6d87ca8ecee87ad257ce6f"),
"meta":("Arijs_2009_cleaned_meta_table.tsv.gz",1466,"391819dea419e57c7985b8102530ab966d0687aa")}
# Frozen marker panels; not externally validated signatures for individual patient care.
PANELS={
"inflammatory_sentinels":["IL1B","IL6","CXCL8","S100A8","S100A9","TNF"],
"epithelial_sentinels":["EPCAM","CDH1","KRT20","MUC2","CLDN1","TJP1"],
"published_vedolizumab_vascular_2026":["SPP1","STC1","TIMP1","CXCL6","OLR1","THBD","PGLYRP1","PRG2","FSTL1","KCNJ8","FGFR1","PF4","CCND2","MSX1"]
}
PAPER="https://doi.org/10.1038/s41591-026-04741-8"
SCORES_ARE_NOT_CURES=True

def get_bytes(kind):
    f,n,sha=SOURCES[kind]
    req=urllib.request.Request(URL+f,headers={"User-Agent":"EUREKA-002-research-source-validation/1.0"})
    with urllib.request.urlopen(req,timeout=120) as r: b=r.read(n+1)
    if len(b)!=n:raise AssertionError(kind+" size mismatch")
    observed=hashlib.sha1(b"blob "+str(n).encode()+b"\\0"+b).hexdigest()
    if observed!=sha:raise AssertionError(kind+" SHA mismatch")
    print("VERIFIED",kind,n,observed,flush=True)
    return b

def get_gene_mapping(names):
    out={}; missing={}
    for name in sorted(set(names)):
        endpoint="https://rest.ensembl.org/lookup/symbol/homo_sapiens/"+urllib.parse.quote(name)+"?content-type=application/json"
        try:
            req=urllib.request.Request(endpoint,headers={"User-Agent":"EUREKA-002-research/1.0","Accept":"application/json"})
            with urllib.request.urlopen(req,timeout=35) as r: record=json.load(r)
            gene=record["id"]
            if not gene.startswith("ENSG"):raise ValueError("non-ENSG ID")
            out[name]=gene
        except Exception as e:
            missing[name]=str(e)[:140]
        time.sleep(0.15)
    return out,missing

def rows_from_gz(b):
    return csv.reader(io.TextIOWrapper(gzip.GzipFile(fileobj=io.BytesIO(b)),encoding="utf-8"),delimiter="\\t")

def describe(xs):
    xs=sorted(xs)
    if not xs:return None
    def quantile(t):
        i=(len(xs)-1)*t;lo=int(i);hi=min(lo+1,len(xs)-1)
        return round(xs[lo]*(1-(i-lo))+xs[hi]*(i-lo),5)
    return {"n":len(xs),"median":quantile(.5),"q1":quantile(.25),"q3":quantile(.75),"mean":round(statistics.mean(xs),5)}

def main():
    meta=get_bytes("meta")
    r=rows_from_gz(meta)
    hdr=next(r)
    mr=[]
    for line in r:
        if not line:continue
        if len(line)==len(hdr)+1:line=line[1:]
        if len(line)!=len(hdr):raise ValueError("metadata width")
        mr.append(dict(zip(hdr,line)))
    assert len(mr)==133 and len({m["GID"] for m in mr})==133
    g={m["GID"]:m for m in mr}
    cc=[m for m in mr if m["Control"]=="1" and m["Tissue"]=="1"]
    assert len(cc)==6
    uc=[m for m in mr if m["UC"]=="1"]
    assert len(uc)==48
    byperson=defaultdict(list)
    for m in uc:byperson[m["Individual"]].append(m)
    assert len(byperson)==24
    for k,pair in byperson.items():
        assert len(pair)==2 and {x["PostTreatment"] for x in pair}=={"0","1"}
        assert len({x["aTNF_Response"] for x in pair})==1

    gene_names=[s for v in PANELS.values() for s in v]
    mapping,unmapped=get_gene_mapping(gene_names)
    assert len(set(mapping.values()))==len(mapping), "symbol-to-gene mapping collision"
    print("GENE_MAPPING",json.dumps({"found":len(mapping),"requested":len(set(gene_names)),"missing":unmapped},sort_keys=True),flush=True)
    expr=get_bytes("expr")
    r=rows_from_gz(expr)
    head=next(r)
    samples=head[1:] if head and not head[0].startswith("GSM") else head
    assert len(samples)==133 and set(samples)==set(g)
    collected={}
    targets=set(mapping.values())
    nrows=0
    for line in r:
        if not line:continue
        assert len(line)==len(samples)+1
        nrows+=1
        ensembl=line[0].strip().strip('"')
        if ensembl not in targets:continue
        vals=[float(x) for x in line[1:]]
        if not all(math.isfinite(x) for x in vals):raise ValueError("nonfinite expression")
        if ensembl in collected:raise ValueError("duplicate Ensembl feature")
        collected[ensembl]=dict(zip(samples,vals))
    assert nrows==19110, "unexpected matrix feature count"

    avail={}
    for panel,syms in PANELS.items():
        found=[s for s in syms if mapping.get(s) in collected]
        avail[panel]=found
        mincoverage=4 if len(syms)==6 else 10
        if len(found)<mincoverage:raise ValueError(panel+" low coverage "+str(len(found)))
    print("PANEL_COVERAGE",json.dumps({k:{"used":len(v),"requested":len(PANELS[k])} for k,v in avail.items()}),flush=True)
    refs={}
    for pname,syms in avail.items():
        refs[pname]={s:statistics.median(collected[mapping[s]][m["GID"]] for m in cc) for s in syms}
    records=[]
    for patient,pair in sorted(byperson.items()):
        before=next(x for x in pair if x["PostTreatment"]=="0")
        after=next(x for x in pair if x["PostTreatment"]=="1")
        key_before,key_after=before["GID"],after["GID"]
        record={"subject_id":patient,"before_GSM":key_before,"after_GSM":key_after,
                "response":"responder" if before["aTNF_Response"]=="1" else "nonresponder"}
        for pname,syms in avail.items():
            pre=[collected[mapping[s]][key_before] for s in syms]
            post=[collected[mapping[s]][key_after] for s in syms]
            delta=[b-a for a,b in zip(pre,post)]
            healthy=[refs[pname][s] for s in syms]
            record[pname+"_delta"]=round(statistics.mean(delta),6)
            record[pname+"_baseline_abs_ref_dist"]=round(statistics.mean(abs(a-h) for a,h in zip(pre,healthy)),6)
            record[pname+"_followup_abs_ref_dist"]=round(statistics.mean(abs(b-h) for b,h in zip(post,healthy)),6)
            record[pname+"_ref_dist_change"]=round(record[pname+"_followup_abs_ref_dist"]-record[pname+"_baseline_abs_ref_dist"],6)
        records.append(record)
    assert len(records)==24 and sum(x["response"]=="responder" for x in records)==8

    summary={}
    for pname in PANELS:
        summary[pname]={}
        for resp in ("responder","nonresponder"):
            sub=[x for x in records if x["response"]==resp]
            summary[pname][resp]={
                "paired_log2_expression_mean_delta":describe([x[pname+"_delta"] for x in sub]),
                "change_in_distance_to_six_healthy_colon_references":describe([x[pname+"_ref_dist_change"] for x in sub]),
                "fraction_with_downward_panel_change":round(sum(x[pname+"_delta"]<0 for x in sub)/len(sub),4)}
    output={
        "scope":"EXPLORATORY within-patient expression. No functional healing, causal drug effect, clinical prediction, or treatment recommendation.",
        "study":"GSE16879 / Arijs 2009",
        "meta":{"n_uc_patients":len(byperson),"n_uc_samples":len(uc),"n_reference_colon":len(cc),"n_features":nrows},
        "panels":PANELS,"gene_mapping":mapping,"unmapped_symbols":unmapped,
        "panel_coverage":{k:{"used_symbols":v,"missing_symbols":[s for s in PANELS[k] if s not in v]} for k,v in avail.items()},
        "results":summary,
        "critical_qualifications":[
            "Labels are the source contemporaneous post-treatment response groups; no control intervention group is available.",
            "Immune/epithelial panels are manually prespecified SENTINEL markers, not clinically validated activity or healing signatures.",
            "Healthy reference distance is a descriptive molecular comparison, not epithelial barrier function or a causal counterfactual.",
            "The published 14-gene vascular signature was derived for VEDOLIZUMAB, not infliximab; this is a drug-specificity negative-control probe.",
            "Bulk biopsies do not distinguish per-cell regulation from tissue composition; n=24 patients, 8 vs 16.",
            "No held-out performance claim or multiplicity-adjusted biomarker discovery."]
    }
    out=Path("outputs");out.mkdir(exist_ok=True)
    (out/"summary.json").write_text(json.dumps(output,indent=2)+"\\n")
    fields=list(records[0])
    with (out/"patient_level_exploratory_scores.tsv").open("w",newline="") as f:
        w=csv.DictWriter(f,fieldnames=fields,delimiter="\\t");w.writeheader();w.writerows(records)
    print("RESULTS",json.dumps({"meta":output["meta"],"panel_coverage":output["panel_coverage"],"results":summary},sort_keys=True),flush=True)
    print("ARTIFACT",str(out.resolve()),flush=True)

if __name__=="__main__":main()
