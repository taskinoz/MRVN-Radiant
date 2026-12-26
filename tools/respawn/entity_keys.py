#!/usr/bin/env python3
"""What entity keys and spawnflags mean, for the editor's retail_entities.ent files.

Each line of _KEYS is `key[, key...]: meaning`. Prefixes say how well it is known:
  (none)  the game reads it: a key field of Titanfall 2's server.dll, a string in a
          game binary, or a script that uses it;
  ~       the same, but the meaning is inferred from the name and retail values;
  !       found in no game binary or script that was checked: input for Respawn's own
          editor or compiler, or a leftover. It changes nothing in game unless the
          text says that remap reads it.
Scripts also build some names, such as "gamemode_" + mode. A trailing * matches any suffix. `class/key` overrides one class.

  python entity_keys.py FILE.ent...    describe the keys of generated files again

Copyright (C) 2026 MRVN-Radiant contributors. GPL-2.0-or-later.
"""
import re
import sys
from pathlib import Path
from xml.sax.saxutils import escape

_KEYS = """
angles: Direction as pitch, yaw, roll in degrees.
targetname: Name that other entities and scripts use to find this one.
target: targetname of the entity this one points at.
model: Model path (.mdl in Titanfall, .rmdl in Apex).
scale: Model size, 1 is normal.
skin: Index of the model's texture set.
spawnflags: Sum of the options below.
script_name: Name level scripts look this entity up by.
script_noteworthy: ~Second label for level scripts.
script_flag: Script flag that turns this entity on and off.
script_radius: Radius in units that scripts use for this point.
script_height: Height in units that scripts use for this zone.
script_goal_radius: How close, in units, soldiers must get to count as there.
script_goal_height: Height range, in units, that goes with script_goal_radius.
script_tweakable: A script may change this light while the game runs. remap reads it.
instance_name: Name of the prefab instance this came from. Scripts group entities by it.
link_guid: This entity's id for script links.
link_to_guid_*: link_guid of an entity this one links to. Scripts follow these links.
spawnclass: !Editor group of the entity (reLight, reEffect, ...).
teamnum, TeamNum, teamnumber: Team: 0 none, 2 IMC, 3 Militia.
name: Always world.

gamemode_at: 0 or empty takes this out of Bounty Hunt.
gamemode_cp: 0 or empty takes this out of Hardpoint.
gamemode_ctf: 0 or empty takes this out of Capture the Flag.
gamemode_exfil: 0 or empty takes this out of Exfiltration.
gamemode_fd: 0 or empty takes this out of Frontier Defense.
gamemode_ffa: 0 or empty takes this out of Free for All.
gamemode_fw: 0 or empty takes this out of Frontier War.
gamemode_lts: 0 or empty takes this out of Last Titan Standing.
gamemode_tdm: 0 or empty takes this out of Attrition and other team deathmatch modes.
gamemode_*: 0 or empty takes this out of the game mode with this short name.
phase_*: ~1 lets this spawn be used in that phase of a staged mode.
mobility_1_easy, mobility_2_normal, mobility_3_hard: !Difficulty of the Gauntlet this belongs to.

_light: Colour and brightness: red green blue (0-255) and strength.
_lightHDR: !Colour for HDR in Valve's compiler; -1 -1 -1 1 means the same as _light.
_lightscaleHDR: !Strength for HDR in Valve's compiler.
_ambient: !Colour and strength of the light from the sky. remap reads it.
ambient_color: !Ambient colour of an older format.
color: Colour, 0-1 or 0-255 per channel depending on the class.
brightness: Extra strength factor.
style: Light pattern index. Every retail map uses 0, and remap writes 0.
pitch: Up and down angle in degrees, down is negative. It wins over the pitch in angles.
_cone: Outer angle of the spot, in degrees from its middle.
_inner_cone: Angle in degrees within which the spot has full strength.
_exponent: Falloff between the inner and the outer cone; 1 is even.
_distance: Range in units, beyond which there is no light.
_fifty_percent_distance: !Distance at which the light has half its strength. remap reads it.
_zero_percent_distance: !Distance at which the light ends. remap reads it.
_half_bright_fraction: ~Distance at half strength as a part of the range, for PBR lights.
_emitter_radius: ~Size of the glowing source, for its highlight.
_pbr_falloff: 1 uses a physical inverse-square falloff instead of the distance keys.
_specular_intensity: Strength of the light's highlight, 0 is none.
realtime: !1 lights the world in real time; 0 bakes it into the lightmap. remap reads it.
realtime_shadows: 1 lets a realtime light cast moving shadows.
shadow: !1 lets the light cast shadows. remap reads it.
shadow_bias: Offset against shadow acne, 0 is the default.
shadow_filter_size: ~Softness of the shadow edge, in texels.
shadow_upres: ~1 uses a larger shadow map.
tweak_light_index: ~Slot of a light that scripts change.
parentBrushModel: Brush model (*N) the light moves with.
lightEnvironmentIndex: Which light environment (*N) a volume uses.
SunSpreadAngle: !Size of the sun in degrees, for softer baked shadows. remap reads it.
sun_highlight_size: !Size of the sun's highlight. remap reads it.
shadows: ~1 lets the sun cast shadows.
lighting_mode, strict_realtime: !Lighting option of Respawn's compiler. Retail has 0.
cloudmask: Texture of the cloud shadows, laid across the map along the sun.
cloudoffset: Top left corner (x y z) of the cloud mask and its width in units.
useNonLocalWorldLights: !Lighting option of Respawn's compiler for brush entities.
bakedSunFraction: !Baked share of the sun on this brush entity, -1 is automatic.
lightingMethod: !How Respawn's compiler lit the prop.
lightingorigin: targetname of an info_lighting whose place is used to light the prop.
luxelsize: !Lightmap texel size in Respawn's compiler. remap uses _remap_luxelsize on worldspawn instead.
lightprobe_voronoi_leafsize: !Light probe density in Respawn's compiler.
vrad_brush_cast_shadows: !1 lets the brush entity cast baked shadows in Valve's compiler.

cubemapID, cubeMapIndex: !Number of the cubemap this volume uses, set by the compiler. remap reads it.
envmap_volume/target: targetname of the env_cubemap that surfaces in this volume use.
target_noRename: !Keeps the editor from renaming the target in a prefab.
mins, maxs: Corners of the box, set by the compiler.

StartDisabled, startdisabled: 1 starts turned off until a script or input turns it on.
StartHintDisabled: 1 starts turned off until a script turns it on.
enabled: 1 starts turned on.
start_active: 1 starts playing when the map loads.
start_delay: Seconds to wait before starting.
stop_delay: !Seconds to wait before stopping.
wait: Seconds before it can fire again, -1 is once.
delete: ~1 removes the vehicle when it gets here.

solid: Collision: 0 none, 2 bounding box, 6 the model's collision.
solidity: Collision: 0 while visible, 1 never, 2 always.
solidbsp: ~1 tests against the brushes instead of a box.
collide_ai: !1 blocks AI, 0 lets it pass. Compiler input.
collide_bullet: !1 blocks bullets. Compiler input.
collide_human: !1 blocks pilots. Compiler input.
collide_sight: !1 blocks line of sight. Compiler input.
collide_titan: !1 blocks Titans. Compiler input.
triangle_collision: !1 collides with triangles instead of brushes. Compiler input.
splitNavmesh: !1 cuts the navmesh at this brush, so that it can open and close. Compiler input.
navMeshUnwalkable_extra_large: !1 keeps Titans off this prop in the navmesh. Compiler input.
invert_exclusion: 1 blocks only the excluded NPC class, instead of all others.
rendermode: How it is drawn: 0 normal, 1 colour, 2 texture, 3 and 9 glow, 4 solid, 5 additive, 10 not at all.
renderamt: Opacity, 0-255.
rendercolor: Colour the model or sprite is multiplied with, 0-255 per channel.
renderfx: Pulse and flicker effect, 0 is none.
fadedist: Distance in units at which it disappears, -1 is automatic and 0 never.
fade_dist: ~Distance in units over which the sound area blends, 0 is off.
disableshadows: 1 casts no shadow.
disablereceiveshadows: !1 takes no shadows, in Valve's engine.
disableshadowsinbake: !1 casts no baked shadow in Respawn's compiler.
disableshadowdepth, shadowdepthnocache, disableflashlight: Flashlight shadow option of Valve's engine.
drawinfastreflection: 1 draws it in fast water reflections.
shadowcastdist: !Distance within which it casts shadows.
AnimateInStaticShadow: ~1 updates its shadow while it animates.
VisibilityFlags: Who sees it: 1 its owner, 2 its team, 4 the enemy team, 7 everyone.
ClientSide: 1 exists only on the client: cheaper, but scripts on the server cannot reach it.
mincpulevel, maxcpulevel, mingpulevel, maxgpulevel, disableX360: !Detail level option of Valve's engine.
onMovingGeo: !Set when it stands on moving geometry.

DefaultAnim: Animation played from the start.
DefaultCycle: Point at which the animation starts, 0-1.
HoldAnimation: 1 stays on the last frame instead of returning to the default animation.
RandomAnimation: 1 plays random idle animations.
MinAnimTime, MaxAnimTime: Shortest and longest time in seconds between random animations.
SuppressAnimSounds: !1 mutes the sounds of its animations.
SetBodyGroup: Body group of the model.
DisableBoneFollowers: 1 makes no collision for moving bones.
PerformanceMode: Pieces when it breaks: 0 normal, 1 none, 2 all.
ExplodeDamage, ExplodeRadius: Damage and radius in units when it breaks, 0 is no explosion.
pressuredelay: Seconds between being triggered and breaking.
health: Damage it takes before it breaks.

physicsmode: Physics: 0 automatic, 1 on the server, 2 on the server without pushing players, 3 on the client.
massScale: Factor on the model's mass, 0 is unchanged.
inertiaScale: Resistance to turning, 1 is normal.
physdamagescale: Factor on damage from impacts.
minhealthdmg: Damage below this is ignored.
nodamageforces: 1 is not pushed by damage.
damagetoenablemotion: Damage that sets it moving if it started frozen.
forcetoenablemotion: Impact force that sets it moving if it started frozen.
Damagetype: Damage it does on impact: 0 blunt, 1 sharp.
allowfunnel: Portal 2 option for its tractor beams.
LinearDamping, AngularDamping: Slows movement and turning, 0 is none.
GravityScale: Factor on gravity, 1 is normal.

effect_name: Name of the particle effect.
in_skybox: 1 draws the effect in the 3D sky.
kill_for_replay: 1 removes the effect during a kill replay.
kill_if_over_limit: ~1 may be dropped when there are too many effects.
playEndCap: 1 plays the effect's ending when it stops.
flag_reverse: !1 plays while script_flag is off, instead of on.
warmup_time: ~Seconds of the effect to simulate before it is first seen.
warmup_and_pause: ~1 simulates warmup_time and then holds still.

soundName: Sound event to play.
soundscape: Name of the sound area.
play_event: ~Ambient sound event to play inside.
environment: ~Reverb setting inside.
floor_occlusion_base, floor_occlusion_incremental: ~How far the first floor in between, and each further one, muffles sound, in percent.
occlusion_adjustment: ~Factor on how much walls muffle the sound, in percent.
polyline_segment_*: ~Two points, relative to the origin. The sound comes from the nearest point on these lines.
requireLOS: 1 works only with a clear line to the player.
radius, Radius: Radius in units.
fadein_duration, fadeout_duration: !Seconds the sound takes to fade in and out.
musicpostfix: !Ending of the level's music event names.

triggerFilterUseNew: 1 uses the filters below instead of the old spawnflags.
triggerFilterPlayer: Players that trigger it, such as all or none.
triggerFilterNpc: NPCs that trigger it, such as all or none.
triggerFilterNpcFlip: ~1 turns the NPC filter around.
triggerFilterNpcOwnedByPlayer: ~NPCs that trigger it by owner; any ignores the owner.
triggerFilterNonCharacter: 1 triggers for props, projectiles and other things.
triggerFilterPhaseShift: any, or nonphaseshift for only what is not in phase shift.
triggerFilterLifeState: any, or alive for only living characters.
triggerFilterPlayerDecoys: 1 triggers for a player's decoys.
triggerFilterPlayerVehicles: ~1 triggers for vehicles.
triggerFilterTeamIMC: 1 triggers for the IMC.
triggerFilterTeamMilitia: 1 triggers for the Militia.
triggerFilterTeamBeast: 1 triggers for wildlife.
triggerFilterTeamNeutral: 1 triggers for neutral characters.
triggerFilterTeamOther: 1 triggers for every other team.
triggerNearbyRadius: ~Units outside the trigger at which it already counts as near.

damage: Damage per second.
damagecap: Most damage per second for damagemodel 1.
damagemodel: 0 the same damage all the time, 1 doubling while inside.
damageSourceName: Cause of death to show, such as fall or burn.
nodmgforce: !1 does not push what it hurts.
slipSpeed, slipAcceleration: ~Sliding speed and acceleration, -1 is the default.
initial_fwd_velocity, initial_vert_velocity: !Forward and upward speed given when the skydive starts.
zone_name: Name of the area, read by scripts.
priority: The higher number wins where two overlap.

fogenable: 1 turns the fog on.
fogcolor: Colour of the fog, 0-255 per channel.
fogcolorstrength: Strength of fogcolor.
fogdircolor: Colour of the fog towards the sun.
fogdircolorstrength: Strength of fogdircolor.
fogdirhalfangle: Angle from the sun, in degrees, at which fogdircolor is halved.
fogangles: Direction of the sun glow in the fog.
use_angles: 1 uses fogangles, 0 the sun's direction.
fogdensity: Factor on how dense the fog is.
fogdistoffset: Units from the camera before the fog starts.
fogztop, fogzbottom: Heights at which the fog has its top and its bottom density.
foghalfdisttop, foghalfdistbottom: Units at which the fog hides half of the view, at the top and the bottom height.
forceontosky: 1 draws the fog over the sky too.
minfadetime: Shortest time in seconds for blending into this fog.
fogstart, fogend, fogmid, fogmaxdensity, fogmiddensity: !Fog setting of an older format.
fogtopz, fogbottomz, fogtopstrength, fogbottomstrength: !Fog setting of an older format.
skyscale: How much smaller the 3D sky is than the world. Retail uses 1000.
sky_camera/scale: How much smaller the 3D sky is than the world.
useworldfog: 1 uses the world's fog in the 3D sky.
vl_color, vl_intensity, vl_scatter, vl_distFalloff, vl_in_shadow_scatter: ~Setting of the volumetric light.
filename: Colour correction file (.raw).
maxweight: Strength of the colour correction, 0-1.
minfalloff, maxfalloff: Distances in units between which the correction fades out, -1 is everywhere.
fadeInDuration, fadeOutDuration: Seconds to fade in and out.
cheapwaterstartdistance, cheapwaterenddistance: Distances in units between which water changes to its simple form.
minwind, maxwind: Weakest and strongest normal wind.
mingust, maxgust: Weakest and strongest gust.
mingustdelay, maxgustdelay: Shortest and longest time in seconds between gusts.
gustduration: Seconds a gust lasts.
gustdirchange: Most degrees the wind turns in a gust.

nodeid: Number of the node, unique in the map.
hinttype: Number for what the node is good for, such as a window or a kind of cover.
nodeFOV: Degrees the node looks over, for hints and cover.
MinimumState, MaximumState: Least and most alert state an NPC may use it in: 1 idle, 2 alert, 3 combat.
IgnoreFacing: 0 the NPC must face it, 1 it need not, 2 the hint decides.
TargetNode: nodeid of the node this one leads to, -1 is none.
hotspot: Kind of hint, such as door or window. The scripts know a fixed list.
halfwidth, halfheight: Half the width and height of the window, in units.
right: Direction of the window's right side.
traverseType: How NPCs cross here. The number picks the animation.
UseableBy: !Who may use it. Retail always has 0.
assaulttimeout: Seconds an NPC stays here.
assaulttolerance: Units from the point within which the NPC may fight.
arrivaltolerance: Units from the point at which the NPC has arrived.
allowdiversion: 1 lets the NPC leave to fight.
allowdiversionradius: Units from the point within which it may leave to fight.
clearoncontact: 1 ends the assault when an enemy is met.
faceAssaultPointAngles: 1 turns the NPC to this point's direction.
forcecrouch: 1 makes the NPC crouch here.
nevertimeout: 1 keeps the NPC here until told otherwise.
strict: 1 makes the NPC ignore distractions on the way.
urgent: !1 makes the NPC hurry.
change_navmesh: 1 updates the navmesh while it moves.
startDisconnected: 1 starts with the navmesh cut here.
squadName: ~Squad that NPCs from here join.
aiType: !Kind of AI for this place.
additionalequipment: Weapon the NPC holds.
AccuracyMultiplier: Factor on the NPC's aim.
bodytype, headtype: ~Body and head of the MRVN robot.

MoveSpeed: Speed of what moves along the rope.
Slack: How far the rope hangs, in units.
Type: Kind of rope: 0 rope, 1 semi-rigid, 2 rigid.
Subdiv: How finely the rope is divided, 0-8.
Barbed: 1 draws barbed wire.
Width, width: Thickness in units.
func_wallrun_curve/width: ~Width of the curve.
TextureScale: Units per repeat of the texture.
Collide: 1 lets the rope collide with the world.
Dangling: 1 leaves the far end loose.
Breakable: 1 can be broken.
UseWind: 1 lets the wind move the rope.
RopeMaterial, Material: Material of the rope.
NextKey: targetname of the next point.
PositionInterpolator: Path between points: 0 straight, 1 smooth, 2 rope.
Zipline: 1 makes this a zipline.
ZiplineAutoDetachDistance: Units before the end at which the rider lets go.
ZiplineSagEnable, ZiplineSagHeight: 1 lets the zipline sag, and by how many units.
ZiplineMoveSpeedScale, ZiplineSpeedScale: Factor on the speed of travel.
ZiplineLengthScale: Factor on the length; more than 1 hangs lower.
ZiplineFadeDistance: Units at which the zipline disappears, -1 is the default.
ZiplineVertical: 1 is a vertical zipline.
ZiplineVersion: ~Version of the zipline code to use.
ZiplineDropToBottom: ~1 lets the lower end drop to the floor.
ZiplinePreserveVelocity: 1 keeps the rider's speed when they let go.
ZiplinePushOffInDirectionX: 1 pushes the rider along the zipline's own X direction when they let go.
DetachEndOnSpawn, DetachEndOnUse: 1 lets the lower end loose, at the start or on first use.
_zipline_rest_point_*: Points the zipline runs through, set by the editor.
AllowZiplines: 1 lets ziplines attach to it.
BreakZiplines: 1 breaks ziplines it moves into.

orientationtype: How the vehicle turns here: 0 not at all, 1 along the path, 2 smoothly, 3 to this node's angles.
speed: Speed from here on, 0 is unchanged.
behavior: !What the vehicle does here, such as Delete.
dropoffCount: !How many soldiers leave here.
SendSignal, WaitSignal: Signal the vehicle sends here, or waits for.
objectiveTarget: !Entity the objective marker shows.
instamission, refuel: !Setting of an early Titanfall 1 mode.
SpawnAsPhysicsMover: 1 is moved by physics instead of by the server's movement code.
leveledplaced: 1 is run by the level's mover script, which ignores others.
parent_linked_ents: 1 attaches linked entities, so they move along.
player_collides: 1 is solid for players.
path_speed: Speed along the path, in units per second.
path_wait: Seconds to wait here.
ease_from_node, ease_to_node: 1 speeds up from, or slows down to, this node.
teleport_to_node, teleport: 1 jumps here instead of moving.
perfect_circular_rotation: 1 follows an exact circle.
circular_rotation_time: ~Seconds for a full turn.
num_smooth_points: Points added to smooth the curve, -1 is the default.
tangent_type: How the curve through this node is made.
zero_g_movement: !Movement setting of the mover.
no_parent: !1 does not attach the mover to anything.
sound_start_move, sound_stop_move: Sound when it starts and when it stops.
stop_sound_move_on_stop: 1 ends the moving sound when it stops.
scr_flag_set, scr_flag_clear: Script flag to set, or to clear, here.
MoveToWaypointSpeed: !Speed on the way to a waypoint.
FollowMoverDistance: !Units it stays behind the mover ahead.
original_tank_location: 1 is where the hover tank starts.
rotation_axis: Axis it turns around: pitch, yaw or roll.
rotate_forever_speed: Degrees per second for turning without end, 0 is off.
rotate_to_degrees: Degrees to turn by.
rotate_to_time: Seconds that turn takes.
rotate_to_ease: 1 starts and stops the turn softly.
rotate_to_return_delay: Seconds before turning back, -1 is never.
rotate_to_loop_time: Seconds before it repeats, -1 is never.
use_local_rotation: 1 turns around its own axes instead of the world's.
flag_clear_resets: 1 turns back when the script flag is cleared.

hardpointGroup: !Which hardpoint this is: A, B or C. Northstar's scripts read it.
hardpointName: !Name of the hardpoint.
pushHardpointGroup: !Hardpoint this spawn pushes towards.
triggerTarget: !targetname of the capture trigger. Northstar's scripts read it.
controlTarget: !Entity that the hardpoint controls.
nearTarget: !Assault points near the hardpoint; * matches any ending.
hardpointFrontlineOverride, hardpointFrontlineYaw: !1 uses the given direction for the front line here.
group: Name of the front line group.
spectrepoint, spectreSpawn: !Spectre setting of an early mode.
turretId: !Number that joins this turret to its site. Northstar's scripts read it.
bombSiteLocation: !Number of the bomb site.
powerUpType: !Item that appears here. Northstar's scripts read it.
locationName: !Name of the smoke screen place.
route_name: !Name of the route this node belongs to.
useForRandomSpawns: !1 may be picked for random spawns.
job: Job the MRVN robot does here, such as window.
tempJob: 1 is a job for one time only.
hover: 1 keeps this node in the air instead of dropping it to the floor.
leveled_animation: Animation to play here.
leveled_model: !Model shown in the editor.
height: ~Height in units.
anim: !Animation for the character here.
fxgroup: !Name that groups effects.

deathfield_stages_radius: !Radius of the ring in each stage, in units.
minimap_zoom_scales: !Zoom of the minimap in each stage.
spawn_start_dome: !1 puts a dome over the spawns at the start.

percentage: !Chance in percent that this is used.
probability: !Chance from 0 to 1 that this is used.
zone_class: Name of the loot table.
zone_priority: !The zone with the higher number decides the loot.
limit_height: !1 uses script_height, 0 has no height limit.
inherit: ~Definition this one takes its settings from.
resource_tags: !Tags of the building, for picking resources.
subgroup_radius: !Units within which entries form one group.
indoor_spawn: !1 is inside a building.
only_spawn_in_freelance: !1 exists only in the mode freelance.
starts_in_flight: !1 starts flying.
singleUse: 1 works only once.
requireHoldUse: !1 must be held instead of tapped.
hackRadius: !Units within which things are hacked.
toggleFlagWhenHacked: 1 switches the script flag when hacked.
spawner: ~1 spawns NPCs.

propdata: Break settings.
material: Kind of material: 0 glass.
explosion: Direction of the shards: 0 random, 1 away from the attack.
explodemagnitude: Strength of an explosion when it breaks, 0 is none.
fragility: How easily it cracks.
surfacetype: 0 glass, 1 tile.
error: ~How far from square the pane may be.
gibdir: Direction the pieces fly.
spawnobject: Item left behind, 0 is none.
lowerleft, lowerright, upperleft, upperright: Corners of the pane, set by the compiler.
verts: Points of the wallrun curve, set by the compiler.

HDRColorScale: Factor on the brightness in HDR.
GlowProxySize: Size in units of the area tested to see whether the glow is visible.
framerate: Frames per second of the sprite.
spotlightlength, spotlightwidth: Length and width of the beam, in units.
maxspeed: Fastest turning speed.
axis: End point of the line that ragdolls are pulled to.
force: Strength of the pull, less than 0 pushes away.

skyname: Sky texture. Titanfall 1 shows a black sky without it.
chaptertitle: Title shown when the level starts.
mapversion: !Number of times the map was saved.
world_mins, world_maxs: Corners of the map, set by the compiler.
detailmaterial, detailvbsp: !Grass and detail sprites of Valve's compiler.
maxblobcount: Paint limit of Portal 2.
minpropscreenwidth, maxpropscreenwidth: !Setting of Valve's compiler for hiding small props.
editor_dr*: !Where the editor's camera was.
"""

