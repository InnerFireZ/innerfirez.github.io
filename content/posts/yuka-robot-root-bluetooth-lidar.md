---
title: "I Asked My AI to Help Reverse My Robot Mower"
date: 2026-11-28
lastmod: 2026-12-06
author: "Zachary Mitev"
draft: false
tags: ["hardware", "reverse-engineering", "hacking", "mammotion", "uart", "bluetooth", "linux", "lidar", "embedded"]
description: "Reverse engineering and hacking my Mammotion Yuka Mini 2 1000 robot mower: UART root access, firmware analysis, Bluetooth research and LiDAR mapping."
summary: "A hands-on Mammotion Yuka Mini 2 1000 reverse-engineering story: UART root access, firmware analysis, Bluetooth security research, LiDAR maps and an Android app, with help from AI."
images: ["/images/yuka/robot-exterior.png", "/images/yuka/compute-board-heatsink-removed.jpg"]
slug: "yuka-robot-root-bluetooth-lidar"
showToc: true
TocOpen: false
---

I bought a Mammotion Yuka Mini 2 1000 to cut grass. That was the sensible part of this project.

Then I looked at the cameras, the LiDAR and the computer inside it. Could I see what those sensors were seeing? Drive it from my laptop? Get a usable scan of the garden out of it? At that point, leaving it alone would have required more self-control than I had available.

I work in cybersecurity, and hacking my own hardware is part of the fun. This time I also had an AI assistant beside me. I handled the screws, cables and physical checks; it helped work through firmware, follow code in Ghidra and REA — an AI-assisted binary browser — and build the tools we needed. We made hypotheses, tested them and kept evidence — sometimes the hypothesis was wrong, sometimes our tool; the robot was good at settling arguments.

The first goal was a shell. A few days later, I had owner SSH, an Android app, a browser dashboard, camera access, and millions of recorded LiDAR points.

The method never varied once it was working: extract the firmware read-only, trace the startup scripts and config files, follow the binaries in Ghidra and REA, and confirm each claim with a narrow live observation.

Every number in this post came out of that loop.

**What you’ll learn:**

- How an unauthenticated U-Boot prompt becomes root on a Horizon X5 robot board — including the bootargs trick.
- The A/B-slot trap: why “it booted slot B” can lie about which binary is running.
- Why a Wi-Fi scan finds nothing to control: middleware pinned to loopback by design.
- A BLE path that reaches root command execution — and how it was verified without an exploit recipe.
- Decoding an unfamiliar LiDAR wire format live, and exporting your own 3D garden map.

{{< figure src="/images/yuka/robot-exterior.png" alt="Exterior of a Mammotion Yuka Mini 2 1000 showing its white body, cameras, LiDAR and wheels" caption="The Yuka Mini 2 1000 before the screwdrivers come out. Official product image." attr="Mammotion" attrlink="https://de.mammotion.com/products/yuka-mini-2-1000-maehroboter" width="680" align="center" >}}

## Inside the Mammotion Yuka Mini 2 1000

There were several boards to distinguish: motor and power electronics, a motor controller built on an STM32H562, and a fan-cooled compute board. A connector marked DEBUG on one board did not automatically lead to the Linux computer on another board.

An early measurement of roughly 3.3 V on a debug pin was a lead, not a UART identification. The useful connector eventually turned up on the compute board, labelled **调试串口**: debug serial.

With the USB-to-UART adapter connected and its power pin left disconnected, we got readable output at **115200 baud, 8N1**. The boot log gave us a much better starting point: Horizon X5, U-Boot, Linux and Buildroot. Later inspection confirmed **eight Cortex-A55 cores, 2 GiB of RAM and nominally 32 GB of eMMC**.

There was a fairly capable Linux machine in there. It just happened to have wheels and a cutting deck.

{{< figure src="/images/yuka/robot-opened.jpg" alt="Opened Yuka mower with its connected boards, wiring and heatsinks exposed" caption="The starting point: several boards, plenty of wiring, and no reason to assume the first debug header would be the right one." width="580" align="center" >}}

{{< figure src="/images/yuka/compute-board-heatsink-removed.jpg" alt="Mammotion Yuka Mini 2 1000 compute board on the workbench beside its removed heatsink and pink thermal interface material" caption="With the heatsink lifted off, the compute board and its connectors are much easier to inspect." width="580" align="center" >}}

## How this robot actually works {#architecture}

Before the hacking, the useful background. Mapping the extracted firmware showed a conventional embedded design in the best sense — and understanding it explained most of what came later.

