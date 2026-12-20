"""Auditable plot kernels for observed values and summaries."""
import hashlib
import json
import math
from pathlib import Path
import statistics as st
import warnings

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager, ft2font
import numpy as np
from data_core import number

PALETTE=["#0072B2","#E69F00","#009E73","#CC79A7","#D55E00","#56B4E9","#000000","#8B6B00"]
MARKERS=("o","s","^","D","P","X","v","p")
LINES=("-","--",":","-.")
INTERVALS={"sd":"sample standard deviation (SD)", "sem":"standard error of the mean (SEM)",
           "ci95":"two-sided 95% Student t confidence interval for the mean"}
HATCH=("/","\\","xx","..","++","oo","--","**")

def _txt(v):
    if v is None:
        return ""
    return str(v).strip()

def _category(value):
    text = str(value) if value is not None else ""
    return text if text.strip() else ""

def _font(text):
    points={ord(c) for c in text if ord(c)>127}
    if not points:
        return "DejaVu Sans"
    for f in font_manager.fontManager.ttflist:
        if ("dejavu" in f.name.lower() or any(w in f.name.lower() for w in
                        ("cjk","source han","yahei","hei","noto","simsun","deng"))):
            try:
                if all(ft2font.FT2Font(f.fname).get_char_index(c) for c in points):
                    return f.name
            except (RuntimeError,OSError):
                continue
    return "DejaVu Sans"

def _summ(vals, stat, err):
    ys=[y for _,y in vals]
    if stat=="count":
        if err not in (None, "none"):
            raise ValueError("count uncertainty requires a declared count model; this renderer does not infer it")
        return len(ys),None
    if stat not in ("mean","median","sum"):
        raise ValueError("choose mean, median, sum or count")
    v={"mean":st.fmean,"median":st.median,"sum":math.fsum}[stat](ys)
    if err not in (None,"none",*INTERVALS):
        raise ValueError("supported mean intervals: sd, sem, ci95; use verified external intervals otherwise")
    if err in (None,"none"):
        return v,None
    if stat!="mean":
        raise ValueError("SD/SEM/CI95 are supported for mean bars only")
    if len(ys)<2:
        return v,None
    sd=st.stdev(ys)
    if err=="sd":
        return v,sd
    sem=sd/math.sqrt(len(ys))
    if err=="sem":
        return v,sem
    try:
        from scipy.stats import t
    except ImportError as exc:
        raise ValueError("ci95 requires SciPy; no substitute interval was drawn") from exc
    return v,sem*float(t.ppf(.975,len(ys)-1))

