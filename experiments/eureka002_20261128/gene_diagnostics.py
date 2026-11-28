#!/usr/bin/env python3
"""Independent implementation of selected per-gene UC analyses.
Post-hoc gene breakdown of previously frozen panels; not discovery validation.
Uses an ENSEMBL mapping recorded by the first source-pinned analysis.
"""
import csv,gzip,hashlib,io,json,statistics,urllib.request
from pathlib import Path
from collections import defaultdict

COMMIT="9b21a86c3a6cfbe577dcbfa126861e46ab6109ca"
BASE="https://raw.githubusercontent.com/microbialman/IBDTherapyResponsePaper/"+COMMIT+"/Module_Analyses/Data/Input/"
SOURCES={
"expr":("Arijs_2009_cleaned_expr_dat.tsv.gz",20091660,"9513de840c38bba5dc6d87ca8ecee87ad257ce6f"),
"meta":("Arijs_2009_cleaned_meta_table.tsv.gz",1466,"391819dea419e57c7985b8102530ab966d0687aa")}
MAP={"CCND2":"ENSG00000118971","CDH1":"ENSG00000039068","CLDN1":"ENSG00000163347",
"CXCL6":"ENSG00000124875","CXCL8":"ENSG00000169429","EPCAM":"ENSG00000119888",
"FGFR1":"ENSG00000077782","FSTL1":"ENSG00000163430","IL1B":"ENSG00000125538",
"IL6":"ENSG00000136244","KCNJ8":"ENSG00000121361","KRT20":"ENSG00000171431",
"MSX1":"ENSG00000163132","MUC2":"ENSG00000198788","OLR1":"ENSG00000173391",
"PF4":"ENSG00000163737","PGLYRP1":"ENSG00000008438","PRG2":"ENSG00000186652",
"S100A8":"ENSG00000143546","S100A9":"ENSG00000163220","SPP1":"ENSG00000118785",
"STC1":"ENSG00000159167","THBD":"ENSG00000178726","TIMP1":"ENSG00000102265",
"TJP1":"ENSG00000104067","TNF":"ENSG00000232810"}
PANELS={"inflammatory":["IL1B","IL6","CXCL8","S100A8","S100A9","TNF"],
"epithelial":["EPCAM","CDH1","KRT20","MUC2","CLDN1","TJP1"],
"vascular":["SPP1","STC1","TIMP1","CXCL6","OLR1","THBD","PGLYRP1","PRG2","FSTL1","KCNJ8","FGFR1","PF4","CCND2","MSX1"]}
EXPECTED={"inflammatory":{"responder":-1.82262,"nonresponder":-1.19622},
"epithelial":{"responder":-0.34218,"nonresponder":-0.04831},
"vascular":{"responder":-0.57513,"nonresponder":-0.40635}}

def verified(kind):
    filename,n,sha=SOURCES[kind]
    with urllib.request.urlopen(BASE+filename,timeout=110) as r:data=r.read(n+1)
    assert len(data)==n
    assert hashlib.sha1(b"blob "+str(n).encode()+b"\0"+data).hexdigest()==sha
    return data

def rstyle_meta(raw):
    reader=csv.reader(io.StringIO(gzip.decompress(raw).decode()),delimiter="\t")
    header=next(reader)
    items=[]
    for row in reader:
        if len(row)==len(header)+1:row=row[1:]
        assert len(row)==len(header)
        items.append(dict(zip(header,row)))
    return items