{{< figure src="/images/yuka/robot-data-path.svg" alt="Diagram of the Yuka data path: stereo cameras and LiDAR feed a Horizon X5 Linux compute board; commands cross mcuproxy to an STM32 MCU that drives motors, blades and lights; CycloneDDS middleware is loopback-only; your tools observe from inside the box" caption="The whole machine at a glance. Cameras and LiDAR feed a Linux SoC; motion leaves through a serial bridge to an STM32. All middleware traffic lives on loopback." link="/images/yuka/robot-data-path.svg" >}}

The boot path is plain SysV init: `rcS` runs ordered `S??*` scripts that mount partitions and load modules, then hand off to `/app/init.sh`:

{{< figure src="/images/yuka/boot-chain.svg" link="/images/yuka/boot-chain.svg" alt="Boot chain diagram: SysV init runlevel 3, then rcS running ordered S?? startup scripts that mount partitions and load kernel modules, then A/B slot aliases where system and app slots can differ after OTA, then /app/init.sh starting the robot stack and process supervisor" caption="Boot path, straight out of the extracted startup scripts." >}}

Three findings shaped everything after that, and none of them was where I expected.

The first was the update scheme. It is an ordinary A/B-slot design — but after an OTA, the system slot and the app slot can point at different copies of the software. “It booted slot B” turned out not to be a reliable answer to “which binary is running,” a distinction I kept getting wrong in my head until the startup scripts set me straight.

The second was physical: the Linux computer never touches the motors. Wheels, blades and lights belong to a separate real-time microcontroller — an STM32H562 — and a bridge process forwards chassis commands to it over internal serial links running at more than ten times the debug console’s speed. Confusing the two wastes an evening.

{{< figure src="/images/yuka/drive-chain.svg" link="/images/yuka/drive-chain.svg" alt="Drive chain diagram: phone or laptop sends BLE commands to the robot’s BLE daemon and system services, which publish a chassis command topic that never leaves the box; mcuproxy bridges it over serial to the STM32H562 real-time MCU that drives motors and blade, with a guard loop sending zero-speed frames when telemetry goes stale" caption="How a drive command becomes motion: every hop traced in the firmware, with a guard loop that zero-speeds a stale session." >}}

The third reframed the whole project: the robot’s “network” is mostly fiction. Its message middleware, CycloneDDS, carries 135 topics — lidar scans, camera images, chassis commands — but it is bound to loopback, and startup firewall rules reject that traffic from anything but loopback. A Wi-Fi scan would never find a control port, because there isn’t one. Every control path we saw ran through Bluetooth or the cloud. That single fact explains the dead ends better than anything else in this post.

Recovering the topic table was a static-analysis win — it came straight out of the middleware library, checksum-verified, and small per-process config files named the camera as writer, perception as reader: the pipeline was legible before a single packet was captured.

The supervisor inside that box restarts missing services — sensible for a garden, awkward for analysis: killing “just one process” can trigger coordinated restarts tied to update and map-recovery flags.

That was the machine we inherited. Most of the work that followed was about its edges.

## A login password, then a bootloader prompt

The Linux console wanted a password. One documented development-board default failed, and I stopped guessing. Interrupting U-Boot was more productive: it gave us an unauthenticated `Hobot>` prompt.

We could inspect the partition table and read files from eMMC. There were **24 GPT partitions**, including separate system and application slots. U-Boot also accepted temporary kernel arguments:

```text
setenv bootargs 'init=/bin/sh rdinit=/bin/sh ro'
boot
```

The next boot launched `/bin/sh` instead of normal init. We checked `id`: **UID 0**. We also checked the process identity: the shell itself was PID 1.

That distinction matters at the terminal: exiting a PID-1 shell can panic the kernel. No `saveenv` meant a restart restored ordinary startup, and the vendor password stayed unchanged.

The boot log printed successful signature checks too — this bootloader accepted altered init arguments. It did not prove that every secure-boot check could be bypassed.

## Getting the firmware off without spending a week on UART

A shell was useful. Copying a full 32 GB image through the serial cable sounded less useful.

The compute board had a USB-A host socket occupied by a removable connectivity dongle. Because it was a host port, the practical extraction device was a flash drive. With power off, I swapped the dongle for a **64 GB Kingston drive**.

