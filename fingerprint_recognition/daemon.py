import json
import os
import socket
import subprocess
import time
import re
import math
import sys

import cv2 as cv
import numpy as np

# --- Local Project Imports ---
# Sensor communication
import goodix
import protocol
import tool

# Robust Image Processing Pipeline
from utils.normalization import normalize
from utils.segmentation import create_segmented_and_variance_images
from utils import orientation
from utils.frequency import ridge_freq
from utils.gabor_filter import gabor_filter
from utils.skeletonize import skeletonize
from utils.crossing_number import minutiae_at

# --- Constants ---
TARGET_FIRMWARE = "GF5298_GM168SEC_APP_13016"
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
TEMPLATE_FILE = 'templates.json'

class FingerprintSensor:
    """Handles communication with the Goodix 538D sensor."""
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

    def capture_image(self, temp_tiff_path="temp_finger.tif"):
        """Captures a fingerprint and saves it as a 16-bit TIFF image."""
        if not self.device: raise RuntimeError("Device not initialized.")
        print("Starting OpenSSL server...")
        tls_server = subprocess.Popen(
            ["openssl", "s_server", "-nocert", "-psk", PSK.hex(), "-port", "4433", "-quiet"],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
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
                print("\n>>> Waiting for finger... <<<")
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
            image_array = tool.decode_image(decrypted_image_data)
            np_image_16bit = np.array(image_array, dtype=np.uint16).reshape((SENSOR_HEIGHT, SENSOR_WIDTH))
            cv.imwrite(temp_tiff_path, np_image_16bit)
            print(f"Image captured and saved to {temp_tiff_path}")
            return temp_tiff_path
        finally:
            print("Stopping OpenSSL server...")
            tls_server.terminate()
            tls_server.wait()

class FingerprintProcessor:
    """Handles image processing, minutiae extraction, and matching."""
    def create_template_from_file(self, image_path):
        print(f"Processing image: {image_path}")
        input_img = cv.imread(image_path, -1) # Use -1 to load the full 16-bit depth
        if input_img is None: raise RuntimeError(f"Could not read image at {image_path}")
        
        block_size = 16
        normalized_img = normalize(input_img.copy(), float(100), float(100))
        (segmented_img, normim, mask) = create_segmented_and_variance_images(normalized_img, block_size, 0.2)
        angles = orientation.calculate_angles(normalized_img, W=block_size, smoth=False)
        freq = ridge_freq(normim, mask, angles, block_size, kernel_size=5, minWaveLength=5, maxWaveLength=15)
        gabor_img = gabor_filter(normim, angles, freq)
        thin_image = skeletonize(gabor_img)
        
        # The crossing_number function in this library returns an image, not a list.
        # We need to adapt it to return a list of minutiae.
        minutiae_list = self._extract_minutiae_from_cn_image(thin_image)
        
        if not minutiae_list:
            raise RuntimeError("Could not extract any minutiae points from the image.")
            
        print(f"Successfully extracted {len(minutiae_list)} minutiae points.")
        return minutiae_list

    def _extract_minutiae_from_cn_image(self, thin_image):
        """A custom extractor that uses the crossing_number logic to return a list."""
        minutiae = []
        # The library's crossing_number.minutiae_at expects a binarized 0/1 image
        binary_image = np.zeros_like(thin_image)
        binary_image[thin_image < 10] = 1.0
        binary_image = binary_image.astype(np.int8)

        (y, x) = thin_image.shape
        for i in range(1, x - 1):
            for j in range(1, y - 1):
                minutia_type = minutiae_at(binary_image, j, i, kernel_size=3)
                if minutia_type != "none":
                    minutiae.append({'x': i, 'y': j, 'type': minutia_type, 'angle': 0.0})
        return minutiae

    def match_templates(self, template1, template2, spatial_tolerance=8, angle_tolerance=15.0):
        """A robust alignment-based matching algorithm."""
        print("Matching templates...")
        if not template1 or not template2: return 0.0

        best_match_count = 0
        
        # Iterate through each minutia in template1 as a potential anchor point
        for m1_anchor in template1:
            # Iterate through each minutia in template2 as a potential anchor point
            for m2_anchor in template2:
                # Align template2 to template1 based on this anchor pair
                # Simple alignment: translate so anchors overlap, rotate so angles match.
                # Note: A real system uses more complex transforms (e.g., affine, homography)
                
                angle_diff = m1_anchor['angle'] - m2_anchor['angle']
                cos_a = math.cos(math.radians(angle_diff))
                sin_a = math.sin(math.radians(angle_diff))
                
                tx = m1_anchor['x'] - m2_anchor['x']
                ty = m1_anchor['y'] - m2_anchor['y']
                
                current_matches = 0
                
                # Check how many other points match with this alignment
                used_t2_indices = set()
                for m1 in template1:
                    for i, m2 in enumerate(template2):
                        if i in used_t2_indices: continue

                        # Apply the transformation to m2
                        m2_transformed_x = m2['x'] * cos_a - m2['y'] * sin_a + tx
                        m2_transformed_y = m2['x'] * sin_a + m2['y'] * cos_a + ty
                        m2_transformed_angle = m2['angle'] + angle_diff

                        dist = math.sqrt((m1['x'] - m2_transformed_x)**2 + (m1['y'] - m2_transformed_y)**2)
                        ang_diff = 180 - abs(abs(m1['angle'] - m2_transformed_angle) - 180)

                        if dist < spatial_tolerance and ang_diff < angle_tolerance and m1['type'] == m2['type']:
                            current_matches += 1
                            used_t2_indices.add(i)
                            break
                            
                if current_matches > best_match_count:
                    best_match_count = current_matches
        
        score = best_match_count / max(len(template1), len(template2))
        return score

def main():
    USERNAME = "prahlada"
    ENROLLED_TEMPLATE_FILE = 'enrolled_template.json'
    MATCH_SCORE_THRESHOLD = 0.20

    print("--- Goodix Fingerprint Authentication Engine ---")
    
    sensor = FingerprintSensor()
    processor = FingerprintProcessor()

    try:
        if not os.path.exists(ENROLLED_TEMPLATE_FILE):
            print(f"No enrolled template found. Starting enrollment for '{USERNAME}'...")
            sensor.initialize()
            
            image_file = sensor.capture_image()
            template = processor.create_template_from_file(image_file)
            
            with open(ENROLLED_TEMPLATE_FILE, 'w') as f:
                json.dump(template, f, indent=4)
            print(f"Enrollment successful. Template saved to {ENROLLED_TEMPLATE_FILE}.")
            os.remove(image_file)
        else:
            print("Enrolled template found. Starting verification...")
            with open(ENROLLED_TEMPLATE_FILE, 'r') as f:
                enrolled_template = json.load(f)
            
            sensor.initialize()
            live_image_file = sensor.capture_image()
            live_template = processor.create_template_from_file(live_image_file)
            
            match_score = processor.match_templates(enrolled_template, live_template)
            print(f"Final match score: {match_score:.2f}")

            if match_score > MATCH_SCORE_THRESHOLD:
                print("\n✅ Verification successful!")
            else:
                print("\n❌ Verification failed.")
            os.remove(live_image_file)

    except Exception as e:
        print(f"\nAn error occurred: {e}")
        import traceback
        traceback.print_exc()

if __name__ == "__main__":
    main()
