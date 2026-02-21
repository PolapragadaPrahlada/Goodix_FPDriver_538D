
import cv2 as cv
from glob import glob
import os
import numpy as np

# Import all the necessary utility functions from the project
from fingerprint_recognition.utils.poincare import calculate_singularities
from fingerprint_recognition.utils.segmentation import create_segmented_and_variance_images
from fingerprint_recognition.utils.normalization import normalize
from fingerprint_recognition.utils.gabor_filter import gabor_filter
from fingerprint_recognition.utils.frequency import ridge_freq
from fingerprint_recognition.utils import orientation
from fingerprint_recognition.utils.crossing_number import calculate_minutiaes
from fingerprint_recognition.utils.skeletonize import skeletonize

def run_and_save_pipeline_steps(input_image_path, output_dir):
    """
    Runs the full fingerprint processing pipeline on a single image and saves 
    the output of each step to the specified directory.
    """
    print(f"Processing image: {input_image_path}")

    # Create output directory if it doesn't exist
    os.makedirs(output_dir, exist_ok=True)
    print(f"Saving step-by-step results to: {output_dir}")

    # Read the input image
    input_img = cv.imread(input_image_path, 0)
    if input_img is None:
        print(f"Error: Could not read image at {input_image_path}")
        return

    # --- Start of Pipeline ---

    block_size = 16

    # Step 1: Normalization
    print("Step 1: Normalizing image...")
    normalized_img = normalize(input_img.copy(), float(100), float(100))
    cv.imwrite(os.path.join(output_dir, "1_normalized.png"), normalized_img)

    # Step 2: Segmentation and ROI Masking
    print("Step 2: Segmenting fingerprint area...")
    (segmented_img, normim, mask) = create_segmented_and_variance_images(normalized_img, block_size, 0.2)
    cv.imwrite(os.path.join(output_dir, "2_segmented.png"), segmented_img)

    # Step 3: Orientation Estimation
    print("Step 3: Estimating ridge orientation...")
    angles = orientation.calculate_angles(normalized_img, W=block_size, smoth=False)
    orientation_img = orientation.visualize_angles(segmented_img, mask, angles, W=block_size)
    cv.imwrite(os.path.join(output_dir, "3_orientation.png"), orientation_img)

    # Step 4: Frequency Estimation
    print("Step 4: Estimating ridge frequency...")
    freq = ridge_freq(normim, mask, angles, block_size, kernel_size=5, minWaveLength=5, maxWaveLength=15)
    # The frequency map itself is not easily visualizable, so we skip saving it as a standalone image.

    # Step 5: Gabor Filtering
    print("Step 5: Applying Gabor filter for enhancement...")
    gabor_img = gabor_filter(normim, angles, freq)
    cv.imwrite(os.path.join(output_dir, "4_gabor_filtered.png"), gabor_img)

    # Step 6: Skeletonization (Thinning)
    print("Step 6: Thinning ridges to a single pixel...")
    thin_image = skeletonize(gabor_img)
    cv.imwrite(os.path.join(output_dir, "5_skeletonized.png"), thin_image)

    # Step 7: Minutiae Extraction
    print("Step 7: Extracting and marking minutiae...")
    minutiae_img = calculate_minutiaes(thin_image)
    cv.imwrite(os.path.join(output_dir, "6_minutiae.png"), minutiae_img)
    
    # Step 8: Singularity Detection
    print("Step 8: Detecting and marking singularities...")
    singularities_img = calculate_singularities(thin_image, angles, 1, block_size, mask)
    cv.imwrite(os.path.join(output_dir, "7_singularities.png"), singularities_img)
    
    print("\nPipeline complete. All step images have been saved.")


if __name__ == '__main__':
    # Get the path to the directory where this script is located
    script_dir = os.path.dirname(os.path.realpath(__file__))
    
    # Define input and output directories relative to the script's location
    img_dir = os.path.join(script_dir, 'fingerprint_recognition/sample_inputs/')
    output_dir = os.path.join(script_dir, 'fingerprint_recognition/output/')
    
    # Find the first image file in the input directory
    image_paths = glob(os.path.join(img_dir, '*'))
    if not image_paths:
        print(f"Error: No images found in {img_dir}. Please add a sample fingerprint image.")
    else:
        first_image_path = image_paths[0]
        run_and_save_pipeline_steps(first_image_path, output_dir)