{{< figure src="/images/yuka/usb-firmware-extraction.jpg" alt="64 GB Kingston USB flash drive connected to the Yuka compute board beside its cooling fan during firmware extraction" caption="The 64 GB Kingston drive in the compute board’s USB host socket, ready to receive the firmware backup. The fan and heatsink stayed in place." >}}

The red cable in the photo is mine — my own UART adapter run, the way into the machine’s console. Everything after that started from it.

Back in the recovery shell, we verified the external disk’s identity before formatting its partition as exFAT. FAT32’s 4 GB file limit would not have accommodated the full **32 GB** eMMC image.

From the recovery shell, we marked the eMMC read-only and copied the main user area, two boot regions and selected filesystem archives — startup scripts, binaries, configuration, factory data, user storage — onto the drive. The microcontrollers’ own memories were not included.

{{< figure src="/images/yuka/emmc-detail.png" alt="Close-up of the FORESEE eMMC package on the compute board" caption="The compute board’s eMMC. The acquisition covered its main user area and separate boot regions; other processors remained separate targets." >}}

One qualification belongs in the story: I stopped the final whole-image checksum pass. The expected byte count was present, but the full image remains marked **unverified**. Smaller exports had completed their own checks. A complete-looking file and a verified acquisition are different claims.

After flushing and unmounting the drive, I moved it to the laptop and retained the original USB copy. From then on, most questions could start with the extracted files instead of another trip inside the mower. The extraction was deliberate about scale: the current app alone yielded 1,295 regular files, **268 distinct ELF binaries** and **1,858 declared library dependencies**, every file hash-pinned so a different build could not silently masquerade as the one we analysed.

## Root is nicer when you can close the case

I wanted normal robot operation and a shell at the same time. Catching U-Boot with the case open every time was going to get old quickly.

We hung owner SSH on **TCP 33090** from an existing optional startup hook, files in writable userdata, vendor partitions left read-only. The daemon got its own process name because a vendor stop script used `killall sshd` — an inconvenient surprise for a second instance called `sshd`.

The laptop generated an Ed25519 client key, and only its public half went to the robot. The robot generated its server identity; we pinned that key from the UART console before trusting network access. A later owner account also provided password-based access with UID 0, through a bind-mounted account entry. We left the original vendor root password alone.

After a normal reboot, SSH returned UID 0 while PID 1 was ordinary `init` and the robot applications were running. The setup even survived one app-driven firmware update, which was encouraging without being a promise about future updates.

We also broke things ourselves. An early listener could start before Wi-Fi had an address and remain reachable only on loopback. Later, our key validator rejected a legitimate restricted key and prevented startup. Those were bugs in our additions. Fixing them and checking another normal reboot was part of making owner access useful.

## Bluetooth led somewhere more interesting than battery status

Ordinary Bluetooth control came first. Using the existing PyMammotion project, we read status and sent manual-drive commands. With the blade removed for testing, the first confirmed movement was about **two centimetres**. A modest distance, but a very satisfying one.

Following the Bluetooth request path through the firmware then revealed an undocumented maintenance route with a much larger consequence: it could reach Linux command execution.

We verified **root command execution over Bluetooth on my robot**, through the existing owner BLE connection. The initial request for command output did not produce a usable reply, so we used a harmless temporary marker as an independent witness. SSH established that it was absent before the Bluetooth request and present afterwards, owned by UID 0. We removed it after checking.

The command travelled over Bluetooth; SSH was how we verified the result. We did not establish whether an unrelated, previously unpaired client could reach the same path, and this test says nothing about internet exposure or every firmware version.

The class of finding matters more than the payload. Bluetooth is not an exotic side door here — it is how the official app talks to the robot, and every unit of this model line has it. A request path that reaches root command execution makes the normal pairing model part of the root trust boundary: anyone who can complete a pairing inherits a machine that drives with a blade, sitting on a home network. The verified claim stays narrow — my robot, firmware 2.3.30.26, my owner connection — but this is the shape of finding vendors patch quietly.

I am withholding the Bluetooth trigger, message construction and authorization details. The finding belongs in the account of what we learned; the public post does not need to provide an exploit recipe. Nothing here should be read as a claim that vendor remediation has been confirmed.

## An Android app for my own robot

We also built **Yuka Explorer**, an Android app that puts robot status, battery information, directional controls, task actions and lights on the phone. Because the robot exposes no LAN control API to talk to — loopback DDS and all — the app goes straight to Bluetooth, the same services the official app speaks to. Drive requests reuse the same normalized input and guard loop as the laptop controller, so phone and terminal never disagree about who can move the robot. It can capture camera snapshots over Wi-Fi or Bluetooth, open an authenticated owner SSH terminal over a Bluetooth link — useful when the laptop is indoors and the robot is at the far fence — and request recovery of owner access if an update clears keys. It gives me a practical way to inspect and control my mower without bringing the laptop into the garden.

