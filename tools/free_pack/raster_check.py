import json, math, sys, struct
import numpy as np
from PIL import Image
def read_glb(p):
    b = open(p,'rb').read(); jl = struct.unpack('<I', b[12:16])[0]; js = json.loads(b[20:20+jl]); bin_ = b[20+jl+8:]
    def acc(i):
        a = js['accessors'][i]; v = js['bufferViews'][a['bufferView']]
        dt = np.uint32 if a['componentType']==5125 else np.float32
        n = {'SCALAR':1,'VEC2':2,'VEC3':3}[a['type']]
        return np.frombuffer(bin_, dt, a['count']*n, v['byteOffset']).reshape(-1, n) if n>1 else np.frombuffer(bin_, dt, a['count'], v['byteOffset'])
    pr = js['meshes'][0]['primitives'][0]
    P = acc(pr['attributes']['POSITION']); P = np.stack([P[:,0], -P[:,2], P[:,1]],1)   # back to Z-up
    N = acc(pr['attributes']['NORMAL']); N = np.stack([N[:,0], -N[:,2], N[:,1]],1)
    return P, N, acc(pr['attributes']['TEXCOORD_0']), acc(pr['indices']).reshape(-1,3)
def render(glb, tex, W=360, H=300, az=35, el=20):
    P,N,T,I = read_glb(glb); img = np.asarray(Image.open(tex).convert('RGBA'), np.float32)/255
    a, e = math.radians(az), math.radians(el)
    fwd = np.array([math.cos(e)*math.sin(a), math.cos(e)*math.cos(a), math.sin(e)])  # from object to camera
    right = np.cross([0,0,1], fwd); right/=np.linalg.norm(right); up = np.cross(fwd, right)
    c = (P.max(0)+P.min(0))/2; R = np.linalg.norm(P.max(0)-P.min(0))/2
    x = (P-c)@right; y = (P-c)@up; z = (P-c)@fwd
    s = min(W,H)*0.46/R; sx = W/2 + x*s; sy = H/2 - y*s
    zb = np.full((H,W), -1e9); out = np.zeros((H,W,3)); out[:] = (0.55,0.62,0.7); L = np.array([0.4,-0.3,0.85]); L/=np.linalg.norm(L)
    th, tw = img.shape[:2]
    for t in I:
        xs, ys = sx[t], sy[t]
        x0,x1 = int(max(xs.min(),0)), int(min(xs.max()+1,W)); y0,y1 = int(max(ys.min(),0)), int(min(ys.max()+1,H))
        if x0>=x1 or y0>=y1: continue
        gx, gy = np.meshgrid(np.arange(x0,x1)+0.5, np.arange(y0,y1)+0.5)
        d = (ys[1]-ys[2])*(xs[0]-xs[2]) + (xs[2]-xs[1])*(ys[0]-ys[2])
        if abs(d)<1e-9: continue
        w0 = ((ys[1]-ys[2])*(gx-xs[2]) + (xs[2]-xs[1])*(gy-ys[2]))/d; w1 = ((ys[2]-ys[0])*(gx-xs[2]) + (xs[0]-xs[2])*(gy-ys[2]))/d; w2 = 1-w0-w1
        m = (w0>=0)&(w1>=0)&(w2>=0)
        if not m.any(): continue
        zz = w0*z[t[0]]+w1*z[t[1]]+w2*z[t[2]]
        uv = w0[...,None]*T[t[0]]+w1[...,None]*T[t[1]]+w2[...,None]*T[t[2]]
        u = (uv[...,0]%1.0)*(tw-1); v = (uv[...,1]%1.0)*(th-1)
        col = img[v.astype(int), u.astype(int)]
        m &= col[...,3] > 0.45; m &= zz > zb[y0:y1,x0:x1]
        n = N[t].mean(0); lam = 0.45+0.55*abs(n@L)
        zb[y0:y1,x0:x1][m] = zz[m]; out[y0:y1,x0:x1][m] = col[...,:3][m]*lam
    return Image.fromarray((np.clip(out,0,1)*255).astype(np.uint8))
if __name__ == '__main__':
    import glob, os
    root = sys.argv[1]; names = sys.argv[3:]; tiles=[]
    for n in names:
        d = json.load(open(f'{root}/{n}/asset.json'))
        f = d['variants'][0]['lods'][0]['file'] if 'variants' in d else d['lods'][0]['file']
        tex = f"{root}/{n}/{d['maps']['base']}"
        im = render(f'{root}/{n}/{f}', tex); tiles.append(im)
        print(n, d.get('variants',[{}])[0].get('lods', d.get('lods'))[0]['size_m'] if 'variants' in d else d['lods'][0]['size_m'], [l['triangles'] for l in (d['variants'][0]['lods'] if 'variants' in d else d['lods'])])
    Wd = Image.new('RGB',(360*len(tiles),300)); [Wd.paste(t,(i*360,0)) for i,t in enumerate(tiles)]; Wd.save(sys.argv[2], quality=80)
