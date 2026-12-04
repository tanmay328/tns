import {
  CORE_SCHEMA,
  DUMP_SCHEMA,
  NOT_RESOLVED,
  defineScalarTag,
  dump as yamlDump,
  load as yamlLoad,
} from "js-yaml";

import * as types from "lib/types";

const SECRET_PREFIX = "!secret ";

const secretTag = defineScalarTag("!secret", {
  resolve: (source: string) => {
    const trimmed = source.trim();
    return trimmed ? `${SECRET_PREFIX}${trimmed}` : NOT_RESOLVED;
  },
  identify: (data: unknown) =>
    typeof data === "string" && data.startsWith(SECRET_PREFIX),
  represent: (data: string) => data.slice(SECRET_PREFIX.length).trim(),
});

const TNS_LOAD_SCHEMA = CORE_SCHEMA.withTags(secretTag);
const TNS_DUMP_SCHEMA = DUMP_SCHEMA.withTags(secretTag);

const DEFAULT_RESTART_COMPONENTS = new Set([
  "webserver",
  "storage",
  "data_stream",
]);

const VALID_LOG_LEVELS = new Set([
  "debug",
  "info",
  "warning",
  "error",
  "critical",
  "fatal",
  "notset",
]);

function isPlainRecord(value: unknown): value is Record<string, any> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function makeDeps(
  overrides: Partial<types.ComponentDependencies> = {},
): types.ComponentDependencies {
  const missingPackages = overrides.missing_packages ?? [];
  const missingBinaries = overrides.missing_binaries ?? [];
  const platformSupported = overrides.platform_supported ?? true;
  const notes = overrides.notes ?? [];
  const satisfied =
    overrides.satisfied ??
    (platformSupported &&
      missingPackages.length === 0 &&
      missingBinaries.length === 0);

  return {
    satisfied,
    missing_packages: missingPackages,
    missing_binaries: missingBinaries,
    platform_supported: platformSupported,
    notes,
  };
}

function makeSimpleRootSchema(
  name: string,
  description: string,
  options: types.ComponentSchemaNode[],
): types.ComponentSchemaNode[] {
  return [
    {
      name,
      type: "map",
      required: true,
      description,
      value: options,
    },
  ];
}

const LOGGER_SCHEMA = makeSimpleRootSchema(
  "logger",
  "Logger component configuration.",
  [
    {
      name: "default_level",
      type: "select",
      optional: true,
      default: "info",
      description: "Default log level for all TNS loggers.",
      options: [
        { type: "constant", value: "debug" },
        { type: "constant", value: "info" },
        { type: "constant", value: "warning" },
        { type: "constant", value: "error" },
        { type: "constant", value: "critical" },
      ],
    },
    {
      name: "logs",
      type: "map",
      optional: true,
      default: {},
      description: "Per-logger level overrides.",
      value: [
        {
          name: { type: "string" },
          type: "select",
          required: true,
          description: "Logger level.",
          options: [
            { type: "constant", value: "debug" },
            { type: "constant", value: "info" },
            { type: "constant", value: "warning" },
            { type: "constant", value: "error" },
          ],
        },
      ],
    },
    {
      name: "cameras",
      type: "map",
      optional: true,
      default: {},
      description: "Per-camera log level overrides.",
      value: [],
    },
  ],
);

const FFMPEG_SCHEMA = makeSimpleRootSchema(
  "ffmpeg",
  "FFmpeg component configuration.",
  [
    {
      name: "camera",
      type: "map",
      required: true,
      description: "FFmpeg camera definitions.",
      value: [
        {
          name: { type: "CAMERA_IDENTIFIER" },
          type: "map",
          description: "Camera identifier.",
          value: [
            {
              name: "name",
              type: "string",
              optional: true,
              description: "Friendly camera name.",
            },
            {
              name: "host",
              type: "string",
              required: true,
              description: "Camera hostname or IP address.",
            },
            {
              name: "port",
              type: "integer",
              optional: true,
              default: 554,
              valueMin: 1,
              valueMax: 65535,
              description: "RTSP port.",
            },
            {
              name: "path",
              type: "string",
              required: true,
              description: "Stream path.",
            },
            {
              name: "username",
              type: "string",
              optional: true,
              description: "Stream username.",
            },
            {
              name: "password",
              type: "string",
              optional: true,
              description: "Stream password.",
            },
          ],
        },
      ],
    },
  ],
);

const DISCORD_SCHEMA = makeSimpleRootSchema(
  "discord",
  "Discord webhook notification configuration.",
  [
    {
      name: "webhook_url",
      type: "string",
      required: true,
      description: "Discord webhook URL.",
    },
    {
      name: "detection_label",
      type: "string",
      optional: true,
      default: "person",
      description: "Object label that triggers notifications.",
    },
    {
      name: "send_thumbnail",
      type: "boolean",
      optional: true,
      default: true,
      description: "Attach thumbnail image to notification.",
    },
    {
      name: "cameras",
      type: "map",
      required: true,
      description: "Cameras enabled for Discord notifications.",
      value: [],
    },
  ],
);