# bit: name, meaning. The info_target ones are script constants in server.dll, SpectreNode is in
# TFO's node code (build_tf1_ain.py) and the others are in Valve's public code.
_TRIGGER = {0: ("Clients", "Players trigger it."), 1: ("NPCs", "NPCs trigger it."),
            6: ("Everything", "Anything but physics debris triggers it."),
            12: ("NoBots", "Valve's option against bots. Retail sets it on nearly every trigger.")}
_TRANSMIT = {0: ("Transmit", "Clients near it know it."), 1: ("AlwaysTransmit", "Every client knows it, wherever it is.")}
_ROPE = {0: ("AutoResize", "Fits the length to the distance between the ends.")}
_BRUSH = {1: ("IgnoreUse", "A player's use key passes through.")}
FLAGS = {
    "beam_spotlight": {0: ("StartOn", "Starts turned on."), 1: ("NoDynamicLight", "Does not light the surface it hits.")},
    "env_fog_controller": {0: ("Master", "The map's main fog.")},
    "func_brush": _BRUSH, "func_brush_lightweight": _BRUSH,
    "info_node_spectre": {20: ("SpectreNode", "Spectres use this node. Retail always sets it.")},
    "info_target": _TRANSMIT, "info_target_clientside": _TRANSMIT,
    "info_target_fx": _TRANSMIT, "info_target_fx_clientside": _TRANSMIT,
    "keyframe_rope": _ROPE, "move_rope": _ROPE,
    "prop_physics": {0: ("StartAsleep", "Does not move until touched."), 1: ("NoPhysicsDamage", "Impacts do not hurt it."),
                     2: ("Debris", "Does not collide with players or other debris."),
                     3: ("MotionDisabled", "Frozen until something enables it."),
                     8: ("OutputOnUse", "Fires an output when used.")},
}


