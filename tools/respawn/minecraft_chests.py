#!/usr/bin/env python3
"""Recover Minecraft chest placements for compact native Apex loot bins.

Copyright (C) 2026 MRVN-Radiant contributors. GPL-2.0-or-later.
Minecraft inputs and textures retain their original ownership.
"""
import argparse
import json
from pathlib import Path

from minecraft_world import sections

CHESTS = {'minecraft:chest', 'minecraft:trapped_chest'}
# Native chest model faces local +X. Minecraft +Z maps to game -Y.
YAWS = {'north':90, 'south':-90, 'east':0, 'west':180}
# Vector to the right as viewed by a player looking at the chest's front.
RIGHT = {'north':(1,0), 'south':(-1,0), 'east':(0,1), 'west':(0,-1)}


def chest_blocks(world, bounds):
    """Read palette chest blocks, including hidden chests, without a dense world."""
    result=[]
    for (x,y,z),palette,values in sections(world,bounds):
        ids={i for i,state in enumerate(palette) if state['Name'] in CHESTS}
        if not ids:continue
        for i,state_id in enumerate(values):
            if state_id not in ids:continue
            p=(x+i%16,y+i//256,z+(i//16)%16)
            if all(bounds[a]<=p[a]<=bounds[a+3] for a in range(3)):
                result.append((*p,palette[state_id]))
    return result


def placements(blocks, anchor=(-1577,64,-620), scale=48):
    """Merge only reciprocal left/right halves; never merge adjacent singles.

    A crop can cut a double chest in half; keep that half as a single and record
    the original type rather than dropping it or fetching outside the selection.
    """
    cells={tuple(row[:3]):row[3] for row in blocks if row[3]['Name'] in CHESTS}
    done=set();result=[]
    for p,state in sorted(cells.items()):
        if p in done:continue
        prop=state.get('Properties',{});facing=prop.get('facing','north')
        if facing not in YAWS:raise ValueError(f'Unsupported chest facing: {facing}')
        kind=prop.get('type','single');parts=[p]
        if kind in ('left','right'):
            dx,dz=RIGHT[facing];sign=1 if kind=='left' else -1
            neighbor=(p[0]+sign*dx,p[1],p[2]+sign*dz)
            other=cells.get(neighbor)
            if other and neighbor not in done:
                op=other.get('Properties',{})
                if other['Name']==state['Name'] and op.get('facing','north')==facing and op.get('type')==('right' if kind=='left' else 'left'):
                    parts.append(neighbor)
        done.update(parts)
        center=(sum(q[0]+.5 for q in parts)/len(parts),p[1],sum(q[2]+.5 for q in parts)/len(parts))
        origin=[(center[0]-anchor[0])*scale,-(center[2]-anchor[2])*scale,(center[1]-anchor[1])*scale]
        double=len(parts)==2
        result.append(dict(id=f'mrvn_mc_chest_{len(result):04d}',origin=origin,angles=[0,YAWS[facing],0],
                           size='double' if double else 'single',source_cells=[list(q) for q in sorted(parts)],
                           source_type=kind,source_block=state['Name'],facing=facing,
                           weapon_rolls=2 if double else 1,max_loot_entities=4 if double else 2,
                           cropped_half=kind!='single' and not double))
    return result


def export(world,bounds,output,anchor=(-1577,64,-620),scale=48):
    blocks=chest_blocks(world,bounds);items=placements(blocks,anchor,scale)
    report=dict(source_world=str(world),bounds=list(bounds),anchor=list(anchor),scale=scale,
                source_chest_blocks=len(blocks),containers=len(items),
                singles=sum(c['size']=='single' for c in items),doubles=sum(c['size']=='double' for c in items),
                cropped_halves=sum(c['cropped_half'] for c in items),chests=items)
    output.parent.mkdir(parents=True,exist_ok=True)
    output.write_text(json.dumps(report,indent=2),encoding='utf-8')
    return report


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--world',required=True,type=Path)
    p.add_argument('--bounds',nargs=6,type=int,default=[-2077,36,-1120,-1077,159,-120])
    p.add_argument('--output',required=True,type=Path)
    args=p.parse_args();r=export(args.world,args.bounds,args.output)
    print(json.dumps({k:v for k,v in r.items() if k!='chests'},indent=2))
