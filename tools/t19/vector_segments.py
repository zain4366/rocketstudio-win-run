"""Extract the vector line segments of Fernandez 2009 page 41 (Fig. 4.2.1a/b) with their stroke colour, in page coordinates."""
import sys, json, re
import pypdf
r = pypdf.PdfReader(sys.argv[1]); pg = r.pages[int(sys.argv[2])]
data = pg.get_contents().get_data().decode("latin-1")
tok = re.findall(r"\[[^\]]*\]|\([^)]*\)|/[^\s/\[\]()<>]+|[-+]?\d*\.?\d+(?:[eE][-+]?\d+)?|[A-Za-z'\"*]+", data)
def mul(a, b):
    return [a[0]*b[0]+a[1]*b[2], a[0]*b[1]+a[1]*b[3], a[2]*b[0]+a[3]*b[2], a[2]*b[1]+a[3]*b[3], a[4]*b[0]+a[5]*b[2]+b[4], a[4]*b[1]+a[5]*b[3]+b[5]]
ctm = [1, 0, 0, 1, 0, 0]; stack = []; col = "0 0 0"; stack_col = []
cur = None; path = []; segs = []; stack_args = []
def tp(x, y):
    return (ctm[0]*x + ctm[2]*y + ctm[4], ctm[1]*x + ctm[3]*y + ctm[5])
for t in tok:
    if re.fullmatch(r"[-+]?\d*\.?\d+(?:[eE][-+]?\d+)?", t):
        stack_args.append(float(t)); continue
    a = stack_args; stack_args = []
    if t == "q": stack.append((ctm[:], col))
    elif t == "Q": ctm, col = stack.pop()
    elif t == "cm": ctm = mul(a[-6:], ctm)
    elif t == "RG": col = " ".join(f"{v:g}" for v in a[-3:])
    elif t == "G": col = f"gray {a[-1]:g}"
    elif t == "m": cur = tp(a[-2], a[-1]); path.append([cur])
    elif t == "l":
        p = tp(a[-2], a[-1]); path[-1].append(p); cur = p
    elif t in ("S", "s"):
        for pl in path:
            if len(pl) > 1: segs.append({"c": col, "p": pl})
        path = []
    elif t in ("n", "f", "F", "f*", "B", "b"): path = []
json.dump(segs, open(sys.argv[3], "w"))
import collections
cnt = collections.Counter(s["c"] for s in segs)
print(len(segs), cnt.most_common(12))
