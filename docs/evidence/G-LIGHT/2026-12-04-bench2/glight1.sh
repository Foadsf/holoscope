#!/system/bin/sh
# G-LIGHT-1: light the flash's two driver nodes one at a time at their maximum level, alternating, 5 times each.
# Root only (characterisation; an app cannot reach these nodes on a stock device). Logs CLOCK_BOOTTIME seconds.
T=/sys/class/leds/torch-sec1/brightness
L=/sys/class/leds/leds-sec1/brightness
echo 0 > $T
echo 0 > $L
for i in 1 2 3 4 5; do
  echo "torch on $(cut -d' ' -f1 /proc/uptime)"; echo 15 > $T; sleep 0.6; echo 0 > $T
  echo "torch off $(cut -d' ' -f1 /proc/uptime)"; sleep 0.6
  echo "leds on $(cut -d' ' -f1 /proc/uptime)"; echo 15 > $L; sleep 0.6; echo 0 > $L
  echo "leds off $(cut -d' ' -f1 /proc/uptime)"; sleep 0.6
done
echo 0 > $T
echo 0 > $L
echo "final torch=$(cat $T) leds=$(cat $L)"
