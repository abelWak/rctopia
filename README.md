# RCTopia: proof of concept

Drive a real 1:10-scale RC car from a web browser, from anywhere.
This first version runs **one car**. The Raspberry Pi in the car streams live video and takes steering and throttle from one driver at a time.

What it does:
- **Live video** from the car over WebRTC (the same low-delay technology as video calls).
- **Controls:** keyboard (W A S D or arrows), an Xbox/PlayStation controller plugged into the driver's computer, or two touch pads on a phone (left: throttle, right: steering).
- **Access code**, so only people you invite can drive. Everyone else can watch.
- **Timed sessions** (30 minutes by default). When the time is up, the next person can drive.
- **Failsafe:** if the driver's connection drops, their tab closes or their phone freezes, the car stops within 0.3 seconds.
- **Delay readout** in the corner, so you can see how responsive it is from different places.
- **Speed limit** (50% forward, 40% reverse to start), set in `config.json`.

Not in this version yet: payments and booking, more than one car, battery level, and a public website. Those come after the test shows it feels good to drive.

## The garage page

Open `http://<pi-address>:8000` to get the RCTopia garage:
- **Garage list:** every car, with a dot showing whether it's free (green), being driven (orange) or offline (grey).
- **Video window:** the selected car's live camera, with a LIVE badge, the car's name, the delay readout and a Full screen button. On a phone held sideways, the video fills the screen and the touch pads sit on top of it.
- **Drive panel:** enter the access code and press **Start driving**. While you drive, it shows your session's time left and an **End session** button.
- **Controls panel:** steering and throttle meters, and which input is in use (keyboard, game controller or touch pads).

**Listing several cars:** copy `car/static/cars.example.json` to `car/static/cars.json` on the Pi that serves the page, and put in one line per car. Leave `url` empty for the car serving the page, and give each other car its address, for example `http://rctopia-car2:8000`. Without a `cars.json`, the page shows only its own car.

**Demo mode:** open `http://<pi-address>:8000/#demo` to try the page with three simulated cars and a simulated camera, with no hardware. The access code is `demo`.

## Parts (per car)

| Part | Notes | About |
|---|---|---|
| 1:10 RC car with a standard ESC and steering servo | Any hobby-grade car with 3-wire servo plugs (e.g. Traxxas, Arrma, Redcat). A brushed or sensored ESC with reverse. | $250–500 |
| Raspberry Pi 4 (2 GB) or Raspberry Pi Zero 2 W | **Not a Pi 5**: it has no hardware video encoder, so video uses more power and runs hotter. | $15–55 |
| Raspberry Pi Camera Module 3 **Wide** | Wide angle makes driving much easier. | $35 |
| Raspberry Pi Pico (or a PCA9685 16-channel servo board) | Sends the steering and throttle signals. The Pico is the default: it plugs into the Pi by USB and stops the truck on its own if the Pi freezes. | $5–10 |
| 2 servo extension leads and a few female-to-female jumper wires | For the Pico wiring, so nothing on the truck has to be cut. | $5 |
| 5 V 3 A step-down (buck) converter | Powers the Pi from the car battery. | $10 |
| microSD card (32 GB) | | $10 |
| Wires, mounting tape, a camera mount | | $10 |
| MPU-6050 tilt sensor board (optional) | Shows drivers how far the truck leans, so they can ease off before it rolls. Without it, the tilt gauge stays hidden. | $3–8 |

## Wiring (Raspberry Pi Pico, the default)

This is the wiring for the Traxxas TRX-4 Sport, which has just two servo plugs: the steering servo and the speed control (ESC). Other trucks with standard 3-wire plugs are the same.

```
Car battery ──► ESC ──► motor
     │           3-wire plug: white ─────────────► Pico GP1 (pin 2)
     │                        black ─────────────► Pico GND (pin 3)
     │                        red ───┐
     │          Steering servo plug: │
     │                        red ───┘ (join the two reds; nothing else)
     │                        white ─────────────► Pico GP0 (pin 1)
     │                        black ─────────────► Pico GND (pin 3)
     └──► buck converter (5 V) ──► Pi 5V and GND pins

Pico micro-USB ──► any Pi USB port (this powers the Pico and carries the commands)
Camera ribbon  ──► Pi camera connector
MPU-6050 (optional) ──► Pi pins: VCC ── 3.3V (pin 1), GND ── GND (pin 6), SDA ── SDA (pin 3), SCL ── SCL (pin 5)
```
- Unplug the ESC and steering servo from the truck's radio receiver. The receiver isn't used.
- **Never connect a red wire to the Pico.** The ESC's red wire carries about 6 V for the servo, and the Pico takes at most 5.5 V.
- Both black wires go to the Pico's GND pin, so all grounds are shared.
- Use a USB *data* cable. Some cheap cables only carry power, and the Pi won't see the Pico.

