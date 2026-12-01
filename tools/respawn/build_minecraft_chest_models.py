#!/usr/bin/env python3
"""Author and compile Minecraft chest meshes, lid clips and native S3 materials.

GPL-2.0-or-later. Uses the user's r5-model-compiler and Minecraft/Apex assets.
"""
import argparse
import copy
import hashlib
import io
import json
import math
from pathlib import Path
import shutil
import subprocess
import sys
import zipfile

from PIL import Image
from build_quake_materials import write_dds
from rpak_apex import ApexRPak

PAK='mp_mrvn_minecraft_survival_games_chests'
BASE='world/stasis/stasis_trim_01/stasis_trim_01'
# Static models (the door) draw with rigid shaders, skinned ones with sknp.
DOOR_BASE='models/door/canyonlands_door_double_01'
MAT='models/mrvn_minecraft/chest/'
MODEL='mdl/mrvn_minecraft/chest/'


def quad(corners,normal,material,bone):
    """Two triangles from four (position, (u, v)) corners, counter-clockwise from outside."""
    verts=[(p,normal,uv,bone) for p,uv in corners]
    return [(material,[verts[i] for i in indices]) for indices in ((0,1,2),(0,2,3))]


def cube(lo,hi,material,bone,tex=(0,0),pixels=(14,10,14)):
    """Minecraft's ModelPart box, with its UV net on a 64 pixel sheet.

    Local +X is Minecraft's south (the front), +Y its east and +Z its up. Chests
    are drawn without the usual entity flip, so every side is rotated 180 degrees
    on the sheet, the front is the last strip and the second cap is the top.
    """
    x0,y0,z0=lo;x1,y1,z1=hi;u,v=tex;w,h,d=pixels
    uv=lambda a,b:(a/64,1-b/64)
    def side(corners,normal,u1,u2):
        # corners: bottom-left, bottom-right, top-right, top-left seen from outside
        coords=(uv(u2,v+d),uv(u1,v+d),uv(u1,v+d+h),uv(u2,v+d+h))
        return quad(list(zip(corners,coords)),normal,material,bone)
    result=[]
    # Caps: u follows +Y; the top's v falls toward the front, the bottom's too.
    result+=quad([((x0,y0,z1),uv(u+d+w,v+d)),((x1,y0,z1),uv(u+d+w,v)),
                  ((x1,y1,z1),uv(u+d+2*w,v)),((x0,y1,z1),uv(u+d+2*w,v+d))],(0,0,1),material,bone)
    result+=quad([((x0,y1,z0),uv(u+d+w,v+d)),((x1,y1,z0),uv(u+d+w,v)),
                  ((x1,y0,z0),uv(u+d,v)),((x0,y0,z0),uv(u+d,v+d))],(0,0,-1),material,bone)
    result+=side(((x0,y0,z0),(x1,y0,z0),(x1,y0,z1),(x0,y0,z1)),(0,-1,0),u,u+d)
    result+=side(((x1,y1,z0),(x0,y1,z0),(x0,y1,z1),(x1,y1,z1)),(0,1,0),u+d+w,u+2*d+w)
    result+=side(((x1,y0,z0),(x1,y1,z0),(x1,y1,z1),(x1,y0,z1)),(1,0,0),u+2*d+w,u+2*d+2*w)
    result+=side(((x0,y1,z0),(x0,y0,z0),(x0,y0,z1),(x0,y1,z1)),(-1,0,0),u+d,u+d+w)
    return result