const MQTT_SCHEMA = makeSimpleRootSchema(
  "mqtt",
  "MQTT broker and Home Assistant discovery configuration.",
  [
    {
      name: "broker",
      type: "string",
      required: true,
      description: "MQTT broker hostname or IP address.",
    },
    {
      name: "port",
      type: "integer",
      optional: true,
      default: 1883,
      valueMin: 1,
      valueMax: 65535,
      description: "MQTT broker port.",
    },
    {
      name: "username",
      type: "string",
      optional: true,
      description: "MQTT username.",
    },
    {
      name: "password",
      type: "string",
      optional: true,
      description: "MQTT password.",
    },
    {
      name: "base_topic",
      type: "string",
      optional: true,
      default: "tns",
      description: "Root MQTT topic prefix.",
    },
  ],
);

const WEBSERVER_SCHEMA = makeSimpleRootSchema(
  "webserver",
  "TNS Webserver component configuration.",
  [
    {
      name: {
        type: "deprecated",
        name: "port",
        value: "Use CLI or environment configuration for listening port.",
      },
      type: "integer",
      deprecated: true,
      description: "HTTP port.",
    },
    {
      name: "debug",
      type: "boolean",
      optional: true,
      default: false,
      description: "Enable Tornado debug mode.",
    },
    {
      name: "subpath",
      type: "string",
      optional: true,
      description: "Optional reverse-proxy subpath.",
    },
    {
      name: "public_url_expiry_hours",
      type: "integer",
      optional: true,
      default: 24,
      valueMin: 1,
      valueMax: 744,
      description: "Default lifetime of shared public image URLs.",
    },
    {
      name: "public_url_max_downloads",
      type: "integer",
      optional: true,
      default: 0,
      valueMin: 0,
      description: "Maximum downloads for shared public URLs (0 = unlimited).",
    },
  ],
);

const STORAGE_SCHEMA = makeSimpleRootSchema(
  "storage",
  "Storage retention and tier management.",
  [
    {
      name: "recorder",
      type: "map",
      optional: true,
      description: "Recording storage tiers.",
      value: [],
    },
    {
      name: "snapshots",
      type: "map",
      optional: true,
      description: "Snapshot storage tiers.",
      value: [],
    },
    {
      name: "timelapse",
      type: "map",
      optional: true,
      description: "Timelapse storage tiers.",
      value: [],
    },
  ],
);

const YOLO_SCHEMA = makeSimpleRootSchema(
  "yolo",
  "Ultralytics YOLO object detector configuration.",
  [
    {
      name: "object_detector",
      type: "map",
      required: true,
      description: "Object detector configuration.",
      value: [
        {
          name: "model_path",
          type: "string",
          required: true,
          default: "yolov8n.pt",
          description: "Path or identifier of the YOLO model.",
        },
        {
          name: "cameras",
          type: "map",
          required: true,
          description: "Camera assignments.",
          value: [],
        },
      ],
    },
  ],
);

