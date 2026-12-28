"""Passive cradle dimensional checks. Assumed inspection limits, not factory tolerances."""
from math import dist,hypot,tan,cos,radians
from shapely.geometry import Point,LineString,Polygon,MultiPoint,box
from cradle import (A,SPOTS,CONTACT,NAMES,FOOT,FRAME,SEAT,CROWN,MARK,PEG)
from contacts import NETS,PAPER,FOLD,GATE

# Finished dimensions measured before use. The board has no forced fit or clamp.
TOL=dict(finished_NPTH_D=[3.05,3.30], peg_D=[2.25,2.50], peg_height=[.90,1.10],
    board_T=[1.45,1.75],support_Z=[15.8,16.2], max_seat_flatness=.15,
    pitch_mismatch=.35, post_xy=.20, radius_growth=.10, board_feature_xy=.30,
    board_bow_down=.15, part_height_growth=.30, base_height_growth=.20)
# Horizontal probe envelopes normal to their long axis. Heights measured from the rear face.
PROBES=dict(offset=.25,opening_shift=.10,assy_solder_xy=.20,
    angle_from_normal_deg=[14.,16.],direction='splay along X, away from each other',
    z_intervals_D=[[0.,.5,.4],[.5,8.,1.6],[8.,20.,4.],[20.,60.,10.]],
    solder_overhang=.70, max_solder_height=4.)
SILK={'TP4':'3V3','TP3':'IN','TP2':'0V','TP1':'V5P'}

def posts(d,boxes):
    tol=TOL
    # Each actual peg center can move no farther from its hole center than the
    # maximum radial play, e. For a support interpolated at fraction t along
    # the two pegs and normal coordinate u in pitches, the resulting planar
    # displacement is bounded by (abs(1-t)+abs(t)+2*abs(u))*e.
    D0,D1=tol['finished_NPTH_D'];p0,p1=tol['peg_D']
    e=(D1-p0)/2
    minrad=(D0-p1)/2
    either=minrad-tol['pitch_mismatch']/2
    assert either>.09
    drop=SEAT-tol['support_Z'][0]+tol['board_bow_down']+tol['part_height_growth']
    cap_t=tol['board_T'][0]-tol['peg_height'][1]
    deck=min(b[2] for b in boxes.values())-drop-(FRAME+MARK+tol['base_height_growth'])
    assert min(deck,cap_t)>.30
    details={}
    for i,((x,y),r)in enumerate(zip(SPOTS,CONTACT)):
        pt=Point(x,y)
        t,u=(x+A)/(2*A),(y-A)/(2*A)
        slip=(abs(t)+abs(1-t)+2*abs(u))*e
        cost=slip+tol['post_xy']+tol['board_feature_xy']+tol['radius_growth']
        at_mask=min(pt.distance(o)for o in d['front'])-r
        at_drill=min(pt.distance(o)for o in d['vias'])-r
        at_edge=(d['od']/2)-hypot(x-.000025,y+.000025)-r
        body=[];actual=[]
        for ref,b in boxes.items():
            xy=hypot(max(0,x-b[3],b[0]-x),max(0,y-b[4],b[1]-y))
            radius=r+max(0.,min(1.,(CROWN+.2-(b[2]-drop))/(CROWN-FRAME)))*(FOOT-r)
            body.append((xy-radius,ref))
            actual.append((xy-r,ref))
        nearest=min(body)
        clearance=min(at_mask,at_drill,at_edge,nearest[0])-cost
        assert clearance>.25,(NAMES[i],clearance)
        # A support must cover the hole even if the edges are not concentric.
        # North and south support radii have separate limits. Only the north
        # pair registers. Lower posts are allowed partial annular overlap.
        reg=None
        if i<4:
            reg=min(dist((x,y),m)for m in d['mounts'])
            assert reg<.00005
            if i<2:
                assert r-.10-e-tol['post_xy']-D1/2>.70
            else:
                assert slip+tol['post_xy']+tol['board_feature_xy']+D1/2<3.90
        details[NAMES[i]]=dict(xy=[x,y],seat_D=2*r,mask_gap=at_mask,
            drill_gap=at_drill,edge_gap=at_edge,xy_gap_at_cap=min(actual),
            xy_gap_at_widened_column=nearest,datum_error=reg,registration_bound=slip,
            xy_budget=cost,guarded_xy_min=clearance)
    return dict(tolerances=TOL,posts=details,nominal_radial_clearance=3.19989/2-PEG,
        min_radial_clearance=minrad,max_radial_play=e,min_pair_fit_if_centered=either,
        peg_short_of_pcb_rear_min=cap_t,component_to_base_guarded=deck,
        support_hull_margin=min(MultiPoint(SPOTS).convex_hull.exterior.distance(Point(*p['xy']))
            for p in d['spots'].values()))

