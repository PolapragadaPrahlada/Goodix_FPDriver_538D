
import hashlib
import hmac
import random
import re
import socket
import struct
import subprocess
import time

# --- Local Project Imports ---
import goodix
import protocol
import tool

# --- Constants ---
TARGET_FIRMWARE = "GF5298_GM168SEC_APP_13016"
IAP_FIRMWARE = "MILAN_GM168SEC_IAP_10007"
VALID_FIRMWARE = "GF5298_GM168SEC_APP_130[0-9]{2}"
PSK = bytes.fromhex("0000000000000000000000000000000000000000000000000000000000000000")
PMK_HASH = bytes.fromhex("66687aadf862bd776c8fc18b8e9f8e20089714856ee233b3902a591d0d5f2925")
DEVICE_CONFIG = bytes.fromhex(
    "701160712c9d2cc91ce518fd00fd00fd03ba000180ca0008008400bec38600b1"
    "b68800baba8a00b3b38c00bcbc8e00b1b19000bbbb9200b1b194000000960000"
    "00980000009a000000d2000000d4000000d6000000d800000050000105d00000"
    "00700000007200785674003412200010402a0102042200012024003200800001"
    "005c000101560024205800010232000402660000027c00005882007f082a0182"
    "072200012024001400800001405c00e700560006145800040232000c02660000"
    "027c000058820080082a0108005c000101540000016200080464001000660000"
    "027c0000582a0108005c00dc005200080054000001660000027c00005820c51d")
SENSOR_WIDTH = 80
SENSOR_HEIGHT = 64

def run_driver(device: goodix.Device):
    """
    The core logic to capture a single fingerprint image.
    """
    print("Starting OpenSSL server for TLS handshake...")
    tls_server = subprocess.Popen(
        ["openssl", "s_server", "-nocert", "-psk", PSK.hex(), "-port", "4433", "-quiet"],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    
    try:
        time.sleep(0.5)
        if not device.reset(True, False, 20)[0]:
            raise ValueError("Reset failed")

        device.read_sensor_register(0x0000, 4)
        device.read_otp()

        print("Connecting to TLS server...")
        tls_client = socket.socket()
        tls_client.connect(("localhost", 4433))

        try:
            tool.connect_device(device, tls_client)
            print("TLS connection successful.")

            if not device.upload_config_mcu(DEVICE_CONFIG):
                raise ValueError("Failed to upload config")

            device.mcu_switch_to_sleep_mode()
            device.query_mcu_state(b"\x01\x01\x01", False)

            down_payload = b"\x8c\x01\x28\x01\x22\x01\x28\x01\x24\x01\x91\x91\x8b\x8b\x96\x96\x91\x91\x98\x98\x90\x90\x92\x92\x88\x88"
            device.mcu_switch_to_fdt_down(down_payload + b"\x00", False)

            print("\n>>> Waiting for finger... Please place your finger on the sensor. <<<")
            device.mcu_switch_to_fdt_down(down_payload + b"\x01", True)
            print("Finger detected!")

            fdt_mode_payload = b"\x0d\x01\x28\x01\x22\x01\x28\x01\x24\x01\x91\x91\x8b\x8b\x96\x96\x91\x91\x98\x98\x90\x90\x92\x92\x88\x88"
            device.mcu_switch_to_fdt_mode(fdt_mode_payload + b"\x00", False)
            device.mcu_switch_to_fdt_mode(fdt_mode_payload + b"\x01", True)

            device.write_sensor_register(0x022c, b"\x05\x03")

            get_image_payload = b"\x41\x03\xa5\x00\x9f\x00\xa5\x00\xa1\x00"
            tls_client.sendall(device.mcu_get_image(get_image_payload, goodix.FLAGS_TRANSPORT_LAYER_SECURITY_DATA)[9:])

            print("Reading decrypted image from server...")
            decrypted_image_data = tls_server.stdout.read(7684)[:-4]
            
            print("Decoding image data...")
            image_array = tool.decode_image(decrypted_image_data)

            print("Saving image to fingerprint_auth/fingerprint.pgm...")
            tool.write_pgm(image_array, SENSOR_WIDTH, SENSOR_HEIGHT, "fingerprint_auth/fingerprint.pgm")
            print("Image saved successfully.")

        finally:
            print("Closing TLS client.")
            tls_client.close()
    finally:
        print("Terminating OpenSSL server.")
        tls_server.terminate()
        tls_server.wait()

def main():
    """
    Main entry point. Initializes the device and runs the capture driver.
    """
    product_id = 0x538d # Your specific device ID

    # We are removing the firmware flashing logic for safety and simplicity.
    # The script will now only focus on capturing an image.

    print("--- Simplified Fingerprint Capture ---")

    try:
        device = goodix.Device(product_id, protocol.USBProtocol)
        device.nop()

        firmware_version = device.firmware_version()
        print(f"Firmware: {firmware_version}")
        
        # Check firmware and PSK
        if not re.fullmatch(TARGET_FIRMWARE, firmware_version):
            raise RuntimeError(f"Firmware '{firmware_version}' is not the expected target '{TARGET_FIRMWARE}'.")

        reply = device.preset_psk_read(0xbb020001, len(PMK_HASH), 0)
        if not reply[0] or reply[1] != 0xbb020001 or reply[2] != PMK_HASH:
             raise RuntimeError("Failed to validate PSK.")

        print("Device is ready.")
        run_driver(device)

    except Exception as e:
        print(f"\nAn error occurred: {e}")
        import traceback
        traceback.print_exc()

if __name__ == "__main__":
    main()
