"""Build a textured GLB and an editable MRVN map of the filmed Apex test range.

Uses numpy, Pillow and trimesh. Optional native build uses remap, RePak and
local Season 3 templates. See docs/respawn/RESPAWN_GENESIS_RANGE.md.
"""
import argparse
from collections import defaultdict
from contextlib import contextmanager
import copy
import json
from pathlib import Path
import shutil
import subprocess

import numpy as np
from PIL import Image, ImageDraw, ImageFont
import trimesh

from apex_native_regression import entity
from build_quake_materials import write_dds
import build_navmesh
from genesis_range import course, SPAWNS
from inspect_bsp import inspect
from minecraft_scenery import sky_dome
from rpak_apex import ApexRPak
import stage_r5_map

LEVEL = "mp_mrvn_genesis_range"
PREFIX = "world/mrvn_genesis/"
COLOURS = dict(grid="#89898c", tile="#c5c5c5", steel="#55575b", charcoal="#26292e",
               red="#884d43", blue="#495665", white="#f7f8fb", orange="#e7832d",
               scarlet="#bf3930", gold="#ffcc51", cyan="#57b6ea", purple="#a478e9", lime="#90bf33")
SIGNS = dict(metrics=("HALL OF METRICS", "#202023", "#ffcc42"),
             doors=("Hall Of Doors", "#202023", "#ffcc42"),
             single=("Single Door", "#202023", "#ffcc42"),
             double=("Double Doors", "#202023", "#ffcc42"),
             cover=("Concealment", "#492a17", "#ffca38"),
             header=("APEX", "#be3c2d", "white"),
             screen=("RANGE     /     01", "#292d32", "#e7efef"),
             banner=("APEX", "#156188", "white"), green=("305", "#104d46", "white"))
HEIGHTS = {72: "Standing Full Cover", 64: "Standing Cover", 48: "Crouch Cover",
           24: "Crouch Firing", 40: "Standing Firing"}


