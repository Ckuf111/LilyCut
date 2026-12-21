# Optional models

## Invisible watermark

Download Meta VideoSeal (TorchScript, MIT license) into this folder:

https://dl.fbaipublicfiles.com/videoseal/y_256b_img.jit

Keep the file name `y_256b_img.jit`. Without it Lily Cut simply skips the invisible watermark.

## Face detection for the head-locked camera

Download YuNet from OpenCV Zoo into this folder:

https://github.com/opencv/opencv_zoo/raw/main/models/face_detection_yunet/face_detection_yunet_2023mar.onnx

Without it the face is found with a simpler detector.
