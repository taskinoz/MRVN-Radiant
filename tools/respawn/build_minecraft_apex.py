#!/usr/bin/env python3
"""Build a local Apex S3/R5Reloaded Minecraft geometry port, with bounded RAM.

GPL-2.0-or-later. Inputs and generated game assets remain locally owned assets.
Unlike the TF2 importer, retain only exposed blocks from a dense palette volume;
this preserves caves connected to air without millions of Python block objects.
"""
import argparse
from collections import Counter
import copy
import hashlib
import json
import math
from pathlib import Path
import shutil
import subprocess

import numpy as np
from PIL import Image
import build_minecraft_ports as mc
from build_quake_materials import write_dds
from compiler_regression import entity
from minecraft_world import sections
from minecraft_scenery import sky_dome, sky_texture, sky_void_texture
from rpak_apex import ApexRPak
import stage_r5_map
import build_navmesh

LEVEL = 'mp_mrvn_minecraft_survival_games'
PREFIX = 'world/mrvn_minecraft_survival_games/'
SCALE = 48
ANCHOR = (-1577, 64, -620)
# Native S3 alpha-blended, unlit world (wldc) material with one texture. Retail's
# own glass materials are model (rgdp/sknp) shaders, which cannot draw world meshes.
GLASS_TEMPLATE = 'tools/toolsfogvolume'
GLASS_BLOCK = 'minecraft:glass'
# Legend select: without these the client keeps the player's view. Offsets between
# the two match retail; the legend stands on the circle before the cornucopia.
CHARACTER_SELECT = (('target_char_sel_camera_new', (24, -1000, -192), 90),
                    ('target_char_sel_pilot_new', (8, -892, -240), -90))


def survival_level_script(mins, maxs, spawn, dome=None):
    """stage_r5_map's level script with the dropship raised above the island on both VMs.

    `dome` is the glass enclosure's (x, y, radius): the dropship crosses it, so anyone
    who lands outside it is returned to the spawn.
    """
    text = stage_r5_map.level_script(LEVEL, mins, maxs, spawn)
    text = text.replace('    print( "MRVN_LEVEL_INIT', '''#if SERVER
    SURVIVAL_SetPlaneHeight( 8192 )
    SURVIVAL_SetAirburstHeight( 2048 )
    SURVIVAL_SetMapCenter( <0,0,0> )
    SURVIVAL_SetMapDelta( 1024 )
    print( "MRVN_LEVEL_INIT''', 1)
    text = text.replace('    thread MRVN_KeepPlayersInBounds()\n}', '''    thread MRVN_KeepPlayersInBounds()
#endif
#if CLIENT
    Freefall_SetPlaneHeight( 8192 )
    Freefall_SetDisplaySeaHeightForLevel( -54 )
#endif
}

#if SERVER''', 1)
    text = text.replace('            vector p = player.GetOrigin()', '''            if ( player.GetPlayerNetBool( "playerInPlane" ) )
                continue
            vector p = player.GetOrigin()''')
    if dome:
        x, y, radius = dome
        text = text.replace('IsAlive( player ) && ( p.x <', f'IsAlive( player ) && ( Distance2D( p, <{x:.1f},{y:.1f},0> ) > {radius:.1f} || p.x <')
    return text + '\n#endif\n'


def shared_rson(level):
    return f'When: "SERVER || CLIENT"\nScripts:\n[\n mp/levels/_{level}.nut\n]\n'


def palette_volume(world, bounds):
    volume = np.zeros(tuple(bounds[i+3]-bounds[i]+1 for i in range(3)), np.uint16)
    states = [{'Name': 'minecraft:air'}]
    lookup = {json.dumps(states[0], sort_keys=True): 0}
    for origin, palette, values in sections(world, bounds):
        ids = []
        for state in palette:
            key = json.dumps(state, sort_keys=True)
            if key not in lookup:
                lookup[key] = len(states)
                states.append(state)
            ids.append(lookup[key])
        block = np.asarray(ids, np.uint16)[np.asarray(values)].reshape(16,16,16).transpose(2,0,1)
        lo = [max(origin[i], bounds[i]) for i in range(3)]
        hi = [min(origin[i]+16, bounds[i+3]+1) for i in range(3)]
        if any(a >= b for a,b in zip(lo,hi)): continue
        volume[tuple(slice(lo[i]-bounds[i],hi[i]-bounds[i]) for i in range(3))] = block[
            tuple(slice(lo[i]-origin[i],hi[i]-origin[i]) for i in range(3))]
    return volume, states


