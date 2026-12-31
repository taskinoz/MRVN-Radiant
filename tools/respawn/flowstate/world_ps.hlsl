// World pixel shaders for Season 30: unlit (signs, light panels, screens), glass, and the glow that
// an emissive texture adds over a lit material (its own mesh, drawn with the glass blending).
// Copyright (C) 2026 MRVN-Radiant contributors. GPL-2.0-or-later.
//
// Opaque lit materials use the game's own pixel shader (world_vs.hlsl). These are for the
// kinds common.rpak has no world shader for. Same inputs as world_vs.hlsl's outputs.
//
//   dxc -T ps_6_0 -E ps_main -O3 -Qstrip_debug -Qstrip_reflect -Fo world_unlit_ps.dxil world_ps.hlsl
//   dxc -T ps_6_0 -E ps_main -O3 -Qstrip_debug -Qstrip_reflect -DGLASS -Fo world_glass_ps.dxil world_ps.hlsl
//   dxc -T ps_6_0 -E ps_main -O3 -Qstrip_debug -Qstrip_reflect -DGLOW -Fo world_glow_ps.dxil world_ps.hlsl
//   dxc -T ps_6_0 -E ps_main -O3 -Qstrip_debug -Qstrip_reflect -DLAYERS -Fo world_layers_ps.dxil world_ps.hlsl
cbuffer CBufUberStatic : register(b0)
{
    float4 c_uv1RotScale : packoffset(c0);
    float2 c_uv1Translate : packoffset(c1);
    float c_maskScale : packoffset(c8.w);
    float c_hasMask : packoffset(c9.y);
    float c_opacity : packoffset(c9.x);
    float c_tsaaMotionAlphaThreshold : packoffset(c13.y);
    uint c_tsaaResponsiveFlag : packoffset(c13.w);
    float3 c_albedoTint : packoffset(c22.y);
};

cbuffer CBufUberDynamic : register(b1)
{
    float c_desaturate : packoffset(c0.w);
    uint c_materialID : packoffset(c1.x);
};

cbuffer CBufCommonPerCamera : register(b3)
{
    float3 c_cameraOrigin : packoffset(c0);
    float4 c_fog[5] : packoffset(c11);
    float3 c_skyColor : packoffset(c16);
    float3 c_sunColor : packoffset(c17);
    float c_envMapLightScale : packoffset(c17.w);
    float3 c_sunDir : packoffset(c18);
    uint c_branchFlags : packoffset(c37.w);
    float2 c_rcpRenderTargetSize : packoffset(c38.z);
    float c_tuaaMipMapBias : packoffset(c41.y);
    float c_zNear : packoffset(c41.z);
    float c_viewportMinZ : packoffset(c42.x);
    float2 c_rcpViewportScale : packoffset(c43.z);
    uint c_ssrtEnable : packoffset(c45.w);
    float4 c_dof[3] : packoffset(c58);
};

cbuffer CubemapSample : register(b6)
{
    float4 c_cubemapAmbient[128] : packoffset(c0);
    float c_skyIntensityFactor : packoffset(c128.x);
};

SamplerState allSamplers[8] : register(s0);
Texture2D albedoTexture : register(t0);
Texture2D normalTexture : register(t1);
Texture2D glossTexture : register(t2);
#ifdef LAYERS
Texture2D specTexture : register(t3);
Texture2D albedo2 : register(t4);
Texture2D normal2 : register(t5);
Texture2D gloss2 : register(t6);
Texture2D spec2 : register(t7);
Texture2D blendMask : register(t8);
#endif
TextureCubeArray cubemaps : register(t40);
Texture2D lightmapTexture0 : register(t41);
Texture2D lightmapTexture1 : register(t42);
Texture2D<uint> lightmapLightIDs : register(t65);

