// Native level entry point. Resolve marker origins from the compiled map so
// developers can move them in the editor without regenerating the script.
untyped

global function CodeCallback_MapInit

void function CodeCallback_MapInit()
{
    PrecacheModel( $"mdl/door/canyonlands_door_single_02.rmdl" )
    PrecacheModel( $"mdl/props/octane_jump_pad/octane_jump_pad.rmdl" )
    AddCallback_EntitiesDidLoad( Genesis_Load )
}

void function Genesis_Open( entity door )
{
    entity user = CreateEntity( "info_target" )
    user.SetOrigin( door.GetOrigin() - 100 * door.GetForwardVector() )
    door.OpenDoor( user )
    user.Destroy()
}

void function Genesis_Load()
{
// GENESIS_PLACEMENTS
    printt( "GENESIS_RANGE_READY" )
}
