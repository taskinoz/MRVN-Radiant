#!/usr/bin/env python3
"""Build R1Delta or Apex S3 from an exported Source-port scene.

The input is build_source_ports.py output. All assets remain local and are
reconstructed from the user's Source game. GPL-2.0-or-later.
"""
import argparse
import copy
import io
import json
import math
from pathlib import Path
import re
import shutil
import subprocess
import struct

from PIL import Image
from build_quake_materials import write_dds
from build_source_ports import mip_levels
from build_tf1_quake_textures import write_vtf
from compiler_regression import entity
from rpak_apex import ApexRPak
import stage_r5_map


def runtime_image(source, name):
    """The editor PNG can be a black size-only placeholder; use the pak input."""
    material=source/'assets/material'/Path(name+'_wld.json')
    spec=json.loads(material.read_text())
    texture=spec['$textures']['0']
    path=source/'assets'/Path(texture).with_suffix('.dds')
    if not path.is_file():raise ValueError(f'Missing runtime albedo for {name}: {path}')
    return path


def read_runtime_image(path):
    data=bytearray(path.read_bytes())
    if data[:4]!=b'DDS ':raise ValueError(f'Expected DDS albedo: {path}')
    if data[84:88]==b'DX10':
        fmt=struct.unpack_from('<I',data,128)[0]
        # Pillow's decoder omits some sRGB enum aliases. Their pixel/block
        # layout is identical; preserve the encoded RGB values for re-packing.
        aliases={29:28,72:71,75:74,78:77,99:98}
        struct.pack_into('<I',data,128,aliases.get(fmt,fmt))
    return Image.open(io.BytesIO(data)).convert('RGBA')


def normalize_scene_normals(path):
    """Accept older Source export scenes with slightly non-unit VVD normals."""
    data=bytearray(path.read_bytes());magic,count=struct.unpack_from('<4sI',data)
    if magic!=b'RSM1':raise ValueError('Expected RSM1 scene')
    offset=8
    for _ in range(count):
        length=struct.unpack_from('<I',data,offset)[0];offset+=4+length
        vertices,indices=struct.unpack_from('<2I',data,offset);offset+=8
        for i in range(vertices):
            at=offset+i*44+12
            normal=struct.unpack_from('<3f',data,at);length=math.sqrt(sum(v*v for v in normal))
            if not math.isfinite(length) or length<1e-12:raise ValueError('Invalid recovered normal')
            struct.pack_into('<3f',data,at,*(v/length for v in normal))
        offset+=vertices*44+indices*4
    if offset!=len(data):raise ValueError('Malformed RSM1 scene extent')
    path.write_bytes(data)


def apex_materials(images, flags, out, native, repak, level):
    templates={name:native.material(asset) for asset,name in native.materials()
               if name in ('world/dev/dev_gray_512','world/dev/dev_gray_512_colpass','tools/toolsfogvolume')}
    assets=out/'assets';files=[]
    for name,path in images.items():
        image=read_runtime_image(path)
        texture='texture/'+name+'.rpak'
        dest=assets/Path(texture).with_suffix('.dds');dest.parent.mkdir(parents=True,exist_ok=True)
        write_dds(dest,mip_levels(image),True)
        files.append(dict(_type='txtr',_path=texture,**{'$disableStreaming':True}))
        unlit='_sky' in name or bool(re.search(r'\b(trans|alphashadow)\b',flags[name]))
        base='tools/toolsfogvolume' if unlit else 'world/dev/dev_gray_512'
        for part in (('',) if unlit else ('_colpass','')):
            spec,uber=templates[base+part];spec=copy.deepcopy(spec)
            spec.update(name=name+part,width=image.width,height=image.height)
            spec['$textures']['0']=texture
            if unlit:spec['$textures']={'0':texture}
            spec['$colpassMaterial']='0x0' if unlit or part else f'material/{name}_colpass_wldc.rpak'
            relative=f'material/{name}{part}_wldc.rpak';dest=assets/relative;dest.parent.mkdir(parents=True,exist_ok=True)
            dest.with_suffix('.json').write_text(json.dumps(spec,indent=2))
            dest.with_suffix('.uber').write_bytes(uber)
            files.append(dict(_type='matl',_path=relative))
    config=dict(version=8,name=level,assetsDir=str(assets),outputDir=str(out/'pak-build'),
                keepDevOnly=True,compressLevel=0,hasDynamicLibrary=False,files=files)
    recipe=out/'build-rpak.json';recipe.write_text(json.dumps(config,indent=2))
    with (out/'repak.log').open('wb') as log:
        subprocess.run([str(repak.resolve()),str(recipe)],stdout=log,stderr=subprocess.STDOUT,check=True)
    pak=out/'pak-build'/(level+'.rpak')
    actual={name for _,name in ApexRPak(pak).materials()}
    if set(images)-actual:raise ValueError('Missing Apex material assets')
    return pak


