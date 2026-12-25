// World-surface vertex shader for "screenspace_general" in Titanfall 1 and Titanfall Online.
// The register numbers and offsets are the games'; the rest is yours to change.
// Copyright (C) 2026 MRVN-Radiant contributors. GPL-2.0-or-later.

cbuffer PerCamera : register(b2)
{
    float3 c_cameraOrigin        : packoffset(c0);
    row_major float4x4 c_toClip  : packoffset(c1);     // from positions relative to the camera
    float c_gameTime             : packoffset(c13.w);  // seconds
};

cbuffer PerModel : register(b3)
{
    row_major float3x4 c_toCamera : packoffset(c0);
};

struct Output
{
    float2 uv    : TEXCOORD0;
    float3 world : TEXCOORD1;
    float  time  : TEXCOORD2;
    float4 position : SV_POSITION;
};

Output main(float3 position : POSITION, float2 uv : TEXCOORD0)
{
    Output o;
    float3 relative = mul(c_toCamera, float4(position, 1));
    o.position = mul(c_toClip, float4(relative, 1));
    o.uv = uv;
    o.world = relative + c_cameraOrigin;
    o.time = c_gameTime;
    return o;
}