def door_mesh(material):
    """One iron door leaf hinged on the origin, extending +Y, as native doors do."""
    x0,x1,y0,y1,z0,z1=-4.5,4.5,-4.5,43.5,0,96
    t=3/16
    face=lambda corners,normal,r:quad(list(zip(corners,((r[0],r[2]),(r[1],r[2]),(r[1],r[3]),(r[0],r[3])))),normal,material,0)
    result=[]
    # Both faces run from the hinge (u=0) to the handle (u=1).
    result+=face(((x1,y0,z0),(x1,y1,z0),(x1,y1,z1),(x1,y0,z1)),(1,0,0),(0,1,0,1))
    result+=face(((x0,y1,z0),(x0,y0,z0),(x0,y0,z1),(x0,y1,z1)),(-1,0,0),(1,0,0,1))
    result+=face(((x1,y1,z0),(x0,y1,z0),(x0,y1,z1),(x1,y1,z1)),(0,1,0),(0,t,0,1))
    result+=face(((x0,y0,z0),(x1,y0,z0),(x1,y0,z1),(x0,y0,z1)),(0,-1,0),(t,0,0,1))
    result+=face(((x0,y0,z1),(x1,y0,z1),(x1,y1,z1),(x0,y1,z1)),(0,0,1),(0,t,1-t/2,1))
    result+=face(((x0,y1,z0),(x1,y1,z0),(x1,y0,z0),(x0,y0,z0)),(0,0,-1),(0,t,0,t/2))
    return result


def door_sources(folder):
    folder.mkdir(parents=True,exist_ok=True)
    material=MAT+'iron_door'
    mesh=door_mesh(material)
    smd(folder/'reference.smd',mesh,lid=False)
    path=folder/'door.qc'
    path.write_text('''$modelname "mrvn_minecraft/chest/iron_door.rmdl"
$cdmaterials ""
$origin 0 0 0 -90
$surfaceprop "metal"
$body "door" "reference.smd"
$staticprop
$sequence "idle" "reference.smd" fps 30
$bbox -4.5 -4.5 0 4.5 43.5 96
$collisionmodel "reference.smd" { $mass 50 }
''',encoding='ascii')
    return path,[material]


def smd(path, triangles=(), angles=(0,), lid=True):
    lines=['version 1','nodes','0 "root" -1']+(['1 "lid" 0'] if lid else [])+['end','skeleton']
    for i,angle in enumerate(angles):
        lines += [f'time {i}','0 0 0 0 0 0 0']+([f'1 -21 0 27 0 {angle:.9f} 0'] if lid else [])
    lines+=['end']
    if triangles:
        lines+=['triangles']
        for material,vertices in triangles:
            lines.append(material)
            for p,n,uv,bone in vertices:
                values=' '.join(f'{v:.9f}' for v in (*p,*n,*uv))
                lines.append(f'{bone} {values} 1 {bone} 1')
        lines+=['end']
    path.write_text('\n'.join(lines)+'\n',encoding='ascii')


def sources(folder,size):
    folder.mkdir(parents=True,exist_ok=True)
    width=21 if size=='single' else 45
    mesh=[]
    if size=='single':halves=[(-21,21,'normal',14)]
    else:halves=[(-45,0,'normal_right',15),(0,45,'normal_left',15)]
    for y0,y1,texture,w in halves:
        mesh+=cube((-21,y0,0),(21,y1,30),MAT+texture,0,(0,19),(w,10,14))
        mesh+=cube((-21,y0,27),(21,y1,42),MAT+texture,1,(0,0),(w,5,14))
    # Each half of a double chest carries its own half latch.
    if size=='single':latches=[(-3,3,'normal',2)]
    else:latches=[(-3,0,'normal_right',1),(0,3,'normal_left',1)]
    for y0,y1,texture,w in latches:
        mesh+=cube((21,y0,21),(24,y1,33),MAT+texture,1,(0,0),(w,4,1))
    smd(folder/'reference.smd',mesh)
    smd(folder/'collision.smd',cube((-21,-width,0),(21,width,42),MAT+'normal',0))
    angles=[-math.pi/2*((k/15)**2*(3-2*k/15)) for k in range(16)]
    smd(folder/'open.smd',angles=angles)
    smd(folder/'close.smd',angles=list(reversed(angles)))
    smd(folder/'opened.smd',angles=[-math.pi/2])
    qc=f'''$modelname "mrvn_minecraft/chest/{size}.rmdl"
$cdmaterials ""
$origin 0 0 0 -90
$surfaceprop "wood"
$body "chest" "reference.smd"
$sequence "idle" "reference.smd" fps 30 loop
$sequence "loot_bin_01_idle" "reference.smd" fps 30 loop
$sequence "loot_bin_01_open" "open.smd" fps 30 fadein 0 fadeout 0
$sequence "loot_bin_01_close" "close.smd" fps 30 fadein 0 fadeout 0
$sequence "loot_bin_01_open_idle" "opened.smd" fps 30 loop
$attachment "ref" "root" 0 0 0
$attachment "lid_probe" "lid" 42 0 0
$bbox -36 -{width} 0 24 {width} 69
$hbox 0 "root" -21 -{width} 0 24 {width} 42
$collisionmodel "collision.smd" {{ $mass 10 }}
'''
    path=folder/'chest.qc';path.write_text(qc,encoding='ascii')
    return path,sorted({m for m,_ in mesh})