def tf1_materials(images, flags, out):
    for name,path in images.items():
        image=read_runtime_image(path);dest=out/'assets/materials'/name
        dest.parent.mkdir(parents=True,exist_ok=True)
        write_vtf(dest.with_suffix('.vtf'),image.width,image.height,mip_levels(image))
        shader='UnlitGeneric' if '_sky' in name else 'LightmappedGeneric'
        extra='\n "$translucent" "1"' if 'trans' in flags[name] and '_sky' not in name else ''
        if 'alphashadow' in flags[name]:extra='\n "$alphatest" "1"'
        dest.with_suffix('.vmt').write_text(f'"{shader}"\n{{\n "$basetexture" "{name}"{extra}\n}}\n')


def build(args):
    source=args.source.resolve();out=args.output.resolve();out.mkdir(parents=True,exist_ok=False)
    report=json.loads((source/'conversion.json').read_text());old_level=report['level']
    level=old_level if args.target=='r1' else old_level.replace('mp_','mp_mrvn_',1)
    shaders=(source/'assets/shaders/source_ports.shader').read_text()
    flags=dict(re.findall(r'textures/(\S+)\s*\{([^{}]*)\}',shaders))
    names=[path.relative_to(source/'assets/textures').with_suffix('').as_posix()
           for path in (source/'assets/textures').rglob('*.png')]
    images={name:runtime_image(source,name) for name in names}
    shutil.copytree(source/'assets',out/'assets',ignore=shutil.ignore_patterns('material','texture'))
    scene=out/'assets/models/source_props.rsm'
    if scene.exists():normalize_scene_normals(scene)
    adapted=[]
    for name,body in flags.items():
        if name in images and ('_sky' in name or (args.target=='apex' and 'alphashadow' in body)):
            body=re.sub(r'\$compileflag\s+(sky|alphashadow)', '$compileflag trans',body)
            if '$compileflag trans' not in body:body+='\n $compileflag trans\n'
        adapted.append(f'textures/{name}\n{{{body}}}\n')
    (out/'assets/shaders/source_ports.shader').write_text('\n'.join(adapted))
    text=(source/(old_level+'.map')).read_text()
    text=re.sub(r'\{\s*"classname" "mrvn_mp_menu"[^{}]*\}\s*','',text)
    # An authored camera is required by R1Delta and useful for the Apex lobby.
    spawn=json.loads((source/'spawns.json').read_text())[0]
    pos=spawn['origin'];yaw=spawn['yaw']
    text+=entity(classname='info_intermission',origin=' '.join(map(str,(pos[0],pos[1],pos[2]+64))),angles=f'0 {yaw} 0')
    text=text.replace('"classname" "worldspawn"','"classname" "worldspawn"\n"_viewportals" "1"\n"_vis_detail" "512"',1)
    path=out/(level+'.map');path.write_text(text)
    if args.target=='r1':
        tf1_materials(images,flags,out);game='titanfallonline';pak=None
    else:
        if not args.native_rpak or not args.repak:raise ValueError('Apex requires --native-rpak and --repak')
        pak=apex_materials(images,flags,out,ApexRPak(args.native_rpak),args.repak,level);game='apexlegends'
    with (out/'compile.log').open('wb') as log:
        subprocess.run([str(args.remap.resolve()),'-game',game,'-fs_basepath',str(out),'-bsp',str(path)],stdout=log,stderr=subprocess.STDOUT,check=True)
    if args.target=='apex':
        manifest=stage_r5_map.build_package(path.with_suffix('.bsp'),out/'package',level,
                    ('mp_rr_canyonlands_mu1','mp_rr_desertlands_64k_x_64k',*stage_r5_map.DEFAULT_PAKS))
        dest=out/'package/paks/Win64'/pak.name;dest.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(pak,dest)
        manifest['files'].append(dest.relative_to(out/'package').as_posix())
        (out/'package/package.json').write_text(json.dumps(manifest,indent=2))
    report.update(level=level,target=args.target,engine_verified=False,
                  limits=['Moving Source entities and physics props are not ported',
                          'Apex alpha surfaces use a plain blended unlit shader'] if args.target=='apex' else
                         ['Moving Source entities and physics props are not ported'])
    (out/'conversion.json').write_text(json.dumps(report,indent=2))
    (out/'spawns.json').write_text((source/'spawns.json').read_text())
    return report


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('source','output','remap'):p.add_argument('--'+name,type=Path,required=True)
    p.add_argument('--target',choices=('r1','apex'),required=True)
    p.add_argument('--native-rpak',type=Path);p.add_argument('--repak',type=Path)
    print(json.dumps(build(p.parse_args()),indent=2))