const INITIAL_COMPONENTS: types.ComponentDetail[] = [
  {
    name: "background_subtractor",
    title: "Background Subtractor",
    description:
      "Detects motion using OpenCV background subtraction algorithms for efficient video analysis.",
    tags: ["motion_detector"],
    category: null,
    domains: ["motion_detector"],
    internal: false,
    configured: false,
    state: "disabled",
    raw_state: null,
    errors: [],
    validation_error: null,
    domain_entries: [],
    dependencies: makeDeps(),
    yaml_template:
      "background_subtractor:\n  motion_detector:\n    cameras:\n      camera_1:\n        fps: 1\n",
    schema: makeSimpleRootSchema(
      "background_subtractor",
      "Background Subtractor configuration.",
      [
        {
          name: "motion_detector",
          type: "map",
          required: true,
          description: "Motion detector configuration.",
          value: [],
        },
      ],
    ),
    config: {},
    yaml_snippet:
      "background_subtractor:\n  motion_detector:\n    cameras:\n      camera_1:\n        fps: 1\n",
  },
  {
    name: "codeprojectai",
    title: "Codeproject.AI",
    description:
      "Runs a fast, local, and open-source AI server for detection and recognition tasks.",
    tags: ["face_recognition", "license_plate_recognition", "object_detector"],
    category: null,
    domains: [
      "face_recognition",
      "license_plate_recognition",
      "object_detector",
    ],
    internal: false,
    configured: true,
    state: "loaded",
    raw_state: "retrying",
    errors: [
      {
        source: "domain",
        message: "Retrying connection to Codeproject.AI server on port 32168",
        component_name: "codeprojectai",
      },
    ],
    validation_error: null,
    domain_entries: [],
    dependencies: makeDeps(),
    yaml_template:
      "codeprojectai:\n  host: 127.0.0.1\n  port: 32168\n  object_detector:\n    cameras:\n      camera_1:\n        fps: 1\n",
    schema: makeSimpleRootSchema(
      "codeprojectai",
      "Codeproject.AI server connection settings.",
      [
        {
          name: "host",
          type: "string",
          required: true,
          default: "127.0.0.1",
          description: "Codeproject.AI host address.",
        },
        {
          name: "port",
          type: "integer",
          optional: true,
          default: 32168,
          valueMin: 1,
          valueMax: 65535,
          description: "Codeproject.AI server port.",
        },
      ],
    ),
    config: {
      host: "127.0.0.1",
      port: 32168,
      object_detector: { cameras: { camera_1: { fps: 1 } } },
    },
    yaml_snippet:
      "codeprojectai:\n  host: 127.0.0.1\n  port: 32168\n  object_detector:\n    cameras:\n      camera_1:\n        fps: 1\n",
  },
  {
    name: "compreface",
    title: "CompreFace",
    description:
      "Provides open-source face recognition that is easy to integrate into any system.",
    tags: ["face_recognition"],
    category: null,
    domains: ["face_recognition"],
    internal: false,
    configured: false,
    state: "disabled",
    raw_state: null,
    errors: [],
    validation_error: null,
    domain_entries: [],
    dependencies: makeDeps(),
    yaml_template:
      "compreface:\n  host: 127.0.0.1\n  port: 8000\n  face_recognition:\n    recognition_api_key: !secret compreface_api_key\n    cameras:\n      camera_1: {}\n",
    schema: makeSimpleRootSchema("compreface", "CompreFace configuration.", [
      {
        name: "host",
        type: "string",
        required: true,
        default: "127.0.0.1",
        description: "CompreFace host.",
      },
      {
        name: "port",
        type: "integer",
        optional: true,
        default: 8000,
        description: "CompreFace port.",
      },
    ]),
    config: {},
    yaml_snippet:
      "compreface:\n  host: 127.0.0.1\n  port: 8000\n  face_recognition:\n    recognition_api_key: !secret compreface_api_key\n    cameras:\n      camera_1: {}\n",
  },
  {
    name: "darknet",
    title: "Darknet",
    description:
      "State of the art Object Detection using the YOLOv7, YOLOv4 and YOLOv3 framework.",
    tags: ["object_detector"],
    category: null,
    domains: ["object_detector"],
    internal: false,
    configured: true,
    state: "failed",
    raw_state: "failed",
    errors: [
      {
        source: "setup",
        message: "Failed to load Darknet weights file yolov7.weights",
        component_name: "darknet",
      },
    ],
    validation_error: "Invalid weights_path in darknet configuration",
    domain_entries: [],
    dependencies: makeDeps(),
    yaml_template:
      "darknet:\n  object_detector:\n    cameras:\n      camera_1:\n        fps: 1\n        labels:\n          - label: person\n            confidence: 0.75\n",
    schema: makeSimpleRootSchema(
      "darknet",
      "Darknet object detector configuration.",
      [
        {
          name: "object_detector",
          type: "map",
          required: true,
          description: "Object detector settings.",
          value: [],
        },
      ],
    ),
    config: {
      object_detector: {
        cameras: {
          camera_1: { fps: 1, labels: [{ label: "person", confidence: 0.75 }] },
        },
      },
    },
    yaml_snippet:
      "darknet:\n  object_detector:\n    cameras:\n      camera_1:\n        fps: 1\n        labels:\n          - label: person\n            confidence: 0.75\n",
  },
  {
    name: "data_stream",
    title: "Data Stream",
    description:
      "Internal publish/subscribe event and data bus coordinating TNS components and domains.",
    tags: ["system"],
    category: "required",
    domains: [],
    internal: true,
    configured: true,
    state: "loaded",
    raw_state: "loaded",
    errors: [],
    validation_error: null,
    domain_entries: [],
    dependencies: makeDeps(),
    yaml_template: "",
    schema: null,
    config: {},
    yaml_snippet: "",
  },
  {
    name: "deepstack",
    title: "DeepStack",
    description:
      "Performs object and face detection using DeepStack AI models on local devices.",
    tags: ["object_detector", "face_recognition"],
    category: null,
    domains: ["face_recognition", "object_detector"],
    internal: false,
    configured: false,
    state: "disabled",
    raw_state: null,
    errors: [],
    validation_error: null,
    domain_entries: [],
    dependencies: makeDeps(),
    yaml_template:
      "deepstack:\n  host: 127.0.0.1\n  port: 5000\n  object_detector:\n    cameras:\n      camera_1:\n        fps: 1\n",
    schema: makeSimpleRootSchema("deepstack", "DeepStack AI configuration.", [
      {
        name: "host",
        type: "string",
        required: true,
        default: "127.0.0.1",
        description: "DeepStack host.",
      },
      {
        name: "port",
        type: "integer",
        optional: true,
        default: 5000,
        description: "DeepStack port.",
      },
    ]),
    config: {},
    yaml_snippet:
      "deepstack:\n  host: 127.0.0.1\n  port: 5000\n  object_detector:\n    cameras:\n      camera_1:\n        fps: 1\n",
  },
  {
    name: "discord",
    title: "Discord",
    description:
      "Sends notifications to Discord channels using webhooks integration.",
    tags: ["notification"],
    category: null,
    domains: [],
    internal: false,
    configured: false,
    state: "disabled",
    raw_state: null,
    errors: [],
    validation_error: null,
    domain_entries: [],
    dependencies: makeDeps(),
    yaml_template:
      "discord:\n  webhook_url: !secret discord_webhook_url\n  cameras:\n    camera_1: {}\n",
    schema: DISCORD_SCHEMA,
    config: {},
    yaml_snippet:
      "discord:\n  webhook_url: !secret discord_webhook_url\n  cameras:\n    camera_1: {}\n",
  },
  {
    name: "dlib",
    title: "dlib",
    description:
      "Offers face recognition and machine learning tools using the dlib C++ toolkit.",
    tags: ["face_recognition"],
    category: null,
    domains: ["face_recognition"],
    internal: false,
    configured: false,
    state: "missing_dependency",
    raw_state: null,
    errors: [],
    validation_error: null,
    domain_entries: [],
    dependencies: makeDeps({
      missing_packages: ["dlib", "face_recognition", "PIL", "sklearn"],
      notes: [
        "Missing Python package(s): dlib, face_recognition, PIL, sklearn.",
      ],
    }),
    yaml_template:
      "dlib:\n  face_recognition:\n    cameras:\n      camera_1: {}\n",
    schema: makeSimpleRootSchema("dlib", "dlib face recognition settings.", [
      {
        name: "face_recognition",
        type: "map",
        required: true,
        description: "Face recognition settings.",
        value: [],
      },
    ]),
    config: {},
    yaml_snippet:
      "dlib:\n  face_recognition:\n    cameras:\n      camera_1: {}\n",
  },
  {
    name: "edgetpu",
    title: "Google Coral EdgeTPU",
    description:
      "Provides fast, efficient, and private AI inferencing with Google Coral EdgeTPU.",
    tags: ["image_classification", "object_detector"],
    category: null,
    domains: ["image_classification", "object_detector"],
    internal: false,
    configured: false,
    state: "missing_dependency",
    raw_state: null,
    errors: [],
    validation_error: null,
    domain_entries: [],
    dependencies: makeDeps({
      missing_packages: ["tflite_runtime", "pycoral"],
      notes: ["Missing Python package(s): tflite_runtime, pycoral."],
    }),
    yaml_template:
      "edgetpu:\n  object_detector:\n    cameras:\n      camera_1:\n        fps: 1\n",
    schema: makeSimpleRootSchema("edgetpu", "EdgeTPU configuration.", [
      {
        name: "object_detector",
        type: "map",
        optional: true,
        description: "Object detector configuration.",
        value: [],
      },
    ]),
    config: {},
    yaml_snippet:
      "edgetpu:\n  object_detector:\n    cameras:\n      camera_1:\n        fps: 1\n",
  },
  {
    name: "fastalpr",
    title: "fastALPR",
    description:
      "Local, in-process license plate recognition using ONNX models. No external server required.",
    tags: ["license_plate_recognition"],
    category: "new",
    domains: ["license_plate_recognition"],
    internal: false,
    configured: false,
    state: "disabled",
    raw_state: null,
    errors: [],
    validation_error: null,
    domain_entries: [],
    dependencies: makeDeps(),
    yaml_template:
      "fastalpr:\n  license_plate_recognition:\n    cameras:\n      camera_1: {}\n",
    schema: makeSimpleRootSchema(
      "fastalpr",
      "fastALPR license plate recognition settings.",
      [
        {
          name: "license_plate_recognition",
          type: "map",
          required: true,
          description: "License plate recognition camera assignments.",
          value: [],
        },
      ],
    ),
    config: {},
    yaml_snippet:
      "fastalpr:\n  license_plate_recognition:\n    cameras:\n      camera_1: {}\n",
  },
  {
    name: "ffmpeg",
    title: "FFmpeg",
    description:
      "Handles video, audio, and multimedia streams using FFmpeg libraries and tools.",
    tags: ["camera"],
    category: "choose_one",
    domains: ["camera"],
    internal: false,
    configured: true,
    state: "loaded",
    raw_state: "loaded",
    errors: [],
    validation_error: null,
    domain_entries: [
      {
        component: "ffmpeg",
        domain: "camera",
        identifier: "camera1",
        require_domains: [],
        optional_domains: [],
        state: "loaded",
        error: null,
      },
      {
        component: "ffmpeg",
        domain: "camera",
        identifier: "camera2",
        require_domains: [],
        optional_domains: [],
        state: "loaded",
        error: null,
      },
    ],
    dependencies: makeDeps(),
    yaml_template:
      "ffmpeg:\n  camera:\n    camera_1:\n      name: Camera 1\n      host: 192.168.1.10\n      port: 554\n      path: /Streaming/Channels/101/\n",
    schema: FFMPEG_SCHEMA,
    config: {
      camera: {
        camera1: {
          name: "Camera 1",
          host: "192.168.1.10",
          port: 554,
          path: "/Streaming/Channels/101/",
        },
      },
    },
    yaml_snippet:
      "ffmpeg:\n  camera:\n    camera1:\n      name: Camera 1\n      host: 192.168.1.10\n      port: 554\n      path: /Streaming/Channels/101/\n",
  },
  {
    name: "go2rtc",
    title: "go2rtc",
    description: "Enables live streaming and relaying of video streams.",
    tags: ["protocol"],
    category: "featured",
    domains: [],
    internal: false,
    configured: true,
    state: "loaded",
    raw_state: "loaded",
    errors: [],
    validation_error: null,
    domain_entries: [],
    dependencies: makeDeps(),
    yaml_template:
      "go2rtc:\n  streams:\n    camera_1:\n      - rtsp://user:pass@192.168.1.10:554/Streaming/Channels/101/\n",
    schema: makeSimpleRootSchema("go2rtc", "go2rtc live stream relay.", [
      {
        name: "streams",
        type: "map",
        optional: true,
        description: "Stream definitions.",
        value: [],
      },
    ]),
    config: {
      streams: {
        camera1: ["rtsp://192.168.1.10:554/Streaming/Channels/101/"],
      },
    },
    yaml_snippet:
      "go2rtc:\n  streams:\n    camera1:\n      - rtsp://192.168.1.10:554/Streaming/Channels/101/\n",
  },
  {
    name: "gotify",
    title: "Gotify",
    description:
      "Sends notifications to a Gotify server when a recording starts.",
    tags: ["notification"],
    category: null,
    domains: [],
    internal: false,
    configured: false,
    state: "disabled",
    raw_state: null,
    errors: [],
    validation_error: null,
    domain_entries: [],
    dependencies: makeDeps(),
    yaml_template:
      "gotify:\n  url: http://127.0.0.1:8080\n  token: !secret gotify_token\n  cameras:\n    camera_1: {}\n",
    schema: makeSimpleRootSchema("gotify", "Gotify notification settings.", [
      {
        name: "url",
        type: "string",
        required: true,
        description: "Gotify server URL.",
      },
      {
        name: "token",
        type: "string",
        required: true,
        description: "Gotify application token.",
      },
    ]),
    config: {},
    yaml_snippet:
      "gotify:\n  url: http://127.0.0.1:8080\n  token: !secret gotify_token\n  cameras:\n    camera_1: {}\n",
  },
  {
    name: "gstreamer",
    title: "GStreamer",
    description:
      "Links media processing systems for complex workflows using GStreamer pipelines.",
    tags: ["camera"],
    category: "choose_one",
    domains: ["camera"],
    internal: false,
    configured: false,
    state: "missing_dependency",
    raw_state: null,
    errors: [],
    validation_error: null,
    domain_entries: [],
    dependencies: makeDeps({
      missing_packages: ["gi"],
      notes: ["Missing Python package(s): gi."],
    }),
    yaml_template:
      "gstreamer:\n  camera:\n    camera_1:\n      name: Camera 1\n      host: 192.168.1.10\n      port: 554\n      path: /Streaming/Channels/101/\n",
    schema: makeSimpleRootSchema("gstreamer", "GStreamer camera settings.", [
      {
        name: "camera",
        type: "map",
        required: true,
        description: "GStreamer camera definitions.",
        value: [],
      },
    ]),
    config: {},
    yaml_snippet:
      "gstreamer:\n  camera:\n    camera_1:\n      name: Camera 1\n      host: 192.168.1.10\n      port: 554\n      path: /Streaming/Channels/101/\n",
  },
  {
    name: "hailo",
    title: "Hailo-8",
    description:
      "Enables high-performance object detection on edge devices using Hailo AI processors.",
    tags: ["object_detector"],
    category: null,
    domains: ["object_detector"],
    internal: false,
    configured: false,
    state: "missing_dependency",
    raw_state: null,
    errors: [],
    validation_error: null,
    domain_entries: [],
    dependencies: makeDeps({
      platform_supported: false,
      missing_packages: ["hailo_platform"],
      missing_binaries: ["hailortcli"],
      notes: [
        "Supported on linux (current host: windows).",
        "Missing Python package(s): hailo_platform.",
        "Missing binary(ies): hailortcli.",
      ],
    }),
    yaml_template:
      "hailo:\n  object_detector:\n    cameras:\n      camera_1:\n        fps: 1\n",
    schema: makeSimpleRootSchema("hailo", "Hailo-8 accelerator settings.", [
      {
        name: "object_detector",
        type: "map",
        required: true,
        description: "Object detector camera settings.",
        value: [],
      },
    ]),
    config: {},
    yaml_snippet:
      "hailo:\n  object_detector:\n    cameras:\n      camera_1:\n        fps: 1\n",
  },
  {
    name: "logger",
    title: "Logger",
    description: "Provides detailed and flexible logging control for TNS.",
    tags: ["system"],
    category: null,
    domains: [],
    internal: false,
    configured: true,
    state: "loaded",
    raw_state: "loaded",
    errors: [],
    validation_error: null,
    domain_entries: [],
    dependencies: makeDeps(),
    yaml_template: "logger:\n  default_level: info\n",
    schema: LOGGER_SCHEMA,
    config: {
      default_level: "info",
      logs: { "tns.components.ffmpeg": "debug" },
    },
    yaml_snippet:
      "logger:\n  default_level: info\n  logs:\n    tns.components.ffmpeg: debug\n",
  },
  {
    name: "mog2",
    title: "MOG2",
    description:
      "Detects motion using the MOG2 background subtraction algorithm from OpenCV.",
    tags: ["motion_detector"],
    category: null,
    domains: ["motion_detector"],
    internal: false,
    configured: true,
    state: "loaded",
    raw_state: "loaded",
    errors: [],
    validation_error: null,
    domain_entries: [
      {
        component: "mog2",
        domain: "motion_detector",
        identifier: "camera1",
        require_domains: [{ domain: "camera", identifier: "camera1" }],
        optional_domains: [],
        state: "loaded",
        error: null,
      },
    ],
    dependencies: makeDeps(),
    yaml_template:
      "mog2:\n  motion_detector:\n    cameras:\n      camera_1:\n        fps: 1\n",
    schema: makeSimpleRootSchema("mog2", "MOG2 motion detector settings.", [
      {
        name: "motion_detector",
        type: "map",
        required: true,
        description: "Motion detector configuration.",
        value: [],
      },
    ]),
    config: { motion_detector: { cameras: { camera1: { fps: 1 } } } },
    yaml_snippet:
      "mog2:\n  motion_detector:\n    cameras:\n      camera1:\n        fps: 1\n",
  },
  {
    name: "mqtt",
    title: "MQTT",
    description:
      "Enables lightweight publish-subscribe messaging for device communication using MQTT.",
    tags: ["protocol", "motion_detector"],
    category: null,
    domains: ["motion_detector"],
    internal: false,
    configured: false,
    state: "disabled",
    raw_state: null,
    errors: [],
    validation_error: null,
    domain_entries: [],
    dependencies: makeDeps(),
    yaml_template:
      "mqtt:\n  broker: 127.0.0.1\n  port: 1883\n  username: !secret mqtt_user\n  password: !secret mqtt_pass\n",
    schema: MQTT_SCHEMA,
    config: {},
    yaml_snippet:
      "mqtt:\n  broker: 127.0.0.1\n  port: 1883\n  username: !secret mqtt_user\n  password: !secret mqtt_pass\n",
  },
  {
    name: "nvr",
    title: "NVR",
    description:
      "It is required that you use the NVR, without it TNS won't really do anything.",
    tags: ["nvr"],
    category: "required",
    domains: ["nvr"],
    internal: false,
    configured: true,
    state: "loaded",
    raw_state: "loaded",
    errors: [],
    validation_error: null,
    domain_entries: [
      {
        component: "nvr",
        domain: "nvr",
        identifier: "camera1",
        require_domains: [{ domain: "camera", identifier: "camera1" }],
        optional_domains: [
          { domain: "motion_detector", identifier: "camera1" },
        ],
        state: "loaded",
        error: null,
      },
    ],
    dependencies: makeDeps(),
    yaml_template: "nvr:\n  camera_1: {}\n",
    schema: makeSimpleRootSchema("nvr", "NVR camera pipeline bindings.", [
      {
        name: { type: "CAMERA_IDENTIFIER" },
        type: "map",
        description: "Camera identifier bound to NVR.",
        value: [],
      },
    ]),
    config: { camera1: {} },
    yaml_snippet: "nvr:\n  camera1: {}\n",
  },
  {
    name: "onvif",
    title: "ONVIF",
    description:
      "Control and configure ONVIF compatible cameras directly from TNS.",
    tags: ["protocol"],
    category: "new",
    domains: [],
    internal: false,
    configured: false,
    state: "disabled",
    raw_state: null,
    errors: [],
    validation_error: null,
    domain_entries: [],
    dependencies: makeDeps(),
    yaml_template:
      "onvif:\n  cameras:\n    camera_1:\n      port: 80\n      username: !secret onvif_user\n      password: !secret onvif_pass\n",
    schema: makeSimpleRootSchema("onvif", "ONVIF camera settings.", [
      {
        name: "cameras",
        type: "map",
        required: true,
        description: "ONVIF cameras map.",
        value: [],
      },
    ]),
    config: {},
    yaml_snippet:
      "onvif:\n  cameras:\n    camera_1:\n      port: 80\n      username: !secret onvif_user\n      password: !secret onvif_pass\n",
  },
  {
    name: "storage",
    title: "Storage",
    description:
      "Manages TNS's database and file storage, organizing recordings and snapshots efficiently.",
    tags: ["system"],
    category: "featured",
    domains: [],
    internal: false,
    configured: true,
    state: "loaded",
    raw_state: "loaded",
    errors: [],
    validation_error: null,
    domain_entries: [],
    dependencies: makeDeps(),
    yaml_template: "storage: {}\n",
    schema: STORAGE_SCHEMA,
    config: {},
    yaml_snippet: "storage: {}\n",
  },
  {
    name: "telegram",
    title: "Telegram",
    description:
      "Controls ONVIF PTZ cameras and sends notifications through Telegram.",
    tags: ["notification"],
    category: null,
    domains: [],
    internal: false,
    configured: false,
    state: "disabled",
    raw_state: null,
    errors: [],
    validation_error: null,
    domain_entries: [],
    dependencies: makeDeps(),
    yaml_template:
      "telegram:\n  telegram_bot_token: !secret telegram_bot_token\n  telegram_chat_ids:\n    - 123456789\n",
    schema: makeSimpleRootSchema("telegram", "Telegram bot settings.", [
      {
        name: "telegram_bot_token",
        type: "string",
        required: true,
        description: "Telegram Bot API token.",
      },
      {
        name: "telegram_chat_ids",
        type: "list",
        required: true,
        description: "Authorized chat IDs.",
        values: [{ type: "integer" }],
      },
    ]),
    config: {},
    yaml_snippet:
      "telegram:\n  telegram_bot_token: !secret telegram_bot_token\n  telegram_chat_ids:\n    - 123456789\n",
  },
  {
    name: "webhook",
    title: "Webhook",
    description:
      "Sends webhooks to external services when specific events occur.",
    tags: ["notification"],
    category: null,
    domains: [],
    internal: false,
    configured: false,
    state: "disabled",
    raw_state: null,
    errors: [],
    validation_error: null,
    domain_entries: [],
    dependencies: makeDeps(),
    yaml_template:
      "webhook:\n  cool_hook:\n    trigger:\n      event: camera_1/motion_detected\n    url: http://example.com/webhook\n",
    schema: makeSimpleRootSchema("webhook", "Outbound webhook hooks.", [
      {
        name: { type: "string" },
        type: "map",
        description: "Hook identifier.",
        value: [
          {
            name: "url",
            type: "string",
            required: true,
            description: "Destination webhook URL.",
          },
        ],
      },
    ]),
    config: {},
    yaml_snippet:
      "webhook:\n  cool_hook:\n    trigger:\n      event: camera_1/motion_detected\n    url: http://example.com/webhook\n",
  },
  {
    name: "webserver",
    title: "Webserver",
    description:
      "Serves the TNS web UI for managing and interacting with your instance via browser.",
    tags: ["system"],
    category: null,
    domains: [],
    internal: false,
    configured: true,
    state: "loaded",
    raw_state: "loaded",
    errors: [],
    validation_error: null,
    domain_entries: [],
    dependencies: makeDeps(),
    yaml_template: "webserver:\n  port: 8888\n",
    schema: WEBSERVER_SCHEMA,
    config: { debug: false },
    yaml_snippet: "webserver:\n  debug: false\n",
  },
  {
    name: "yolo",
    title: "Ultralytics YOLO",
    description:
      "Supports object detection using Ultralytics YOLO models from v3 to the latest versions.",
    tags: ["object_detector"],
    category: null,
    domains: ["object_detector"],
    internal: false,
    configured: true,
    state: "loaded",
    raw_state: "loading",
    errors: [],
    validation_error: null,
    domain_entries: [],
    dependencies: makeDeps(),
    yaml_template:
      "yolo:\n  object_detector:\n    model_path: yolov8n.pt\n    cameras:\n      camera_1:\n        fps: 1\n",
    schema: YOLO_SCHEMA,
    config: {
      object_detector: {
        model_path: "yolov8n.pt",
        cameras: { camera_1: { fps: 1 } },
      },
    },
    yaml_snippet:
      "yolo:\n  object_detector:\n    model_path: yolov8n.pt\n    cameras:\n      camera_1:\n        fps: 1\n",
  },
];

