# RCTopia: Raspberry Pi Pico servo driver (MicroPython).
#
# The Pi 4 sends one line over USB about 10 times a second:   P <steering µs> <throttle µs>
# This turns those into servo pulses on GP0 (steering) and GP1 (speed control).
# If no good line arrives for 0.5 s, the truck goes to neutral by itself, even if the Pi 4 has frozen.
#
# Wiring: GP0 (pin 1) -> steering servo white, GP1 (pin 2) -> ESC white, GND (pin 3) -> both black wires.
# Never connect a red wire to the Pico.

import sys, select, time
from machine import Pin, PWM

NEUTRAL, LOW, HIGH = 1500, 1000, 2000        # pulse widths in microseconds; anything outside LOW..HIGH is clamped
TIMEOUT_MS = 500

steer = PWM(Pin(0)); esc = PWM(Pin(1))
for p in (steer, esc):
    p.freq(50)

def out(s_us, e_us):
    steer.duty_ns(int(max(LOW, min(HIGH, s_us))) * 1000)
    esc.duty_ns(int(max(LOW, min(HIGH, e_us))) * 1000)

def parse(line):
    """'P 1500 1620' -> (1500, 1620), anything else -> None."""
    parts = line.strip().split()
    if len(parts) != 3 or parts[0] != 'P':
        return None
    try:
        s, e = int(parts[1]), int(parts[2])
    except ValueError:
        return None
    if not (500 <= s <= 2500 and 500 <= e <= 2500):
        return None
    return s, e

def run():
    out(NEUTRAL, NEUTRAL)                     # the speed control only arms if it sees neutral at power-on
    led = Pin('LED', Pin.OUT)
    poll = select.poll(); poll.register(sys.stdin, select.POLLIN)
    buf = ''; last = time.ticks_ms(); stopped = True
    while True:
        n = 0                                 # read what has arrived one character at a time, so a cut-off line can't stall us
        while n < 200 and poll.poll(20 if n == 0 else 0):
            n += 1; ch = sys.stdin.read(1)
            if ch == '\n':
                cmd = parse(buf); buf = ''
                if cmd:
                    out(*cmd); last = time.ticks_ms(); stopped = False
            elif len(buf) < 40:
                buf += ch
        if not stopped and time.ticks_diff(time.ticks_ms(), last) > TIMEOUT_MS:
            out(NEUTRAL, NEUTRAL); stopped = True
        led.value(0 if stopped else (time.ticks_ms() // 100) % 2)   # off: waiting; blinking: being driven

if __name__ == '__main__':
    run()
