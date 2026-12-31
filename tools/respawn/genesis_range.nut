// Server-only extension to the generated Genesis level script.
void function Genesis_Start()
{
    PrecacheModel( $"mdl/door/canyonlands_door_single_02.rmdl" )
    PrecacheModel( $"mdl/props/octane_jump_pad/octane_jump_pad.rmdl" )
    if ( GameRules_GetGameMode() == "tdm" )
        AddCallback_OnClientConnected( Genesis_Connected )
    FlagWait( "EntitiesDidLoad" )
    wait 0.25
// GENESIS_PLACEMENTS
    print( "GENESIS_RANGE_READY" )
}

void function Genesis_Connected( entity player )
{
    thread Genesis_FirstSpawn( player )
}

void function Genesis_FirstSpawn( entity player )
{
    player.EndSignal( "OnDestroy" )
    // In a solo SDK 2.3 session TDM can enter Playing with no spawn selected.
    while ( GetGameState() != eGameState.Playing )
        wait 0.25
    wait 2
    if ( IsAlive( player ) || player.p.isSpectating || Length( player.GetOrigin() ) > 1 )
        return
    DecideRespawnPlayer( player, true )
    player.SetOrigin( <320,416,8> )
    player.SnapEyeAngles( <0,90,0> )
    player.UnfreezeControlsOnServer()
    if ( !IsValid( player.GetNormalWeapon( WEAPON_INVENTORY_SLOT_PRIMARY_0 ) ) )
    {
        entity pistol = player.GiveWeapon( "mp_weapon_semipistol", WEAPON_INVENTORY_SLOT_PRIMARY_0, [] )
        pistol.SetWeaponPrimaryClipCount( pistol.GetWeaponPrimaryClipCountMax() )
        SURVIVAL_AddToPlayerInventory( player, SURVIVAL_Loot_GetLootDataByRef( "mp_weapon_semipistol" ).ammoType, 60 )
        player.SetActiveWeaponByName( eActiveInventorySlot.mainHand, "mp_weapon_semipistol" )
    }
}

void function Genesis_pad( string name, vector pos )
{
    entity pad = MapEditor_CreateProp( $"mdl/props/octane_jump_pad/octane_jump_pad.rmdl", pos, <0,90,0>, true, 50000 )
    SetTargetName( pad, name )
    // The editor variant keeps its trigger after taking damage.
    pad.SetScriptName( "map_editor_jumppad" )
    MapEditor_CreateJumpPad( pad )
}

void function Genesis_zip( string name, vector pos, vector endpoint )
{
    // The SDK assigns unique names to link the two rope entities.
    MapEditor_CreateZipline( pos, endpoint )
}

void function Genesis_door( string name, vector pos, bool paired, bool opened )
{
    // Single doors take the hinge, pairs take the seam. Local +Y points east.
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
        ref = SURVIVAL_Loot_GetLootDataByRef( ref ).ammoType

    if ( !SURVIVAL_Loot_IsRefValid( ref ) )
    {
        print( "GENESIS_FALLBACK " + item )
        ref = ammo ? SURVIVAL_Loot_GetLootDataByRef( "mp_weapon_rspn101" ).ammoType : "health_pickup_health_small"
    }
    int amount = SURVIVAL_Loot_GetLootDataByRef( ref ).countPerDrop
    while ( true )
    {
        entity pickup = SpawnGenericLoot( ref, pos, <0,90,0>, amount )
        SetTargetName( pickup, name )
        // Partial ammo pickups leave the original stack alive.
        while ( IsValid( pickup ) )
            wait 0.5
        wait 5
    }
}

void function Genesis_bin( string name, vector pos )
{
    entity bin = CreateLootBin( pos, <0,0,0> )
    SetTargetName( bin, name )
    ClearLootBinContents( bin )
    AddLootToLootBin( bin, "mp_weapon_rspn101" )
    AddLootToLootBin( bin, "health_pickup_combo_large" )
    bin.e.shouldSpawnLoot = true
}

void function Genesis_tick( string name, vector pos, int yaw )
{
    entity tick = SpawnLootTick( pos + <0,0,50>, <0,yaw,0> )
    SetTargetName( tick, name )
}

void function Genesis_target( string name, vector pos, int yaw )
{
    while ( true )
    {
        entity dummy = CreateEntity( "npc_dummie" )
        SetSpawnOption_AISettings( dummy, "npc_training_dummy" )
        SetTargetName( dummy, name )
        dummy.SetOrigin( pos )
        dummy.SetAngles( <0,yaw,0> )
        DispatchSpawn( dummy )
        SetTeam( dummy, 99 )
        dummy.SetMaxHealth( 100 )
        dummy.SetHealth( 100 )
        dummy.SetShieldHealthMax( 100 )
        dummy.SetShieldHealth( 100 )
        dummy.SetTakeDamageType( DAMAGE_YES )
        dummy.SetDamageNotifications( true )
        dummy.SetDeathNotifications( true )
        dummy.SetValidHealthBarTarget( true )
        SetObjectCanBeMeleed( dummy, true )
        dummy.DisableHibernation()
        while ( IsValid( dummy ) && IsAlive( dummy ) )
            wait 0.25
        wait 3
        if ( IsValid( dummy ) )
            dummy.Destroy()
    }
}
