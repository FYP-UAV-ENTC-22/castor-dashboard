# Radio firmware

`multisik/` is MP SiK 2.6 from https://github.com/Project-GrADyS/SiK-multipoint (commit 6d0cc8d) with the changes in `patches/`. Licence in `multisik/COPYING`.
`stock/` is https://github.com/ArduPilot/SiK (commit dc90d9d), unmodified. Licence in `stock/COPYING`.

## Build (sdcc 4.2)

    cd multisik/Firmware
    rm -rf obj/hm_trp/radio~hm_trp
    make install~radio~hm_trp BOARDS=hm_trp NOYIELD=1 BASEWIN=160 NOUNLOCKRESET=1

The last step of `make` asks for python2 and fails. That is harmless; the image is `dst/radio~hm_trp.ihx` and is identical to `images/mpsik26_swarm_v2_hm_trp.ihx`. Check it with

    python3 ../../stock/Firmware/tools/check_code.py obj/hm_trp/radio~hm_trp/radio~hm_trp.ihx 4096

| Option | Effect |
|---|---|
| `NOYIELD=1` | Strict slots, drones cannot use the base window |
| `BASEWIN=160` | Base window 1.6 times longer |
| `NOUNLOCKRESET=1` | No self-reset when the base is lost |

## Flash

Connect one radio by USB, with no Pixhawk on it, then

    python3 stock/Firmware/tools/uploader.py --port /dev/ttyUSB0 images/mpsik26_swarm_v2_hm_trp.ihx

QGroundControl cannot flash these radios. Back up the settings first with `tools/backup_radio.py`. To restore a radio use `images/stock_ardupilot_sik_hm_trp.ihx`.

# Ground LoRa receiver (control panel)

`lora_ground/` is the firmware for the receiver on the laptop's USB: Seeed XIAO ESP32S3 + Wio-SX1262 (either kit
version, found by itself). It receives the payload ESP's status frame once a second and passes every packet to the
app as a text line (`PKT <rssi> <snr> <hex>`); the app (`gcs/swarmgcs/lora.py`) finds the port by the receiver's
`ALIVE castor-lora-ground` line and shows each drone's pose link on the Control page.

Radio, the same on both ends: 866.0 MHz, SF7, BW 125 kHz, CR 4/5, sync word 0x12, preamble 8, CRC on.

    pio run -d firmware/lora_ground -t upload --upload-port /dev/ttyACM0

(PlatformIO with the espressif32 platform and RadioLib 7.) A brand-new kit may need a manual bootloader entry once:
hold B, tap R, release B, flash, then press R.
