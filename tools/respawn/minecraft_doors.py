#!/usr/bin/env python3
"""Recover two-block iron doors and exact closed hinge positions. GPL-2.0-or-later."""
import argparse
import json
import math
from pathlib import Path
from minecraft_world import sections
from minecraft_chests import YAWS
from build_minecraft_ports import Models


def placements(blocks, models, anchor=(-1577,64,-620), scale=48):
    cells={tuple(row[:3]):row[3] for row in blocks}
    rows=[]
    for p,state in sorted(cells.items()):
        props=state.get('Properties',{})
        if props.get('half')!='lower':continue
        upper=cells.get((p[0],p[1]+1,p[2]))
        if not upper or upper.get('Properties',{}).get('half')!='upper':
            raise ValueError(f'Incomplete iron door at {p}')
        def box(opened):
            copy=dict(state,Properties=dict(props,open='true' if opened else 'false'))
            shape=models.shapes(json.dumps(copy,sort_keys=True))
            if len(shape)!=1:raise ValueError(f'Unsupported iron door model at {p}')
            return shape[0][:2]
        closed=box(False);opened=box(True)
        # Their intersection is the hinge square, inset half the thickness.
        pivot=[(max(closed[0][a],opened[0][a])+min(closed[1][a],opened[1][a]))/2 for a in (0,2)]
        origin=[(p[0]+pivot[0]/16-anchor[0])*scale,-(p[2]+pivot[1]/16-anchor[2])*scale,(p[1]-anchor[1])*scale]
        yaw=YAWS[props['facing']];rad=math.radians(yaw)
        cy=(closed[0][2]+closed[1][2])/2
        cx=(closed[0][0]+closed[1][0])/2
        local_y=-(cx-pivot[0])*math.sin(rad)-(cy-pivot[1])*math.cos(rad)
        negative=local_y<0
        rows.append(dict(id=f'mrvn_mc_iron_door_{len(rows):04d}',source_cell=list(p),
                         origin=origin,angles=[0,yaw,0],model='iron_negative' if negative else 'iron_positive',
                         is_left=negative,source_facing=props['facing'],source_hinge=props['hinge'],
                         source_open=props.get('open')=='true',link=None))
    by_cell={tuple(r['source_cell']):r for r in rows}
    for row in rows:
        if row['link']:continue
        x,y,z=row['source_cell']
        neighbors=((x+dx,y,z+dz) for dx,dz in ((1,0),(-1,0),(0,1),(0,-1)))
        matches=[by_cell[q] for q in neighbors if q in by_cell and
                 by_cell[q]['source_facing']==row['source_facing'] and
                 by_cell[q]['source_hinge']!=row['source_hinge'] and not by_cell[q]['link']]
        if len(matches)==1:
            row['link']=matches[0]['id'];matches[0]['link']=row['id']
    return rows


def export(world,bounds,jar,output):
    blocks=[]
    for (x,y,z),palette,values in sections(world,bounds):
        ids={i for i,s in enumerate(palette) if s['Name']=='minecraft:iron_door'}
        if not ids:continue
        for i,sid in enumerate(values):
            if sid not in ids:continue
            p=(x+i%16,y+i//256,z+i//16%16)
            if all(bounds[a]<=p[a]<=bounds[a+3] for a in range(3)):
                blocks.append((*p,palette[sid]))
    rows=placements(blocks,Models(jar))
    report=dict(source_world=str(world),bounds=list(bounds),source_blocks=len(blocks),doors=rows)
    output.parent.mkdir(parents=True,exist_ok=True);output.write_text(json.dumps(report,indent=2))
    return report


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('world','jar','output'):p.add_argument('--'+name,type=Path,required=True)
    p.add_argument('--bounds',nargs=6,type=int,default=[-2077,36,-1120,-1077,159,-120])
    args=p.parse_args();report=export(args.world,args.bounds,args.jar,args.output)
    print(json.dumps(dict(doors=len(report['doors']),source_blocks=report['source_blocks'])))