def main():
    meta=rstyle_meta(verified("meta"))
    assert len(meta)==133
    c={m["GID"]:m for m in meta}
    biopsies=defaultdict(dict)
    for m in meta:
        if m["UC"]=="1":biopsies[m["Individual"]][m["PostTreatment"]]=m
    assert len(biopsies)==24 and all(set(x)=={"0","1"} for x in biopsies.values())
    b=verified("expr")
    reader=csv.reader(io.TextIOWrapper(gzip.GzipFile(fileobj=io.BytesIO(b)),encoding="utf-8"),delimiter="\t")
    header=next(reader)
    columns=header[1:] if not header[0].startswith("GSM") else header
    assert len(columns)==133 and set(columns)==set(c)
    expr={}
    id_names={v:k for k,v in MAP.items()}
    all_rows=0
    for row in reader:
        if not row:continue
        assert len(row)==134
        all_rows+=1
        gene=row[0].strip().strip('"')
        if gene in id_names:
            assert gene not in expr
            expr[gene]=dict(zip(columns,map(float,row[1:])))
    assert all_rows==19110
    absent=sorted(set(MAP.values())-set(expr))
    assert absent==[MAP["MUC2"]], "annotation coverage changed"
    geneout=[]
    changes=defaultdict(dict)
    for subject,p in sorted(biopsies.items()):
        m0,m1=p["0"],p["1"]
        assert m0["aTNF_Response"]==m1["aTNF_Response"]
        resp="responder" if m0["aTNF_Response"]=="1" else "nonresponder"
        for symbol,gene in MAP.items():
            if gene not in expr:continue
            changes[subject][symbol]=expr[gene][m1["GID"]]-expr[gene][m0["GID"]]
        changes[subject]["response"]=resp
    for panel,genes in PANELS.items():
        used=[s for s in genes if MAP[s] in expr]
        for symbol in used:
            g0=[changes[s][symbol] for s in changes if changes[s]["response"]=="responder"]
            g1=[changes[s][symbol] for s in changes if changes[s]["response"]=="nonresponder"]
            assert len(g0)==8 and len(g1)==16
            geneout.append({"panel":panel,"symbol":symbol,"ensembl":MAP[symbol],
                "mean_delta_R":round(statistics.mean(g0),6),
                "mean_delta_NR":round(statistics.mean(g1),6),
                "R_minus_NR_mean_delta":round(statistics.mean(g0)-statistics.mean(g1),6),
                "n_R_decreases":sum(x<0 for x in g0),"n_NR_decreases":sum(x<0 for x in g1)})
        for label in ("responder","nonresponder"):
            numbers=[statistics.mean([changes[sub][s] for s in used]) for sub in changes if changes[sub]["response"]==label]
            actual=statistics.mean(numbers)
            assert abs(actual-EXPECTED[panel][label])<0.00002,(panel,label,actual)
    epi=[s for s in PANELS["epithelial"] if MAP[s] in expr]
    epi_loo={}
    for leave in epi:
        used=[s for s in epi if s!=leave]
        m0=statistics.mean(statistics.mean(changes[sub][s] for s in used) for sub in changes if changes[sub]["response"]=="responder")
        m1=statistics.mean(statistics.mean(changes[sub][s] for s in used) for sub in changes if changes[sub]["response"]=="nonresponder")
        epi_loo[leave]=round(m0-m1,6)
    out=Path("outputs");out.mkdir(exist_ok=True)
    with (out/"gene_level_diagnostics.tsv").open("w",newline="") as f:
        w=csv.DictWriter(f,fieldnames=list(geneout[0]),delimiter="\t");w.writeheader();w.writerows(geneout)
    conclusion={"status":"INDEPENDENT_IMPLEMENTATION_REPRODUCED_PRIMARY_GROUP_MEANS",
    "n_uc_patients":24,"n_features":all_rows,"n_reported_genes":len(geneout),
    "missing_gene_symbols":["MUC2"],"expected_group_means_reproduced":True,
    "epithelial_leave_one_marker_out_RminusNR":epi_loo,
    "gene_level_top_contributors":sorted([g for g in geneout if g["panel"]=="epithelial"],key=lambda x:abs(x["R_minus_NR_mean_delta"]),reverse=True),
    "caveat":"Post-hoc marker contributions, not a causal repair mechanism, predictor, or treatment recommendation."}
    (out/"gene_diagnostics.json").write_text(json.dumps(conclusion,indent=2)+"\n")
    print("INDEPENDENT_QC",json.dumps(conclusion,sort_keys=True))
if __name__=="__main__":main()