## The LiDAR finally gets a window

The firmware backup already contained **PCD point clouds**, ground-cloud files and navigation rasters. One saved global cloud held **28,685 points**. We could inspect those before solving live acquisition.

Fresh scans came from the local `lidar_data` DDS topic, but the packaged subscriber’s generic decoder misread the sample — our first numbers were misleading. A subscriber printing data is not proof that it understands the data.

We launched a fresh subscriber under the installed debugger, stopped in its receive callback and copied the valid native sample span. The debugger controlled our observer, not the robot’s normal mapping or sensor processes. Checking the header, record stride and payload length gave us a defensible decoder.

One accepted snapshot contained **14,400 input entries**, of which **6,361** had usable finite XYZ coordinates. Treating the whole buffer as tightly packed XYZ floats would have drawn something, but it would have been nonsense.

Soon I could stand in front of the robot and watch the cloud change on the laptop. The first viewer updated every few seconds. It was already fun; rotating a larger recording was considerably less fun until we reduced the rendering work during interaction.

## How a scan became a map

A live scan shows the scene relative to a sensor at that moment. Accumulating a scene while the robot moves requires more: where the sensor was, how it was oriented, and when each point was measured. Simply appending every scan would smear movement into the geometry.

We traced the native mapping code to recover the sensor-to-IMU and IMU-to-body transforms, the local pose representation, and the direction of the coordinate conversion. This was a place where decompiler output needed checking against instructions: a hidden return register had made one matrix helper’s recovered signature misleading.

The accumulator used each point’s timestamp to find surrounding pose samples, interpolated translation and rotation, and applied the recovered transform chain. Points without a valid temporal bracket were rejected and counted. No nearest-pose shortcuts, no extrapolation.

The progression was measurable. An early accepted recording combined **30 scans and 300 poses** into **268,868 finite, pose-bracketed points**. Continuous collection later produced an owner recording of **949 scans and 8,316,529 points**, spanning roughly eight minutes including startup and final checks.

Those counts show that collection and export worked. They do not, by themselves, validate dimensions, moving-map accuracy or alignment with the vendor’s saved yard map. The coordinate units and global registration still needed independent physical checks.

{{< figure src="/images/yuka/dashboard-overview.png" alt="Yuka Explorer browser dashboard showing a saved-frame-map 3D pointcloud preview with Build live map and Stop and save buttons, PLY and PCD export controls, perception history thumbnails, telemetry tiles and idle Bluetooth and driving panels" caption="The current dashboard with a saved-frame-map copy loaded: 139 pose-matched frames, 309,509 finite points in this view, 77,378 rendered in the preview. Live-map building, PLY/PCD export and perception history are visible; camera preview, Bluetooth link and driving stand idle." >}}

The dashboard now offers **Build live map** and **Stop & save**, with an accumulating preview. It displays a bounded sample to keep the browser responsive, while full PLY and PCD exports retain all accepted points. I can now build my own 3D map of the garden the way I want it, export it as a standard point-cloud file, and take it with me — open it in CloudCompare, keep it as a record, or reuse it later without the vendor app or its cloud.

One recording failed safely: a local-pose validity guard tripped mid-run. Rather than stitch through uncertainty, the tool now keeps labelled, unverified segments after interruptions — and a failed capture never overwrites the previous accepted map. Segment recovery was deployed, but not yet physically tested.

There is a second useful map source too. We decoded saved vendor frame poses and associated point-cloud chunks. A newer saved copy yielded **309,509 finite points** in a reconstructed historical view. That is a different product from the live scanner or our local accumulator, and the dashboard keeps those views distinct.

## What the robot sees around it {#robot-vision}

The point cloud is only one view of the scene. The saved perception output was even more interesting to browse: matched groups containing left and right camera images, a disparity visualization, and the robot’s segmentation image with boxed numeric annotations.

{{< figure src="/images/yuka/perception-pipeline.svg" link="/images/yuka/perception-pipeline.svg" alt="Vision pipeline diagram: stereo cameras feed a hardware ISP/VSE image path, then serial-gated GDC lens correction, shared-memory frame segments, and an accelerated perception node producing segmentation with boxes and a disparity view" caption="Vision under the hood: lens correction gated per robot, frames that cross as shared memory, and perception running at a bounded target rate." >}}

