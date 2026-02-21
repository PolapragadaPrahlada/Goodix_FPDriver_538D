
import os
import sys
import cv2 as cv
import numpy as np
import subprocess
import time
import socket

import goodix
import protocol
import tool

# --- Constants required for sensor operation ---
PMK_HASH = bytes.fromhex("66687aadf862bd776c8fc18b8e9f8e20089714856ee233b3902a591d0d5f2925")
PSK = bytes.fromhex("0000000000000000000000000000000000000000000000000000000000000000")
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

# --- Sensor Communication Class (Minimal Version) ---
class FingerprintSensor:
    def __init__(self, product_id=0x538d):
        self.product_id = product_id
        self.device = None
        print(f"FingerprintSensor initialized for Product ID: {hex(self.product_id)}")

    def initialize(self):
        if self.device: return True
        print("Initializing sensor...")
        self.device = goodix.Device(self.product_id, protocol.USBProtocol)
        self.device.nop()
        self.device.firmware_version()
        reply = self.device.preset_psk_read(0xbb020001, len(PMK_HASH), 0)
        if not reply[0] or reply[1] != 0xbb020001 or reply[2] != PMK_HASH:
             raise RuntimeError("Failed to validate PSK.")
        print("Device firmware and PSK are valid. Initialization successful.")
        return True

    def capture_image_to_file(self, output_path="verified_capture.tif"):
        """Captures a fingerprint, decodes it correctly, and saves it as a 16-bit TIFF image."""
        if not self.device: raise RuntimeError("Device not initialized.")
        
        print("Starting OpenSSL server for TLS handshake...")
        tls_server = subprocess.Popen(
            ["openssl", "s_server", "-nocert", "-psk", PSK.hex(), "-port", "4433", "-quiet"],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT
        )
        try:
            time.sleep(0.5)
            if not self.device.reset(True, False, 20)[0]: raise RuntimeError("Reset failed")
            self.device.read_sensor_register(0x0000, 4)
            self.device.read_otp()
            
            tls_client = socket.socket()
            try:
                tls_client.connect(("localhost", 4433))
                tool.connect_device(self.device, tls_client)
                if not self.device.upload_config_mcu(DEVICE_CONFIG): raise RuntimeError("Failed to upload config")
                self.device.mcu_switch_to_sleep_mode()
                self.device.query_mcu_state(b"\x01\x01\x01", False)
                down_payload = b"\x8c\x01\x28\x01\x22\x01\x28\x01\x24\x01\x91\x91\x8b\x8b\x96\x96\x91\x91\x98\x98\x90\x90\x92\x92\x88\x88"
                self.device.mcu_switch_to_fdt_down(down_payload + b"\x00", False)
                print("\n>>> Waiting for finger... Please place your finger on the sensor. <<<")
                self.device.mcu_switch_to_fdt_down(down_payload + b"\x01", True)
                print("Finger detected!")
                fdt_mode_payload = b"\x0d\x01\x28\x01\x22\x01\x28\x01\x24\x01\x91\x91\x8b\x8b\x96\x96\x91\x91\x98\x98\x90\x90\x92\x92\x88\x88"
                self.device.mcu_switch_to_fdt_mode(fdt_mode_payload + b"\x00", False)
                self.device.mcu_switch_to_fdt_mode(fdt_mode_payload + b"\x01", True)
                self.device.write_sensor_register(0x022c, b"\x05\x03")
                get_image_payload = b"\x41\x03\xa5\x00\x9f\x00\xa5\x00\xa1\x00"
                tls_client.sendall(self.device.mcu_get_image(get_image_payload, goodix.FLAGS_TRANSPORT_LAYER_SECURITY_DATA)[9:])
            finally:
                tls_client.close()

            decrypted_image_data = tls_server.stdout.read(7684)[:-4]
            
            # Use the CORRECT decoding function from tool.py
            image_array = tool.decode_image(decrypted_image_data)
            
            np_image_16bit = np.array(image_array, dtype=np.uint16).reshape((SENSOR_HEIGHT, SENSOR_WIDTH))
            
            cv.imwrite(output_path, np_image_16bit)
            print(f"Image captured correctly and saved to {output_path}")
            return output_path
        finally:
            print("Stopping OpenSSL server...")
            tls_server.terminate()
            tls_server.wait()

# --- Main Execution ---
def main():
    print("--- Save Verified TIFF Test ---")
    try:
        sensor = FingerprintSensor()
        sensor.initialize()
        sensor.capture_image_to_file()
        print("\nTest finished successfully. Please inspect 'verified_capture.tif'.")
    except Exception as e:
        print(f"\nAn error occurred: {e}")
        import traceback
        traceback.print_exc()

if __name__ == "__main__":
    main()