def electrical(d,boxes,top):
    a=PROBES
    pre=d['spots'];q=a['offset'];c=cos(radians(a['angle_from_normal_deg'][1]))
    slope0,slope1=[tan(radians(h))for h in a['angle_from_normal_deg']]
    gap=d['pitch'][0]
    cu,mask=pre['TP4']['Cu_diameter'],pre['TP4']['opening_diameter']
    contact=min(cu/2,mask/2-a['opening_shift'])-q-.20/c
    neighbor=gap-(mask/2+a['opening_shift'])-(q+.20/c+.5*slope1)
    assert contact>.11 and neighbor>1.6
    positions=[(ref,Point(*p['xy']))for ref,p in pre.items()]
    height=max((b[5]-top,k)for k,b in boxes.items())
    assert height[0]<=a['max_solder_height']
    reach={}
    for ref,p in positions:
        x,y=p.x,p.y
        probe=LineString([(x-4*slope1,y),(x+4*slope1,y)])
        limit=probe.distance(d['solder'])-q-.80/c-a['assy_solder_xy']
        distance=probe.distance(d['solder'])
        reach[ref]=dict(to_solder_projection=p.distance(d['solder']),
            full_splay_sweep_to_solder=distance,guarded_probe_to_solder=limit)
        assert limit>1.35,(ref,limit)
        # Nothing tall on the other side of the unobstructed row.
        assert y+10/(2*c)+q<74
        assert x-60*slope1-10/(2*c)-q>-74
    pairs={}
    for ref,p in positions:
        if ref=='TP2':continue
        pitch=abs(p.x-pre['TP2']['xy'][0])
        guard=[pitch-2*q+2*lo*slope0-D/c for lo,hi,D in a['z_intervals_D']]
        assert min(guard)>1.00,(ref,guard)
        pairs['TP2+'+ref]=dict(guarded_barrel_gaps=guard,minimum=min(guard))
    footprint=MultiPoint(SPOTS).convex_hull
    reserve=min(footprint.exterior.distance(p)for ref,p in positions)
    assert all(footprint.contains(p)for ref,p in positions) and reserve>4
    for ref,p in pre.items():p.update(silk=SILK[ref])
    return dict(orientation='rear up, J1 north, J4 west, x right, y up',
      TP_left_to_right=list(NETS),TP=pre,pitch=gap,copper_edge_gap=gap-cu,
      mask_window_edge_gap=gap-mask,tip_assumptions=a,radial_landing_margin=contact,
      bare_metal_to_adjacent_opening_min=neighbor,solder_height_STEP=height,
      solder_clearance=reach,simultaneous_tip_pairs=pairs,
      USB_channel_probe_y_gap=74.-64.40028-10/(2*c)-q,
      limits='Manual voltage probing only. No blind registration, clamping, supply or current injection.')

def paper(d):
    area=d['paper']
    folded=box(-35.,36.,35.,54.)
    assert area.covers(folded)
    solder=area.distance(d['solder'])
    openings=min(area.distance(Point(*p['xy']))-p['opening_diameter']/2 for p in d['spots'].values())
    assert solder>1 and openings>2
    for x,y in d['mounts']:
        if y<0:continue
        assert abs(area.distance(Point(x,y))-GATE/2)<1.e-5
    return dict(outline=PAPER,fold_line_Y=FOLD,window_upper_open=[-2.,61.6,13.5,66.1],
        registration_window_side=GATE,flat_to_solder_reserve=solder,flat_to_opening=openings,
        warning='For unpowered placement only. Remove before probing. Never use as insulation.')