def exposure(solid):
    """Six masks: neighbor is not a full opaque cube (outside is air)."""
    result = []
    for face in mc.FACES:
        step = mc.STEPS[face]
        axis = next(i for i,v in enumerate(step) if v)
        adjacent = np.zeros_like(solid)
        dst = [slice(None)]*3; src = dst.copy()
        dst[axis] = slice(None,-1) if step[axis]>0 else slice(1,None)
        src[axis] = slice(1,None) if step[axis]>0 else slice(None,-1)
        adjacent[tuple(dst)] = solid[tuple(src)]
        result.append(~adjacent)
    return result


def transform(p):
    return ((p[0]-ANCHOR[0])*SCALE, -(p[2]-ANCHOR[2])*SCALE, (p[1]-ANCHOR[1])*SCALE)


def glass_blocks(world, bounds):
    """Every plain glass cell down to the selection floor, including above its top.

    The original island sits in a glass sphere cut off at Minecraft Y=255, far
    above the terrain crop. Reading only the crop would leave its upper wall missing.
    """
    scan=(bounds[0],0,bounds[2],bounds[3],255,bounds[5])
    cells=set()
    for origin,palette,values in sections(world,scan):
        ids=[i for i,s in enumerate(palette) if s['Name']==GLASS_BLOCK]
        if not ids: continue
        block=np.asarray(values,np.uint16).reshape(16,16,16).transpose(2,0,1)
        for x,y,z in zip(*np.nonzero(np.isin(block,ids))):
            p=(origin[0]+int(x),origin[1]+int(y),origin[2]+int(z))
            if p[1]>=bounds[1]: cells.add(p)
    return cells


def glass_cubes(cells):
    """Glass boxes with faces between adjacent glass cells hidden, as Minecraft does."""
    cubes={}
    for p in cells:
        mat=tuple('_hidden' if tuple(p[a]+mc.STEPS[face][a] for a in range(3)) in cells else 'glass'
                  for face in mc.FACES)
        if any(m!='_hidden' for m in mat): cubes[p]=mat
    return cubes


def sphere_fit(cells):
    """Least-squares centre and radius of a voxel shell, in block-centre space.

    The original enclosure is one 500-block sphere, so a smooth patch shell keeps
    its silhouette without the 604,000 brushes a cube per glass block would take.
    """
    points=np.asarray([(x+.5,y+.5,z+.5) for x,y,z in cells],float)
    def fit(p):
        design=np.column_stack((2*p,np.ones(len(p))))
        d=np.linalg.lstsq(design,(p*p).sum(1),rcond=None)[0]
        centre=tuple(float(v) for v in d[:3])
        return centre,math.sqrt(max(0.0,float(d[3])+sum(v*v for v in centre)))
    centre,radius=fit(points)
    # Interior panes and windows are not part of the shell; refit without them.
    distance=np.linalg.norm(points-np.asarray(centre),axis=1)
    keep=points[np.abs(distance-radius)<2]
    return fit(keep) if len(keep)>3 else (centre,radius)


def glass_shell(cells, centre, radius):
    """Split source glass into the spherical enclosure and the panes inside it."""
    inside=set()
    for p in cells:
        if abs(math.dist((p[0]+.5,p[1]+.5,p[2]+.5),centre)-radius)<=1.5: inside.add(p)
    return inside, cells-inside