def material_assets(jar,native,assets):
    templates={}
    for asset,name in native.materials():
        for base,kind in ((BASE,'sknp'),(DOOR_BASE,'rgdp')):
            if name in (base,base+'_colpass'):
                material=native.material(asset)
                if material[0]['shaderType']==kind:templates[name]=material
    if len(templates)!=4:raise ValueError('Native plain material templates not found')
    files=[]
    def texture(name,im,srgb):
        path='texture/mrvn_minecraft/chest/'+name+'.rpak';dst=assets/Path(path).with_suffix('.dds')
        dst.parent.mkdir(parents=True,exist_ok=True);levels=[]
        while True:
            levels.append((im.width,im.height,im.tobytes()))
            if im.size==(1,1):break
            im=im.resize((max(1,im.width//2),max(1,im.height//2)),Image.Resampling.BOX)
        write_dds(dst,levels,srgb)
        files.append(dict(_type='txtr',_path=path,**{'$disableStreaming':True}))
        return path
    flats={str(i):texture(name,Image.new('RGBA',(4,4),colour),False) for i,name,colour in
           ((1,'flat_normal',(128,128,255,255)),(2,'flat_gloss',(8,8,8,255)),(3,'flat_spec',(8,8,8,255)))}
    with zipfile.ZipFile(jar) as z:
        read=lambda name:Image.open(io.BytesIO(z.read(f'assets/minecraft/textures/{name}.png'))).convert('RGBA')
        for name in ('normal','normal_left','normal_right','iron_door'):
            if name=='iron_door':
                # One leaf: upper half over lower half. The windows are see-through in
                # Minecraft; this opaque material fills them with a dark grey.
                im=Image.new('RGBA',(16,32),(70,70,70,255))
                for half,y in (('top',0),('bottom',16)):
                    im.alpha_composite(read(f'block/iron_door_{half}'),(0,y))
            else:
                im=read(f'entity/chest/{name}')
            im=im.resize((im.width*16,im.height*16),Image.Resampling.NEAREST)
            preview=assets/'preview'/f'{name}.png';preview.parent.mkdir(parents=True,exist_ok=True);im.save(preview)
            albedo=texture(name,im,True)
            base,kind=(DOOR_BASE,'rgdp') if name=='iron_door' else (BASE,'sknp')
            for part in ('_colpass',''):
                spec,uber=templates[base+part];spec=copy.deepcopy(spec)
                spec.update(name=MAT+name+part,width=im.width,height=im.height)
                # Use a plain four-input skin shader. The native loot-bin shader
                # has extra colour/detail inputs that contaminate the wood atlas.
                spec['$textures'].update({'0':albedo,**flats})
                spec['surfaceProp']='metal' if name=='iron_door' else 'wood'
                spec['$colpassMaterial']='0x0' if part else f'material/{MAT}{name}_colpass_{kind}.rpak'
                path=f'material/{MAT}{name}{part}_{kind}.rpak';dst=assets/path;dst.parent.mkdir(parents=True,exist_ok=True)
                dst.with_suffix('.json').write_text(json.dumps(spec,indent=2));dst.with_suffix('.uber').write_bytes(uber)
                files.append(dict(_type='matl',_path=path))
    return files


def build(args):
    out=args.output.resolve();out.mkdir(parents=True,exist_ok=False)
    sys.path.insert(0,str(args.compiler.parent.parent/'tools'))
    from mdl54 import Model,SequenceAsset,asset_guid
    from pack54 import package
    compiled=out/'compiled';compiled.mkdir();paths=[]
    for size in ('single','double','iron_door'):
        folder=out/'source'/size
        qc,materials=door_sources(folder) if size=='iron_door' else sources(folder,size)
        model=compiled/f'{size}.rmdl'
        cmd=[str(args.compiler.resolve()),'--target','s3','--external-assets','--packed-positions','-o',str(model)]
        for material in materials:
            kind='rgdp' if size=='iron_door' else 'sknp'
            guid=asset_guid(f'material/{material}_{kind}.rpak')
            cmd+=['--material-guid',f'{material}={guid:016x}','--material-type',f'{material}={kind}']
        cmd.append(str(qc))
        with (out/f'compile-{size}.log').open('wb') as log:subprocess.run(cmd,stdout=log,stderr=subprocess.STDOUT,check=True)
        paths.append(model)
        if size == 'iron_door':
            continue
        rig = Model(model.with_suffix('.rrig'), 's3')
        clips = {}
        for path in compiled.glob(size + '.seq*.rseq'):
            clip = SequenceAsset(path, rig)
            seq = clip.sequences[0]
            frames = clip.animation(seq['animations'][0])
            # QC's default +90 root correction must be cancelled for in-place
            # lids, including collision and the static reference pose.
            if any(abs(v) > 0.0002 for frame in frames for v in (*frame[0][0], *frame[0][1])):
                raise ValueError(f'{size}/{clip.name}: moving root in chest clip')
            clips[clip.name] = frames
        for name, start, end in (('open', 0, -math.pi/2), ('close', -math.pi/2, 0)):
            frames = clips['loot_bin_01_' + name]
            if len(frames) != 16 or abs(frames[0][1][1][1]-start) > .0002 or abs(frames[-1][1][1][1]-end) > .0002:
                raise ValueError(f'{size}/{name}: incorrect lid animation endpoints')
    stage=out/'model-package'
    package(paths,stage,PAK,str(args.repak),'s3')
    config=json.loads((stage/f'{PAK}.json').read_text())
    config['files']+=material_assets(args.jar,ApexRPak(args.apex_rpak),stage/'sources')
    final=out/'pak';final.mkdir();config['outputDir']=str(final)
    buildmap=out/'build-complete.json';buildmap.write_text(json.dumps(config,indent=2))
    with (out/'repak-complete.log').open('wb') as log:
        subprocess.run([str(args.repak.resolve()),str(buildmap)],stdout=log,stderr=subprocess.STDOUT,check=True)
    inventory=ApexRPak(final/f'{PAK}.rpak')
    expected={MAT+n for n in ('normal','normal_left','normal_right','iron_door')}
    if not expected.issubset({n for a,n in inventory.materials()}):raise ValueError('Missing chest material assets')
    report=dict(target='s3',pak=str(final/f'{PAK}.rpak'),compiler_sha256=hashlib.sha256(args.compiler.read_bytes()).hexdigest(),
                models={p.stem:dict(path=MODEL+p.stem+'.rmdl',bones=len(Model(p,'s3').bones),physics_bytes=Model(p,'s3').get('i',0x1DC)) for p in paths},runtime_verified=False)
    (out/'report.json').write_text(json.dumps(report,indent=2));return report


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for flag in ('compiler','repak','jar','apex-rpak','output'):p.add_argument('--'+flag,type=Path,required=True)
    print(json.dumps(build(p.parse_args()),indent=2))
