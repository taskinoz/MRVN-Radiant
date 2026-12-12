"""TF1 AIN flight bits: where dropships, titans and drop pods can arrive.

Copyright (C) 2026 MRVN-Radiant contributors. GPL-2.0-or-later.
Original implementation of the rules in TFO's `_flightpath_shared.nut`,
`_flightpath_shared_utility.nut`, `mp/_goblin_dropship.nut`, `mp/_titan_hotdrop.nut`,
`mp/_replacement_titans_drop.nut` and `mp/_zipline.nut`, which the game runs after
it builds a graph (CodeCallback_AINFileBuilt). Each analysis owns 8 bits of a node's
64 script bits, one per 45-degree yaw, least significant bit first; the game reads
them with GetNodeScriptData_Boolean to pick drop spots.

The scripts measure the dropship, titan and drop pod animations. Those numbers come
from a profile captured from the user's own install (tf1_flight_profile.py); the
rest (hull sizes, masks, distances) are the scripts' constants. Native node queries
were read from TFO's server_local.dll: GetNeighborNodes walks links breadth first (any
hull from the start node, the asked hull after), GetNearestNodeToPos is the nearest node
in 3D behind a cache of its last answers. Spectre nodes (node flag 0x2000000) are
skipped as the dropship scripts skip IsSpectreNode. Compared with TFO's rebuild of
retail mp_boneyard and mp_airbase, every sampled dropship bit but one matches.
"""
import collections
import math

DROPSHIP = 'models/vehicle/goblin_dropship/goblin_dropship.mdl'
ATLAS = 'models/titans/atlas/atlas_titan.mdl'
DROPPOD = 'models/vehicle/droppod_fireteam/droppod_fireteam.mdl'
ZIPLINE_IDLE = 'pt_zipline_slide_idle'
STEPS, YAW_STEP = 8, 45.0
HULL_HUMAN, HULL_TITAN = 0, 4
OPTIMAL_ZIPNODE_DIST_SQRD = 16384.0
SAFE_TITANFALL_DISTANCE, SAFE_TITANFALL_DISTANCE_CTF = 125.0, 270.0
WORLD_LIMIT = 16000.0
NEAREST_BOX, NEAREST_REUSE, NEAREST_KEPT = 720.0, 24.0, 32
# Masks the scripts name (contents bits that only entities carry do not matter here).
NPCWORLDSTATIC = 0x2000B
SPECTRE_NODE = 0x2000000
EDGE_MASK = 0x220400B | 0x201400B | 0x200400B | 0x202400B   # titan, player, solid and NPC solid
SOLDIER = ((-16.0, -16.0, 0.0), (16.0, 16.0, 72.0))
# Without a captured profile: the titan and drop pod analyses from the scripts'
# constants (bounds, masks, the titan's settings hull). The titan's impact offset
# is animation data, so it is taken as zero; dropships need the profile.
DEFAULT_PROFILE = {
    'indices': {f'{ATLAS} at_hotdrop_drop_2knee_turbo': 2, f'{DROPPOD} pod_testpath': 3},
    'analyses': {
        f'{ATLAS} at_hotdrop_drop_2knee_turbo': {'model': ATLAS, 'anim': 'at_hotdrop_drop_2knee_turbo', 'hull': 4,
                                                 'iterator': 1, 'mask': 0x20400B, 'mins': [-65, -65, 0], 'maxs': [65, 65, 240]},
        f'{DROPPOD} pod_testpath': {'model': DROPPOD, 'anim': 'pod_testpath', 'hull': 4, 'iterator': 1,
                                    'mask': 0x22000B, 'mins': [-64, -64, 0], 'maxs': [64, 64, 97.331]}},
    'titan': {'0': {'offset': [0.0, 0.0, 0.0], 'mins': [-60, -60, 0], 'maxs': [60, 60, 235], 'mask': 0x20400B}},
    'callin': {}}


def add(a, b):
    return tuple(a[k] + b[k] for k in range(3))


def sub(a, b):
    return tuple(a[k] - b[k] for k in range(3))


def scale(a, f):
    return tuple(x * f for x in a)


def dot(a, b):
    return sum(a[k] * b[k] for k in range(3))


def norm(a):
    length = math.sqrt(dot(a, a))
    return scale(a, 1.0 / length) if length > 0 else a


def matrix(angles):
    """Source AngleMatrix as rows; columns are forward, left, up."""
    p, y, r = (math.radians(v) for v in angles)
    sp, cp, sy, cy, sr, cr = math.sin(p), math.cos(p), math.sin(y), math.cos(y), math.sin(r), math.cos(r)
    return ((cp * cy, sr * sp * cy - cr * sy, cr * sp * cy + sr * sy),
            (cp * sy, sr * sp * sy + cr * cy, cr * sp * sy - sr * cy),
            (-sp, sr * cp, cr * cp))