def glass_dome(material, centre, radius, sectors=96, band=8):
    """The source glass sphere as smooth inward-facing patches, tiled once per block.

    The enclosure is the Y=0..255 slice of a sphere, so curved patches replace one
    brush per glass block. It stays open at the Minecraft world ceiling, as built.
    """
    cx,cy,cz=transform(centre)
    r=radius*SCALE
    lo=max((0-ANCHOR[1])*SCALE,cz-r)
    hi=min((256-ANCHOR[1])*SCALE,cz+r)
    bands=max(1,round((hi-lo)/(band*SCALE)))
    # A whole number of block tiles around the ring keeps the frame grid seamless.
    tiles=max(1,round(math.tau*r/SCALE))
    patches=[]
    for i in range(bands):
        # Bands descend, so the winding faces inward like the sky dome's.
        z0=hi-(hi-lo)*i/bands;z1=hi-(hi-lo)*(i+1)/bands
        for j in range(sectors):
            whole=math.floor(tiles*j/sectors)  # keep texture coordinates small
            rows=[]
            for row in range(3):
                turn=(j+row/2)/sectors
                points=[]
                for col in range(3):
                    z=z0+(z1-z0)*col/2
                    span=math.sqrt(max(0.0,r*r-(z-cz)**2))
                    x=cx+span*math.cos(math.tau*turn);y=cy+span*math.sin(math.tau*turn)
                    points.append(f'( {x:.3f} {y:.3f} {z:.3f} {tiles*turn-whole:.5f} {-z/SCALE:.5f} )')
                rows.append('( '+' '.join(points)+' )')
            patches.append('{\npatchDef2\n{\n'+material+'\n( 3 3 0 0 0 )\n(\n'+'\n'.join(rows)+'\n)\n}\n}')
    return patches


def brush(lo, hi, mats):
    a,b = transform(lo),transform(hi)
    low = tuple(min(x,y) for x,y in zip(a,b)); high = tuple(max(x,y) for x,y in zip(a,b))
    lines = mc.box_brush(low,high,'TEMP').splitlines()
    for i,mat in enumerate(mats):
        lines[i+1] = lines[i+1].replace('TEMP',PREFIX+mat).replace(' 0 0 0 1 1 0 0 0',' 0 0 0 0.1875 0.1875 0 0 0')
    return '\n'.join(lines)


