# IoT Room Temperature Controller

An ESP32 reads a DHT22 sensor and switches a fan or humidifier according to the room's temperature and relative humidity. A Raspberry Pi or laptop records both readings in SQLite and displays the last hour in a Dash web interface.

## Control rules

The ESP32 makes the switching decisions. The server records readings and plots trends.

| Temperature | Relative humidity | Fan | Humidifier |
| --- | --- | --- | --- |
| Below 25 °C or above 27 °C | Below 40% | Off | On |
| Below 25 °C or above 27 °C | Above 60% | On | Off |
| Any other combination | Any | Off | Off |

At exactly 25 °C, 27 °C, 40% RH or 60% RH, both relays are off. An independent LED lights above 30 °C. For example, at 28 °C and 50% RH the fan stays off.

## Hardware

![ESP32 wiring with DHT22 on GPIO4, fan relay on GPIO16 and humidifier relay on GPIO17](docs/ESP32-Circuit.png)

The diagram assumes an ESP32-WROOM board and a 5 V active-low relay module with 3.3 V compatible inputs. Check the board labels before wiring. [ESP32-WROVER boards reserve GPIO16 and GPIO17](https://docs.espressif.com/projects/esp-idf/en/v5.3/esp32/hw-reference/get-started-devkitc.html).

- **Sensor** — Connect DHT22 VCC to 3V3 and GND to ESP32 GND. If needed, add a [10 kΩ pull-up](https://learn.adafruit.com/dht/connecting-to-a-dhtxx-sensor) between DATA and 3V3.
- **Relay supply** — Connect regulated 5 V to VCC. Join the 5 V supply negative, relay GND and ESP32 GND. The bridge in the diagram marks a wire crossing without a junction.
- **Fan** — Route +12 V through COM1 and NO1 to fan positive. Connect fan negative to the 12 V supply negative.
- **Humidifier** — For a 5 V unit, route +5 V through COM2 and NO2 to humidifier positive. Return its negative to the 5 V supply negative. Verify the unit's voltage label before applying power.


| Component | ESP32 GPIO | Function |
| --- | --- | --- |
| DHT22 | 4 | Temperature and humidity data |
| Fan relay | 16 | Active-low output |
| Humidifier relay | 17 | Active-low output |
| Indicator LED | 2 | Active-high output |

[Relay assembly](docs/Project_Connections.jpg) · [Optional tilt mechanism](docs/Tilting_Setup.jpg)

The separate [tilt sketch](firmware/Tilt/Tilt.ino) uses pulse pin 2 and direction pin 3 on a second controller. It alternates direction every 50 pulses. The climate controller works independently.

## Run the dashboard

Use Python 3.12 on Linux or Raspberry Pi OS. From the repository root, run the following in Bash.

```bash
cd dashboard
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m unittest
export DEVICE_KEY="$(python -c 'import secrets; print(secrets.token_hex(32))')"
python app.py
```

Open [the local dashboard](http://127.0.0.1:8050/dashboard/). The server creates its database on startup. The test uses an independent in-memory database.

### Try it without hardware

Stop the server with Ctrl+C, then run this in the same shell to start it in the background and submit two sample readings.

```bash
python app.py &
server_pid=$!
sleep 5
for pair in temperature/28.5 humidity/65; do
  curl -fsS -H "X-Device-Key: $DEVICE_KEY" \
    -d "value=${pair#*/}" "http://127.0.0.1:8050/api/feeds/wemos1/${pair%/*}"
done
```

Both graphs should update within two seconds. Run `kill "$server_pid"` to stop the background server. Sample readings remain in the local database.

### Connect the ESP32

1. On the server, run `BIND_ADDRESS=0.0.0.0 python app.py` in the same shell. Use a trusted local network. The development server uses plain HTTP and the web graphs are visible to anyone who can reach it.
2. In [firmware/ClimateController](firmware/ClimateController), copy `secrets.example.h` to `secrets.h`. Enter your Wi-Fi details, the server's LAN IP and the same device key. Use `printf '%s\n' "$DEVICE_KEY"` privately to copy the key. Store it securely and reuse it after restarting your shell.
3. In Arduino IDE, install the ESP32 board package, Adafruit DHT sensor library and Adafruit Unified Sensor. Open `ClimateController.ino`, select the board and serial port, then upload.
4. Check the serial monitor for HTTP 200 responses. The sketch attempts uploads at least five seconds apart. The device identifier `wemos1` is retained for compatibility.

The server updates the registered key at startup. If you change it, update the sketch too. Older firmware that puts the key in the URL is incompatible with this version.

## Scope and limitations

- The dashboard reports measured conditions. The ESP32 sketch does not poll for manual commands or report actual relay states.
- Wi-Fi retries can delay the control loop. Failed sensor reads leave the previous outputs unchanged. This is a supervised bench prototype.
- The optional desktop client uses the same database. From the dashboard directory, install PyQt5 and Matplotlib, run `python database_setup.py` to set the local admin password, then run `python gui_app.py`. Desktop login applies only to that client.

## Verification

The [integration test](dashboard/test_app.py) checks dashboard access, rejected credentials, accepted readings, SQLite storage and the data plotted on both charts.
