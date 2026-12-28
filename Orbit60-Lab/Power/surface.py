"""Finite-element sampling for the viewer. Analysis values never come from the raster."""
from base64 import b64encode
from zlib import compress,decompress
import math
import numpy as np
from scipy.ndimage import distance_transform_edt
import shapely as sh
from copper import require

def encode(raw):
    return b64encode(compress(raw,9)).decode('ascii')
def contour(poly):
    # Integer micrometre / 5 grid for the display only. Width 150 mm fits uint16.
    rings=sh.get_rings(sh.simplify(poly,.002, preserve_topology=True))
    pieces=[]
    for ring in rings:
        xy=np.rint(sh.get_coordinates(ring)[:-1]*200)
        require(len(xy)<65535 and np.min(xy)>=0 and np.max(xy)<65535,'contour range')
        pieces.extend([np.array([len(xy)],'<u2'),xy.astype('<u2').ravel()])
    return encode(np.concatenate(pieces).astype('<u2').tobytes())

class Grid:
    def __init__(self,m,width=512):
        self.width=width
        p=m.xy*(width/150)-.5
        ids=np.full(width*width,-1,dtype='int32')
        bc=np.zeros((width*width,2),dtype='float64')
        for start in range(0,len(m.tri),20000):
            f=m.tri[start:start+20000]
            tri=p[f]
            a=np.ceil(tri.min(axis=1)).astype('int32')
            b=np.floor(tri.max(axis=1)).astype('int32')
            dx=b-a+1
            counts=dx[:,0]*dx[:,1]
            keep=np.repeat(np.arange(len(f),dtype='int32'),counts)
            if not len(keep):continue
            locs=np.arange(len(keep))-(np.cumsum(counts)-counts)[keep]
            x=a[keep,0]+locs%dx[keep,0]
            y=a[keep,1]+locs//dx[keep,0]
            base=tri[keep,0]
            v=tri[keep,1]-base;w=tri[keep,2]-base
            px=x-base[:,0];py=y-base[:,1]
            det=v[:,0]*w[:,1]-v[:,1]*w[:,0]
            s=(px*w[:,1]-py*w[:,0])/det
            t=(v[:,0]*py-v[:,1]*px)/det
            inside=(s>=-1e-8)&(t>=-1e-8)&(s+t<=1+1e-8)
            k=(y*width+x)[inside]
            ids[k]=start+keep[inside]
            bc[k,0]=s[inside];bc[k,1]=t[inside]
        live=ids>=0
        self.f=m.map[m.tri[ids[live]]]
        self.bc=bc[live]
        self.live=live
        self.n=int(live.sum())
        require(abs(self.n*(150/width)**2/m.raw_area-1)<.004,'raster area mismatch')
        # No extrapolation is used for numeric evidence. In the viewer one boundary
        # pixel may be missing when clipping by the more detailed vector outline.
        idx=distance_transform_edt((~live).reshape(width,width),return_distances=False,return_indices=True)
        self.nearest=np.ravel_multi_index(idx,(width,width)).ravel()
        x=m.xy[m.tri[ids[live]]]
        check=(1-self.bc.sum(axis=1))[:,None]*x[:,0]+self.bc[:,0,None]*x[:,1]+self.bc[:,1,None]*x[:,2]
        flat=np.flatnonzero(live)
        want=(np.column_stack((flat%width,flat//width))+.5)*150/width
        self.linear_error=float(np.max(abs(want-check)))
        require(self.linear_error<1e-7,'barycentric interpolation')
    def pack(self,values):
        lo=float(values.min());hi=float(values.max())
        g=values[self.f]
        v=g[:,0]+self.bc[:,0]*(g[:,1]-g[:,0])+self.bc[:,1]*(g[:,2]-g[:,0])
        code=np.zeros(len(self.live),dtype=np.int32)
        code[self.live]=np.rint((v-lo)*4094/(hi-lo))
        code=code[self.nearest]
        # Leave only a thin border outside the sheet for antialiasing.
        d=np.arange(len(code))
        far=(abs(d%self.width-self.nearest%self.width)>3)|(abs(d//self.width-self.nearest//self.width)>3)
        code[far]=0
        delta=np.diff(code,prepend=0).astype('<i2')
        encoded=encode(delta.tobytes())
        error=np.max(abs(lo+np.cumsum(delta)[self.live]*(hi-lo)/4094-v))
        require(error<=(hi-lo)/8188+1e-8,'field encoding')
        return [round(lo,7),round(hi,7),encoded]
