import sys,glob,os
for d in sys.argv[1:]:
    rows=[]
    for f in glob.glob(d+'/*.rel'):
        for l in open(f,errors='replace'):
            p=l.split()
            if len(p)>3 and p[0]=='A' and p[1] in('DSEG','OSEG','ISEG','BSEG','IABS','BIT_BANK') and p[2]=='size':
                rows.append((int(p[3],16),p[1],os.path.basename(f)))
    print('==',d); tot={}
    for s,a,f in sorted(rows,reverse=True):
        tot[a]=tot.get(a,0)+s
        if s: print(f'{f:18}{a:6}{s}')
    print('totals',tot)