def class_flags(cls):
    return FLAGS.get(cls) or (_TRIGGER if cls.startswith("trigger_") else {})


# Sizes of the characters that stand at a point, from the games' hulls.
_PILOT, _TITAN = "-16 -16 0 16 16 72", "-60 -60 0 60 60 235"
BOXES = {"info_spawnpoint_human": _PILOT, "info_spawnpoint_human_start": _PILOT, "info_spawnpoint_marvin": _PILOT,
         "info_arenas_spawn_location": _PILOT, "info_spawnpoint_titan": _TITAN, "info_replacement_titan_spawn": _TITAN}
for _name in ("", "_cover_crouch", "_cover_left", "_cover_right", "_cover_stand", "_safe_hint", "_spectre"):
    BOXES["info_node" + _name] = "-13 -13 0 13 13 72"


# Marker shapes written by build_editor_models.py.
_FIGURE, _BIG = "models/editor/playerstart.obj", "models/dev/mp_titan_spawn_start.obj"
MODELS = {"info_spawnpoint_human": _FIGURE, "info_spawnpoint_human_start": _FIGURE, "info_spawnpoint_marvin": _FIGURE,
          "info_arenas_spawn_location": _FIGURE, "info_spawnpoint_titan": _BIG, "info_replacement_titan_spawn": _BIG,
          "info_spawnpoint_dropship": "models/dev/mp_dropship_spawn_start.obj",
          "info_spawnpoint_droppod": "models/editor/droppod.obj",
          "info_spawnpoint_droppod_start": "models/editor/droppod.obj"}


