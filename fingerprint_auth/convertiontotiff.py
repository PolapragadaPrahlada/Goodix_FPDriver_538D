from PIL import Image
import os

def convert_pgm_to_tif(pgm_path, tif_path):
    """
    Converts a PGM image file to a TIF image file using Pillow.

    :param pgm_path: Path to the input PGM file.
    :param tif_path: Path for the output TIF file.
    """
    try:
        # Open the PGM image file
        with Image.open(pgm_path) as img:
            # Save the image in TIF format
            # Pillow automatically handles the format conversion based on the file extension
            img.save(tif_path, format="TIFF")
        print(f"Successfully converted '{pgm_path}' to '{tif_path}'")
    except IOError as e:
        print(f"Error during conversion: {e}")

# Example Usage:
# Define your input and output file paths
input_pgm = 'fingerprint.pgm'
output_tif = 'output_image.tif'

# Create a dummy PGM file for demonstration if it doesn't exist
if not os.path.exists(input_pgm):
    # Create a simple 100x100 grayscale image (mode 'L')
    dummy_img = Image.new('L', (100, 100), color=128)
    dummy_img.save(input_pgm, format='PPM') # Use PPM as a stand-in, user will have PGM
    print(f"Created a dummy file '{input_pgm}' for demonstration.")

# Perform the conversion
convert_pgm_to_tif(input_pgm, output_tif)

