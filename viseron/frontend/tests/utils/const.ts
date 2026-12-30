// Same config as in the docs

// Example setup-status errors covering different source types.
export const MOCK_SETUP_STATUS_COMPONENTS = [
  {
    name: "ffmpeg",
    state: "failed",
    errors: [],
    validation_error:
      "required key not provided @ data['ffmpeg']['camera']['viseron_camera']['host']",
    domains: [],
  },
  {
    name: "darknet",
    state: "failed",
    errors: [
      {
        source: "import",
        message: "Failed to import component 'darknet': No module named 'cv2'",
        component_name: "darknet",
      },
    ],
    validation_error: null,
    domains: [],
  },
  {
    name: "mqtt",
    state: "failed",
    errors: [
      {
        source: "setup",
        message:
          "Failed to connect to MQTT broker at 192.168.1.10:1883: Connection refused",
        component_name: "mqtt",
      },
    ],
    validation_error: null,
    domains: [],
  },
  {
    name: "codeprojectai",
    state: "failed",
    errors: [
      {
        source: "setup_domains",
        message:
          "Failed to set up domain 'object_detector' for identifier 'viseron_camera'",
        component_name: "codeprojectai",
        domain: "object_detector",
        identifier: "viseron_camera",
      },
    ],
    validation_error: null,
    domains: [],
  },
  {
    name: "compreface",
    state: "failed",
    errors: [
      {
        source: "domain",
        message:
          "Domain 'face_recognition' for identifier 'viseron_camera' failed to set up, retrying in 30 seconds",
        component_name: "compreface",
        domain: "face_recognition",
        identifier: "viseron_camera",
      },
    ],
    validation_error: null,
    domains: [],
  },
];

// Entities served by the mocked `get_entities` command.
export const MOCK_ENTITIES = {
  "binary_sensor.camera1_object_detected": {
    entity_id: "binary_sensor.camera1_object_detected",
    state: "off",
    attributes: { name: "Camera 1 Object Detected", domain: "binary_sensor" },
  },
  "binary_sensor.camera1_motion_detected": {
    entity_id: "binary_sensor.camera1_motion_detected",
    state: "on",
    attributes: { name: "Camera 1 Motion Detected", domain: "binary_sensor" },
  },
  "toggle.camera2_connection": {
    entity_id: "toggle.camera2_connection",
    state: "on",
    attributes: { name: "Camera 2 Connection", domain: "toggle" },
  },
  "sensor.camera3_status": {
    entity_id: "sensor.camera3_status",
    state: "recording",
    attributes: { name: "Camera 3 Status", domain: "sensor" },
  },
};