struct Input
{
    centroid float2 uv : TEXCOORD0;
    centroid float2 uvDetail : TEXCOORD1;
    centroid float3 position : TEXCOORD4;
    centroid float3 normal : NORMAL;
    centroid float3 tangent : TANGENT;
    centroid float3 binormal : BINORMAL;
    centroid float2 lightmap : TEXCOORD5;
    centroid float4 clipPrevFrame : TEXCOORD6;
    nointerpolation uint cubemap : CUBEMAP_ID;
    noperspective float4 clip : SV_Position;
};

struct Output
{
    float4 colour : SV_Target0;
    float4 motion : SV_Target1;
    float4 depthOfField : SV_Target2;
    uint streaming : SV_Target3;
    float4 diffuse : SV_Target4;
    float4 normal : SV_Target5;
    float4 surface : SV_Target6;
};

static const float3 LUMA = float3(0.2126, 0.7152, 0.0722);

// The engine's height and distance fog: how much of it, and its colour.
float4 Fog(float3 relative)
{
    const float3 dir = normalize(relative);
    const float dist = max(1e-5, length(relative) + c_fog[1].w);
    const float a = c_cameraOrigin.z, b = a + relative.z;
    const float low = min(a, b), range = max(a, b) - low, scale = 1 / max(range, 1e-5);
    const float below = saturate(scale * (c_fog[4].x - low)), under = saturate(scale * (c_fog[4].y - low));
    const float between = (under - below) * dist;
    const float start = c_fog[0].x + c_fog[0].z * saturate((low - c_fog[4].x) * c_fog[4].z);
    const float slope = c_fog[0].z * saturate(range * c_fog[4].z) / dist;
    const float depth = dist * c_fog[0].x * below + (dist - under * dist) * c_fog[0].y + (start + between * 0.5 * slope) * between;
    const float sun = saturate((dot(c_fog[3].xyz, dir) - c_fog[2].w) * c_fog[3].w);
    return float4(c_fog[1].xyz + c_fog[2].xyz * sun * sun, (1 - exp2(-depth)) * c_fog[0].w);
}

float CircleOfConfusion(float clipZ)
{
    const float d = c_zNear / (clipZ - c_viewportMinZ);
    const float near = lerp(saturate(c_dof[0].z * d + c_dof[0].w), saturate(c_dof[1].x * d + c_dof[1].y), c_dof[0].x);
    const float far = lerp(saturate(c_dof[1].z * d + c_dof[1].w), saturate(c_dof[2].x * d + c_dof[2].y), c_dof[0].y);
    return near > far ? -near : far;
}

#if defined(GLASS) || defined(LAYERS)
float3 Lightmap(float2 at, float3 n, float3 geometric, out float3 irradiance, out float3 skyDir)
{
    float2 size;
    lightmapLightIDs.GetDimensions(size.x, size.y);
    const float2 uv = min(at / min(size, 1024), 0.99999994);
    const float4 direct = lightmapTexture0.Sample(allSamplers[1], uv), sky = lightmapTexture1.Sample(allSamplers[1], uv);
    irradiance = direct.rgb * (c_branchFlags & 0x8000 ? direct.a * 3.984375 + 0.015625 : 1);
    skyDir = sky.rgb * 2.007874 - 1;
    const float dd = dot(skyDir, skyDir), nd = dot(n, skyDir);
    const float visible = saturate(0.5 * sqrt(dd) * (max(nd, dd) + nd));
    return irradiance * saturate(dot(n, geometric)) + c_skyColor * visible + c_sunColor * saturate(dot(n, c_sunDir)) * sky.a;
}
#endif

