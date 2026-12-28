"""Linear triangular FEM for the extracted Rev.C copper. Units mA, µV, mΩ, mm.
All terminal rim nodes are tied. All other edges have zero prescribed normal flux.
"""
import os
for key in ('OPENBLAS_NUM_THREADS','MKL_NUM_THREADS','OMP_NUM_THREADS','NUMEXPR_NUM_THREADS','VECLIB_MAXIMUM_THREADS'):
    os.environ[key]='1'
from collections import defaultdict,Counter
import time,math,gc
import numpy as np
import shapely as sh
from shapely import Polygon,Point
from scipy.spatial import cKDTree
from scipy.sparse import coo_matrix,csr_matrix,diags
from scipy.sparse.linalg import splu
import triangle
from copper import Board, Area, PointRef, require
RHO=17.241  # nΩ·m, standard annealed copper at 20 °C
ALPHA=.00393
# area caps, in mm²; geometric simplification tolerance, in mm
LEVELS={'coarse':(4.,.025,.010),'medium':(1.,.00625,.004),'fine':(.25,.00156,.0015),'dense':(.125,.00078,.00065)}
class Mesh:
    def __init__(self,area,terminals,settings,contact=.30):
        self.a=area
        self.term=terminals
        mx,local,tol=settings
        self.contour=poly=area.carved(terminals,contact)
        # Mark conductor rings by direct containment before boundary simplification.
        holes=sh.get_interior_ring(poly,np.arange(len(poly.interiors)))
        interior=sh.polygons(holes)
        hp=sh.get_coordinates(sh.point_on_surface(interior))
        labels=np.ones(len(hp),dtype=np.int32)
        xy=np.array([area.points[k].xy for k in terminals])
        tree=sh.STRtree(interior)
        for j,k in enumerate(terminals):
            ids=tree.query(Point(*xy[j]),predicate='within')
            require(len(ids)==1,f'{area.label} contact {k}, missing ring')
            i=ids[0]
            require(labels[i]==1,f'{area.label} merged contacts {k}')
            labels[i]=j+2
        simplified=sh.simplify(poly,tol,preserve_topology=True)
        require(simplified.is_valid and len(simplified.interiors)==len(interior),area.label+' simplification')
        rings=sh.get_rings(simplified)
        coords,ids=sh.get_coordinates(rings,return_index=True)
        keep=np.flatnonzero(ids[1:]==ids[:-1])
        pos=coords[keep]
        tag=ids[keep]
        marks=np.r_[1,labels][tag]
        idx=np.arange(len(pos),dtype='int32')
        stops=np.r_[np.flatnonzero(tag[1:]!=tag[:-1]),len(pos)-1]
        end=idx+1;end[stops]=np.r_[0,stops[:-1]+1]
        segments=np.column_stack((idx,end))
        # The sampled point identifying a hole must remain inside after simplification.
        if len(interior):
            shp=sh.polygons(rings[1:])
            mask=~sh.contains_xy(shp,hp[:,0],hp[:,1])
            if np.any(mask):hp[mask]=sh.get_coordinates(sh.point_on_surface(shp[mask]))
        data={'vertices':pos,'segments':segments,'segment_markers':marks}
        if len(hp):data['holes']=hp
        cap=mx if 1<area.layer<6 else local
        opts='pq25a'+format(cap,'.10f')+'Q'
        gen=triangle.triangulate(data,opts)
        self.xy=gen['vertices'];self.tri=gen['triangles']
        self.mark=gen['vertex_markers'].ravel()
        # Native contact indices are [0, nContact); free vertices follow.
        free=np.flatnonzero(self.mark<2)
        self.map=np.array(self.mark-2,dtype=np.int32)
        self.map[free]=np.arange(len(free))+len(terminals)
        require(set(self.map[self.mark>=2])==set(range(len(terminals))),area.label+' boundary labels')
        self.n=len(free)+len(terminals)
        self.raw_area=float(poly.area)
        self.mesh_area=float(simplified.area)
        self.cap=cap
    def stiffness(self,thick):
        # Integral of sigma*t*grad(N_i).grad(N_j) over each triangle.
        pos=self.xy;f=self.tri
        a=pos[f[:,1]]-pos[f[:,0]]
        b=pos[f[:,2]]-pos[f[:,0]]
        area2=a[:,0]*b[:,1]-a[:,1]*b[:,0]
        require(np.min(area2)>0 and np.max(area2)<2*self.cap*1.001,self.a.label+' area/orientation')
        require(abs(.5*float(area2.sum())-self.mesh_area)<max(1e-7,1e-10*self.mesh_area),self.a.label+' mesh area')
        scale=(thick/RHO)*.5/area2
        w0=scale*(a*b).sum(axis=1)
        w1=scale*((a-b)*a).sum(axis=1)
        w2=scale*((b-a)*b).sum(axis=1)
        edges=self.map[f]
        x=edges[:,[1,2,0]].T.ravel();y=edges[:,[2,0,1]].T.ravel()
        # Contract ideal rim nodes; elements fully within one terminal carry no current.
        w=np.concatenate((w0,w1,w2))
        keep=x!=y
        tri=coo_matrix((-w[keep],(x[keep],y[keep])),shape=(self.n,self.n)).tocsr()
        mat=tri+tri.T
        mat.setdiag(-np.asarray(mat.sum(axis=1)).ravel())
        mat=mat.tocsr()
        return mat
    def describe(self):
        return dict(id=self.a.label,nodes=len(self.xy),triangles=len(self.tri),dofs=self.n,terminals=len(self.term),
                    raw_mm2=self.raw_area,mesh_mm2=self.mesh_area,delta_pct=(self.mesh_area/self.raw_area-1)*100)