let mockStore: Map<string, types.ComponentDetail> = new Map(
  INITIAL_COMPONENTS.map((item) => [item.name, structuredClone(item)]),
);

export function resetMockComponents(): void {
  mockStore = new Map(
    INITIAL_COMPONENTS.map((item) => [item.name, structuredClone(item)]),
  );
}

function toComponentInfo(detail: types.ComponentDetail): types.ComponentInfo {
  const {
    schema: _schema,
    config: _config,
    yaml_snippet: _yaml,
    ...info
  } = structuredClone(detail);
  return info;
}

export function getMockComponents(
  includeInternal = false,
): types.ComponentInfo[] {
  return Array.from(mockStore.values())
    .filter((item) => includeInternal || !item.internal)
    .map(toComponentInfo);
}

export function getMockComponentDetail(
  name: string,
): types.ComponentDetail | null {
  const found = mockStore.get(name);
  return found ? structuredClone(found) : null;
}

function validateComponentSection(
  name: string,
  section: Record<string, any>,
): string | null {
  if (
    name === "logger" &&
    section.default_level !== undefined &&
    !VALID_LOG_LEVELS.has(String(section.default_level))
  ) {
    return `Validation error for logger: invalid default_level '${String(
      section.default_level,
    )}'`;
  }
  if (name === "mqtt" && !section.broker) {
    return "Validation error for mqtt: required key 'broker' not provided";
  }
  if (name === "discord" && !section.webhook_url) {
    return "Validation error for discord: required key 'webhook_url' not provided";
  }
  return null;
}

