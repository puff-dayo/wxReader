#version 120

uniform sampler2D uTex;
uniform float uStrength;
varying vec2 vTex;

float luminance(vec3 c)
{
    return dot(c, vec3(0.299, 0.587, 0.114));
}

void main()
{
    vec4 color = texture2D(uTex, vTex);
    float sum = 0.0;
    float weights = 0.0;
    for (int y = 0; y < 5; y++)
    {
        for (int x = 0; x < 5; x++)
        {
            vec2 uv = (vec2(float(x), float(y)) + 0.5) / 5.0;

            vec3 rgb = texture2D(uTex, uv).rgb;
            float l = luminance(rgb);
            float w = pow(l, 8.0);

            sum += l * w;
            weights += w;
        }
    }
    float whiteLevel = sum / max(weights, 0.00001);
    whiteLevel = clamp(whiteLevel, 0.5, 1.0);
    vec3 corrected = clamp(color.rgb / whiteLevel, 0.0, 1.0);
    gl_FragColor = vec4(
        mix(color.rgb, corrected, uStrength),
        color.a
    );
}