"""Seed MongoDB `component_specs` with one document per component (keyed by
part_number) and create the text index on datasheet_notes."""
from pymongo import ASCENDING, TEXT

from db import mongo

SPECS = [
    {"part_number": "RES-10K-0805", "category": "Resistor", "resistance": "10 kOhm", "tolerance": "1%", "power_rating": "0.125 W",
     "datasheet_notes": "Thick film chip resistor in 0805 package. Common pull-up value for I2C lines and microcontroller reset pins. Temperature coefficient 100 ppm/C. Suitable for reflow soldering."},
    {"part_number": "RES-220R-TH", "category": "Resistor", "resistance": "220 Ohm", "tolerance": "5%", "power_rating": "0.25 W",
     "datasheet_notes": "Carbon film through-hole resistor. Typical current limiting resistor for 5V LED indicators on breadboard prototypes. Colour bands red red brown gold."},
    {"part_number": "RES-1K-0603", "category": "Resistor", "resistance": "1 kOhm", "tolerance": "1%", "power_rating": "0.1 W",
     "datasheet_notes": "Thick film chip resistor 0603. Used as base resistor for transistor switching and as series termination. Halogen free, RoHS compliant."},
    {"part_number": "RES-4K7-TH", "category": "Resistor", "resistance": "4.7 kOhm", "tolerance": "1%", "power_rating": "0.25 W",
     "datasheet_notes": "Metal film through-hole resistor with low noise. Standard pull-up for one-wire temperature sensors like DS18B20 and I2C buses."},
    {"part_number": "CAP-100N-0805", "category": "Capacitor", "capacitance": "100 nF", "voltage_rating": "50 V", "dielectric": "X7R",
     "datasheet_notes": "Multilayer ceramic capacitor for decoupling and bypass next to every IC power pin. Stable X7R dielectric from -55C to 125C. Place close to VCC."},
    {"part_number": "CAP-10U-ELEC", "category": "Capacitor", "capacitance": "10 uF", "voltage_rating": "25 V", "dielectric": "Aluminium electrolytic",
     "datasheet_notes": "Radial aluminium electrolytic capacitor, polarized. Observe polarity: the stripe marks the negative lead. Used for bulk filtering on regulator output."},
    {"part_number": "CAP-1U-0603", "category": "Capacitor", "capacitance": "1 uF", "voltage_rating": "16 V", "dielectric": "X5R",
     "datasheet_notes": "Ceramic chip capacitor 0603 for LDO regulator stability and local decoupling. Capacitance derates with DC bias voltage."},
    {"part_number": "CAP-470U-ELEC", "category": "Capacitor", "capacitance": "470 uF", "voltage_rating": "35 V", "dielectric": "Aluminium electrolytic",
     "datasheet_notes": "Low ESR electrolytic capacitor for motor driver supply rails and power supply ripple smoothing. 105C rated, 2000 hour lifetime. Polarized."},
    {"part_number": "IC-ATMEGA328P", "category": "IC", "pin_count": 28, "package": "DIP-28",
     "datasheet_notes": "8-bit AVR microcontroller, 32 KB flash, 2 KB SRAM, 1 KB EEPROM, up to 20 MHz. Same chip used on the Arduino Uno. Supports SPI, I2C (TWI) and UART. Operating voltage 1.8 to 5.5 V."},
    {"part_number": "IC-NE555", "category": "IC", "pin_count": 8, "package": "DIP-8",
     "datasheet_notes": "Precision timer for astable and monostable operation. Generates PWM and clock pulses. Supply 4.5 to 16 V, output can sink or source 200 mA."},
    {"part_number": "IC-LM7805", "category": "IC", "pin_count": 3, "package": "TO-220",
     "datasheet_notes": "Fixed 5V linear voltage regulator, 1.5 A output with thermal shutdown and short circuit protection. Requires heatsink at high current. Input up to 35 V."},
    {"part_number": "IC-ESP32-WROOM", "category": "IC", "pin_count": 38, "package": "SMD module",
     "datasheet_notes": "Dual-core Xtensa microcontroller module with integrated WiFi and Bluetooth LE. 4 MB flash, 3.3 V logic only, not 5V tolerant. Ideal for IoT sensor nodes and MQTT telemetry."},
    {"part_number": "IC-L293D", "category": "IC", "pin_count": 16, "package": "DIP-16",
     "datasheet_notes": "Quadruple half-H driver for bidirectional DC motor control, 600 mA per channel, with internal clamp diodes. Common in line-follower robots and stepper motor projects."},
    {"part_number": "LED-RED-5MM", "category": "LED", "colour": "Red", "forward_voltage": "2.0 V", "forward_current": "20 mA",
     "datasheet_notes": "Diffused 5mm indicator LED, 625 nm wavelength, wide 60 degree viewing angle. Longer leg is the anode. Use a series current limiting resistor."},
    {"part_number": "LED-GRN-5MM", "category": "LED", "colour": "Green", "forward_voltage": "2.2 V", "forward_current": "20 mA",
     "datasheet_notes": "Diffused 5mm green indicator LED, 570 nm wavelength. Power-on and status indicator. Needs a current limiting resistor at 5V."},
    {"part_number": "LED-WS2812B", "category": "LED", "colour": "RGB", "forward_voltage": "5.0 V", "forward_current": "60 mA max",
     "datasheet_notes": "Addressable RGB LED with integrated driver, single-wire 800 kHz data protocol. Chain many pixels from one GPIO. Add a 100nF decoupling capacitor per pixel."},
    {"part_number": "TR-2N2222", "category": "Transistor", "type": "NPN BJT", "vce_max": "40 V", "ic_max": "600 mA", "hfe": "100-300",
     "datasheet_notes": "General purpose NPN switching transistor in TO-92. Drives relays, buzzers and small motors from microcontroller pins with a base resistor."},
    {"part_number": "TR-IRFZ44N", "category": "Transistor", "type": "N-channel MOSFET", "vds_max": "55 V", "id_max": "49 A", "rds_on": "17.5 mOhm",
     "datasheet_notes": "Power MOSFET in TO-220 for high current motor and LED strip switching. Gate threshold 2-4 V, so use a logic level gate driver from 3.3 V microcontrollers."},
]


def main():
    col = mongo()["component_specs"]
    col.drop()
    col.insert_many(SPECS)
    col.create_index([("part_number", ASCENDING)], unique=True)
    col.create_index([("datasheet_notes", TEXT)], name="datasheet_text")
    print("component_specs documents:", col.count_documents({}))
    print("indexes:", list(col.index_information().keys()))
    print("sample:", col.find_one({"part_number": "IC-ESP32-WROOM"}, {"_id": 0}))
    hits = col.find({"$text": {"$search": "motor"}}, {"_id": 0, "part_number": 1, "score": {"$meta": "textScore"}}) \
              .sort([("score", {"$meta": "textScore"})])
    print("text search 'motor':", [h["part_number"] for h in hits])


if __name__ == "__main__":
    main()