from loads import SUPPLY,TAPS
import qdldl

class Network:
    """One supply or return network, including external clusters and all barrel segments."""
    def __init__(self,board,net,scenario,level='medium',contact=.30,verbose=False):
        self.board=board;self.net=net;self.level=level;self.contact=contact
        self.layers=board.layers
        self.source=SUPPLY[net]
        self.selected=list(dict.fromkeys([*self.source,*TAPS[net],*scenario['loads'][net]]))
        self.holes=[k for k in board.pthkeys if board.points[k].net==net]
        self.stack=(1,*board.nets[net],6)
        self.slot={}
        for k in self.holes:
            for l in self.stack:self.slot[l,k]=len(self.slot)
        for k in self.selected:
            if not board.points[k].drill:self.slot[1,k]=len(self.slot)
        ndof=len(self.slot)
        self.mesh={}
        self.interior={}
        self.plane={}
        start=time.monotonic()
        allrows=[];allcols=[];allvalues=[]
        self.log=[]
        self.lnames=defaultdict(list)
        self.dormant=Counter()
        for area in board.areas[net]:
            terms=[k for k in area.points if (area.layer,k) in self.slot]
            if len(terms)<=1:
                self.dormant[area.layer]+=1
                continue
            mesh=Mesh(area,terms,LEVELS[level],contact)
            dof=np.arange(mesh.n,dtype='int32')+(ndof-len(terms))
            dof[:len(terms)]=[self.slot[area.layer,k]for k in terms]
            ndof+=mesh.n-len(terms)
            K=mesh.stiffness(self.layers[area.layer]['thick_um']).tocoo()
            allrows.append(dof[K.row]);allcols.append(dof[K.col]);allvalues.append(K.data)
            self.log.append(mesh.describe())
            self.lnames[area.layer].append(area.label)
            self.mesh[area.label]=(mesh,dof)
            if 1<area.layer<6:self.plane[area.layer]=(mesh,dof)
            if verbose and 1<area.layer<6:print(net,level,area.label,mesh.describe(),flush=True)
            del K
        self.sheet=coo_matrix((np.concatenate(allvalues),(np.concatenate(allrows),np.concatenate(allcols))),shape=(ndof,ndof)).tocsr()
        self.n=ndof
        self.volume={}
        self.wires=[]
        for k in self.holes:
            x,y,u,v,d=board.points[k].drill
            for a,b in zip(self.stack,self.stack[1:]):
                h=self.layers[b]['depth_um']-self.layers[a]['depth_um']
                self.wires.append((k,a,b,h,d*1000,math.hypot(u-x,v-y)*1000))
        self.ix=np.array([self.slot[a,k]for k,a,b,*_ in self.wires],dtype=np.int32)
        self.jx=np.array([self.slot[b,k]for k,a,b,*_ in self.wires],dtype=np.int32)
        self.setup_s=time.monotonic()-start
    def terminal(self,name,mount=6):
        layer=mount if self.board.points[name].drill else 1
        return self.slot[layer,name]
    def connect(self,plating=18.,mount=6):
        # Each drill file diameter is treated as the outer barrel diameter.
        # The assumed hole wall is inward. Slots are stadium sections.
        self.mount=mount;self.plating=plating
        self.zr=np.array([RHO*h/(plating*(math.pi*(d-plating)+2*slot))for k,a,b,h,d,slot in self.wires])
        require((self.zr>0).all(),'barrel thickness')
        rows=np.r_[self.ix,self.jx]
        cols=np.r_[self.jx,self.ix]
        w=np.tile(1/self.zr,2)
        off=coo_matrix((-w,(rows,cols)),shape=(self.n,self.n)).tocsr()
        self.K=self.sheet+off+diags(np.bincount(rows,weights=w,minlength=self.n),dtype=float)
        self.fixed=[self.terminal(k) for k in self.source]
        self.free=np.ones(self.n,dtype=bool);self.free[self.fixed]=False
        mat=self.K[self.free][:,self.free].tocsc()
        if hasattr(self,'solver'):del self.solver
        self.solver=qdldl.Solver(mat)
    def parameters(self):
        return dict(net=self.net,level=self.level,contact=self.contact,
            nodes=sum(x['nodes']for x in self.log),triangles=sum(x['triangles']for x in self.log),
            dofs=self.n,meshes=len(self.log),barrel_links=len(self.wires),passive_clusters=sum(self.dormant.values()),
            sheet_area_mm2=sum(x['raw_mm2']for x in self.log),mesh_area_mm2=sum(x['mesh_mm2']for x in self.log))
    def solution(self,loads):
        rhs=np.zeros(self.n);u=np.zeros(self.n)
        for k,current in loads.items():
            require(k in self.selected,'unknown load '+k)
            if current:rhs[self.terminal(k,self.mount)]+=current
        u[self.free]=self.solver.solve(rhs[self.free])
        return u,rhs
    def extract(self,sc,u,rhs,check_gradient=False):
        prescribed=sc['loads'][self.net]
        residue=self.K@u-rhs
        maxKCL=float(np.max(np.abs(residue[self.free])))
        supplied={k:-float(residue[self.terminal(k)])for k in self.source}
        total=sum(prescribed.values())
        balance=abs(total-sum(supplied.values()))
        require(balance<1e-5 and maxKCL<1e-5,f'{self.net} conservation {balance} {maxKCL}')
        taps={k:float(u[self.terminal(k,self.mount)])for k in self.selected}
        dissipated={}
        planeRange={}
        viaCurrents={}
        vert=(u[self.ix]-u[self.jx])/self.zr
        # In V5P and V3V3 voltage DROP increases away from the source.
        # In GND actual V rises towards loads. Report positive current flowing
        # into the board from L1 to deeper layers in every net.
        direction=1 if self.net=='GND' else -1
        for idx,(k,a,b,_,_,_) in enumerate(self.wires):
            if k not in viaCurrents:viaCurrents[k]=[]
            viaCurrents[k].append(float(direction*vert[idx]))
        through=float(np.sum(vert**2*self.zr))
        sheetflow=self.sheet@u
        for l,names in self.lnames.items():
            loss=0
            for name in names:
                mesh,g=self.mesh[name]
                p=u[g]
                # The cluster partition is disjoint within a layer.
                loss+=float(np.dot(p,sheetflow[g]))
                if 1<l<6:planeRange[l]=[float(p.min()),float(p.max())]
            dissipated['L'+str(l)]=loss
        dissipated['barrel']=through
        work=float(np.dot(rhs,u))
        loss_error=abs(sum(dissipated.values())-work)
        require(loss_error<max(.0001,1e-7*work),f'{self.net} energy identity {loss_error}')
        grad_error=0
        if check_gradient:
            for l,names in self.lnames.items():
                heat=0
                for name in names:
                    mesh,g=self.mesh[name];v=u[g[mesh.map]]
                    xx=mesh.xy;f=mesh.tri
                    a=xx[f[:,1]]-xx[f[:,0]];b=xx[f[:,2]]-xx[f[:,0]]
                    du=v[f[:,1]]-v[f[:,0]];dv=v[f[:,2]]-v[f[:,0]]
                    area2=a[:,0]*b[:,1]-a[:,1]*b[:,0]
                    norm2=(du*b[:,1]-dv*a[:,1])**2+(dv*a[:,0]-du*b[:,0])**2
                    heat+=float(np.sum(norm2/area2))*.5*self.layers[l]['thick_um']/RHO
                grad_error=max(grad_error,abs(heat-dissipated['L'+str(l)]))
            require(grad_error<max(.0001,1e-7*work),'element heat mismatch')
        loaded=[k for k,i in prescribed.items()if i>1e-12]
        worst=max(loaded,key=taps.get)
        return dict(case=sc['case'],network=self.net,plating_um=self.plating,mount=self.mount,
            total_ma=total,supplies=supplied,terminal_uv=taps,drop_uv=taps[worst],max_terminal=worst,
            r_weighted_mohm=work/(total**2),layer_nw=dissipated,total_nw=work,
            plane_uv=planeRange,via_ma=viaCurrents,kcl_ma=maxKCL,balance_ma=balance,
            energy_error_nw=loss_error,gradient_error_nw=grad_error if check_gradient else None)
    def run(self,sc,check_gradient=False):
        u,rhs=self.solution(sc['loads'][self.net])
        return self.extract(sc,u,rhs,check_gradient),u
