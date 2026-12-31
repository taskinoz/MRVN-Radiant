// Common server-side placements for the modern gameplay API.
untyped

global function CodeCallback_MRVN_Genesis_ModInit

void function CodeCallback_MRVN_Genesis_ModInit()
{
    if ( GetMapName() != "mp_mrvn_genesis__range" )
        return
    PrecacheModel( $"mdl/door/canyonlands_door_single_02.rmdl" )
    PrecacheModel( $"mdl/props/octane_jump_pad/octane_jump_pad.rmdl" )
    // Register anchors before the high-priority loot tick callback.
// GENESIS_TICKS
    AddCallback_EntitiesDidLoad( Genesis_Load )
}

void function Genesis_Load()
{
// GENESIS_PLACEMENTS
    printt( "GENESIS_RANGE_READY" )
}

void function Genesis_tick( string name, vector pos, int yaw )
{
    entity marker = CreateEntity( "info_target" )
    marker.SetScriptName( "static_loot_tick_spawn" )
    marker.SetOrigin( pos )
    marker.SetAngles( <0,yaw,0> )
    SetTargetName( marker, name )
    DispatchSpawn( marker )
}

void function Genesis_pad( string name, vector pos )
{
    entity pad = JumpPad_CreateAtLocation( pos, <0,90,0>, null, true )
    pad.SetScriptName( "jump_pad_neutral" )
    SetTargetName( pad, name )
}

void function Genesis_zip( string name, vector pos, vector endpoint )
{
    array<entity> line = CreateZipline( pos, endpoint, false, 150 )
    SetTargetName( line[0], name )
}

void function Genesis_door( string name, vector pos, bool paired, bool opened )
{
    int kind = paired ? eMapEditorDoorType.Double : eMapEditorDoorType.Single
    vector anchor = paired ? pos : pos - <30,0,0>
    array<entity> leaves = MapEditor_SpawnDoor( anchor, <0,-90,0>, kind, false, opened )
    foreach ( i, leaf in leaves )
        SetTargetName( leaf, name + "_" + i )
}

void function Genesis_loot( string name, vector pos, string item )
{
    bool ammo = item.find( "ammo:" ) == 0
    string ref = ammo ? item.slice( 5 ) : item
    if ( ammo && SURVIVAL_Loot_IsRefValid( ref ) )
    {
        ref = SURVIVAL_Loot_GetLootDataByRef( ref ).ammoType
        // The modern range omits ground stacks for special or self-supplied weapons.
        if ( ref == "special" || ref == "" || ref == "_none" )
            ref = "health_pickup_combo_small"
    }
    if ( !SURVIVAL_Loot_IsRefValid( ref ) )
    {
        printt( "GENESIS_FALLBACK " + item )
        ref = ammo ? "bullet" : "health_pickup_health_small"
    }
    int count = maxint( 1, SURVIVAL_Loot_GetLootDataByRef( ref ).countPerDrop )
    while ( true )
    {
        entity pickup = SpawnGenericLoot( ref, pos, <0,90,0>, count )
        SetTargetName( pickup, name )
        while ( IsValid( pickup ) )
            wait 0.5
        wait 5
    }
}

void function Genesis_bin( string name, vector pos )
{
    entity bin = CreateCustomLootBin( pos, <0,0,0>, [ "mp_weapon_rspn101", "bullet", "health_pickup_combo_large" ] )
    SetTargetName( bin, name )
}

void function Genesis_target( string name, vector pos, int yaw )
{
    while ( true )
    {
        entity dummy = SpawnNPCTrainingDummy( pos, <0,yaw,0>, 1 )
        if ( !IsValid( dummy ) )
            return
        SetTargetName( dummy, name )
        dummy.SetMaxHealth( 100 )
        dummy.SetHealth( 100 )
        dummy.SetShieldHealthMax( 100 )
        dummy.SetShieldHealth( 100 )
        WaitSignal( dummy, "OnDeath", "OnDestroy" )
        wait 3
    }
}