### Put the program on the Pico (once)

1. Hold the Pico's **BOOTSEL** button while plugging it into a computer. It appears as a drive called `RPI-RP2`.
2. Download MicroPython for the Pico from micropython.org (Raspberry Pi Pico, or Pico W if yours has Wi-Fi) and drag the `.uf2` file onto that drive. The Pico restarts.
3. Install **Thonny** (thonny.org), open `pico/main.py` from this repo, and use **File → Save as → Raspberry Pi Pico**, saved as `main.py`.
4. Unplug it and plug it into the Pi. It runs by itself from then on: its light stays off while it waits and blinks while someone drives.

## Wiring (PCA9685 board instead of a Pico)

Set `"driver": "pca9685"` in `config.json`.

```
Car battery ──► ESC ──► motor
     │            └── 3-wire plug ──► PCA9685 channel 1
     │                                 (the ESC's red wire powers the servo rail)
     │          Steering servo ──────► PCA9685 channel 0
     └──► buck converter (5 V) ──► Pi 5V and GND pins

PCA9685   ◄──►  Raspberry Pi
  VCC     ──    3.3V  (pin 1)
  GND     ──    GND   (pin 6)
  SDA     ──    SDA   (pin 3)
  SCL     ──    SCL   (pin 5)

Camera ribbon ──► Pi camera connector

MPU-6050 (optional) shares the same four Pi pins as the PCA9685:
  VCC ── 3.3V   GND ── GND   SDA ── SDA   SCL ── SCL
```
- Unplug the ESC and servo from the car's radio receiver and plug them into the PCA9685 instead.
- Don't connect anything to the PCA9685's green V+ screw terminal. The ESC powers the servo rail.
- All grounds must be shared. They are, if you wire it as above.

## Set up the Pi

1. Use **Raspberry Pi Imager** to install **Raspberry Pi OS Lite (64-bit)** on the SD card. In the imager's settings, set a username and password, your Wi-Fi, and turn on SSH.
2. Copy this `car` folder to the Pi, for example `scp -r car pi@<pi-address>:~/rctopia-car`.
3. On the Pi, run:
   ```bash
   cd ~/rctopia-car && bash install.sh
   ```
   It prints the page address and the driver access code. To change the code, speed limits or session length, edit `config.json`, then run `sudo systemctl restart rctopia-car`.

## First drive (do this with the wheels off the ground)

1. Put the car on a box so the wheels spin freely. Turn on the Pi first (with the Pico plugged in), then the ESC: the ESC only arms when it sees the neutral signal at power-on.
   On a Traxxas ESC, check it's in **Sport mode**. Racing mode has no reverse, and Training mode halves the power.
2. Open `http://<pi-address>:8000` on a phone or computer on the same Wi-Fi, enter the code and press **Start driving**.
3. Check the directions:
   - **Steering backwards?** Set `"steer_invert": true` in `config.json`.
   - **Throttle backwards?** Set `"esc_invert": true`.
   - **Car creeps when nothing is pressed?** Adjust `esc_neutral_us` (try 1490 or 1510), or run the ESC's own calibration with the car at neutral.
   - **Wheels not straight?** Adjust `steer_center_us`.
4. Close the browser tab while holding throttle. The wheels must stop within half a second. With a Pico, also try pulling its USB cable while holding throttle: the wheels must stop. If they keep turning, switch the ESC off and don't drive until that's fixed.
5. Many ESCs need *brake, release, then reverse* before they go backwards. That's normal.
6. **Tilt sensor (if fitted):** mount it flat, arrow pointing to the front. Put the truck on level ground and run `cd ~/rctopia-car && .venv/bin/python server.py --level`, then `sudo systemctl restart rctopia-car`. Tip the truck by hand: the gauge on the video should lean the same way. If it's backwards, set `tilt_invert_roll` or `tilt_invert_pitch`; if it's mounted sideways, set `tilt_swap_axes`. The gauge turns red past `tilt_warn_deg` (30° by default).

Speed is limited to 40% forward and 35% reverse by default (`max_forward`, `max_reverse`), which suits crawling.

