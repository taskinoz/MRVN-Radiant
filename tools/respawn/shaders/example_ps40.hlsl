// Moving green bands over the base texture; $c0_x to $c0_w scale the colour.
// Copyright (C) 2026 MRVN-Radiant contributors. GPL-2.0-or-later.

cbuffer Material : register(b0)
{
    float4 c_c0;  // $c0_x $c0_y $c0_z $c0_w, and so on to $c4_w
    float4 c_c1;
    float4 c_c2;
    float4 c_c3;
    float4 c_c4;
};

Texture2D baseTexture : register(t0);  // $basetexture
SamplerState baseSampler : register(s0);

float4 main(float2 uv : TEXCOORD0, float3 world : TEXCOORD1, float time : TEXCOORD2) : SV_TARGET
{
    float band = step(0.5, frac(world.z / 64 - time * 0.25));
    float3 colour = lerp(baseTexture.Sample(baseSampler, uv).rgb, float3(0.05, 1, 0.1), band);
    return float4(colour * c_c0.rgb, 1);
}