def _load():
    table = {}
    for line in _KEYS.splitlines():
        if line.strip():
            keys, text = line.split(": ", 1)
            for key in keys.split(", "):
                if key in table:
                    raise ValueError(f"{key} is described twice")
                table[key] = text
    return table


MEANINGS = _load()


def meaning(cls, key):
    """The description of a key, or None if nothing is known about it."""
    text = MEANINGS.get(f"{cls}/{key}") or MEANINGS.get(key)
    if text is None:
        text = next((t for k, t in MEANINGS.items() if k.endswith("*") and key.startswith(k[:-1])), None)
    if text is None:
        return None
    if text[0] == "~":
        return text[1:] + " (Inferred.)"
    if text[0] == "!":
        # Input that remap or Northstar uses is worth setting; the rest is not.
        used = "remap reads it" in text or "scripts read it" in text
        return text[1:] + ("" if used else " Not found in the games' code.")
    return text


_ELEMENT = re.compile(r'<(?P<tag>\w+) (?P<attrs>key="(?P<key>[^"]+)" name="[^"]*" value="[^"]*")>(?P<text>[^<]*)</\w+>')
_CLASS = re.compile(r'<(point|group) name="([^"]+)"')
_FLAG = re.compile(r'<flag key="[^"]*" name="[^"]*" bit="\d+">')
_BOX = re.compile(r' box="[^"]*"')