## Drive it from anywhere (for testing)

The simplest safe way is **Tailscale** (free for personal use). It works on home internet and on Starlink and needs no router changes.
1. Install Tailscale on the Pi: `curl -fsSL https://tailscale.com/install.sh | sh && sudo tailscale up`
2. Install the Tailscale app on your phone or laptop and sign in with the same account.
3. Turn off Wi-Fi on your phone (to use cellular), open `http://<pi-tailscale-name>:8000`, and drive.
4. Send the link to a friend in another state or country, share the Pi with them in Tailscale, and compare the delay readout.

Opening it to the public (anyone with a link, with payments) needs a small cloud server in front of the cars. That's the next step once the test drives feel right.

## Test it on a laptop without a car

```bash
pip install aiohttp
cp car/config.example.json car/config.json
python3 car/server.py --simulate
```
Open http://localhost:8000. There's no video without the camera. `http://localhost:8000/debug` shows the steering and throttle the car would get.

## Files

- `car/server.py`: control server (controls, sessions, failsafe, output to the Pico or a PCA9685).
- `pico/main.py`: the Pico's program. It turns the Pi's commands into servo pulses, and goes to neutral by itself if commands stop for half a second.
- `car/static/index.html`: the garage and driving page.
- `car/static/cars.example.json`: example list of cars for the garage.
- `car/mediamtx.yml`: camera settings (720p, 30 fps, about 2.5 Mbps).
- `car/config.example.json`: settings. `install.sh` copies it to `config.json` with a random access code.
- `car/install.sh`: installs everything on the Pi and starts it on every boot.

## The website (RCTopia.com)

The public website lives in `docs/`. It is plain HTML with no build step, so GitHub Pages can host it for free.

- `docs/index.html`: the front page, with the moving crawler, the fleet, videos, pricing, questions, and account sign-up and log-in.
- `docs/account.html`: the log-in page, and each member's account (details, trucks on their list, password).
- `docs/admin.html`: the admin page (admins only): sign-up numbers, members, and editing the fleet and videos.
- `sql/setup.sql`: the database tables and security rules for accounts, the fleet and videos.
- `docs/cars.json`: the fleet, used until the database is set up. After that, edit the fleet on the admin page. Edit names, zones, colors and descriptions here. Remove `"sample": true` once the real trucks are listed, and the "sample fleet" note goes away.
- `docs/videos.json`: the recorded videos, used until the database is set up (then use the admin page). For each one, set `src` to a YouTube link (easiest) or to an `.mp4` file you put in `docs/videos/`, and optionally `poster` to a picture. Videos without a `src` show as "Coming soon".
- `docs/config.js`: your Supabase project URL and publishable key, for accounts.
- `docs/CNAME`: tells GitHub Pages to answer for rctopia.com.

### Put it online

1. On GitHub, open the repository's **Settings → Pages**. Under **Build and deployment**, choose **Deploy from a branch**, branch `main`, folder `/docs`, and save.
2. Under **Custom domain**, enter `rctopia.com` and save. Tick **Enforce HTTPS** once it is offered (it can take up to an hour).
3. Where you bought the domain, add these DNS records:
   - Four `A` records for `@`: `185.199.108.153`, `185.199.109.153`, `185.199.110.153`, `185.199.111.153`
   - One `CNAME` record for `www` pointing to `abelwak.github.io`

### Turn on accounts

1. Create a free project at supabase.com (a separate one from Rydino).
2. In **Project Settings → API**, copy the Project URL and the **publishable** (anon) key into `docs/config.js`. Never use the `service_role` key here.
3. In **Authentication → URL Configuration**, set the Site URL to `https://rctopia.com` and add `https://rctopia.com/**` and `https://www.rctopia.com/**` to the Redirect URLs.
4. In the **SQL Editor**, click **New query**, paste all of `sql/setup.sql`, and click **Run**. It creates the member, fleet and video tables, their security rules, and the starting fleet. It's safe to run again.
5. On the website, create your own account and confirm it from the email.
6. Back in the SQL Editor, make yourself the admin (use your own email):
   ```sql
   update public.profiles set role = 'admin' where email = 'you@example.com';
   ```
7. Open `https://rctopia.com/admin.html`. You can now see sign-ups, download the member list, make other people admins, and edit the fleet and videos. Changes show on the site straight away.

Supabase's built-in email sender only sends a few emails an hour. Before you announce the site, connect your own email sender under **Authentication → Emails → SMTP Settings** (for example Resend or Postmark).