def textures(font):
    result = {}
    def put(draw, pos, text, size, colour):
        draw.text(pos, text, font=ImageFont.truetype(font, size), anchor="mm", fill=colour)

    for name, colour in COLOURS.items():
        grid = name in ("grid", "tile", "orange", "scarlet", "gold")
        im = Image.new("RGBA", (512, 512) if grid else (16, 16), colour)
        if grid:
            d = ImageDraw.Draw(im)
            line = "#848486" if name == "tile" else "#ccccce" if name == "grid" else "#ffd68e"
            for i in range(0, 512, 64):
                d.line((0, i, 511, i), line, 2 if name == "grid" else 1)
                d.line((i, 0, i, 511), line, 2 if name == "grid" else 1)
                if name == "tile":
                    for j in range(0, 512, 256):
                        put(d, (j+19, i+6), "512X512", 7, "#737375")
        result[name] = im
    for name, (text, bg, fg) in SIGNS.items():
        vertical = name in ("banner", "green")
        im = Image.new("RGBA", (256, 512) if vertical else (512, 128), bg)
        d = ImageDraw.Draw(im)
        if vertical:
            for y in range(512):
                k = np.sin(y/512*np.pi)
                d.line((0, y, 255, y), tuple(int(t*(.5+.88*k)) for t in im.getpixel((0, y))[:3]))
            for x in range(-512, 256, 44):
                d.line((x, 0, x+512, 512), "#448e9b", 2)
            d.polygon([(128, 60), (78, 147), (100, 147), (128, 99), (156, 147), (178, 147)], fg)
            put(d, (128, 232), text, 82, fg)
            put(d, (128, 289), "L E G E N D S" if name=="banner" else "R A N G E", 24, fg)
            d.line((28, 337, 228, 337), fg, 2)
        else:
            put(d, (256, 64), text, 104 if name=="header" else 52, fg)
        result[name] = im
    for h, label in HEIGHTS.items():
        im = Image.new("RGBA", (256, 64 if h==24 else 128), COLOURS["orange"])
        d = ImageDraw.Draw(im)
        d.rectangle((52, 3, 251, 27), "#452b20")
        put(d, (151, 15), label, 18, "white")
        put(d, (148, (im.height+27)//2), str(h), im.height-30, "#251c18")
        d.line((27, 6, 27, im.height-6), "#251c18", 6)
        for y, dy in ((3, 1), (im.height-3, -1)):
            d.polygon([(27, y), (8, y+dy*15), (46, y+dy*15)], "#251c18")
        result["height"+str(h)] = im
    im = Image.new("RGBA", (32, 256), COLOURS["orange"])
    d = ImageDraw.Draw(im)
    d.line((16, 4, 16, 252), "black", 4)
    for y, dy in ((1, 1), (254, -1)):
        d.polygon([(16, y), (2, y+dy*22), (30, y+dy*22)], "black")
    result["arrow"] = im
    im = Image.new("RGBA", (64, 64), "#282621")
    for x in (-32, 0, 32, 64):
        ImageDraw.Draw(im).line((x, 0, x-32, 64), "#ffba1e", 14)
    result["hazard"] = im
    # Azimuthal cloud layer on the inside of the compiler's sky dome.
    rng = np.random.default_rng(154)
    noise = np.zeros((1024, 1024))
    for i in range(5):
        a = rng.standard_normal((8<<i, 8<<i)).astype("f")
        noise += np.asarray(Image.fromarray(a).resize((1024, 1024), Image.Resampling.BICUBIC))*.6**i
    r = np.minimum(1, np.hypot(*np.mgrid[-512:512, -512:512])/512)
    cloud = np.clip(noise*.36+.34, 0, .9)*(1-r**8)
    rgb = (np.array([76, 132, 187])+r[..., None]**2*[106, 65, 23])
    rgb += cloud[..., None]*(235-rgb)
    result["sky"] = Image.fromarray(rgb.astype("uint8")).convert("RGBA")
    return result


class Scene:
    """One convex solid description drives both the DCC mesh and Valve 220 planes."""
    def __init__(self, images):
        self.images = images
        self.zone = ""
        self.solids = []
        self.lights = []
        self.actors = {}
        self.active = None

    @contextmanager
    def actor(self, kind, origin, **options):
        """Keep the proxy in the GLB, leaving the corresponding BSP volume clear."""
        index = sum(a["kind"] == kind for a in self.actors.values())
        self.active = f"gen_{kind}_{index}"
        self.actors[self.active] = dict(kind=kind, origin=origin, **options)
        self.leaf = 0
        try:
            yield
        finally:
            self.active = None

    def light(self, x, y, z):
        self.lights.append(entity("light", origin=f"{x} {y} {z}", _light="196 220 255 140"))

    def box(self, x, y, z, X, Y, Z, mat):
        self.slope(x, y, z, X, Y, Z, Z, mat)

    def slope(self, x, y, z, X, Y, h, H, mat, along_x=False):
        assert x < X and y < Y and z <= min(h, H) and z < max(h, H)
        xy = [(x, y), (X, y), (X, Y), (x, Y)]
        heights = [h, H, H, h] if along_x else [h, h, H, H]
        self.loft([(a, b, z) for a, b in xy], [(*p, t) for p, t in zip(xy, heights)], mat)

    def ring(self, x, y, z, r, Z, R, mat, sides=24):
        def points(height, radius):
            return [(x+radius*np.cos(t), y+radius*np.sin(t), height)
                    for t in np.arange(sides)*(np.pi*2/sides)]
        self.loft(points(z, r), points(Z, 0 if R<.001 else R), mat)

    def loft(self, bottom, top, mat):
        faces = [bottom[::-1], top]
        for i in range(len(top)):
            faces.append([bottom[i-1], bottom[i], top[i], top[i-1]])
        faces = [list(dict.fromkeys(f)) for f in faces]
        group = f"{self.active}_{self.leaf}" if self.active else self.zone
        self.solids.append((group, mat, [np.array(f, float) for f in faces if len(f)>=3]))

    def axes(self, face, mat):
        n = np.cross(face[1]-face[0], face[2]-face[0])
        axis = np.argmax(abs(n))
        u, v = np.eye(3)[[(1, 2), (0, 2), (0, 1)][axis], :]
        if axis != 2:
            u *= np.sign(n[axis]) * (1 if axis == 0 else -1)
        v *= -1
        uv = np.array([u, v])
        if mat in COLOURS or mat == "hazard":
            return np.column_stack((uv/(32 if mat=="hazard" else 256), [0, 0]))
        lo = (face@uv.T).min(axis=0)
        span = np.ptp(face@uv.T, axis=0)
        return np.column_stack((uv, -lo))/span[:, None]

    def export(self, out):
        meshes = defaultdict(lambda: ([], [], []))
        brushes = []
        for zone, mat, faces in self.solids:
            lines = []
            xyz, uv, tris = meshes[zone, mat]
            for face in faces:
                axes = self.axes(face, mat)
                # Zero-area or non-planar surfaces are invalid in both formats.
                n = np.cross(face[1]-face[0], face[2]-face[0])
                assert np.linalg.norm(n)>0 and np.max(abs((face-face[0])@n))<.001
                for i in range(2, len(face)):
                    tris.append((len(xyz), len(xyz)+i-1, len(xyz)+i))
                xyz.extend(face)
                uv.extend(face@axes[:, :3].T+axes[:, 3])
                points = " ".join("( %.6f %.6f %.6f )" % tuple(p) for p in face[[0, 2, 1]])
                vectors = " ".join("[ %.8g %.8g %.8g %.8g ]" % tuple(a)
                                   for a in axes*np.array(self.images[mat].size)[:, None])
                lines.append(f"{points} {PREFIX}{mat} {vectors} 0 1 1")
            if not zone.startswith("gen_"):
                brushes.append("// "+zone+"\n{\n"+"\n".join(lines)+"\n}")
        model = trimesh.Scene()
        materials = {k: trimesh.visual.material.PBRMaterial(name=k, baseColorTexture=v,
                     metallicFactor=0, roughnessFactor=.87) for k, v in self.images.items()}
        for (zone, mat), (xyz, uv, tris) in meshes.items():
            # glTF is Y-up, in metres. trimesh flips texture V on export.
            verts = np.array(xyz)[:, [0, 2, 1]]*[.0254, .0254, -.0254]
            vis = trimesh.visual.TextureVisuals(uv=np.array(uv)*[1, -1]+[0, 1], material=materials[mat])
            mesh = trimesh.Trimesh(verts, tris, visual=vis, process=False)
            name = zone+" - "+mat
            model.add_geometry(mesh, node_name=name, geom_name=name, parent_node_name=zone)
        for zone in sorted({key[0] for key in meshes}):
            model.graph.update(frame_to=zone, frame_from=model.graph.base_frame, matrix=np.eye(4))
        model.export(out/(LEVEL+".glb"), include_normals=True)
        (out/"actors.json").write_text(json.dumps(self.actors, indent=2))
        return brushes


def write_map(out, scene, brushes):
    brushes += sky_dome(PREFIX+"sky", "", centre=(-512, 1024), radius=6200, base=-512,
                        height=3900, floor=False)
    # A closed sky shell and a player clip lid, separate from the visible model.
    from build_source_ports import valve_box
    clip_top = 1536  # A pad launch alone reaches Z 890 before the air jump.
    for low, high, mat in (((-6848, -5312, -640), (5824, 7360, 3584), "shell"),
                           ((-3904, -2048, -192), (2624, 4864, clip_top), "clip")):
        for axis in range(3):
            for side in (0, 1):
                a, b = list(low), list(high)
                if side:
                    a[axis] = b[axis]
                    b[axis] += 32
                else:
                    b[axis] = a[axis]
                    a[axis] -= 32
                brushes.append(valve_box(a, b, PREFIX+mat))
    # Close the lower perimeter above its parapets as well.
    for x0, y0, x1, y1 in ((-544,-2048,-512,-1024), (-3904,-1056,-544,-1024),
                           (1024,-2048,1056,-736), (1024,-736,2624,-704),
                           (-3904,2880,0,2912), (-32,2880,0,3296),
                           (0,3296,320,3328), (576,3296,2624,3328),
                           (288,3296,320,4192), (576,3296,608,4192),
                           (-384,4160,320,4192), (576,4160,1472,4192),
                           (-384,4192,-352,4864), (1440,4192,1472,4864)):
        brushes.append(valve_box((x0, y0, 160), (x1, y1, clip_top), PREFIX+"clip"))
    ents = [entity("worldspawn", "\n".join(brushes), mapversion=220, _remap_luxelsize=16,
                   _viewportals=1, _vis_detail=32, _skysamples=64, _bouncescale=.35, _meshcluster=2048),
            entity("light_environment", origin="640 512 896", angles="52 135 0", pitch="-52",
                   _light="255 246 235 440", _ambient="215 231 255 155",
                   lightEnvironmentIndex="*0", shadows="1"), *scene.lights]
    for team, x, y, yaw in SPAWNS:
        for cls in ("info_player_start", "info_spawnpoint_human", "info_spawnpoint_human_start"):
            ents.append(entity(cls, origin=f"{x} {y} 8", angles=f"0 {yaw} 0", teamnum=team))
    for x, y in ((512, 768), (320, -768), (1600, 2600), (-1792, 512)):
        ents.append(entity("env_cubemap", origin=f"{x} {y} 88"))
    path = out/(LEVEL+".map")
    path.write_text("\n".join(ents)+"\n")
    return path


def assets(out, images):
    root = out/"assets"
    folder = root/"textures"/PREFIX
    folder.mkdir(parents=True)
    for name, colour in (("clip", "#cc4764"), ("shell", "#7abdde")):
        Image.new("RGBA", (16, 16), colour).save(folder/(name+".png"))
    shaders = []
    for name, im in images.items():
        im.save(folder/(name+".png"))
        flags = " $compileflag trans\n $contentflag nonsolid\n" if name == "sky" else ""
        shaders.append(f"textures/{PREFIX}{name}\n{{\n $shadertype LitBumpGeneric\n{flags}}}\n")
    shaders.extend([f"textures/{PREFIX}clip\n{{\n $compileflag nodraw\n $contentflag playerclip\n}}\n",
                    f"textures/{PREFIX}shell\n{{\n $compileflag sky\n}}\n"])
    (root/"shaders").mkdir()
    (root/"shaders/genesis.shader").write_text("\n".join(shaders))


def material_pack(out, images, native, repak):
    root = out/"native"
    files = []
    templates = {name: native.material(asset) for asset, name in native.materials()
                 if name.removesuffix("_colpass") in ("world/dev/dev_gray_512", "tools/toolsblack")}
    for name, im in images.items():
        tex = "texture/mrvn_genesis/"+name+".rpak"
        levels = []
        mip = im
        while True:
            levels.append((*mip.size, mip.tobytes()))
            if mip.size == (1, 1):
                break
            mip = mip.resize(tuple(max(1, d//2) for d in mip.size), Image.Resampling.BOX)
        write_dds((root/tex).with_suffix(".dds"), levels, True)
        files.append(dict(_type="txtr", _path=tex, **{"$disableStreaming": True}))
        base = "tools/toolsblack" if name=="sky" else "world/dev/dev_gray_512"
        dest = "material/"+PREFIX+name
        for part in ("_colpass", ""):
            spec, uber = copy.deepcopy(templates[base+part])
            spec.update(name=PREFIX+name+part, width=im.width, height=im.height)
            spec["$textures"]["0"] = tex
            spec["$colpassMaterial"] = "0x0" if part else dest+"_colpass_wldc.rpak"
            path = dest+part+"_wldc.rpak"
            (root/path).parent.mkdir(exist_ok=True, parents=True)
            (root/path).with_suffix(".json").write_text(json.dumps(spec, indent=2))
            (root/path).with_suffix(".uber").write_bytes(uber)
            files.append(dict(_type="matl", _path=path))
    build = out/"build-rpak.json"
    build.write_text(json.dumps(dict(version=8, name=LEVEL, assetsDir=str(root),
                     outputDir=str(out/"paks"), keepDevOnly=True, compressLevel=0,
                     hasDynamicLibrary=False, files=files), indent=2))
    with (out/"repak.log").open("wb") as log:
        subprocess.run([repak.resolve(), build], cwd=out, stdout=log, stderr=subprocess.STDOUT, check=True)
    pak = out/"paks"/(LEVEL+".rpak")
    missing = {PREFIX+n for n in images}-{n for _, n in ApexRPak(pak).materials()}
    if missing:
        raise ValueError(missing)
    return pak


def gameplay(actors, template=None):
    lines = []
    for name, actor in actors.items():
        kind = actor["kind"]
        origin = "<%s,%s,%s>" % tuple(actor["origin"])
        args = [f'"{name}"', origin]
        if kind == "door":
            args.extend(str(actor[k]).lower() for k in ("double", "opened"))
        elif kind == "loot":
            args.append(json.dumps(actor["ref"]))
        elif kind == "zip":
            args.append("<%s,%s,%s>" % tuple(actor["end"]))
        elif "yaw" in actor:
            args.append(str(actor["yaw"]))
        lines.append(f'    thread Genesis_{kind}( {", ".join(args)} )')
    if template is None:
        template = Path(__file__).with_name("genesis_range.nut").read_text()
    if template.count("// GENESIS_PLACEMENTS") != 1:
        raise ValueError("Missing or duplicate Genesis placement hook")
    return template.replace("// GENESIS_PLACEMENTS", "\n".join(lines))


def package(out, bsp, pak):
    target = out/"package"
    manifest = stage_r5_map.build_package(bsp, target, LEVEL,
        ("mp_rr_canyonlands_mu1", "mp_rr_desertlands_64k_x_64k", *stage_r5_map.DEFAULT_PAKS))
    script = target/"platform/scripts/vscripts/mp/levels"/f"_{LEVEL}.nut"
    base = script.read_text()
    hook = "    thread MRVN_KeepPlayersInBounds()"
    if base.count(hook) != 1:
        raise ValueError("Unknown stage_r5_map init block")
    script.write_text(base.replace(hook, hook+"\n    thread Genesis_Start()")+"\n"+
                      gameplay(json.loads((out/"actors.json").read_text())))
    dest = target/"paks/Win64"/pak.name
    dest.parent.mkdir(parents=True)
    shutil.copyfile(pak, dest)
    manifest["files"].append(dest.relative_to(target).as_posix())
    (target/"package.json").write_text(json.dumps(manifest, indent=2))
    settings = target/"platform/scripts/levels/settings"/(LEVEL+".kv")
    settings.write_text(settings.read_text().replace('\n}\n','\n "StreamDB" "mp_rr_desertlands_64k_x_64k"\n}\n'))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--font", default="arialbd.ttf")
    for flag in ("remap", "repak", "apex-rpak", "navmesh-tools"):
        parser.add_argument("--"+flag, type=Path)
    args = parser.parse_args()
    out = args.output.resolve()
    out.mkdir(parents=True)
    scene = Scene(textures(args.font))
    course(scene)
    brushes = scene.export(out)
    print(len(brushes), "solids", flush=True)
    path = write_map(out, scene, brushes)
    assets(out, scene.images)
    if not args.remap:
        return
    with (out/"compile.log").open("wb") as log:
        subprocess.run([args.remap.resolve(), "-game", "apexlegends", "-fs_basepath", out, "-bsp", path],
                       stdout=log, stderr=subprocess.STDOUT, check=True)
    bsp = path.with_suffix(".bsp")
    inv = inspect(bsp)
    pages = inv["lumps"][83]["length"]//8
    print(pages, "lightmap pages", flush=True)
    if inv["issues"] or pages>32:
        raise ValueError((inv["issues"], pages))
    if args.navmesh_tools:
        inv["nav"] = build_navmesh.build(bsp, args.navmesh_tools, out/"navmesh")
    (out/"inventory.json").write_text(json.dumps(inv, indent=2))
    if args.repak and args.apex_rpak:
        package(out, bsp, material_pack(out, scene.images, ApexRPak(args.apex_rpak), args.repak))


if __name__ == "__main__":
    main()