def is_brush(cls):
    """Classes that hold brushes. Retail TF2 stores a trigger's as *trigger_brush keys, without a model.

    The editor throws away the brushes of a point class when it opens a map, the whole world in worldspawn's case.
    """
    return cls.startswith("trigger_") or cls in ("worldspawn", "envmap_volume", "light_environment_volume")


def annotate(xml):
    """Put meanings, spawnflag checkboxes and character sizes into generated definitions."""
    out, cls = [], ""
    for line in xml.split("\n"):
        if _FLAG.match(line):
            continue  # written again below
        c = _CLASS.match(line)
        if c:
            cls = c[2]
            if c[1] == "point" and is_brush(cls):
                line = _BOX.sub("", line).replace("<point", "<group", 1)
            elif c[1] == "point" and cls in BOXES:
                line = _BOX.sub(f' box="{BOXES[cls]}"', line)
            if c[1] == "point" and cls in MODELS and " model=" not in line:
                line = line.replace(">", f' model="{MODELS[cls]}">')
        m = _ELEMENT.match(line)
        if m:
            text = meaning(cls, m["key"])
            if text:
                retail = m["text"][m["text"].index("Set on "):]
                # The editor draws a class with a model key as that model and would ignore the marker shape.
                tag = "string" if m["tag"] == "model" and cls in MODELS else m["tag"]
                line = f'<{tag} {m["attrs"]}>{escape(text)} {retail}</{tag}>'
        if line == "</point>" and is_brush(cls):
            line = "</group>"
        out.append(line)
        if m and m["key"] == "spawnflags":
            for bit, (name, text) in class_flags(cls).items():
                out.append(f'<flag key="{name}" name="{name}" bit="{bit}">{escape(text)}</flag>')
    return "\n".join(out)


def main(argv=None):
    for path in map(Path, argv if argv is not None else sys.argv[1:]):
        path.write_text(annotate(path.read_text(encoding="utf-8")), encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
