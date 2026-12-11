---
title: "Automating Reverse Engineering: Building PwnRing with an AI Agent"
date: 2026-12-06
lastmod: 2026-12-11
author: "Zachary Mitev"
draft: false
tags: ["reverse-engineering", "hardware", "BLE", "HID", "UART", "AI", "automation", "firmware", "Cardputer", "Android", "Firmware", "NFC"]
categories: ["hardware", "reverse-engineering"]
description: "How I automated power control, UART debugging and firmware extraction around a cheap BLE smart ring, and let an AI agent do the reverse engineering — ending in a ring that types on any phone and leaves by itself. Next: a second, NFC-pairing ring to make the victim's pairing step hands-free."
summary: "Two opened rings, a bench power supply on a script, a Cardputer as SSH-able UART bridge, and an AI agent driving it all: the PwnRing story of automated hardware reverse engineering, from UART pin hunting to a self-releasing BLE HID keyboard — plus the two-ring NFC trick that automates even the pairing."
images: ["/images/pwnring/bench-cardputer.jpg", "/images/pwnring/uart-pads-wired.jpg", "/images/pwnring/app-connected.png"]
slug: "automating-reverse-engineering-pwnring"
showToc: true
TocOpen: false
---

Some rings are accessories. This one turned into a tool.

**PwnRing** started as a cheap BLE "notification watch" — RT11C hardware, the
kind you find in mystery-gadget boxes. Over Bluetooth it acts as a wireless
Rubber Ducky — a ducky-ring, if you like. It pairs to any phone as a standard
BLE HID keyboard, runs a prepared payload — a ducky script — as keystrokes on
that screen, then walks away: ~1.2 s after the last keystroke the demo
firmware drops the paired phone's HID link by itself, and my owner phone
quietly reclaims it seconds later. Nobody ever sees a Disconnect.

And the custom firmware owns the whole ring, not just the typing: the face LCD
shows whatever I choose — text, battery, notifications — the inner and outer
LEDs blink on command, and the button is the trigger for the payload. It even
has owner protection: until the owner approves in the app, the ring stays inert
— whoever picks it up gets jewelry, not a keyboard.

But the typing was the easy half. What actually made this possible was the
bench: a USB-controlled power supply, a Cardputer doing UART duty, and an AI
agent that runs the whole thing without touching a cable — power cycles, boot
logs, firmware pulls — so the reverse engineering could happen overnight
instead of during my desk hours. This is how that automation came together.

## Why I bought three rings

Cheap BLE rings are consumables — this project spent three of them to get here.

**Ring #1 — the map.** Bought for exactly one question: where does the UART
actually live? Coating scrapped off the pads, multimeter probes, the boot log
as ground truth — and once the pads were identified, it became a parts donor.
Every teardown photo in this post is ring #1.

![The opened ring: curved flex PCB with the display, driver and BLE module stripped out](/images/pwnring/ring-flex-opened.jpg)

This is the part that mattered: the curved mainboard out of the case — the
BLE SoC, crystal and RF passives laid bare, ready to be probed.