def forward_right(angles):
    m = matrix(angles)
    return tuple(m[r][0] for r in range(3)), tuple(-m[r][1] for r in range(3))


def compose(a, b):
    """Vector.AnglesCompose: the rotation of B applied in A's frame."""
    ma, mb = matrix(a), matrix(b)
    m = [[sum(ma[i][k] * mb[k][j] for k in range(3)) for j in range(3)] for i in range(3)]
    fwd, left, up = (m[0][0], m[1][0], m[2][0]), (m[0][1], m[1][1], m[2][1]), (m[0][2], m[1][2], m[2][2])
    xy = math.hypot(fwd[0], fwd[1])
    if xy > 0.001:
        return (math.degrees(math.atan2(-fwd[2], xy)), math.degrees(math.atan2(fwd[1], fwd[0])),
                math.degrees(math.atan2(left[2], up[2])))
    return math.degrees(math.atan2(-fwd[2], xy)), math.degrees(math.atan2(-left[0], left[1])), 0.0


def from_point(point, world, fwd, right):
    """GetOriginFromPoint: an animation point placed at WORLD facing FWD."""
    x, y, z = point['origin']
    return add(add(add(world, scale(fwd, x)), scale(right, -y)), (0.0, 0.0, z))


class Analysis:
    """Everything the analyses need about one graph."""

    def __init__(self, nodes, links, world, ents, profile):
        self.world, self.profile = world, profile or DEFAULT_PROFILE
        self.nodes = nodes
        self.nearest_cache = collections.deque(maxlen=NEAREST_KEPT)
        self.pos = [[add(n['origin'], (0.0, 0.0, n['offsets'][h])) for h in range(5)] for n in nodes]
        self.adjacent = [[] for _ in nodes]
        for i, j, hulls in links:
            self.adjacent[i].append((j, hulls))
            self.adjacent[j].append((i, hulls))
        for row in self.adjacent:
            row.sort()
        self.hardpoints = [sub(e['origin'], (0.0, 0.0, 100.0)) for e in ents if e['classname'] == 'info_hardpoint']
        self.flag_spawns = [e['origin'] for e in ents if e['classname'] == 'info_spawnpoint_flag']
        soldier = (profile or {}).get('soldier')
        self.soldier = (tuple(soldier['mins']), tuple(soldier['maxs'])) if soldier else SOLDIER

    # Native queries -------------------------------------------------------
    def nearest_node(self, pos):
        """GetNearestNodeToPos (TFO server_local.dll 0x676300): the node whose origin is
        nearest in 3D, within NEAREST_BOX on every axis, leaving out nodes without a cluster.

        The engine first looks in a cache of its last 32 answers, newest first, and
        reuses the one for any position within NEAREST_REUSE units, so the result
        depends on the queries before it. Entries last 120 s, longer than 32 take."""
        for where, index in self.nearest_cache:
            if math.dist(pos, where) < NEAREST_REUSE:
                return index
        best, index = None, -1
        for i, node in enumerate(self.nodes):
            o = node['origin']
            if any(abs(pos[k] - o[k]) > NEAREST_BOX for k in range(3)) or node.get('cluster', 0) == -1:
                continue
            d = math.dist(pos, o)
            if best is None or d < best:
                best, index = d, i
        self.nearest_cache.appendleft((pos, index))
        return index

    def neighbour_nodes(self, start, count=20, hull=HULL_HUMAN):
        """GetNeighborNodes (TFO server_local.dll 0x676790): breadth first, at most
        COUNT nodes with the start node itself as the first. Every link of the start
        node counts; after that only links with bit 0 for HULL (not traverses, 32/64)."""
        out, seen = [start], {start}
        for i in out:
            for j, hulls in self.adjacent[i]:
                if len(out) >= count:
                    return out
                if j not in seen and (i == start or hulls[hull] & 1):
                    seen.add(j)
                    out.append(j)
        return out

    # Shared tests ---------------------------------------------------------
    def near_blocker(self, origin):
        return (any(math.dist(h, origin) < SAFE_TITANFALL_DISTANCE for h in self.hardpoints) or
                any(math.dist(f, origin) < SAFE_TITANFALL_DISTANCE_CTF for f in self.flag_spawns))

    def drop_point_clear(self, start, mins, maxs, mask):
        """TitanTestDropPoint: room to fall 8000 units, or the sky."""
        end = add(start, (0.0, 0.0, 8000.0))
        result = self.world.trace(start, end, mins, maxs, mask)
        if result['start_solid']:
            return False
        if result['fraction'] < 1.0 and not result['hit_sky'] and math.dist(result['end'], end) > 16:
            return False
        return True

    def hull_drop_point(self, base, mins, maxs, mask, cap):
        """HullTraceDropPoint: drop the hull from 1000 above to the ground near BASE."""
        result = self.world.trace(add(base, (0.0, 0.0, 1000.0)), add(base, (0.0, 0.0, -512.0)), mins, maxs, mask)
        if result['all_solid'] or result['start_solid'] or result['hit_sky']:
            return None
        if result['fraction'] in (0.0, 1.0) or abs(result['end'][2] - base[2]) > cap:
            return None
        return result['end']

    def edges_flat(self, point):
        """EdgeTraceDropPoint: ground within 48 units at four corners 64 out, 96 in total.
        The script's abs() is Squirrel's integer abs: each difference is truncated."""
        total = 0
        for dx, dy in ((64, 64), (-64, 64), (64, -64), (-64, -64)):
            start = add(point, (dx, dy, 64.0))
            result = self.world.trace(start, add(point, (dx, dy, -64.0)), mask=EDGE_MASK)
            dif = abs(int(result['end'][2] - point[2]))
            total += dif
            if dif > 48:
                return False
        return total <= 96

    # Analyses ---------------------------------------------------------------
    def drop_pod(self, analysis, base, yaw):
        mins, maxs, mask = tuple(analysis['mins']), tuple(analysis['maxs']), analysis['mask']
        origin = self.hull_drop_point(base, mins, maxs, mask, 20) or base   # TitanHulldropSpawnpoint prep
        if self.near_blocker(origin):
            return False
        return self.drop_point_clear(origin, mins, maxs, mask) and self.edges_flat(origin)

    def titan(self, analysis, base, yaw):
        if self.near_blocker(base):
            return False
        mins, maxs, mask = tuple(analysis['mins']), tuple(analysis['maxs']), analysis['mask']
        titan = self.profile['titan']['0']
        tmins, tmaxs, tmask = tuple(titan['mins']), tuple(titan['maxs']), titan['mask']
        ox, oy, oz = titan['offset']
        c, s = math.cos(math.radians(yaw)), math.sin(math.radians(yaw))
        impact = add(base, (ox * c - oy * s, ox * s + oy * c, oz))
        # ModifyOriginForDrop: settle the titan where the impact frame meets the ground.
        result = self.world.trace(add(impact, (0.0, 0.0, 20.0)), add(impact, (0.0, 0.0, -20.0)), tmins, tmaxs, tmask)
        origin = (base[0], base[1], base[2] + result['end'][2] - impact[2] + 3.0)
        if not self.drop_point_clear(origin, mins, maxs, mask):
            return False
        if self.world.trace(origin, origin, tmins, tmaxs, tmask)['fraction'] < 1.0:   # TitanCanStand
            return False
        if self.hull_drop_point(origin, mins, maxs, mask, 20) is None:
            return False
        return self.edges_flat(origin)

    def legal_flight(self, analysis, origin, fwd, right):
        points = [from_point(p, origin, fwd, right) for p in analysis['points']]
        mins, maxs, mask = tuple(analysis['mins']), tuple(analysis['maxs']), analysis['mask']
        for a, b in zip(points, points[1:]):
            result = self.world.trace(a, b, mins, maxs, mask)
            if result['fraction'] < 1.0 and not result['hit_sky'] and math.dist(result['end'], points[-1]) > 16:
                return False
        return True

    def deploy_nodes(self, deploy_origin, deploy_angles):
        fwd, _ = forward_right(deploy_angles)
        result = self.world.trace(deploy_origin, add(deploy_origin, scale(fwd, 3000.0)), mask=NPCWORLDSTATIC)
        if result['fraction'] >= 1.0:
            return None
        node = self.nearest_node(result['end'])
        if node == -1 or self.spectre(node):
            return None
        return {n: {'origin': self.pos[n][HULL_HUMAN], 'node': n}
                for n in self.neighbour_nodes(node) if not self.spectre(n)}

    def spectre(self, node):
        # mp/_goblin_dropship.nut skips IsSpectreNode nodes: spawnflag 0x100000 in the
        # map, node flag 0x2000000 in the graph (build_tf1_ain.NODE_SPECTRE).
        return bool(self.nodes[node].get('flags', 0) & SPECTRE_NODE)

    def hook_origin(self, origin, node_origin, attach_origin):
        drop = sub(node_origin, origin)
        distance = math.sqrt(dot(drop, drop))
        drop = norm(drop)
        end = add(attach_origin, scale(drop, distance + 1500.0))
        result = self.world.trace(attach_origin, end, mask=NPCWORLDSTATIC)
        if result['fraction'] == 1.0 or math.dist(result['end'], attach_origin) < 300:
            return None
        return result['end']

    def best_node(self, attach, candidates, origin, deploy_forward, fwd, right, angles, centre=None):
        for node in candidates:
            node['dot'] = dot(node['vec'], deploy_forward)
        if not candidates:
            return None
        attach_origin = from_point(attach, origin, fwd, right)
        attach_fwd, attach_right = forward_right(compose(angles, attach['angles']))
        offset_origin = from_point(self.zipline_offset, attach_origin, attach_fwd, attach_right)
        passed = []
        for node in sorted(candidates, key=lambda n: -n['dot']):
            if node['dot'] < 0.3:
                return None
            if self.world.trace(offset_origin, node['origin'], *self.soldier, mask=NPCWORLDSTATIC)['fraction'] < 1.0:
                continue
            if self.hook_origin(offset_origin, node['origin'], attach_origin) is None:
                continue
            if centre is None:
                return node
            node['rating'] = abs(OPTIMAL_ZIPNODE_DIST_SQRD - math.dist(centre['origin'], node['origin']) ** 2)
            passed.append(node)
        if centre is not None and passed:
            return min(passed, key=lambda n: n['rating'])
        return None

    def side_nodes(self, table, side, analysis, origin, fwd, right, angles, deploy_origin, deploy_angles):
        deploy_forward, deploy_right = forward_right(deploy_angles)
        right_forward = norm(add(scale(deploy_forward, 0.8), scale(deploy_right, -0.2)))
        left_forward = norm(add(scale(deploy_forward, 0.8), scale(deploy_right, 0.2)))
        attach = analysis['attach'][side]

        def aim(nodes, direction=None):
            for node in nodes:
                target = add(node['origin'], scale(direction, 50.0)) if direction else node['origin']
                node['vec'] = norm(sub(target, deploy_origin))

        def culled(direction):
            return [t for t in table.values() if dot(t['vec'], direction) >= 0.0]
        nodes = list(table.values())
        aim(nodes)
        centre = self.best_node(attach[2], nodes, origin, deploy_forward, fwd, right, angles)
        if not centre:
            return False
        del table[centre['node']]
        left_dir = scale(deploy_right, -1.0)
        nodes = culled(left_dir)
        aim(nodes, left_dir)
        left = self.best_node(attach[1], nodes, origin, right_forward, fwd, right, angles, centre)
        if not left:
            return False
        del table[left['node']]
        nodes = culled(deploy_right)
        aim(nodes, deploy_right)
        return self.best_node(attach[0], nodes, origin, left_forward, fwd, right, angles, centre) is not None

    def dropship(self, analysis, origin, yaw):
        angles = (0.0, yaw, 0.0)
        fwd, right = forward_right(angles)
        start = from_point(analysis['points'][0], origin, fwd, right)
        if any(abs(v) > WORLD_LIMIT for v in start):
            return False
        if not self.legal_flight(analysis, origin, fwd, right):
            return False
        deploy = analysis['preview']
        deploy_origin = from_point(deploy, origin, fwd, right)
        flat = (0.0, compose(angles, deploy['angles'])[1], 0.0)
        for side, turn in (('right', -90.0), ('left', 90.0)):
            side_angles = compose(compose(flat, (0.0, turn, 0.0)), (50.0, 0.0, 0.0))
            table = self.deploy_nodes(deploy_origin, side_angles)
            if not table or not self.side_nodes(table, side, analysis, origin, fwd, right, angles,
                                                deploy_origin, side_angles):
                return False
        return True

    def run(self):
        """Per node, the 64 script bits; and per analysis the number of bits set."""
        bits = [0] * len(self.nodes)
        counts = {}
        profile = self.profile
        tests = {DROPSHIP: self.dropship, ATLAS: self.titan, DROPPOD: self.drop_pod}
        zipline = [a for a in profile['analyses'].values() if a['anim'] == ZIPLINE_IDLE]
        self.zipline_offset = zipline[0]['preview'] if zipline else None
        for key, index in sorted(profile['indices'].items(), key=lambda item: item[1]):
            analysis = profile['analyses'][key]
            test = tests.get(analysis['model'])
            if test is None or (test == self.dropship and self.zipline_offset is None):
                continue
            hull, step = analysis['hull'], analysis['iterator'] or 1
            lift = (0.0, 0.0, profile.get('callin', {}).get(analysis['model'], 0.0))
            count = 0
            for i in range(0, len(self.nodes), step):
                origin = add(self.pos[i][hull], lift)
                if test == self.drop_pod:        # the pod test ignores yaw
                    hits = list(range(STEPS)) if test(analysis, origin, 0.0) else []
                else:
                    hits = [p for p in range(STEPS) if test(analysis, origin, p * YAW_STEP)]
                for p in hits:
                    bits[i] |= 1 << (index * STEPS + p)
                count += len(hits)
            counts[key] = count
        return bits, counts