export function updateMockComponent(
  name: string,
  payload: types.UpdateComponentPayload,
): { status: number; body: Record<string, any> } {
  const existing = mockStore.get(name);
  if (!existing) {
    return {
      status: 404,
      body: { status: 404, error: `Unknown component '${name}'` },
    };
  }

  if (existing.internal) {
    return {
      status: 400,
      body: {
        status: 400,
        error: `Component '${name}' is internal and cannot be configured`,
      },
    };
  }

  const enabled = payload.enabled !== false;
  const reloadAfter = Boolean(payload.reload);
  const hasYaml = payload.yaml !== undefined;
  const hasConfig = payload.config !== undefined;

  if (!enabled) {
    existing.configured = false;
    existing.config = {};
    existing.yaml_snippet = existing.yaml_template;
    existing.raw_state = null;
    existing.validation_error = null;
    existing.errors = [];
    existing.state = existing.dependencies.satisfied
      ? "disabled"
      : "missing_dependency";

    return {
      status: 200,
      body: {
        success: true,
        component: name,
        enabled: false,
        restart_required: DEFAULT_RESTART_COMPONENTS.has(name),
        errors: [],
      },
    };
  }

  if (!hasYaml && !hasConfig) {
    return {
      status: 400,
      body: {
        status: 400,
        error:
          "Either 'config' or 'yaml' must be provided when enabled is true",
      },
    };
  }

  if (hasYaml && hasConfig && payload.config !== null) {
    return {
      status: 400,
      body: {
        status: 400,
        error: "Provide either 'config' or 'yaml', not both",
      },
    };
  }

  let section: Record<string, any>;
  let nextYamlSnippet: string;

  if (hasYaml) {
    try {
      const parsed = yamlLoad(payload.yaml ?? "", { schema: TNS_LOAD_SCHEMA });
      if (parsed === null || parsed === undefined) {
        section = {};
      } else if (!isPlainRecord(parsed)) {
        return {
          status: 400,
          body: {
            status: 400,
            error: "Invalid YAML: Component YAML payload must be a mapping",
          },
        };
      } else if (Object.keys(parsed).length === 1 && name in parsed) {
        const inner = parsed[name];
        if (inner === null || inner === undefined) {
          section = {};
        } else if (!isPlainRecord(inner)) {
          return {
            status: 400,
            body: {
              status: 400,
              error: `Invalid YAML: '${name}' section must be a mapping`,
            },
          };
        } else {
          section = inner;
        }
      } else {
        section = parsed;
      }
      nextYamlSnippet = payload.yaml ?? `${name}:\n`;
    } catch (err) {
      return {
        status: 400,
        body: {
          status: 400,
          error: `Invalid YAML: ${err instanceof Error ? err.message : String(err)}`,
        },
      };
    }
  } else {
    section = isPlainRecord(payload.config) ? { ...payload.config } : {};
    nextYamlSnippet = yamlDump(
      { [name]: section },
      { schema: TNS_DUMP_SCHEMA, noRefs: true, lineWidth: -1 },
    );
  }

  const validationError = validateComponentSection(name, section);
  if (validationError) {
    return {
      status: 400,
      body: {
        status: 400,
        error: validationError,
      },
    };
  }

  if (reloadAfter && section.__simulate_reload_error) {
    const reloadErr: types.SetupError = {
      source: "setup",
      message: `Reload failed for ${name}`,
      component_name: name,
    };
    return {
      status: 400,
      body: {
        status: 400,
        success: false,
        restart_required: DEFAULT_RESTART_COMPONENTS.has(name),
        errors: [reloadErr],
        error: reloadErr.message,
      },
    };
  }

  existing.configured = true;
  existing.config = structuredClone(section);
  existing.yaml_snippet = nextYamlSnippet;
  existing.validation_error = null;
  existing.errors = [];
  if (reloadAfter) {
    if (existing.dependencies.satisfied) {
      existing.state = "loaded";
      existing.raw_state = "loaded";
    } else {
      existing.state = "missing_dependency";
      existing.raw_state = "failed";
    }
  }

  return {
    status: 200,
    body: {
      success: true,
      component: name,
      enabled: true,
      restart_required: DEFAULT_RESTART_COMPONENTS.has(name),
      errors: [],
    },
  };
}