{{< figure src="/images/yuka/robot-perception-redacted.png" alt="Archived dashboard view of left and right garden images, a grayscale disparity image and colourful vendor segmentation with numeric boxes" caption="The robot’s saved view of a tree and the surrounding garden: stereo images above, vendor disparity and segmentation below. This is an archived observation, not a live display. House details are blurred for privacy." >}}

Seeing all four images together made the perception pipeline much easier to reason about than reading topic names in a registry.

Labels need care: the disparity JPEG holds visualization pixels, not metres, and the boxed numbers are real vendor output whose class mapping we never verified. I am not going to turn a raw ID into “person” or “tree” because it looks plausible in one picture.

We also tried stereo matching on the laptop using a timestamp-matched pair from older encoded camera recordings. OpenCV produced a colour-coded **relative disparity** study, with black where it accepted no match. That was our own experiment, separate from the robot’s internal disparity output.

{{< figure src="/images/yuka/relative-disparity-redacted.png" alt="Dashboard stereo study showing an archived grayscale garden image beside a coloured relative disparity estimate" caption="A separate host-computed stereo experiment. The colour image is relative disparity, not the robot’s internal depth result or calibrated metric depth. House details in the camera image are blurred for privacy." >}}

The dashboard grew a chronological perception history: we imported **30 complete four-image sets** from a prior outdoor task, and new matched sets can be retained while watching recordings and downloaded as a group. Saved observations — not a live stream, and no proof of what triggered each recording.

{{< figure src="/images/yuka/perception-history.png" alt="Perception history in the dashboard showing chronological garden camera images beside their vendor segmentation views" caption="Perception history from a prior outdoor task. Matched image groups stay together, so I can inspect the scene alongside the corresponding vendor output." >}}

We recovered historical coverage reports as well: **48 reports, 11,557 separate paths and 60,244 stored points**. They give a useful view of the geometry saved with previous work reports. They are not an exact wheel track, a live route plan or a GPS-aligned overlay on the cloud.

{{< figure src="/images/yuka/coverage-history.png" alt="Historical coverage report rendered as separate blue path segments with gaps around areas in the garden" caption="A decoded historical coverage report: 162 separate paths in this selected report. The renderer preserves their boundaries instead of inventing connections between them." >}}

## Where the AI helped

The useful division of work was straightforward. I could make a measurement, reconnect a board, listen to a speaker or watch the robot move. The assistant could help follow references across binaries, compare layouts, draft decoders and turn a one-off experiment into a usable tool. Keeping the project notes and receipts meant we could return to a question without relying on either of us remembering it perfectly.

It needed checking. A plausible function name did not prove a coordinate frame. A log line saying SSH started did not prove a listener was reachable. A nicely rendered cloud could still come from a wrong stride. Some of our most useful progress came from finding those mistakes early enough to correct them. The toolchain itself stayed boring: Ghidra and REA for the binaries, scrcpy and adb for the phone, OpenCV for the stereo experiment, CloudCompare for point clouds, Python with PyMammotion for Bluetooth.

## Lessons, and what is next

Three habits did most of the work, and none of them is tooling:

- **Output is not understanding.** The subscriber printing LiDAR “data” proved nothing until a decoder was checked against the wire format. A pretty render still comes from whatever stride you assume.
- **Verify with a witness, not a claim.** The marker file that SSH proved absent before the Bluetooth request and present after it is stronger evidence than any log line the robot could write about itself.
- **AI buys breadth, not correctness.** It reads binaries fast and drafts decoders faster. The human half is still the loop: hypothesis, witness, check.

And the order generalises. On a consumer robot with this stack, read the startup scripts first, then the middleware registry inside the shared libraries, and only then the binaries. The bootloader and the update scheme usually tell you more about where the edges are than any single exploit does. This mower is one device; full Linux inside a garden machine, a BLE control plane and loopback-only middleware are a pattern I would expect to find in more of them.

Where this goes next is honest: physical map accuracy and registration against the vendor’s saved yard map, physical validation of some control paths, and continuous mapping while patrolling remain open. Voice changes are underway: custom WAV clips can already be played through the robot’s speaker over the owner SSH — verified on the real robot — and the full voice pack, Half-Life 2 files included, comes later. Those are good reasons to keep investigating.

The grass is still there too. Apparently that was the original project.