def material_pack(models, names, out, native, repak):
    assets = out/'assets'; files=[]; shaders=[]
    templates = {}
    for asset,name in native.materials():
        if name in ('world/dev/dev_gray_512','world/dev/dev_gray_512_colpass','tools/toolsblack','tools/toolsblack_colpass',GLASS_TEMPLATE):
            templates[name] = native.material(asset)
    def tx(name, im):
        path = 'texture/mrvn_minecraft_survival_games/'+name+'.rpak'
        # Native S3 resident textures, nearest-neighbor enlarged top mip.
        levels=[]
        while True:
            levels.append((im.width,im.height,im.tobytes()))
            if im.size == (1,1): break
            im = im.resize((max(1,im.width//2),max(1,im.height//2)),Image.Resampling.BOX)
        dest=assets/Path(path).with_suffix('.dds');dest.parent.mkdir(parents=True,exist_ok=True)
        write_dds(dest,levels,True)
        files.append(dict(_type='txtr',_path=path,**{'$disableStreaming':True}))
        return path
    for name in sorted(names):
        if name in ('_nodraw','_hidden'):
            shaders.append('textures/'+PREFIX+name+'\n{\n $compileflag nodraw\n}\n');continue
        sky = name.startswith('_sky')
        see_through = name=='glass'
        im = sky_texture() if name=='_sky' else sky_void_texture() if sky else mc.block_texture(models,name)
        if im.getextrema()[3][0]<255 and not see_through:
            base=Image.new('RGBA',im.size,(105,145,100,255) if 'leaves' in name else (150,192,215,255));base.alpha_composite(im);im=base
        if not sky: im=im.resize((im.width*16,im.height*16),Image.Resampling.NEAREST)
        dest=assets/('textures/'+PREFIX+name+'.png');dest.parent.mkdir(parents=True,exist_ok=True);im.save(dest)
        albedo=tx(name,im)
        if see_through:
            spec,uber=templates[GLASS_TEMPLATE];spec=copy.deepcopy(spec)
            spec.update(name=PREFIX+name,width=im.width,height=im.height)
            spec['$textures']={'0':albedo};spec['surfaceProp']='glass'
            path='material/'+PREFIX+name+'_wldc.rpak';dest=assets/path;dest.parent.mkdir(parents=True,exist_ok=True)
            dest.with_suffix('.json').write_text(json.dumps(spec,indent=2));dest.with_suffix('.uber').write_bytes(uber)
            files.append(dict(_type='matl',_path=path))
            shaders.append('textures/'+PREFIX+name+'\n{\n $shadertype LitBumpGeneric\n $compileflag trans\n}\n')
            continue
        base='tools/toolsblack' if sky else 'world/dev/dev_gray_512'
        for part in ('_colpass',''):
            spec,uber=templates[base+part];spec=copy.deepcopy(spec)
            spec.update(name=PREFIX+name+part,width=im.width,height=im.height)
            slots=spec['$textures'];slots['0']=albedo
            spec['$colpassMaterial']='0x0' if part else 'material/'+PREFIX+name+'_colpass_wldc.rpak'
            if sky: spec['$textures']={'0':albedo}
            path='material/'+PREFIX+name+part+'_wldc.rpak';dest=assets/path;dest.parent.mkdir(parents=True,exist_ok=True)
            dest.with_suffix('.json').write_text(json.dumps(spec,indent=2));dest.with_suffix('.uber').write_bytes(uber)
            files.append(dict(_type='matl',_path=path))
        # The cloud dome is visible unlit geometry, not a tools sky face (Apex skips those).
        shaders.append('textures/'+PREFIX+name+'\n{\n $shadertype LitBumpGeneric\n'+(' $contentflag nonsolid\n $compileflag trans\n' if sky or name=='water_still' else '')+'}\n')
    (assets/'shaders').mkdir(parents=True)
    (assets/'shaders/minecraft_apex.shader').write_text('\n'.join(shaders))
    pakname=LEVEL+'_materials'
    manifest=dict(version=8,name=pakname,assetsDir=str(assets),outputDir=str(out/'pak-build'),keepDevOnly=True,compressLevel=0,hasDynamicLibrary=False,files=files)
    build=out/'build-rpak.json';build.write_text(json.dumps(manifest,indent=2))
    with (out/'repak.log').open('wb') as log: subprocess.run([str(repak.resolve()),str(build)],cwd=out,stdout=log,stderr=subprocess.STDOUT,check=True)
    pak=out/'pak-build'/f'{pakname}.rpak'
    actual={n for _,n in ApexRPak(pak).materials()}
    missing={PREFIX+n for n in names if not n.startswith('_hidden') and n!='_nodraw'}-actual
    if missing: raise ValueError(f'Missing native materials: {missing}')
    return pak


def build(args):
    out=args.output.resolve();out.mkdir(parents=True,exist_ok=False)
    bounds=args.bounds
    volume,states=palette_volume(args.world,bounds)
    models=mc.Models(args.jar)
    shapes=[];opaque=[]
    for state in states:
        name=state['Name'].split(':')[-1]
        # Iron doors become native prop_door entities along with the chest models.
        if name=='iron_door' and args.chest_models:name='air'
        shape=[] if name in mc.SKIP or name in ('water','lava') else models.shapes(json.dumps(state,sort_keys=True))
        shapes.append(shape)
        # Glass must not hide the block faces behind it.
        opaque.append(state['Name']!=GLASS_BLOCK and len(shape)==1 and shape[0][:2]==((0,0,0),(16,16,16)))
    # The original island sits inside a glass sphere that reaches Y=255, above the crop.
    glass_ids=[i for i,s in enumerate(states) if s['Name']==GLASS_BLOCK]
    glass=glass_blocks(args.world,bounds) if glass_ids else set()
    glass_centre,glass_radius=sphere_fit(glass) if glass else ((0,0,0),0)
    shell,panes=glass_shell(glass,glass_centre,glass_radius) if glass else (set(),set())
    glass_boxes=glass_cubes(panes)
    dome=glass_dome(PREFIX+'glass',glass_centre,glass_radius) if shell else []
    glass_in_crop=np.isin(volume,glass_ids) if glass_ids else np.zeros(volume.shape,bool)
    solid=np.asarray(opaque)[volume]
    exposed=exposure(solid)
    surface=np.logical_or.reduce(exposed)&(volume!=0)&~glass_in_crop
    print(f'Volume {volume.shape}: {np.count_nonzero(volume):,} source blocks, {np.count_nonzero(surface):,} candidate surface blocks',flush=True)
    cubes={};small=[];names={'_sky','_sky_void','_nodraw'};counts=Counter()
    for index in zip(*np.nonzero(surface)):
        sid=int(volume[index]);state=states[sid];p=tuple(index[i]+bounds[i] for i in range(3));name=state['Name'].split(':')[-1]
        counts[name]+=1
        if name=='water':
            x,y,z=index
            if y+1<volume.shape[1] and states[int(volume[x,y+1,z])]['Name']=='minecraft:water':continue
            mat=('_nodraw','water_still','_nodraw','_nodraw','_nodraw','_nodraw')
            small.append((p,(p[0]+1,p[1]+.875,p[2]+1),mat));names.add('water_still');continue
        for lo,hi,mat in shapes[sid]:
            if opaque[sid]:
                mat=tuple(m if exposed[i][index] else '_hidden' for i,m in enumerate(mat))
                if all(m=='_hidden' for m in mat): continue
                cubes[p]=mat
            else:
                small.append((tuple(p[i]+lo[i]/16 for i in range(3)),tuple(p[i]+hi[i]/16 for i in range(3)),mat))
            names.update(mat)
    print(f'Merging {len(cubes):,} full surface cubes; {len(small):,} detail boxes',flush=True)
    if glass:
        cubes.update(glass_boxes);names.add('glass');counts['glass']=len(glass)
        print(f'Glass enclosure: {len(shell):,} shell cells as {len(dome):,} patches '
              f'(centre {tuple(round(v,1) for v in glass_centre)}, radius {glass_radius:.2f} blocks), '
              f'{len(panes):,} interior pane cells',flush=True)
    boxes=mc.merge_cubes(cubes)
    # Merge water separately to avoid a brush per water texel.
    water={a:m for a,b,m in small if m[1]=='water_still'}
    small=[v for v in small if v[2][1]!='water_still']
    for a,b,m in mc.merge_cubes(water):small.append((a,(b[0],a[1]+.875,b[2]),m))
    boxes+=small
    print(f'Writing {len(boxes):,} brushes, {len(names)} materials',flush=True)
    spawns=[]
    for tx,tz in ((-1577,-640),(-1577,-600),(-1680,-620),(-1470,-620)):
        best=None
        for x in range(tx-8,tx+9):
            for z in range(tz-8,tz+9):
                ix,iz=x-bounds[0],z-bounds[2]
                if not(0<=ix<volume.shape[0] and 0<=iz<volume.shape[2]):continue
                for iy in range(volume.shape[1]-5,-1,-1):
                    sid=int(volume[ix,iy,iz]);name=states[sid]['Name']
                    if not opaque[sid] or any(s in name for s in ('leaves','log','glass')):continue
                    if np.any(volume[ix,iy+1:iy+5,iz]):continue
                    score=(x-tx)**2+(z-tz)**2
                    if best is None or score<best[0]:best=(score,(x,iy+bounds[1],z))
                    break
        if best is None: raise ValueError('No spawn near '+str((tx,tz)))
        p=best[1];pos=transform((p[0]+.5,p[1]+1,p[2]+.5));spawns.append(tuple(v+(4 if i==2 else 0) for i,v in enumerate(pos)))
    path=out/(LEVEL+'.map')
    with path.open('w') as stream:
        stream.write('{\n"classname" "worldspawn"\n"_remap_preculled" "1"\n"_remap_luxelsize" "96"\n"_meshcluster" "4096"\n"_skysamples" "16"\n"_bouncescale" "0"\n"_remap_probe_floor" "0.03"\n')
        for a,b,m in boxes:stream.write(brush(a,b,m)+'\n')
        stream.write('\n'.join(dome)+'\n')
        stream.write('\n'.join(sky_dome(PREFIX+'_sky',PREFIX+'_sky_void',radius=35500,base=-2000,height=15000))+'\n}\n')
        stream.write(entity(classname='light_environment',origin='0 0 6000',angles='45 135 0',pitch='-45',_light='255 244 228 510',_ambient='232 247 255 170',lightEnvironmentIndex='*0',shadows='1'))
        for script_name,at,yaw in CHARACTER_SELECT:
            stream.write(entity(classname='info_target_clientside',script_name=script_name,
                                origin=' '.join(map(str,at)),angles=f'0 {yaw} 0',scale='1'))
        for i,p in enumerate(spawns):
            origin=' '.join(f'{v:g}' for v in p)
            for cls in ('info_player_start','info_spawnpoint_human','info_spawnpoint_human_start'):
                stream.write(entity(classname=cls,origin=origin,angles='0 90 0',teamnum=str(2+i%2)))
    report=dict(level=LEVEL,selection_bounds_minecraft=bounds,anchor=ANCHOR,scale=SCALE,source_non_air_blocks=int(np.count_nonzero(volume)),brushes=len(boxes),textures=len(names),spawns=spawns,glass_cells=len(glass),glass_dome_patches=len(dome),glass_sphere_centre=[round(v,2) for v in glass_centre],glass_sphere_radius_blocks=round(glass_radius,2),source_sha256=hashlib.sha256(args.world.read_bytes()).hexdigest(),author='Vareide',source_url='https://www.planetminecraft.com/project/the-original-survival-games-map/',engine_verified=False,omitted_model_types=dict(models.omitted),approximated_rotated_types=dict(models.approximated),surface_block_types=dict(counts))
    (out/'conversion.json').write_text(json.dumps(report,indent=2))
    del volume,solid,exposed,surface,cubes,small,boxes
    pak=material_pack(models,names,out,ApexRPak(args.apex_rpak),args.repak)
    with (out/'compile.log').open('wb') as log:
        subprocess.run([str(args.remap.resolve()),'-game','apexlegends','-fs_basepath',str(out),'-bsp',str(path)],stdout=log,stderr=subprocess.STDOUT,check=True)
    inventory=mc.inspect(path.with_suffix('.bsp'))
    if inventory['issues']:raise ValueError(inventory['issues'])
    pages=inventory['lumps'][83]['length']//8
    # The local S3 renderer overruns its lightmap binding table on the 43-page
    # build. Keep generated releases inside the 32-page resource table.
    if pages>32:raise ValueError(f'{pages} Apex lightmap pages exceed the S3 binding budget of 32')
    report.update(lightmap_pages=pages,render_meshes=inventory['lumps'][80]['length']//28,
                  bsp_bytes=path.with_suffix('.bsp').stat().st_size)
    (out/'conversion.json').write_text(json.dumps(report,indent=2))
    if args.navmesh_tools:
        # stage_r5_map packages the navmesh folder beside the BSP.
        report['navmeshes']=build_navmesh.build(path.with_suffix('.bsp'),args.navmesh_tools,out/'navmesh')
        (out/'conversion.json').write_text(json.dumps(report,indent=2))
    chest_options = None
    if args.chest_models:
        if not args.game:
            raise ValueError('--chest-models requires --game for the native loot-bin script')
        import minecraft_chests
        inventory = minecraft_chests.placements(minecraft_chests.chest_blocks(args.world, args.bounds))
        placements_path = out / 'chest-placements.json'
        placements_path.write_text(json.dumps({'chests': inventory}, indent=2))
        import minecraft_doors
        doors_path = out / 'door-placements.json'
        minecraft_doors.export(args.world, args.bounds, args.jar, doors_path)
        chest_options = (args.chest_models, placements_path, args.game, doors_path)
    package_output(out, pak, args.game if args.install else None, chest_options)
    return report


def package_output(out, pak, game=None, chest_options=None):
    """Package a completed compile; also usable after a separately resumed compile."""
    path=out/(LEVEL+'.map')
    package=out/'package'
    report=json.loads((out/'conversion.json').read_text())
    dome=None
    if report.get('glass_dome_patches'):
        x,y,_=transform(report['glass_sphere_centre'])
        dome=(x,y,report['glass_sphere_radius_blocks']*SCALE+64)
    # The engine loads the map-named RPak itself. Listing it as an additional
    # dependency while falling back to mp_lobby stalls native dependency loading.
    stage_r5_map.build_package(path.with_suffix('.bsp'),package,LEVEL,
                              ('mp_rr_canyonlands_mu1','mp_rr_desertlands_64k_x_64k',*stage_r5_map.DEFAULT_PAKS))
    target=package/'paks/Win64'/(LEVEL+'.rpak');target.parent.mkdir(parents=True);shutil.copyfile(pak,target)
    settings=package/'platform/scripts/levels/settings'/(LEVEL+'.kv')
    settings.write_text(settings.read_text().replace('\n}\n','\n "StreamDB" "mp_rr_desertlands_64k_x_64k"\n}\n'))
    spawn=stage_r5_map.first_spawn(package/'maps'/f'{LEVEL}_spawn.ent')
    if spawn is None:raise ValueError('Missing authored ground spawn')
    mins,maxs=stage_r5_map.bsp_bounds(path.with_suffix('.bsp'))
    (package/'platform/scripts/vscripts/mp/levels'/f'_{LEVEL}.nut').write_text(survival_level_script(mins,maxs,spawn,dome))
    (package/'platform/scripts/levels'/f'{LEVEL}.rson').write_text(shared_rson(LEVEL))
    manifest=json.loads((package/'package.json').read_text());manifest['files'].append(target.relative_to(package).as_posix())
    (package/'package.json').write_text(json.dumps(manifest,indent=2))
    (package/'README.txt').write_text(
        'Survival Games (Minecraft) - local Apex S3 / R5Reloaded geometry port\n\n'
        'Original Minecraft build: Vareide\n'
        'https://www.planetminecraft.com/project/the-original-survival-games-map/\n'
        'Minecraft assets: Mojang/Microsoft. Apex assets: Respawn Entertainment.\n'
        'Local conversion: MRVN-Radiant. Retain these credits. No redistribution license is granted.\n\n'
        'Extract into your R5Reloaded directory, preserving maps/, vpk/, paks/ and platform/.\n'
        f'Load locally: map {LEVEL} tdm\n'
        'Uses installed Flowstate, Canyonlands mu1 and Worlds Edge dependency packs.\n'
        'For R5Reloaded S3, not current online Apex. No survival-game rules, ring or loot.\n'
        'Redstone is static; the original glass enclosure is restored and water and leaves use opaque materials.\n'
        '48 units/block; 1001-block square by default. See conversion.json beside the build for bounds.\n')
    if chest_options:
        from package_minecraft_chests import package_chests
        package_chests(package, *chest_options)
    if game:
        stage_r5_map.install(package,game)
        if chest_options:
            from package_minecraft_chests import install_shared
            install_shared(package,game)
    shutil.make_archive(str(out/(LEVEL+'-r5-local')), 'zip',package)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for flag in ('world','jar','output','remap','repak','apex-rpak'):p.add_argument('--'+flag,type=Path,required=True)
    p.add_argument('--bounds',nargs=6,type=int,default=[-2077,36,-1120,-1077,159,-120])
    p.add_argument('--game',type=Path)
    p.add_argument('--chest-models',type=Path,help='compiled chest build directory; add native animated loot bins')
    p.add_argument('--navmesh-tools',type=Path,help='folder of r5nav (tools/respawn/navmesh): add navmeshes')
    p.add_argument('--install',action='store_true')
    print(json.dumps(build(p.parse_args()),indent=2))
