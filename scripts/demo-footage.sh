#!/usr/bin/env bash
# Generate a small synthetic library (6 clips, about 17 minutes of video, around
# 10 minutes to render) to try ReelScout without real footage. Only ffmpeg is
# needed.
#
#   scripts/demo-footage.sh [OUT_DIR]      # default: ./demo-footage
#
# With Docker, after `docker compose build`:
#   docker run --rm --user "$(id -u):$(id -g)" --entrypoint bash \
#     -v "$PWD/scripts:/scripts:ro" -v ~/footage:/out \
#     reelscout:local /scripts/demo-footage.sh /out
set -euo pipefail

out=${1:-demo-footage}
mkdir -p "$out"

W=960; H=540; R=25
v_calm()  { echo "gradients=s=${W}x${H}:r=$R:speed=0.004:c0=0x1d3557:c1=0x457b9d:c2=0xa8dadc:c3=0xf1faee:seed=$1"; }
v_sun()   { echo "gradients=s=${W}x${H}:r=$R:speed=0.01:c0=0xff7b00:c1=0xffb703:c2=0xfb5607:c3=0x8338ec:type=radial:seed=$1"; }
v_frac()  { echo "mandelbrot=s=240x136:r=$R:start_scale=3:end_scale=0.002:end_pts=40,scale=${W}:${H}"; }
v_life()  { echo "life=s=320x180:r=$R:mold=10:ratio=0.12:seed=$1:life_color=0x2a9d8f:death_color=0xe76f51:mold_color=0x264653,scale=${W}:${H}:flags=neighbor"; }
v_cell()  { echo "cellauto=s=320x180:r=$R:rule=110:seed=$1,scale=${W}:${H}:flags=neighbor,hue=h=t*20"; }
a_quiet() { echo "anoisesrc=c=pink:a=0.015:seed=$1"; }
a_loud()  { echo "anoisesrc=c=brown:a=0.5:seed=$1,volume='0.4+0.6*gt(sin(t*3),0.3)':eval=frame"; }
a_tone()  { echo "aevalsrc='0.5*sin(2*PI*(330+110*floor(mod(t*2,4)))*t)*gt(mod(t,0.5),0.15)':s=44100"; }

# clip NAME, then one "VIDEO AUDIO SECONDS" triple per segment.
# Quiet, slow segments alternate with loud, busy ones so the pipeline finds peaks.
clip() {
  local name=$1; shift
  local args=() fc="" n=0
  while (( $# )); do
    args+=(-f lavfi -t "$3" -i "$1" -f lavfi -t "$3" -i "$2")
    fc+="[$((2*n)):v]format=yuv420p,setsar=1[v$n];"
    fc+="[$((2*n+1)):a]aformat=sample_rates=44100:channel_layouts=stereo[a$n];"
    n=$((n+1)); shift 3
  done
  for ((i=0; i<n; i++)); do fc+="[v$i][a$i]"; done
  fc+="concat=n=$n:v=1:a=1[v][a]"
  ffmpeg -nostdin -v error -y "${args[@]}" -filter_complex "$fc" -map "[v]" -map "[a]" \
    -c:v libx264 -preset veryfast -crf 26 -c:a aac -b:a 96k "$out/$name"
  echo "made $out/$name"
}

# DJI_/PXL_ names carry the recording date, so the demo spans several days.
clip DJI_20260412083015_0001_D.MP4 "$(v_calm 1)" "$(a_quiet 1)" 70 "$(v_frac)" "$(a_loud 2)" 30 "$(v_calm 3)" "$(a_quiet 3)" 80 &
clip DJI_20260412101540_0002_D.MP4 "$(v_sun 4)" "$(a_quiet 4)" 60 "$(v_life 5)" "$(a_tone)" 35 "$(v_sun 6)" "$(a_quiet 6)" 60 "$(v_cell 7)" "$(a_loud 7)" 25 &
clip DJI_20260413170210_0003_D.MP4 "$(v_calm 8)" "$(a_quiet 8)" 90 "$(v_cell 9)" "$(a_loud 9)" 30 "$(v_calm 10)" "$(a_quiet 10)" 60 &
clip DJI_20260414093005_0004_D.MP4 "$(v_life 11)" "$(a_quiet 11)" 50 "$(v_frac)" "$(a_tone)" 40 "$(v_sun 12)" "$(a_loud 12)" 30 "$(v_calm 13)" "$(a_quiet 13)" 60 &
clip DJI_20260415190044_0005_D.MP4 "$(v_sun 14)" "$(a_quiet 14)" 80 "$(v_life 15)" "$(a_loud 15)" 30 "$(v_frac)" "$(a_quiet 16)" 40 &
clip PXL_20260416_142233.mp4 "$(v_cell 17)" "$(a_tone)" 30 "$(v_calm 18)" "$(a_quiet 18)" 90 "$(v_sun 19)" "$(a_loud 19)" 30 &
for job in $(jobs -p); do wait "$job"; done
