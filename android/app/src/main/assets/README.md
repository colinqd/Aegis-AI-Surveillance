# Bundled model

`efficientdet_lite0.tflite` is the EfficientDet-Lite0 object detector published by TensorFlow
for the TFLite Task Library, with metadata embedded for on-device post-processing.

- Source: <https://storage.googleapis.com/download.tensorflow.org/models/tflite/task_library/object_detection/android/lite-model_efficientdet_lite0_detection_metadata_1.tflite>
- Origin: TensorFlow Lite Task Library model collection (EfficientDet-Lite0, COCO classes)
- Size: 4,563,519 bytes
- Licence: Apache License 2.0, as published by the TensorFlow project

It is stored as an app asset rather than downloaded at runtime so detection works offline and
cannot silently change under a running installation. Replacing it means shipping a new app
build, which is intentional: a detector swap changes what the product reports.

If the asset is removed, `AegisObjectDetector.create` returns null, the heartbeat reports
`ai_status = disabled`, and the app keeps working with frame-difference motion only.
