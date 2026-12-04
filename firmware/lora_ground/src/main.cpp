// Ground LoRa receiver: XIAO ESP32S3 + Wio-SX1262 on the laptop's USB, for the app's control panel.
// It only passes packets through; the app (gcs/swarmgcs/lora.py) decodes them.
//
// Radio, must match the payload ESP: 866.0 MHz, SF7, BW 125 kHz, CR 4/5, sync word 0x12,
// preamble 8, CRC on. Wio-SX1262: TCXO 1.8 V on DIO3, DIO2 = RF switch, RXEN high in receive.
//
// USB serial lines (115200, text):
//   CASTOR-LORA-GROUND 1 <kit>          at start
//   ALIVE castor-lora-ground rx=<n> crc=<n> tx=<n>   every 2 s (the app finds the port by it)
//   PKT <rssi dBm> <snr dB> <hex>       every packet received with a good CRC
// Commands from the app (later: stream on/off for the payload):
//   TX <hex>                            send one packet, then listen again
#include <Arduino.h>
#include <SPI.h>
#include <RadioLib.h>

#define LORA_FREQ_MHZ 866.0
#define LORA_BW_KHZ 125.0
#define LORA_SF 7
#define LORA_CR 5
#define LORA_SYNCWORD 0x12
#define LORA_PREAMBLE 8
#define LORA_TCXO_V 1.8
#define LORA_TX_DBM 14

#define PIN_SCK 7
#define PIN_MISO 8
#define PIN_MOSI 9

struct Pinout { const char *name; int nss, dio1, rst, busy, rxen; };
static const Pinout pinouts[] = {
  {"B2B connector kit", 41, 39, 42, 40, 38},
  {"pin header version", 5, 2, 3, 4, 6},
};

static Module *mod;
static SX1262 *radio;
static const Pinout *found;
static volatile bool rxFlag;
static uint32_t nRx, nCrc, nTx, lastAlive;
static String line;

static void IRAM_ATTR onDio1() { rxFlag = true; }

static bool tryPinout(const Pinout &p) {
  mod = new Module(p.nss, p.dio1, p.rst, p.busy);
  radio = new SX1262(mod);
  int st = radio->begin(LORA_FREQ_MHZ, LORA_BW_KHZ, LORA_SF, LORA_CR, LORA_SYNCWORD, LORA_TX_DBM, LORA_PREAMBLE, LORA_TCXO_V);
  if (st != RADIOLIB_ERR_NONE) { delete radio; delete mod; return false; }
  radio->setRfSwitchPins(p.rxen, RADIOLIB_NC);
  radio->setDio2AsRfSwitch(true);
  radio->setCRC(true);
  found = &p;
  return true;
}

void setup() {
  Serial.begin(115200);
  SPI.begin(PIN_SCK, PIN_MISO, PIN_MOSI);
  while (!found) {
    for (const Pinout &p : pinouts) if (tryPinout(p)) break;
    if (!found) { Serial.println("ERROR castor-lora-ground: SX1262 not found, trying again"); delay(2000); }
  }
  radio->setPacketReceivedAction(onDio1);
  radio->startReceive();
  Serial.printf("CASTOR-LORA-GROUND 1 %s\n", found->name);
}

static int hexval(char c) {
  if (c >= '0' && c <= '9') return c - '0';
  c |= 0x20;
  return c >= 'a' && c <= 'f' ? c - 'a' + 10 : -1;
}

static void command(const String &c) {
  if (!c.startsWith("TX ")) return;
  uint8_t buf[255];
  size_t n = 0;
  for (size_t i = 3; i + 1 < c.length() && n < sizeof buf; i += 2) {
    int a = hexval(c[i]), b = hexval(c[i + 1]);
    if (a < 0 || b < 0) break;
    buf[n++] = a << 4 | b;
  }
  if (!n) return;
  int st = radio->transmit(buf, n);
  if (st == RADIOLIB_ERR_NONE) nTx++;
  Serial.printf("TXDONE %d\n", st);
  rxFlag = false;
  radio->startReceive();
}

void loop() {
  if (rxFlag) {
    rxFlag = false;
    uint8_t buf[255];
    size_t n = radio->getPacketLength();
    int st = radio->readData(buf, n > sizeof buf ? sizeof buf : n);
    if (st == RADIOLIB_ERR_NONE) {
      nRx++;
      Serial.printf("PKT %.1f %.1f ", radio->getRSSI(), radio->getSNR());
      for (size_t i = 0; i < n; i++) Serial.printf("%02x", buf[i]);
      Serial.println();
    } else if (st == RADIOLIB_ERR_CRC_MISMATCH) {
      nCrc++;
    }
    radio->startReceive();
  }
  while (Serial.available()) {
    char ch = Serial.read();
    if (ch == '\n') { line.trim(); command(line); line = ""; }
    else if (line.length() < 600) line += ch;
  }
  if (millis() - lastAlive >= 2000) {
    lastAlive = millis();
    Serial.printf("ALIVE castor-lora-ground rx=%lu crc=%lu tx=%lu\n", (unsigned long)nRx, (unsigned long)nCrc, (unsigned long)nTx);
  }
}