def render(plot, rows, columns, outdir):
    out=Path(outdir)
    out.mkdir(parents=True,exist_ok=True)
    kind=plot.get("kind")
    if kind not in {"scatter","line","hist","bar","box"}:
        raise ValueError(f"unsupported plot kind {kind!r}")
    x,y,g=plot.get("x"),plot.get("y"),plot.get("group")
    if kind=="hist":
        y=y or x
    if (kind!="hist" and x not in columns) or (y is not None and y not in columns) or (g and g not in columns):
        raise ValueError("specified field not present in actual source")
    if y is None and kind not in ("bar",):
        raise ValueError("an observed numeric field is required")
    stat=plot.get("stat","mean" if y else "count")
    err=plot.get("uncertainty")
    if kind != "bar" and err not in (None,"none"):
        raise ValueError("explicit uncertainty is implemented for mean bars only; use a verified case-specific script for other intervals")
    width=float(plot.get("width_mm",120)); height=float(plot.get("height_mm",width*.72))
    dpi=int(plot.get("dpi",300))
    if not 50<=width<=600 or not 35<=height<=600 or not 300<=dpi<=1200:
        raise ValueError("export width, height or DPI outside supported bounds")
    if (width*dpi/25.4)*(height*dpi/25.4)>36_000_000:
        raise ValueError("raster exceeds 36 million pixels; reduce dimensions or DPI")
    fmt=plot.get("formats",["png","pdf","svg"])
    if not isinstance(fmt,list) or not fmt or any(f not in {"png","pdf","svg"} for f in fmt):
        raise ValueError("allowed formats: png, pdf, svg")
    fmt=list(dict.fromkeys(["png",*fmt]))
    scx,scy=plot.get("xscale","linear"),plot.get("yscale","linear")
    if scx not in ("linear","log") or scy not in ("linear","log") or kind=="bar" and scy!="linear":
        raise ValueError("use linear/log only; comparison bars use a linear baseline")
    if kind=="hist" and (scx!="linear" or scy!="linear"):
        raise ValueError("logarithmic histograms require explicit geometry; use a verified case-specific script")
    groups, omitted = {}, []
    for i, r in enumerate(rows,1):
        gx=_category(r[g]) if g else ""
        vx=number(r[x]) if kind in ("line","scatter") else _category(r[x]) if x else ""
        vy=number(r[y]) if y else 1.0
        if (g and not gx) or vy is None or (kind!="hist" and vx in (None,"")):
            omitted.append(i)
            continue
        if (scx=="log" and ((kind=="hist" and vy<=0) or (kind!="hist" and
                (not isinstance(vx,(int,float)) or vx<=0)))) or (scy=="log" and vy<=0):
            raise ValueError("log axes cannot hide nonpositive or nonnumeric observations")
        groups.setdefault(gx,[]).append((i,vx,vy))
    if not groups:
        raise ValueError("no valid observations for the requested figure")
    if len(groups)>len(MARKERS):
        raise ValueError("too many groups for distinct grayscale-safe encodings; facet explicitly")
    if kind=="hist" and len(groups)>len(LINES):
        raise ValueError("facet histograms with more than four groups to retain grayscale distinctions")
    for v in groups.values():
        if kind=="line" and len({p[1] for p in v})!=len(v):
            raise ValueError("duplicate x in line plot; specify documented aggregation or use points")
    default_x=y if kind=="hist" else x
    default_y="Count" if kind=="hist" else y or "Count"
    labels=[_txt(plot.get("title", "")),_txt(plot.get("xlabel",default_x)),
            _txt(plot.get("ylabel",default_y))]
    titles=list(groups)+[str(vx) for v in groups.values() for _,vx,_ in v
                         if kind in ("bar","box")]
    choice=_font(" ".join(labels+titles))
    plot_data=[]
    with plt.rc_context({"font.family":choice,"font.size":8,"svg.fonttype":"none",
                         "svg.hashsalt":"reproducible-figure","pdf.fonttype":42,
                         "axes.spines.right":False,"axes.spines.top":False}):
        fig,ax=plt.subplots(figsize=(width/25.4,height/25.4),layout="constrained")
        try:
            # A later set_xscale call replaces categorical tick locators.
            ax.set_xscale(scx)
            ax.set_yscale(scy)
            if kind in ("bar","box"):
                levels=sorted({vx for v in groups.values() for _,vx,_ in v})
                if len(levels)>20:
                    raise ValueError("too many category levels; aggregate transparently or facet")
                ax.set_xticks(range(len(levels)), levels, rotation=35 if len(levels)>5 else 0)
            edges=None
            if kind=="hist":
                bins=plot.get("bins",12)
                if isinstance(bins,int) and not 1<=bins<=250:
                    raise ValueError("histogram bins must be 1–250 or explicit cutpoints")
                raw=[vy for v in groups.values() for _,_,vy in v]
                edges=np.histogram_bin_edges(raw,bins=bins)
                if len(edges)<2 or len(edges)>251 or not np.isfinite(edges).all() or not np.all(np.diff(edges)>0) or edges[0]>min(raw) or edges[-1]<max(raw):
                    raise ValueError("bins must be finite increasing and cover all retained values")
            for k,(gx,v) in enumerate(sorted(groups.items())):
                color=PALETTE[k]; label=gx if g else None
                if kind=="scatter":
                    ax.scatter([a[1] for a in v],[a[2] for a in v],s=20,alpha=.72,marker=MARKERS[k],c=color,label=label)
                    plot_data.extend({"row":i,"x":xv,"y":yv,"group":gx} for i,xv,yv in v)
                elif kind=="line":
                    v=sorted(v,key=lambda a:a[1])
                    ax.plot([a[1] for a in v],[a[2] for a in v],linestyle=LINES[k%4],marker=MARKERS[k],
                            linewidth=1,color=color,markersize=3,label=label)
                    plot_data.extend({"row":i,"x":xv,"y":yv,"group":gx} for i,xv,yv in v)
                elif kind=="hist":
                    counts,_=np.histogram([a[2] for a in v],bins=edges)
                    ax.stairs(counts,edges,color=color,linestyle=LINES[k%4],label=label)
                    plot_data.append({"group":gx,"counts":counts.tolist(),"edges":edges.tolist(),
                                      "rows":[{"row":i,"value":yv} for i,_,yv in v]})
                else:
                    for j,lev in enumerate(levels):
                        vals=[(i,yv) for i,xv,yv in v if xv==lev]
                        if not vals:
                            continue
                        dx=.8/len(groups); pos=j-.4+dx*(k+.5)
                        rows_used=[{"row":i,"value":yv} for i,yv in vals]
                        if kind=="bar":
                            est,e=_summ(vals,stat,err)
                            ax.bar(pos,est,width=dx*.92,color=color,edgecolor="#222",
                                   linewidth=.55,hatch=HATCH[k],label=label)
                            if e is not None:
                                ax.errorbar(pos,est,yerr=e,fmt="none",ecolor="#222",capsize=2)
                            rec={"estimate":est,"uncertainty":e,"statistic":stat,
                                 "uncertainty_method":INTERVALS.get(err),
                                 "interval":None if e is None else [est-e,est+e]}
                        else:
                            bp=ax.boxplot([[a[1] for a in vals]],positions=[pos],
                                          widths=dx*.82,patch_artist=True,manage_ticks=False)
                            bp["boxes"][0].set(facecolor=color,hatch=HATCH[k],label=label)
                            a=np.percentile([a[1] for a in vals],[25,50,75]).tolist()
                            lo=float(bp["whiskers"][0].get_ydata()[-1])
                            hi=float(bp["whiskers"][1].get_ydata()[-1])
                            rec={"q1":a[0],"median":a[1],"q3":a[2],
                                 "whisker_method":"1.5 IQR; end at an inlier or the box edge",
                                 "whisker_low":lo,"whisker_high":hi,
                                 "outlier_rows":[i for i,v in vals if v<lo or v>hi]}
                        plot_data.append(dict(rec,level=lev,group=gx,n=len(vals),rows=rows_used))
                        label=None
            ax.set(title=labels[0],xlabel=labels[1],ylabel=labels[2])
            if g:
                ax.legend(title=g,frameon=False)
            fig.align_labels()
            files=[]
            seen=[]
            with warnings.catch_warnings(record=True) as ww:
                warnings.simplefilter("always")
                for f in fmt:
                    p=out/f"figure.{f}"
                    metadata={"CreationDate":None,"ModDate":None} if f=="pdf" else {"Date":None} if f=="svg" else {}
                    fig.savefig(p,dpi=dpi,metadata=metadata)
                    files.append({"name":p.name,"bytes":p.stat().st_size,"sha256":hashlib.sha256(p.read_bytes()).hexdigest()})
                seen=list(dict.fromkeys(str(z.message) for z in ww))
        finally:
            plt.close(fig)
    caption=(f"{labels[0] or kind.capitalize()}. "
             f"Displayed n={sum(map(len,groups.values()))}; {len(omitted)} records excluded from this panel "
             "for missing or invalid selected fields. "
             + (f"Bars show {stat}; uncertainty: {INTERVALS.get(err, 'not drawn')}. " if kind=="bar" else
                "Boxes show median and quartiles; whiskers follow the 1.5 IQR rule and do not extend within the box. " if kind=="box" else "")
             + f"Axes: {labels[1]}, {labels[2]}.")
    if g:
        caption += " Group sizes: " + "; ".join(
            f"{name} (n={len(v)})" for name, v in sorted(groups.items())) + "."
    if kind=="bar" and err in INTERVALS:
        count=sum(rec["uncertainty"] is None for rec in plot_data)
        if count:
            caption += f" {count} group/category estimates have insufficient n for {err.upper()}; intervals are not drawn."
    if plot.get("caption"):
        caption += " "+str(plot["caption"])
    (out/"caption.txt").write_text(caption+"\n",encoding="utf-8")
    result={"kind":kind,"x":x,"y":y,"group":g,"groups":{a:len(b) for a,b in groups.items()},
            "width_mm":width,"height_mm":height,"dpi":dpi,"xscale":scx,"yscale":scy,
            "axis_labels":{"x":labels[1],"y":labels[2]},
            "files":files,"caption":caption,"caption_file":"caption.txt","warnings":seen,
            "row_id":"one-based row in the corresponding read snapshot",
            "excluded_row_ids":omitted,"plotted":plot_data}
    (out/"figure_data.json").write_text(json.dumps(result,indent=2,ensure_ascii=False,allow_nan=False)+"\n",encoding="utf-8")
    return result