![Ring #1's stripped curved mainboard: BLE SoC, crystal and RF components exposed](/images/pwnring/ring-mainboard.jpg)

**Ring #2 — the bench ring.** The second ring became the permanent bench
unit: opened, UART pads soldered and left wired. The pads sit right behind
the display, and the display and button share one flex cable and one black
plastic frame — so I ripped the whole module off together. It doesn't come
back. No screen, no button: only bare silicon and battery remain. No
display means no "read the state off the screen" shortcuts, no button means
no physical escape hatches — every behavior has to be driven over the air
or over UART and observed in the boot log. Harder to build, far more honest
to debug.

**Ring #3 — the final version.** The third ring stayed sealed and became the
demo ring: it lives on my finger, runs the latest beta and does the HID trick on
phones. Nothing soldered on it — it takes firmware over BLE exactly like a
future buyer's ring would.

## Finding the UART pins

The board hides its debug UART under the conformal coating and the shield
cans. I scrapped the coating off the pads and mapped them with a multimeter
and a lot of patience: **3V3, RX, TX and a LOG pin** (boot-log output). The
silk even helpfully prints `RX` and `TX` next to the pads.

![Ring #1 in hand, coating scrapped off the pads — RX/TX silk and 3V3 pad visible](/images/pwnring/ring-in-hand-pads.jpg)

![Main board stripped to the pads — RX, TX, LOG and 3V3 silkscreen visible](/images/pwnring/board-uart-silk.jpg)

The finished pad map of the COLMI R11C_1304, drawn from those photographs plus a
GND confirmation:

![Pad identification diagram: GND, 3V3, LOG, RX, TX marked on the approximate PCB layout](/images/pwnring/pad-id-diagram.png)

Before committing wires, I marked candidate pads on a printed map and
cross-checked each one against the boot log: TX from the ring lights up the
LOG capture the moment it boots; RX takes commands. A wrong guess here costs
a ring, so nothing got soldered on faith.

![UART pads with soldered hook-up wires, held in helping hands](/images/pwnring/uart-pads-wired.jpg)

## Under the epoxy

Cheap rings hide everything under conformal coating and shield cans — but you
don't need a datasheet to know what's on the board. Here's what we know for
sure, and how we know it:

![Board block diagram: cell to charger/PMIC to the BLE SoC, its radio, LEDs, display and button, UART taps, and the scripted bench gear around them](/images/pwnring/board-blocks.svg)

- **The BLE SoC is a Realtek RTL8762-family part.** The laser marking on the
  chip itself reads `8762ESF`, and the custom firmware we ship is built against
  Realtek's BEE3 SDK and runs on these rings — the marking and the SDK agree.
  That's the only spec sheet that matters. The chip under the macro lens:

  ![Macro photo of the ring's BLE SoC — the laser marking reads 8762ESF](/images/pwnring/ble-soc-8762e.jpg)
- **A charger IC sitting at I2C address 0x07**, plus a PMIC that reports cell
  voltage and charge state. We know because we traced it: under bench-only
  power it sleeps and NACKs the bus — our own firmware had to learn to ignore
  its moods (a later release relaxes the LED gate so the ring still blinks
  while the charger IC is asleep). The app reads millivolts and the charge
  flag over a proprietary GATT characteristic; the standard Battery Service is
  stubbed.
- **A crystal and RF passives**, laid bare on the stripped board — every BLE
  radio needs its clock, and yours is visible in the teardown photo above.
- **UART taps: 3V3, RX, TX, LOG and GND** — the silk even prints `RX` and
  `TX`. The LOG pin is the boot log at 2 Mbaud: the ring talking to itself
  while it boots. The single most useful debug channel of the project.
- **Two inner pulse LEDs, outer red/green indicators, a face display, a tact
  button and a ~3.3 V Li-ion cell.** Everything else is passives and epoxy.

## The bench: power on a script, UART on tap

The whole loop, in one frame: the DPS supply up top, the ring in helping
hands with its UART leads, the Cardputer bridge at the bottom right, and the
laptop plus phone in shot — every gadget on this desk talks to software.

![The full bench loop: bench supply, opened ring wired in helping hands, Cardputer bridge and phones](/images/pwnring/bench-full-loop.jpg)

Two gadgets do the real work:

1. **A DPS-150 bench supply on USB.** No knob-twiddling — a tiny script
   (`power_usb.py`) flips the output on and off at 3.3 V with a current limit,
   and writes itself a little receipt per action, so every power cycle in this
   project is machine-run and recorded. It also taught me the hard way that OFF
   is not floating: even with the output off, the ring's debug rail still sat
   at ~0.4 V through the connected lead, so during charger-only tests the
   positive lead just gets pulled out physically.

2. **An M5Stack Cardputer** — the little keyboard computer — as the bench
   bridge. It SSHes over the LAN, so the agent can reach it from anywhere on
   the desk. Two fixed-wired jobs: a GPIO pin drives the ring's boot-strap
   line through a 1 kΩ resistor (strap LOW at power-up = programming boot,
   floating = normal boot), and its UART passively listens to the ring's boot
   log at 2 Mbaud. That log — the ring talking to itself while it boots — was
   the single most useful debug channel this project has.

![The bench: Cardputer running the bridge next to the opened ring in helping hands, wires and level shifters in between](/images/pwnring/bench-cardputer.jpg)

With that, a "power cycle the ring and capture its boot" operation is three
commands, no hands, ~10 seconds, with receipts. The AI agent runs that loop
hundreds of times: strap, power ON, capture LOG, power OFF, verify, move on.

## Letting the agent drive

The rule I settled on: **the agent may run anything the bench can already do,
and must prove each step from evidence, not vibes.** Concretely:

- every supply action writes a receipt JSON (measured voltage, state, timestamp);
- every UART session ends with byte counts and a SHA-256 of the capture;
- firmware work is gated: pre-write backup, post-write full readback, hash
  compare — a failed readback never gets retried blind;
- the ring's owner identity is RAM-only, so a reboot loses it — the agent
  re-claims ownership through the app (simulated button HOLD over UART while
  the phone taps "Claim owner" over ADB) instead of asking me for a finger.

Honest footnote about "the AI": I started with Codex — until it began
refusing the obvious parts. Ask it to read someone else's firmware and patch
an HID run, and it would start lecturing about how payloads "could be dangerous."
So I switched to running a local model on my own computer. Nothing to refuse,
no rate limits, available at 3 a.m. Once it landed, the loop repeated itself
for days on end: power cycle, reflash, capture, verify — over and over, while
I slept.
This is what made overnight work possible. The agent patches runtime code,
builds, flashes over BLE from the Android app, power-cycles, reads the boot
LOG, and iterates — while I sleep. When it believes a build works, it has the
receipts to show for it.

## How the stock firmware actually runs

![Stock ring runtime: BLE/GATT companion link into notification relay, display, LED and battery services; event loop on a 20 ms tick feeding the watchdog and polling the charger; our overlay adds HID keyboard mode and owner protection on the same loop](/images/pwnring/stock-ring-runtime.svg)

- **It's a BLE peripheral, not a "smart" device.** The ring advertises over
  GAP, the phone connects over GATT, and everything the companion app does —
  push text to the face display, blink the LEDs, read battery mV — is a
  write/read against a small set of stock GATT services. Same profile, same
  services, whether the phone runs the stock app or ours.
- **One event queue, one 20 ms tick.** On the ring, BLE events and a 20 ms
  periodic tick feed an event loop. The tick dispatches button events, runs
  LED patterns, polls the charger IC and the board temperature, and feeds the
  hardware watchdog — so a hung loop reboots the ring instead of freezing it.
  That loop is the whole application; there are no threads.
- **The peripherals are all "dumb" endpoints.** The face display is a text
  target with a small font set — the companion app pushes short messages,
  battery info and live previews to it. The inner pulse LEDs and outer
  red/green indicators run on GPIO patterns the event loop drives directly:
  inner pulse for alerts, outer red/green for status. A charge request wins
  over any blink, so the ring never blinks "alive" while charging. The charge
  path runs through the charger IC (I2C 0x07): it wakes when the ring docks
  on its case and runs the red-blink charge profile; lifting it off detects
  charge-off and reports it. The app reads cell millivolts and the charge
  flag over a proprietary telemetry characteristic — the stock app's standard
  Battery Service is stubbed.
- **The button is an event source, not a command.** Short press wakes the app
  link; HOLD is the physical confirmation inside the 60-second owner window.
  Stock firmware maps taps to notification/media hooks — that mapping is exactly
  what our line flips.
- **Our line is an overlay, not a rewrite.** The custom firmware is the ring's
  original device tree — the stock BLE stack, the stock services, the stock
  loop — plus a small C layer: HID keyboard mode with the ducky runner, owner
  protection in RAM, one-shot self-release. That's why the ring still *feels*
  stock: same stack, same bonds, same services. The overlay only adds behavior
  on top of the same event queue.

## The firmware side

The stock firmware (RT11C 1.00.x) knows nothing about typing — its LCD, LEDs
and button all serve the stock notification app. The custom line flips that
and takes the whole ring over: its own LCD content, inner and outer LED
patterns, and the button wired as the payload trigger — a HID ducky payload
runs while the execution LED lights green. The typing itself rides two small
mechanisms:

- **Keyboard mode.** For a demo run the ring switches into HID mode and comes
  up as a standard BLE keyboard with a temporary profile name — any phone
  pairs it as a plain keyboard. The victim sees a keyboard, not "my ring."
- **Owner protection.** The app requests ownership, and the ring only accepts
  if someone physically **holds the ring button for 2 seconds** inside a
  60-second window — proof of possession. Owner lives in RAM: reboot and
  it's gone, re-claim required.

One more detail makes the trick: ~1.2 s after a typing run
ends, the ring quietly leaves keyboard mode and drops the link on its own.
The victim's phone never notices anything — it's a single small runtime
patch.

![One-shot self-release flow: tap types the payload, ~1.2 s after the last keystroke the ring leaves keyboard mode and drops the victim link, owner auto-reconnects](/images/pwnring/fw47-flow.svg)

The Android app carries these firmware images as pinned, sha256-checked
assets: a fresh stock ring — original firmware — flashes straight to the **latest beta**
over BLE from inside the app, in one tap — no PC, no UART, no surgery.

![The app: connected to the ring, owner role held, live "1337" preview](/images/pwnring/app-connected.png)

The app's ring preview on placement — **"1337"** lights up, pulses, then goes
back off:

![App placement animation: "1337" lights on placement, then switches back off](/images/pwnring/app-boot-flash.gif)

The same greeting on the ring itself — **"1337"** scrolling across its LED
display:

![The ring's LED display showing the "1337" greeting](/images/pwnring/ring-display-1337.gif)

## Tap, type, walk away

The finished artifact next to its app — the new ring flashing its
**"1337"** greeting:

![New ring beside the app on the owner phone, showing "1337"](/images/pwnring/new-ring-demo.gif)

Recorded end-to-end run: tap the ring button → the ring types the prepared
payload on the victim phone as a plain BLE keyboard → ~1.2 s after the last
keystroke it leaves keyboard mode and drops the victim's connection on its
own → the owner phone auto-reconnects within seconds and holds. Logcat caught
the whole sequence: the victim's link dropping, then the owner's coming back —
nineteen seconds of "the ring just left", and nothing to touch on either
phone. The victim never saw a Disconnect.

The execution LED lighting green while the bench ring runs its typing demo:

![Ring execution LED glowing green during the live typing demo](/images/pwnring/led-demo.gif)

## The next move: a second ring

One gesture in the trick is still manual: the victim's phone pairing screen.
Commodity hardware turns even that into a natural motion — a programmable
NFC ring.

![A black programmable NFC ring resting on a wooden desk — off-the-shelf NFC rings like this are written from an Android phone and can carry a Bluetooth pairing profile](/images/pwnring/nfc-pair-ring.jpg)

These are cheap off-the-shelf NFC rings — the kind you program from an Android
phone — and one can carry a Bluetooth pairing profile. Worn on the same hand,
hidden on the palm side, a tap reads as *reaching for the phone*: the
pairing prompt appears while the hand is still up, looking like nothing at
all.

Pair that with the PwnRing — a plain BLE keyboard in keyboard mode — and the
two rings become one chain: the NFC ring fires the pairing gesture, the
PwnRing types the prepared payload the moment it's connected. Pairing and
typing happen inside a single natural hand movement. The one-shot self-release
closes the keyboard link ~1.2 s after the last keystroke, and the ring walks
away on its own. The victim never sees a Disconnect — they just saw a hand
reach for a phone.

Two rings, worn as jewelry, and the attack needs nothing else: no handler
phone, no laptop, no bench gear in sight. The pair-and-type chain rides
entirely off the rings themselves — the lowest-profile version of the trick is
also the one that looks like nothing at all. Two rings on a hand, and the most
conspicuous moment of the whole chain is someone checking their phone.

## What it taught me

- **Automation is the multiplier.** One scripted power cycle is a minute of my
  life; a thousand of them is a weekend. The agent doesn't get bored, and it
  doesn't skip steps when the receipts force it.
- **Receipts beat trust.** "It flashed fine" means nothing until a readback
  hash matches. Every claim in this project has a JSON next to it.
- **The LOG pin is the whole game.** A receive-only 2 Mbaud tap on the ring's
  own boot log turned an opaque BLE device into a legible one.
- **AI + real hardware still needs a human for the fun parts** — the soldering,
  the pad hunting, the "wait, what IS this pin" moments. The agent is the
  hands; I'm still the one who opens rings.

Repo: [`innerfirez/pwnring`](https://github.com/InnerFireZ/pwnring) (Android app,
original stock + latest beta bins, full source). If you like turning cheap BLE toys into
infrastructure, this is the template: open it, wire it, script it, and let the
agent do the boring half. Note it's experimental software — use it at your own
risk.