Output ps_main(Input i)
{
    Output o;
    const float2 uv0 = i.uv + c_uv1Translate;
    const float2 uv = float2(dot(uv0, c_uv1RotScale.xy), dot(uv0, c_uv1RotScale.zw));
    const float4 albedo = albedoTexture.Sample(allSamplers[2], uv);
    const float4 fog = Fog(i.position);
    float3 colour = albedo.rgb * c_albedoTint;
    float alpha = 1;
#if defined(GLASS) || defined(LAYERS)
    float2 bump = normalTexture.Sample(allSamplers[2], uv).xy;
    float gloss = glossTexture.Sample(allSamplers[2], uv).r;
    float3 spec = 0.04;
#ifdef LAYERS
    // Keep the endpoints pure. A brighter texel favours layer two in the transition.
    const float a = saturate(i.uvDetail.x);
    const float mask = blendMask.Sample(allSamplers[2], uv).r;
    const float weight = saturate(0.5 + c_maskScale * (a - 0.5 + c_hasMask * (mask - 0.5) * 4 * a * (1 - a)));
    colour = lerp(colour, albedo2.Sample(allSamplers[2], uv).rgb, weight);
    bump = lerp(bump, normal2.Sample(allSamplers[2], uv).xy, weight);
    gloss = lerp(gloss, gloss2.Sample(allSamplers[2], uv).r, weight);
    spec = lerp(specTexture.Sample(allSamplers[2], uv).rgb, spec2.Sample(allSamplers[2], uv).rgb, weight);
#else
    alpha = saturate(albedo.a * c_opacity);
#endif
    const float2 nm = bump * 2.8675690 - 1.4394531;
    const float3 n = normalize(i.normal + nm.x * i.tangent + nm.y * i.binormal);
    const float3 geometric = normalize(i.normal), view = -normalize(i.position);
    const float nv = clamp(dot(n, view), 1e-4, 1);
    float3 irradiance, skyDir;
    const float3 light = Lightmap(i.lightmap, n, geometric, irradiance, skyDir);
    const float rough = max(1 - gloss, 0.04), r2 = rough * rough;
    const float mip = clamp(22.6 * r2 * r2 - 44.4 * rough * r2 + 26.8 * r2 + 3.72 * rough - 0.185, 0, 8) - c_tuaaMipMapBias;
    const uint cube = i.cubemap & 63;
    const float3 mirror = 2 * nv * n - view;
    const float occlusion = saturate((length(skyDir) * c_skyIntensityFactor + dot(irradiance, LUMA)) * c_cubemapAmbient[cube].w)
        * saturate(1 + 1.3 * dot(mirror, geometric));
    const float3 fresnel = spec + (1 - spec) * pow(1 - nv, 5);
    const float3 reflection = cubemaps.SampleLevel(allSamplers[1], float4(mirror, cube), mip).rgb * (c_envMapLightScale * occlusion * fresnel);
    colour = colour * light * alpha + reflection;
#endif
#ifdef GLOW
    alpha = 0;  // premultiplied blending: nothing of what is behind it is covered
#endif
    colour = lerp(colour, fog.rgb * alpha, fog.a);
    if (c_desaturate != 0)
        colour = dot(colour, LUMA);
    o.colour = float4(colour, alpha);

    // Motion since the last frame; the low bits carry a material flag.
    const float2 at = i.clip.xy * c_rcpRenderTargetSize * c_rcpViewportScale;
    const float2 last = i.clipPrevFrame.xy / i.clipPrevFrame.w * float2(0.5, -0.5);
    float2 motion = (at - 0.5 - last) * 1024;
    motion.y = asfloat((asuint(motion.y) & 0xffff8000) | c_tsaaResponsiveFlag);
    const float covers = alpha > c_tsaaMotionAlphaThreshold ? 1 : 0;
    const float coc = CircleOfConfusion(i.clip.z);
    o.motion = float4(motion * covers, 0, covers);
    o.depthOfField = float4(coc * alpha, -alpha, 0, alpha);
    // Which mip this texture wants, read back by the engine from every fourth pixel.
    const float2 dx = ddx_coarse(i.uv) * 4096, dy = ddy_coarse(i.uv) * 4096;
    const uint2 pixel = (uint2)i.clip.xy;
    o.streaming = pixel.x & pixel.y & 1 ? c_materialID << 16 | min((uint)min(dot(dx, dx), dot(dy, dy)), 16384) : 0;
    o.diffuse = float4(0, 0, 0, alpha);
    o.normal = c_ssrtEnable ? float4(0, 1, 0, 0) : 1;
    o.surface = c_ssrtEnable ? 0 : 1;
    return o;
}
