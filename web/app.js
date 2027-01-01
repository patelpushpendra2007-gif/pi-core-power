const state = {
  sessionId: "web-" + Math.random().toString(36).slice(2, 8),
  modelStatus: null,
  attachments: [],
  mode: "deep",
  auth: { owner: false, login_available: false },
  tasks: [],
  workspaceChanges: [],
  activeProjectId: "",
  projectSessions: {},
  artifactVersions: {},
  activeArtifactId: "",
  activeArtifactVersion: 0,
  engineQuality: readEnginePreference(),
  fxMode: "full",
  hudTheme: readHudThemePreference(),
  backgroundScene: "nebula",
  backgroundVideoUrl: "",
  ownsBackgroundVideoUrl: false,
  draggingCore: false,
  dragPointerX: 0,
  dragPointerY: 0,
  coreDragX: 0,
  coreDragY: 0,
  streaming: false,
  reasoning: false,
  activeController: null,
  sessionEpoch: 0,
  welcomeNode: null,
  voicePlaying: false,
  liveVoiceMode: false,
  liveVoiceRecognition: null,
  awaitingVoiceRequest: false,
  micListening: false,
  microphoneStream: null,
  microphoneContext: null,
  microphoneAnalyser: null,
  microphoneSamples: null,
  playbackContext: null,
  playbackAnalyser: null,
  playbackSamples: null,
  playbackAudio: null,
  speechMode: "",
  speechToken: 0,
  speechBoundaryStart: 0,
  speechBoundaryDuration: 220,
  speechBoundaryPeak: 0,
  voiceAmplitude: 0,
  pulse: 0,
  pointerX: 0,
  pointerY: 0,
};

const el = (id) => document.getElementById(id);
let coreRenderer = null;
let coreScene = null;
let coreCamera = null;
let coreVisuals = null;
let coreFrame = 0;
let lastLiteFrame = 0;
let coreLoadStarted = false;
let coreResizeObserver = null;
let drawerCloseTimer = 0;
let threeModule = null;
let backgroundRenderer = null;
let backgroundScene = null;
let backgroundCamera = null;
let backgroundVisuals = null;
let backgroundFrame = 0;
let backgroundLastFrame = 0;
const modeDescriptions = {
  critical: "Fastest model, live output, and immediate action-first responses.",
  balanced: "Smart routing, parallel tools, and quick verification.",
  deep: "Your chosen model with a silent Critic review and full verification.",
  code: "Reads, edits and tests files step by step. Commands wait for your approval.",
  ctf: "Decodes, analyses and solves challenge files, and explains each step.",
};

function qualityStarFactor() {
  return { ultra: 1, balanced: 0.55, lite: 0.2 }[state.engineQuality] || 1;
}

function readEnginePreference() {
  try {
    const saved = localStorage.getItem("pcp-3d-engine-quality");
    if (["ultra", "balanced", "lite"].includes(saved)) return saved;
    const legacy = localStorage.getItem("pcp-3d-fx");
    return legacy === "full" ? "ultra" : "balanced";
  } catch {
    return "ultra";
  }
}

function readHudThemePreference() {
  try {
    const saved = localStorage.getItem("pcp-hud-theme");
    return ["jarvis", "cyberpunk", "deep-space"].includes(saved) ? saved : "jarvis";
  } catch {
    return "jarvis";
  }
}

function hudPalette() {
  return {
    jarvis: {
      core: 0x5beaff,
      inner: 0xffc96a,
      thinking: 0xa682ff,
      background: "#174f94",
      floor: 0x4ca3ba,
      ribbons: [0x43dfff, 0xffc96a, 0x63ffe1],
      stars: [0x72dfff, 0xffe6af, 0xf4fbff],
    },
    cyberpunk: {
      core: 0xff49d7,
      inner: 0xffdf4a,
      thinking: 0xff69df,
      background: "#63105e",
      floor: 0xffd534,
      ribbons: [0xff42d7, 0xffdf4a, 0x42eaff],
      stars: [0xff8ce8, 0xffe564, 0x9df6ff],
    },
    "deep-space": {
      core: 0xb69aff,
      inner: 0x66c7ff,
      thinking: 0xdda5ff,
      background: "#39216e",
      floor: 0x7565c8,
      ribbons: [0xa98bff, 0x5d9dff, 0xe7eeff],
      stars: [0xd6c8ff, 0x83aaff, 0xffffff],
    },
  }[state.hudTheme] || {
    core: 0x5beaff,
    inner: 0xffc96a,
    thinking: 0xa682ff,
    background: "#174f94",
    floor: 0x4ca3ba,
    ribbons: [0x43dfff, 0xffc96a, 0x63ffe1],
    stars: [0x72dfff, 0xffe6af, 0xf4fbff],
  };
}

function getCorePalette(mode) {
  const theme = hudPalette();
  if (mode === "critical") return [0xff624d, theme.inner];
  if (mode === "thinking") return [theme.thinking, theme.core];
  return [theme.core, theme.inner];
}

function syncHudTheme() {
  document.body.dataset.hudTheme = state.hudTheme;
  const selector = el("hudThemeSelect");
  if (selector) selector.value = state.hudTheme;
}

function qualityPixelRatio() {
  return Math.min(window.devicePixelRatio || 1, {
    ultra: 2,
    balanced: 1.35,
    lite: 0.85,
  }[state.engineQuality] || 1);
}

function getThree() {
  if (!threeModule) {
    threeModule = import("https://cdn.jsdelivr.net/npm/three@0.160.0/build/three.module.js");
  }
  return threeModule;
}

function initBackground() {
  document.body.dataset.scene = state.backgroundScene;
  window.addEventListener("resize", resizeBackground, { passive: true });
  void loadThreeBackground();
}

async function loadThreeBackground() {
  if (backgroundRenderer) return;
  try {
    const THREE = await getThree();
    const canvas = el("bgCanvas");
    if (!canvas) return;
    backgroundRenderer = new THREE.WebGLRenderer({
      canvas,
      alpha: true,
      antialias: state.engineQuality === "ultra",
      powerPreference: "low-power",
    });
    backgroundRenderer.setPixelRatio(qualityPixelRatio());
    backgroundRenderer.setClearColor(0x020712, 0);
    backgroundScene = new THREE.Scene();
    backgroundCamera = new THREE.PerspectiveCamera(58, 1, 0.1, 180);
    backgroundCamera.position.set(0, 0, 20);
    backgroundCamera.lookAt(0, 0, -4);

    const shaderMaterial = new THREE.ShaderMaterial({
      transparent: true,
      depthWrite: false,
      uniforms: {
        uTime: { value: 0 },
        uTheme: { value: 0 },
        uTint: { value: new THREE.Color("#174f94") },
      },
      vertexShader: `
        varying vec2 vUv;
        void main() {
          vUv = uv;
          gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
        }
      `,
      fragmentShader: `
        uniform float uTime;
        uniform float uTheme;
        uniform vec3 uTint;
        varying vec2 vUv;
        float hash(vec2 p) {
          return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453);
        }
        float noise(vec2 p) {
          vec2 i = floor(p);
          vec2 f = fract(p);
          f = f * f * (3.0 - 2.0 * f);
          return mix(mix(hash(i), hash(i + vec2(1.0, 0.0)), f.x),
                     mix(hash(i + vec2(0.0, 1.0)), hash(i + vec2(1.0, 1.0)), f.x), f.y);
        }
        void main() {
          vec2 p = (vUv - 0.5) * vec2(1.8, 1.0);
          float t = uTime * 0.035;
          float n = 0.0;
          float amplitude = 0.55;
          for (int i = 0; i < 5; i++) {
            n += noise(p * (1.7 + float(i) * 0.45) + vec2(t, -t * 0.7)) * amplitude;
            amplitude *= 0.52;
          }
          float cloud = smoothstep(0.34, 0.92, n) * (1.0 - smoothstep(0.48, 1.3, length(p)));
          float bands = 0.5 + 0.5 * sin((p.x * 7.0 + p.y * 5.0) + t * 5.0 + n * 9.0);
          vec3 color = uTint * (0.12 + cloud * (0.7 + bands * 0.45));
          if (uTheme > 0.5 && uTheme < 1.5) color += vec3(0.12, 0.025, 0.2) * cloud;
          if (uTheme > 1.5 && uTheme < 2.5) color = mix(color, vec3(0.03, 0.28, 0.17), cloud * 0.7);
          if (uTheme > 2.5) color = mix(color, vec3(0.48, 0.12, 0.035), cloud * 0.8);
          gl_FragColor = vec4(color, 0.72);
        }
      `,
    });
    const backdrop = new THREE.Mesh(new THREE.PlaneGeometry(2, 2), shaderMaterial);
    backdrop.position.z = -60;
    backdrop.scale.set(1, 1, 1);
    backgroundScene.add(backdrop);

    const starLayers = [];
    const starCounts = [950, 650, 400];
    const starColors = [0x72dfff, 0x9abaff, 0xffffff];
    for (let layer = 0; layer < starCounts.length; layer += 1) {
      const positions = new Float32Array(starCounts[layer] * 3);
      for (let i = 0; i < starCounts[layer]; i += 1) {
        positions[i * 3] = (Math.random() - 0.5) * 80;
        positions[i * 3 + 1] = (Math.random() - 0.5) * 46;
        positions[i * 3 + 2] = -52 + Math.random() * 65;
      }
      const geometry = new THREE.BufferGeometry();
      geometry.setAttribute("position", new THREE.BufferAttribute(positions, 3));
      const points = new THREE.Points(geometry, new THREE.PointsMaterial({
        color: starColors[layer],
        size: [0.075, 0.045, 0.025][layer],
        transparent: true,
        opacity: [0.66, 0.48, 0.4][layer],
        sizeAttenuation: true,
        depthWrite: false,
      }));
      points.geometry.setDrawRange(0, Math.floor(starCounts[layer] * qualityStarFactor()));
      backgroundScene.add(points);
      starLayers.push({ points, positions, speed: [0.024, 0.011, 0.006][layer] });
    }

    const floor = new THREE.GridHelper(100, 90, 0x2479a9, 0x12304d);
    floor.position.set(0, -10, -8);
    floor.material.transparent = true;
    floor.material.opacity = 0.32;
    backgroundScene.add(floor);

    const ribbonGroup = new THREE.Group();
    const ribbonColors = [0x30b9ff, 0x736dff, 0x33e6d3];
    for (let index = 0; index < 3; index += 1) {
      const points = [];
      for (let step = 0; step <= 28; step += 1) {
        const x = -24 + step * (48 / 28);
        const y = Math.sin(step * 0.34 + index * 1.7) * (2.1 + index * 0.5) + (index - 1) * 1.5;
        points.push(new THREE.Vector3(x, y, -13 - index * 3));
      }
      const curve = new THREE.CatmullRomCurve3(points);
      const ribbon = new THREE.Mesh(
        new THREE.TubeGeometry(curve, 100, 0.018 + index * 0.006, 5, false),
        new THREE.MeshBasicMaterial({ color: ribbonColors[index], transparent: true, opacity: 0.38, depthWrite: false }),
      );
      ribbonGroup.add(ribbon);
    }
    backgroundScene.add(ribbonGroup);

    const tunnelRings = new THREE.Group();
    for (let index = 0; index < 9; index += 1) {
      const ring = new THREE.Mesh(
        new THREE.TorusGeometry(5 + index * 0.24, 0.016, 4, 90),
        new THREE.MeshBasicMaterial({ color: index % 2 ? 0x7d69ff : 0x4ce6ff, transparent: true, opacity: 0.28, depthWrite: false }),
      );
      ring.position.z = -index * 5.2;
      ring.scale.setScalar(1 - index * 0.035);
      tunnelRings.add(ring);
    }
    tunnelRings.visible = false;
    backgroundScene.add(tunnelRings);

    const solar = new THREE.Mesh(
      new THREE.SphereGeometry(3.2, 32, 24),
      new THREE.MeshBasicMaterial({ color: 0xff8a36, transparent: true, opacity: 0.16, depthWrite: false }),
    );
    solar.position.set(8, 3, -23);
    solar.visible = false;
    backgroundScene.add(solar);

    backgroundVisuals = { THREE, shaderMaterial, starLayers, floor, ribbonGroup, tunnelRings, solar, backdrop };
    resizeBackground();
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
      drawBackground(0);
    } else {
      startBackgroundLoop();
    }
    document.body.classList.add("background-three-ready");
  } catch {
    backgroundRenderer?.dispose();
    backgroundRenderer = null;
    backgroundScene = null;
    backgroundCamera = null;
    backgroundVisuals = null;
  }
}

function resizeBackground() {
  if (!backgroundRenderer || !backgroundCamera) return;
  const width = Math.max(1, window.innerWidth);
  const height = Math.max(1, window.innerHeight);
  backgroundRenderer.setPixelRatio(qualityPixelRatio());
  backgroundRenderer.setSize(width, height, false);
  backgroundCamera.aspect = width / height;
  backgroundCamera.updateProjectionMatrix();
  if (backgroundVisuals?.backdrop) {
    const halfHeight = 80 * Math.tan(backgroundVisuals.THREE.MathUtils.degToRad(29));
    backgroundVisuals.backdrop.scale.set(halfHeight * backgroundCamera.aspect, halfHeight, 1);
  }
}

function startBackgroundLoop() {
  if (!backgroundRenderer || backgroundFrame || window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  backgroundFrame = requestAnimationFrame(drawBackground);
}

function drawBackground(timestamp) {
  backgroundFrame = 0;
  if (!backgroundRenderer || !backgroundVisuals) return;
  const frameLimit = state.engineQuality === "lite" ? 66 : state.engineQuality === "balanced" ? 33 : 0;
  if (frameLimit && timestamp - backgroundLastFrame < frameLimit) {
    backgroundFrame = requestAnimationFrame(drawBackground);
    return;
  }
  backgroundLastFrame = timestamp;
  const visual = backgroundVisuals;
  const seconds = timestamp * 0.001;
  const mode = visualState();
  const speed = mode === "critical" ? 1.85 : mode === "thinking" ? 1.35 : mode === "streaming" ? 0.9 : 0.22;
  const sceneId = { nebula: 0, tunnel: 1, matrix: 2, solar: 3 }[state.backgroundScene] || 0;
  const theme = hudPalette();
  const colors = getCorePalette(mode);
  visual.shaderMaterial.uniforms.uTime.value = seconds;
  visual.shaderMaterial.uniforms.uTheme.value = sceneId;
  visual.shaderMaterial.uniforms.uTint.value.setHex(colors[0]);
  visual.floor.material.color.setHex(theme.floor);
  visual.floor.material.opacity = state.backgroundScene === "matrix" ? 0.5 : 0.32;
  visual.ribbonGroup.children.forEach((ribbon, index) => ribbon.material.color.setHex(theme.ribbons[index]));
  visual.ribbonGroup.rotation.y = Math.sin(seconds * 0.11) * 0.1;
  visual.ribbonGroup.rotation.z = Math.sin(seconds * 0.08) * 0.045;
  visual.tunnelRings.visible = state.backgroundScene === "tunnel";
  visual.tunnelRings.rotation.z = seconds * 0.04 * speed;
  visual.tunnelRings.children.forEach((ring, index) => ring.material.color.setHex(theme.ribbons[index % theme.ribbons.length]));
  visual.solar.visible = state.backgroundScene === "solar";
  visual.solar.material.color.setHex(theme.inner);
  visual.solar.scale.setScalar(1 + Math.sin(seconds * 0.9) * 0.04 + state.pulse * 0.12);
  for (let layerIndex = 0; layerIndex < visual.starLayers.length; layerIndex += 1) {
    const layer = visual.starLayers[layerIndex];
    layer.points.material.color.setHex(theme.stars[layerIndex]);
    const positions = layer.points.geometry.attributes.position;
    const stride = layer.speed * speed;
    const activeCount = Math.floor(positions.count * qualityStarFactor());
    layer.points.geometry.setDrawRange(0, activeCount);
    for (let i = 0; i < activeCount; i += 1) {
      let z = positions.getZ(i) + stride;
      if (z > 18) z = -52;
      positions.setZ(i, z);
    }
    positions.needsUpdate = true;
    layer.points.rotation.y = Math.sin(seconds * 0.08) * 0.015;
    if (mode === "thinking" || mode === "critical") layer.points.material.opacity = 0.78;
    else layer.points.material.opacity = 0.5;
  }
  backgroundRenderer.render(backgroundScene, backgroundCamera);
  if (!window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
    backgroundFrame = requestAnimationFrame(drawBackground);
  }
}

function setBackgroundVideo(url, ownsUrl) {
  const video = el("bg-video");
  if (!video) return;
  if (state.ownsBackgroundVideoUrl && state.backgroundVideoUrl) URL.revokeObjectURL(state.backgroundVideoUrl);
  state.backgroundVideoUrl = url;
  state.ownsBackgroundVideoUrl = ownsUrl;
  video.pause();
  video.src = url;
  video.load();
  video.classList.add("is-active");
  const playAttempt = video.play();
  if (playAttempt?.catch) playAttempt.catch(() => video.classList.remove("is-active"));
}

function clearBackgroundVideo() {
  const video = el("bg-video");
  if (state.ownsBackgroundVideoUrl && state.backgroundVideoUrl) URL.revokeObjectURL(state.backgroundVideoUrl);
  state.backgroundVideoUrl = "";
  state.ownsBackgroundVideoUrl = false;
  if (video) {
    video.pause();
    video.removeAttribute("src");
    video.load();
    video.classList.remove("is-active");
  }
}

function setBackgroundScene(scene) {
  if (!["nebula", "tunnel", "matrix", "solar"].includes(scene)) return;
  state.backgroundScene = scene;
  document.body.dataset.scene = scene;
  document.querySelectorAll(".scene-choice[data-scene]").forEach((button) => {
    button.classList.toggle("is-active", button.dataset.scene === scene);
  });
  clearBackgroundVideo();
}

function initCoreVisuals() {
  syncHudTheme();
  state.fxMode = state.engineQuality === "ultra" ? "full" : "lite";
  syncFxMode();
  bindTiltCards();
  const motionPreference = window.matchMedia("(prefers-reduced-motion: reduce)");
  motionPreference.addEventListener?.("change", (event) => {
    if (event.matches) {
      cancelAnimationFrame(coreFrame);
      coreFrame = 0;
    } else {
      startCoreLoop();
    }
  });
  window.addEventListener("pointermove", (event) => {
    state.pointerX = (event.clientX / Math.max(window.innerWidth, 1) - 0.5) * 2;
    state.pointerY = (event.clientY / Math.max(window.innerHeight, 1) - 0.5) * 2;
  }, { passive: true });
  bindCoreDrag();
  initBackground();
  void loadBackgroundMotionPreference(motionPreference);
  void loadThreeCore();
}

function loadBackgroundMotionPreference(motionPreference) {
  motionPreference.addEventListener?.("change", (event) => {
    if (event.matches) {
      cancelAnimationFrame(backgroundFrame);
      backgroundFrame = 0;
      drawBackground(0);
    } else {
      startBackgroundLoop();
    }
  });
}

function bindCoreDrag() {
  const stage = el("coreStage");
  if (!stage) return;
  stage.addEventListener("pointerdown", (event) => {
    if (event.button !== 0) return;
    state.draggingCore = true;
    state.dragPointerX = event.clientX;
    state.dragPointerY = event.clientY;
    stage.setPointerCapture?.(event.pointerId);
  });
  stage.addEventListener("pointermove", (event) => {
    if (!state.draggingCore) return;
    state.coreDragY += (event.clientX - state.dragPointerX) * 0.009;
    state.coreDragX += (event.clientY - state.dragPointerY) * 0.009;
    state.dragPointerX = event.clientX;
    state.dragPointerY = event.clientY;
  });
  const stopDrag = () => { state.draggingCore = false; };
  stage.addEventListener("pointerup", stopDrag);
  stage.addEventListener("pointercancel", stopDrag);
  stage.addEventListener("lostpointercapture", stopDrag);
}

async function loadThreeCore() {
  if (coreLoadStarted || coreRenderer || state.fxMode === "off") return;
  coreLoadStarted = true;
  try {
    const THREE = await getThree();
    if (state.fxMode === "off") {
      coreLoadStarted = false;
      return;
    }
    const canvas = el("coreCanvas");
    const stage = el("coreStage");
    if (!canvas || !stage) return;
    coreRenderer = new THREE.WebGLRenderer({
      canvas,
      alpha: true,
      antialias: state.engineQuality === "ultra",
      powerPreference: "low-power",
    });
    coreRenderer.setPixelRatio(qualityPixelRatio());
    coreRenderer.setClearColor(0x000000, 0);
    coreScene = new THREE.Scene();
    coreCamera = new THREE.PerspectiveCamera(38, 1, 0.1, 50);
    coreCamera.position.z = 5.2;

    const coreGroup = new THREE.Group();
    const geometry = new THREE.IcosahedronGeometry(1, 2);
    const originalPositions = geometry.attributes.position.array.slice();
    const shell = new THREE.Mesh(geometry, new THREE.MeshBasicMaterial({
      color: 0x62efff,
      wireframe: true,
      transparent: true,
      opacity: 0.86,
    }));
    const inner = new THREE.Mesh(
      new THREE.IcosahedronGeometry(0.57, 1),
      new THREE.MeshBasicMaterial({
        color: 0x3c9aff,
        wireframe: true,
        transparent: true,
        opacity: 0.58,
      }),
    );
    const glow = new THREE.Mesh(
      new THREE.SphereGeometry(0.48, 24, 16),
      new THREE.MeshBasicMaterial({
        color: 0x39cfff,
        transparent: true,
        opacity: 0.11,
      }),
    );
    const plasmaMaterial = new THREE.ShaderMaterial({
      transparent: true,
      blending: THREE.AdditiveBlending,
      depthWrite: false,
      uniforms: {
        uTime: { value: 0 },
        uColor: { value: new THREE.Color(0x43dfff) },
        uPulse: { value: 0 },
      },
      vertexShader: `
        uniform float uTime;
        uniform float uPulse;
        varying vec3 vNormal;
        varying vec3 vPosition;
        void main() {
          vNormal = normalize(normalMatrix * normal);
          vec3 pos = position + normal * (
            sin(position.x * 11.0 + uTime * 2.2) +
            cos(position.y * 13.0 - uTime * 1.7)
          ) * 0.018 * (1.0 + uPulse);
          vPosition = pos;
          gl_Position = projectionMatrix * modelViewMatrix * vec4(pos, 1.0);
        }
      `,
      fragmentShader: `
        uniform vec3 uColor;
        uniform float uPulse;
        varying vec3 vNormal;
        varying vec3 vPosition;
        void main() {
          float facing = abs(dot(normalize(vNormal), vec3(0.0, 0.0, 1.0)));
          float edge = pow(1.0 - facing, 1.8);
          float wave = 0.5 + 0.5 * sin(vPosition.y * 24.0 + vPosition.x * 9.0);
          float energy = 0.38 + edge * 1.4 + wave * 0.34 + uPulse * 0.7;
          gl_FragColor = vec4(uColor * energy, 0.78);
        }
      `,
    });
    const plasma = new THREE.Mesh(new THREE.IcosahedronGeometry(0.49, 5), plasmaMaterial);
    coreGroup.add(shell, inner, glow, plasma);
    coreScene.add(coreGroup);

    const avatarGroup = new THREE.Group();
    avatarGroup.position.z = 0.32;
    coreGroup.add(avatarGroup);
    const headShell = new THREE.Mesh(
      new THREE.IcosahedronGeometry(0.72, 2),
      new THREE.MeshBasicMaterial({ color: 0x78edff, wireframe: true, transparent: true, opacity: 0.26, depthWrite: false }),
    );
    headShell.scale.set(0.82, 1.12, 0.66);
    const faceGlow = new THREE.Mesh(
      new THREE.SphereGeometry(0.55, 28, 20),
      new THREE.MeshBasicMaterial({ color: 0x0b3152, transparent: true, opacity: 0.56, depthWrite: false }),
    );
    faceGlow.scale.set(0.76, 1.03, 0.54);
    faceGlow.position.z = 0.06;
    const visor = new THREE.Mesh(
      new THREE.BoxGeometry(1.05, 0.24, 0.08),
      new THREE.MeshBasicMaterial({ color: 0x55eaff, transparent: true, opacity: 0.12, depthWrite: false }),
    );
    visor.position.set(0, 0.17, 0.42);
    const eyes = [];
    for (const eyeX of [-0.235, 0.235]) {
      const eye = new THREE.Mesh(
        new THREE.BoxGeometry(0.31, 0.045, 0.028),
        new THREE.MeshBasicMaterial({ color: 0x83f6ff, transparent: true, opacity: 0.95 }),
      );
      eye.position.set(eyeX, 0.18, 0.48);
      avatarGroup.add(eye);
      eyes.push(eye);
    }
    const scanLine = new THREE.Mesh(
      new THREE.BoxGeometry(0.92, 0.012, 0.03),
      new THREE.MeshBasicMaterial({ color: 0xc3f8ff, transparent: true, opacity: 0.85 }),
    );
    scanLine.position.set(0, 0.18, 0.51);
    scanLine.visible = false;
    const mouthBars = [];
    const mouthGeometry = new THREE.BoxGeometry(0.033, 0.13, 0.025);
    const mouthMaterial = new THREE.MeshBasicMaterial({ color: 0x78efff, transparent: true, opacity: 0.9 });
    for (let index = 0; index < 13; index += 1) {
      const bar = new THREE.Mesh(mouthGeometry, mouthMaterial);
      bar.position.set((index - 6) * 0.047, -0.34, 0.48);
      avatarGroup.add(bar);
      mouthBars.push(bar);
    }
    const acousticRings = [];
    for (let index = 0; index < 3; index += 1) {
      const ring = new THREE.Mesh(
        new THREE.TorusGeometry(0.21 + index * 0.08, 0.005, 4, 48),
        new THREE.MeshBasicMaterial({ color: 0x69eaff, transparent: true, opacity: 0.38 - index * 0.08, depthWrite: false }),
      );
      ring.position.set(0, -0.34, 0.43 - index * 0.012);
      ring.scale.y = 0.34;
      avatarGroup.add(ring);
      acousticRings.push(ring);
    }
    avatarGroup.add(headShell, faceGlow, visor, scanLine);

    const ringGroup = new THREE.Group();
    const rings = [];
    for (let index = 0; index < 3; index += 1) {
      const ring = new THREE.Mesh(
        new THREE.TorusGeometry(1.48 + index * 0.12, 0.006 + index * 0.001, 4, 112),
        new THREE.MeshBasicMaterial({
          color: index === 1 ? 0x6e8aff : 0x62eaff,
          transparent: true,
          opacity: 0.46 - index * 0.07,
        }),
      );
      ring.rotation.set(0.45 + index * 0.68, 0.55 + index * 0.36, index * 0.62);
      ringGroup.add(ring);
      rings.push(ring);
    }
    coreScene.add(ringGroup);
    const orbitPositions = new Float32Array(32 * 3);
    for (let index = 0; index < 32; index += 1) {
      const angle = (index / 32) * Math.PI * 2;
      orbitPositions[index * 3] = Math.cos(angle) * 1.5;
      orbitPositions[index * 3 + 1] = Math.sin(angle) * 1.5;
      orbitPositions[index * 3 + 2] = Math.sin(angle * 2) * 0.035;
    }
    const orbitGeometry = new THREE.BufferGeometry();
    orbitGeometry.setAttribute("position", new THREE.BufferAttribute(orbitPositions, 3));
    const dataParticles = new THREE.Points(
      orbitGeometry,
      new THREE.PointsMaterial({ color: 0xc3faff, size: 0.045, transparent: true, opacity: 0.95, sizeAttenuation: true }),
    );
    ringGroup.add(dataParticles);

    const particleCount = 260;
    const particlePositions = new Float32Array(particleCount * 3);
    for (let index = 0; index < particlePositions.length; index += 3) {
      particlePositions[index] = (Math.random() - 0.5) * 6.4;
      particlePositions[index + 1] = (Math.random() - 0.5) * 4.2;
      particlePositions[index + 2] = (Math.random() - 0.5) * 3.5;
    }
    const particleGeometry = new THREE.BufferGeometry();
    particleGeometry.setAttribute("position", new THREE.BufferAttribute(particlePositions, 3));
    const particles = new THREE.Points(
      particleGeometry,
      new THREE.PointsMaterial({
        color: 0x70dcff,
        size: state.engineQuality === "lite" ? 0.023 : 0.03,
        transparent: true,
        opacity: state.engineQuality === "lite" ? 0.42 : 0.64,
        sizeAttenuation: true,
      }),
    );
    particles.geometry.setDrawRange(0, state.engineQuality === "lite" ? 70 : state.engineQuality === "balanced" ? 150 : 260);
    coreScene.add(particles);

    coreVisuals = {
      THREE,
      stage,
      coreGroup,
      shell,
      inner,
      glow,
      plasma,
      plasmaMaterial,
      geometry,
      originalPositions,
      rings,
      ringGroup,
      dataParticles,
      particles,
      avatarGroup,
      headShell,
      faceGlow,
      visor,
      eyes,
      scanLine,
      mouthBars,
      acousticRings,
      targetColor: new THREE.Color(0x62efff),
      targetInnerColor: new THREE.Color(0x3c9aff),
      lastState: "",
      lastTheme: "",
    };
    resizeCore();
    window.addEventListener("resize", resizeCore, { passive: true });
    if (typeof ResizeObserver !== "undefined") {
      coreResizeObserver = new ResizeObserver(resizeCore);
      coreResizeObserver.observe(stage);
    }
    canvas.addEventListener("webglcontextlost", (event) => {
      event.preventDefault();
      cancelAnimationFrame(coreFrame);
      coreFrame = 0;
      document.body.classList.remove("three-ready");
      el("coreStageLabel").textContent = "HOLOGRAPHIC AVATAR / CSS HOLOGRAM";
      if (coreResizeObserver) coreResizeObserver.disconnect();
      if (coreRenderer) coreRenderer.dispose();
      coreRenderer = null;
      coreVisuals = null;
      coreScene = null;
      coreCamera = null;
    });
    document.body.classList.add("three-ready");
    el("coreStageLabel").textContent = "HOLOGRAPHIC AVATAR / LIVE";
    coreLoadStarted = false;
    startCoreLoop();
  } catch {
    coreLoadStarted = false;
    document.body.classList.remove("three-ready");
    if (coreResizeObserver) coreResizeObserver.disconnect();
    if (coreRenderer) coreRenderer.dispose();
    coreRenderer = null;
    coreVisuals = null;
    coreScene = null;
    coreCamera = null;
    const label = el("coreStageLabel");
    if (label) label.textContent = "HOLOGRAPHIC AVATAR / CSS HOLOGRAM";
  }
}

function resizeCore() {
  if (!coreRenderer || !coreVisuals || !coreCamera) return;
  const width = Math.max(1, coreVisuals.stage.clientWidth);
  const height = Math.max(1, coreVisuals.stage.clientHeight);
  coreRenderer.setPixelRatio(qualityPixelRatio());
  coreRenderer.setSize(width, height, false);
  coreCamera.aspect = width / height;
  coreCamera.updateProjectionMatrix();
}

function visualState() {
  if (state.mode === "critical") return "critical";
  if (state.reasoning) return "thinking";
  if (state.streaming || state.voicePlaying) return "streaming";
  return "idle";
}

function updateCoreState() {
  const mode = visualState();
  const shell = document.querySelector(".app-shell");
  if (!shell) return;
  document.body.dataset.aiState = mode;
  shell.classList.remove("state-idle", "state-thinking", "state-streaming", "state-critical");
  shell.classList.add(`state-${mode}`);
  const labels = {
    idle: ["CORE · IDLE", "Neural core standing by", "HOLOGRAPHIC AVATAR / IDLE"],
    thinking: ["CORE · REASONING", "Reasoning pathways active", "HOLOGRAPHIC AVATAR / REASONING"],
    streaming: ["CORE · STREAMING", "Live response stream active", "HOLOGRAPHIC AVATAR / SPEAKING"],
    critical: ["CORE · INSTANT", "Critical response mode engaged", "HOLOGRAPHIC AVATAR / INSTANT"],
  };
  const [header, hero, caption] = labels[mode];
  if (el("coreStatusText")) el("coreStatusText").textContent = header;
  if (el("coreStateText")) el("coreStateText").textContent = hero;
  if (el("coreStageLabel")) {
    el("coreStageLabel").textContent = coreRenderer ? caption.replace("IDLE", "LIVE") : caption;
  }
}

function pulseCore(amount = 0.35) {
  state.pulse = Math.min(1, state.pulse + amount);
}

function readAudioLevel(analyser, samples) {
  if (!analyser || !samples) return 0;
  analyser.getByteTimeDomainData(samples);
  let energy = 0;
  for (const sample of samples) {
    const centered = (sample - 128) / 128;
    energy += centered * centered;
  }
  return Math.min(1, Math.sqrt(energy / samples.length) * 4.5);
}

function updateVoiceAmplitude(timestamp) {
  const now = timestamp || performance.now();
  let speechLevel = 0;
  if (state.voicePlaying) {
    if (state.speechMode === "synthesis") {
      const progress = (now - state.speechBoundaryStart) / state.speechBoundaryDuration;
      if (progress >= 0 && progress < 1) {
        speechLevel = state.speechBoundaryPeak * Math.sin(progress * Math.PI) *
          (0.72 + 0.28 * Math.abs(Math.sin(progress * Math.PI * 4)));
      } else {
        speechLevel = 0.12 + Math.max(0, Math.sin(now * 0.035)) * 0.12;
      }
    } else {
      speechLevel = readAudioLevel(state.playbackAnalyser, state.playbackSamples);
      if (speechLevel < 0.04) speechLevel = 0.1 + Math.max(0, Math.sin(now * 0.04)) * 0.1;
    }
  }
  const microphoneLevel = state.micListening
    ? readAudioLevel(state.microphoneAnalyser, state.microphoneSamples)
    : 0;
  const target = Math.max(speechLevel, state.voicePlaying ? 0 : microphoneLevel);
  state.voiceAmplitude += (target - state.voiceAmplitude) * (target > state.voiceAmplitude ? 0.42 : 0.18);
  return state.voiceAmplitude;
}

function startCoreLoop() {
  if (!coreRenderer || state.fxMode === "off" || coreFrame ||
    window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  coreFrame = requestAnimationFrame(renderCoreFrame);
}

function renderCoreFrame(timestamp) {
  coreFrame = 0;
  if (!coreRenderer || !coreVisuals || state.fxMode === "off") return;
  const frameLimit = state.engineQuality === "lite" ? 66 : state.engineQuality === "balanced" ? 33 : 0;
  if (frameLimit && timestamp - lastLiteFrame < frameLimit) {
    coreFrame = requestAnimationFrame(renderCoreFrame);
    return;
  }
  lastLiteFrame = timestamp;
  const time = timestamp * 0.001;
  const mode = visualState();
  const speed = mode === "critical" ? 1.8 : mode === "thinking" ? 1.0 : mode === "streaming" ? 0.82 : 0.24;
  const amplitude = mode === "critical" ? 0.095 : mode === "thinking" ? 0.065 : mode === "streaming" ? 0.075 : 0.027;
  const visuals = coreVisuals;
  const { THREE } = visuals;
  const audioAmplitude = updateVoiceAmplitude(timestamp);
  const pulse = Math.max(state.voicePlaying || state.micListening ? audioAmplitude : 0, state.pulse);
  const palette = getCorePalette(mode);
  if (visuals.lastState !== mode || visuals.lastTheme !== state.hudTheme) {
    visuals.targetColor.setHex(palette[0]);
    visuals.targetInnerColor.setHex(palette[1]);
    visuals.lastState = mode;
    visuals.lastTheme = state.hudTheme;
  }
  visuals.shell.material.color.lerp(visuals.targetColor, 0.075);
  visuals.inner.material.color.lerp(visuals.targetInnerColor, 0.075);
  visuals.glow.material.color.lerp(visuals.targetColor, 0.06);
  visuals.headShell.material.color.lerp(visuals.targetColor, 0.06);
  visuals.faceGlow.material.color.lerp(visuals.targetInnerColor, 0.06);
  visuals.visor.material.color.lerp(visuals.targetColor, 0.08);
  visuals.mouthBars[0].material.color.lerp(visuals.targetColor, 0.08);
  visuals.acousticRings.forEach((ring) => ring.material.color.lerp(visuals.targetColor, 0.05));
  visuals.plasmaMaterial.uniforms.uTime.value = time;
  visuals.plasmaMaterial.uniforms.uColor.value.lerp(visuals.targetColor, 0.08);
  visuals.plasmaMaterial.uniforms.uPulse.value = pulse;

  visuals.coreGroup.rotation.y += speed * 0.011;
  visuals.coreGroup.rotation.x += speed * 0.006;
  visuals.coreGroup.rotation.y += (state.coreDragY + state.pointerX * 0.2 - visuals.coreGroup.rotation.y * 0.025) * 0.025;
  visuals.coreGroup.rotation.x += (state.coreDragX - state.pointerY * 0.12 - visuals.coreGroup.rotation.x * 0.025) * 0.025;
  const nod = mode === "streaming" ? Math.sin(time * 4.1) * 0.035 : Math.sin(time * 0.7) * 0.012;
  visuals.avatarGroup.rotation.y += (state.pointerX * 0.18 + state.coreDragY * 0.14 - visuals.avatarGroup.rotation.y) * 0.055;
  visuals.avatarGroup.rotation.x += (-state.pointerY * 0.1 + state.coreDragX * 0.1 + nod - visuals.avatarGroup.rotation.x) * 0.055;
  visuals.avatarGroup.rotation.z = Math.sin(time * 0.46) * 0.018;
  const blink = Math.pow(Math.max(0, Math.sin(time * 1.34 - 0.8)), 22);
  visuals.eyes.forEach((eye) => {
    eye.scale.y = Math.max(0.08, 1 - blink * 0.94);
    eye.material.color.lerp(visuals.targetColor, 0.06);
  });
  visuals.scanLine.visible = mode === "thinking";
  visuals.scanLine.position.y = 0.17 + Math.sin(time * 3.2) * 0.19;
  const breath = 1 + Math.sin(time * (mode === "idle" ? 1.4 : 4.2)) * (0.025 + pulse * 0.055);
  visuals.coreGroup.scale.setScalar(breath);
  visuals.ringGroup.rotation.y += speed * 0.003;
  visuals.ringGroup.rotation.x += speed * 0.0018;
  const ringPulse = 1 + pulse * (mode === "idle" ? 0.05 : 0.2) + (mode === "thinking" ? Math.sin(time * 3) * 0.025 : 0);
  visuals.ringGroup.scale.setScalar(ringPulse);
  visuals.rings.forEach((ring, index) => {
    ring.rotation.z += speed * (0.0015 + index * 0.0007);
    ring.material.color.lerp(visuals.targetColor, 0.025);
  });
  visuals.dataParticles.rotation.z += speed * 0.008;
  visuals.dataParticles.material.color.lerp(visuals.targetColor, 0.035);
  visuals.mouthBars.forEach((bar, index) => {
    const localWave = 0.28 + 0.72 * Math.abs(Math.sin(time * 10 + index * 0.72));
    const height = 0.035 + audioAmplitude * localWave * 0.28;
    bar.scale.y = height / 0.13;
    bar.position.y = -0.34 + height * 0.5;
  });
  visuals.acousticRings.forEach((ring, index) => {
    ring.scale.set(0.76 + audioAmplitude * (0.9 + index * 0.18), 0.34 + audioAmplitude * 0.24, 1);
    ring.material.opacity = 0.18 + audioAmplitude * (0.62 - index * 0.13);
  });
  visuals.particles.rotation.y += speed * 0.00065;
  visuals.particles.rotation.x = Math.sin(time * 0.16) * 0.05;

  const position = visuals.geometry.attributes.position;
  for (let index = 0; index < position.count; index += 1) {
    const offset = index * 3;
    const x = visuals.originalPositions[offset];
    const y = visuals.originalPositions[offset + 1];
    const z = visuals.originalPositions[offset + 2];
    const wave = 1 + Math.sin(time * (mode === "idle" ? 1.2 : 4.5) + index * 0.31) * amplitude;
    position.setXYZ(index, x * wave, y * wave, z * wave);
  }
  position.needsUpdate = true;
  if (mode === "streaming" || mode === "critical") {
    visuals.glow.material.opacity = 0.09 + Math.sin(time * 15) * 0.025 + pulse * 0.08;
  } else {
    visuals.glow.material.opacity = 0.1 + Math.sin(time * 1.8) * 0.025;
  }
  state.pulse *= 0.91;
  coreRenderer.render(coreScene, coreCamera);
  coreFrame = requestAnimationFrame(renderCoreFrame);
}

function syncFxMode() {
  state.fxMode = state.engineQuality === "ultra" ? "full" : "lite";
  document.body.classList.toggle("fx-full", state.fxMode === "full");
  document.body.classList.toggle("fx-lite", state.fxMode === "lite");
  document.body.classList.remove("fx-off");
  document.body.classList.toggle("engine-ultra", state.engineQuality === "ultra");
  document.body.classList.toggle("engine-balanced", state.engineQuality === "balanced");
  document.body.classList.toggle("engine-lite", state.engineQuality === "lite");
  const button = el("fxModeBtn");
  if (button) {
    button.textContent = `3D Engine · ${state.engineQuality[0].toUpperCase()}${state.engineQuality.slice(1)}`;
    button.setAttribute("aria-label", `3D engine quality is ${state.engineQuality}; activate to change`);
    button.title = "Cycle 3D engine quality: Ultra, Balanced, Lite";
  }
  if (coreRenderer) {
    resizeCore();
    coreVisuals?.particles.geometry.setDrawRange(
      0,
      state.engineQuality === "lite" ? 70 : state.engineQuality === "balanced" ? 150 : 260,
    );
    startCoreLoop();
  }
  if (backgroundRenderer) {
    resizeBackground();
    startBackgroundLoop();
  }
}

function cycleFxMode() {
  const qualities = ["ultra", "balanced", "lite"];
  state.engineQuality = qualities[(qualities.indexOf(state.engineQuality) + 1) % qualities.length];
  state.fxMode = state.engineQuality === "ultra" ? "full" : "lite";
  try {
    localStorage.setItem("pcp-3d-engine-quality", state.engineQuality);
  } catch {
    // Effects remain usable for this page session when storage is disabled.
  }
  syncFxMode();
  if (!coreRenderer) void loadThreeCore();
  if (!backgroundRenderer) void loadThreeBackground();
}

function bindTiltCards() {
  const selector = ".welcome-card, .chip:not(#toggleArtifactsBtn), .project-manager, .project-doc";
  document.addEventListener("pointermove", (event) => {
    if (state.fxMode === "off" || window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    const card = event.target.closest?.(selector);
    if (!card) return;
    const rect = card.getBoundingClientRect();
    const x = (event.clientX - rect.left) / Math.max(rect.width, 1);
    const y = (event.clientY - rect.top) / Math.max(rect.height, 1);
    const intensity = state.fxMode === "lite" ? 2 : 4;
    card.style.setProperty("--sheen-x", `${Math.round(x * 100)}%`);
    card.style.setProperty("--sheen-y", `${Math.round(y * 100)}%`);
    card.style.transform = `perspective(900px) rotateX(${(0.5 - y) * intensity}deg) rotateY(${(x - 0.5) * intensity}deg) translateZ(2px)`;
  }, { passive: true });
  document.addEventListener("pointerout", (event) => {
    const card = event.target.closest?.(selector);
    if (card && !card.contains(event.relatedTarget)) card.style.transform = "";
  }, { passive: true });
}

async function init() {
  el("sessionLabel").textContent = `Session: ${state.sessionId}`;
  bindEvents();
  await loadAuth();
  window.chatLearning?.bind();
  const loaders = [loadHealthAndModels(), loadLanguages(), loadTools()];
  if (state.auth.owner) loaders.push(loadProjects());
  await Promise.allSettled(loaders);
  initCoreVisuals();
  updateCoreState();
}

function notify(message) {
  const box = el("notice");
  box.textContent = message;
  box.classList.remove("hidden");
  window.clearTimeout(notify.timer);
  notify.timer = window.setTimeout(() => box.classList.add("hidden"), 6000);
}

window.addEventListener("unhandledrejection", (event) => {
  if (event.reason?.fromApi) event.preventDefault();
});

// Refusals carry a sentence for the person, so show it and stop the caller.
async function apiFetch(url, options) {
  const res = await fetch(url, options);
  if (![401, 403, 413, 429].includes(res.status)) return res;
  let detail = "That is not allowed.";
  try {
    detail = (await res.json()).detail || detail;
  } catch {
    // Keep the general message when the body is not JSON.
  }
  notify(detail);
  const error = new Error(detail);
  error.fromApi = true;
  throw error;
}

function postJson(url, body) {
  return apiFetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

async function loadAuth() {
  try {
    state.auth = await (await fetch("/api/auth/status")).json();
  } catch {
    notify("The server did not answer. Check that it is running.");
  }
  document.body.classList.toggle("is-guest", !state.auth.owner);
  document.body.classList.toggle("practice-enabled", !!(state.auth.practice_enabled || state.auth.local_practice));
  el("practiceEngines").textContent = state.auth.local_practice ? "Chromium + Python" : "Browser + Python";
  const button = el("authBtn");
  button.classList.toggle("hidden", !state.auth.login_available);
  button.textContent = state.auth.owner ? "Sign out" : "Owner sign-in";
}

async function onAuthButton() {
  if (state.auth.owner) {
    await postJson("/api/auth/logout", {});
    window.location.reload();
    return;
  }
  el("modalTitle").textContent = "Owner sign-in";
  const form = document.createElement("form");
  form.className = "signin-form";
  form.innerHTML = `
    <label for="tokenInput">Access token</label>
    <input id="tokenInput" type="password" autocomplete="current-password" required />
    <button class="btn-primary" type="submit">Sign in</button>
    <p class="muted">This is the PCP_ACCESS_TOKEN value set on the server.</p>`;
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    await postJson("/api/auth/login", { token: el("tokenInput").value });
    window.location.reload();
  });
  el("modalBody").replaceChildren(form);
  el("modalBackdrop").classList.remove("hidden");
  el("tokenInput").focus();
}

function applyModelStatus(status) {
  state.modelStatus = status;
  el("providerSelect").value = status.active.provider;
  populateModels(status.active.provider, status.active.model);
  updateActiveBadges(status);
}

async function choosePreset(preset) {
  const data = await (await postJson("/api/config/preset", { preset })).json();
  applyModelStatus(data.status);
  const unsaved = data.switched.saved === false ? " until the server restarts" : "";
  notify(`Using ${data.switched.model}${unsaved}.`);
}

async function discoverModels() {
  const provider = el("providerSelect").value;
  const res = await postJson(`/api/config/models/${encodeURIComponent(provider)}/discover`, {});
  const data = await res.json();
  if (!res.ok) {
    notify(data.detail || "The model list could not be loaded.");
    return;
  }
  state.modelStatus = data.status;
  populateModels(provider, el("modelSelect").value);
  notify(`${data.models.length} models are available for ${provider}.`);
}

function toggleCard({ title, note, enabled, onToggle, onUse }) {
  const card = document.createElement("div");
  card.className = "card-item";
  const text = document.createElement("div");
  const name = document.createElement("strong");
  name.textContent = title;
  const small = document.createElement("small");
  small.textContent = note;
  text.append(name, document.createElement("br"), small);
  const actions = document.createElement("div");
  actions.className = "card-actions";
  if (onUse && enabled) {
    const use = document.createElement("button");
    use.className = "btn-secondary";
    use.textContent = "Use";
    use.addEventListener("click", onUse);
    actions.appendChild(use);
  }
  if (state.auth.owner) {
    const toggle = document.createElement("button");
    toggle.className = "btn-ghost";
    toggle.textContent = enabled ? "Turn off" : "Turn on";
    toggle.setAttribute("aria-label", `${toggle.textContent} ${title}`);
    toggle.addEventListener("click", () => onToggle(!enabled));
    actions.appendChild(toggle);
  }
  card.append(text, actions);
  return card;
}

function emptyNote(message) {
  const note = document.createElement("p");
  note.textContent = message;
  return note;
}

async function openSkillsModal() {
  const data = await (await apiFetch("/api/skills")).json();
  el("modalTitle").textContent = `Skills (${data.skills.length})`;
  const cards = data.skills.map((skill) => toggleCard({
    title: `/${skill.name}`,
    note: `${skill.category} · ${skill.description}`,
    enabled: skill.enabled,
    onUse: () => {
      el("promptInput").value = `/${skill.name} `;
      el("modalBackdrop").classList.add("hidden");
      el("promptInput").focus();
    },
    onToggle: async (enabled) => {
      await postJson(`/api/skills/${encodeURIComponent(skill.name)}`, { enabled });
      await openSkillsModal();
    },
  }));
  const empty = emptyNote("No skills yet. Add a folder with a SKILL.md file to skills/ in your workspace.");
  const errors = (data.errors || []).map((message) => emptyNote(`Skipped ${message}`));
  el("modalBody").replaceChildren(...(cards.length ? cards : [empty]), ...errors);
  el("modalBackdrop").classList.remove("hidden");
}

async function openExtensionsModal() {
  const data = await (await apiFetch("/api/extensions")).json();
  el("modalTitle").textContent = `Plugins (${data.plugins.length})`;
  const cards = data.plugins.map((plugin) => toggleCard({
    title: `${plugin.name} ${plugin.version}`,
    note: [
      plugin.error || plugin.description,
      plugin.runs_code ? "Runs Python code with full access." : "",
      plugin.permissions.length ? `Uses: ${plugin.permissions.join(", ")}.` : "",
    ].filter(Boolean).join(" "),
    enabled: plugin.enabled,
    onToggle: async (enabled) => {
      const res = await postJson(`/api/extensions/${encodeURIComponent(plugin.name)}`, { enabled });
      if (!res.ok) notify((await res.json()).detail);
      await Promise.all([openExtensionsModal(), loadTools()]);
    },
  }));
  el("modalBody").replaceChildren(...(cards.length ? cards : [emptyNote("No plugins yet. Run: pcp plugin new my-plugin")]));
  el("modalBackdrop").classList.remove("hidden");
}

async function loadHealthAndModels() {
  const res = await apiFetch("/api/config/model");
  const data = await res.json();
  state.modelStatus = data;

  const provSel = el("providerSelect");
  provSel.innerHTML = "";
  for (const [name, info] of Object.entries(data.providers)) {
    const opt = document.createElement("option");
    opt.value = name;
    opt.textContent = `${name.toUpperCase()} ${info.configured ? "✓" : "(Needs Key)"}`;
    if (name === data.active.provider) opt.selected = true;
    provSel.appendChild(opt);
  }
  populateModels(data.active.provider, data.active.model);
  updateActiveBadges(data);
}

function populateModels(providerName, selectedModel) {
  const info = state.modelStatus?.providers?.[providerName];
  const modSel = el("modelSelect");
  modSel.innerHTML = "";
  const models = info?.available_models || [];
  for (const m of models) {
    const opt = document.createElement("option");
    opt.value = m;
    opt.textContent = m;
    if (m === selectedModel || (!selectedModel && m === info.default_model)) opt.selected = true;
    modSel.appendChild(opt);
  }
  el("providerStatus").textContent = info?.configured
    ? `Ready (${providerName})`
    : `Set ${info?.api_key_env || "API Key"} in .env for LLM generation`;
}

function updateActiveBadges(data) {
  el("activeBrainBadge").textContent = `Brain: ${data.active.provider}:${data.active.model}`;
}

async function loadLanguages() {
  const res = await apiFetch("/api/languages");
  const data = await res.json();
  const sel = el("langSelect");
  for (const l of data.languages) {
    const opt = document.createElement("option");
    opt.value = l.code;
    opt.textContent = `${l.name} (${l.native_name})`;
    sel.appendChild(opt);
  }
}

async function loadTools() {
  const res = await apiFetch("/api/tools");
  const data = await res.json();
  el("toolsCount").textContent = String(data.tools.length);
}

function bindEvents() {
  el("chatFeed").addEventListener("click", async (event) => {
    const button = event.target.closest("[data-copy-code]");
    if (!button) return;
    const code = button.closest(".code-block")?.querySelector("code")?.textContent || "";
    try {
      await navigator.clipboard.writeText(code);
      button.textContent = "Copied";
    } catch {
      button.textContent = "Copy failed";
    }
    window.setTimeout(() => { button.textContent = "Copy"; }, 1400);
  });
  el("responseModeSelect").addEventListener("change", (event) => {
    state.mode = event.target.value;
    el("responseModeHint").textContent = modeDescriptions[state.mode];
    updateCoreState();
    const shell = document.querySelector(".app-shell");
    shell.classList.remove("mode-changing");
    requestAnimationFrame(() => shell.classList.add("mode-changing"));
    window.setTimeout(() => shell.classList.remove("mode-changing"), 350);
  });
  el("fxModeBtn").addEventListener("click", cycleFxMode);
  el("hudThemeSelect").addEventListener("change", (event) => {
    const theme = event.target.value;
    if (!["jarvis", "cyberpunk", "deep-space"].includes(theme)) return;
    state.hudTheme = theme;
    try {
      localStorage.setItem("pcp-hud-theme", theme);
    } catch {
      // The selected theme remains active until the page closes.
    }
    syncHudTheme();
  });
  el("liveVoiceBtn").addEventListener("click", toggleLiveVoiceMode);
  el("sceneMenuBtn").addEventListener("click", () => {
    const menu = el("sceneMenu");
    const open = menu.classList.contains("hidden");
    menu.classList.toggle("hidden", !open);
    el("sceneMenuBtn").setAttribute("aria-expanded", String(open));
  });
  document.querySelectorAll(".scene-choice[data-scene]").forEach((button) => {
    button.addEventListener("click", () => {
      setBackgroundScene(button.dataset.scene);
      el("sceneMenu").classList.add("hidden");
      el("sceneMenuBtn").setAttribute("aria-expanded", "false");
    });
  });
  el("chooseBgVideoBtn").addEventListener("click", () => el("bgVideoInput").click());
  el("bgVideoInput").addEventListener("change", (event) => {
    const file = event.target.files?.[0];
    if (!file) return;
    if (!/\.(mp4|webm)$/i.test(file.name)) {
      event.target.value = "";
      return;
    }
    setBackgroundVideo(URL.createObjectURL(file), true);
    el("sceneMenu").classList.add("hidden");
    el("sceneMenuBtn").setAttribute("aria-expanded", "false");
    event.target.value = "";
  });
  el("clearBgVideoBtn").addEventListener("click", () => {
    setBackgroundScene(state.backgroundScene);
    el("sceneMenu").classList.add("hidden");
    el("sceneMenuBtn").setAttribute("aria-expanded", "false");
  });
  document.addEventListener("pointerdown", (event) => {
    if (event.target.closest?.("#sceneMenu, #sceneMenuBtn")) return;
    el("sceneMenu").classList.add("hidden");
    el("sceneMenuBtn").setAttribute("aria-expanded", "false");
  });
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") {
      el("sceneMenu").classList.add("hidden");
      el("sceneMenuBtn").setAttribute("aria-expanded", "false");
    }
  });
  el("projectSelect").addEventListener("change", selectProject);
  el("createProjectBtn").addEventListener("click", createProject);
  el("saveProjectInstructionsBtn").addEventListener("click", saveProjectInstructions);
  el("uploadProjectFileBtn").addEventListener("click", () => el("projectFileInput").click());
  el("projectFileInput").addEventListener("change", uploadProjectFile);
  el("artifactVersionSelect").addEventListener("change", selectArtifactVersion);

  el("providerSelect").addEventListener("change", (e) => {
    populateModels(e.target.value, null);
  });

  el("switchModelBtn").addEventListener("click", async () => {
    const provider = el("providerSelect").value;
    const model = el("modelSelect").value;
    const res = await apiFetch("/api/config/model", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ provider, model, persist: true }),
    });
    const data = await res.json();
    state.modelStatus = data.status;
    updateActiveBadges(data.status);
    populateModels(provider, model);
  });

  document.querySelectorAll("[data-preset]").forEach((button) => {
    button.addEventListener("click", () => choosePreset(button.dataset.preset));
  });
  el("discoverModelsBtn").addEventListener("click", discoverModels);
  el("openSkillsBtn").addEventListener("click", openSkillsModal);
  el("openExtensionsBtn").addEventListener("click", openExtensionsModal);
  el("authBtn").addEventListener("click", onAuthButton);

  el("sendBtn").addEventListener("click", sendMessage);
  el("promptInput").addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      sendMessage();
    }
  });

  document.querySelectorAll(".chip[data-prompt]").forEach((btn) => {
    btn.addEventListener("click", () => {
      el("promptInput").value = btn.dataset.prompt;
      sendMessage();
    });
  });

  el("attachBtn").addEventListener("click", () => el("fileInput").click());
  el("fileInput").addEventListener("change", async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const form = new FormData();
    form.append("file", file);
    const res = await apiFetch("/api/files/upload", { method: "POST", body: form });
    const data = await res.json();
    state.attachments.push(data.attachment);
    renderAttachments();
    e.target.value = "";
  });

  el("micBtn").addEventListener("click", startVoiceInput);
  el("openMemoryBtn").addEventListener("click", openMemoryModal);
  el("openToolsBtn").addEventListener("click", openToolsModal);
  el("sidebarCtfLabBtn")?.addEventListener("click", () => window.pcpCtfLab?.open());
  el("sidebarToggleBtn")?.addEventListener("click", () => {
    const shell = document.querySelector(".app-shell");
    const open = shell?.classList.toggle("sidebar-open");
    el("sidebarToggleBtn")?.setAttribute("aria-expanded", String(Boolean(open)));
  });
  document.querySelector(".workspace")?.addEventListener("click", (e) => {
    if (e.target.closest("#sidebarToggleBtn")) return;
    const shell = document.querySelector(".app-shell");
    if (shell?.classList.contains("sidebar-open")) {
      shell.classList.remove("sidebar-open");
      el("sidebarToggleBtn")?.setAttribute("aria-expanded", "false");
    }
  });
  el("toggleArtifactsBtn").addEventListener("click", () => {
    const isHidden = el("artifactsDrawer").classList.contains("hidden");
    setArtifactsOpen(isHidden);
  });
  el("closeArtifactsBtn").addEventListener("click", () => setArtifactsOpen(false));
  el("stopBtn")?.addEventListener("click", () => {
    if (state.activeController) {
      state.activeController.abort();
      notify("Stopped current response.");
    }
  });
  el("refreshWorkspaceBtn").addEventListener("click", loadWorkspaceFiles);
  el("workspaceSearchBtn").addEventListener("click", searchWorkspace);
  el("saveWorkspaceFileBtn").addEventListener("click", saveWorkspaceFile);
  el("saveWorkspaceRulesBtn").addEventListener("click", saveWorkspaceRules);
  el("saveProjectMemoryBtn").addEventListener("click", saveProjectMemory);
  el("runTerminalBtn").addEventListener("click", runTerminalCommand);
  el("copyArtifactBtn").addEventListener("click", copyArtifact);
  el("downloadArtifactBtn").addEventListener("click", downloadArtifact);
  el("closeModalBtn").addEventListener("click", () => el("modalBackdrop").classList.add("hidden"));
  el("newChatBtn").addEventListener("click", () => {
    if (!state.welcomeNode) {
      state.welcomeNode = document.querySelector("#chatFeed .welcome-card");
    }
    if (state.activeController) {
      state.activeController.abort();
      state.activeController = null;
    }
    state.sessionEpoch += 1;
    state.streaming = false;
    state.reasoning = false;
    state.tasks = [];
    state.attachments = [];
    renderAttachments();
    renderArtifactTasks([]);
    setStreamingControls(false);
    el("promptInput").value = "";
    state.sessionId = "web-" + Math.random().toString(36).slice(2, 8);
    el("sessionLabel").textContent = `Session: ${state.sessionId}`;
    const feed = el("chatFeed");
    feed.innerHTML = "";
    if (state.welcomeNode) feed.appendChild(state.welcomeNode);
    updateCoreState();
    notify("Started a fresh session.");
  });
}

function setStreamingControls(active) {
  const stopBtn = el("stopBtn");
  const sendBtn = el("sendBtn");
  if (stopBtn) stopBtn.classList.toggle("hidden", !active);
  if (sendBtn) sendBtn.disabled = active;
}

function renderAttachments() {
  const tray = el("attachmentTray");
  if (!state.attachments.length) {
    tray.classList.add("hidden");
    tray.innerHTML = "";
    return;
  }
  tray.classList.remove("hidden");
  tray.innerHTML =
    "<span>Attached:</span> " +
    state.attachments
      .map(
        (a, i) =>
          `<span class="tag-pill">${escapeHtml(a.filename)} (${a.kind}) <button onclick="removeAtt(${i})">×</button></span>`
      )
      .join(" ");
}

window.removeAtt = (idx) => {
  state.attachments.splice(idx, 1);
  renderAttachments();
};

async function sendMessage() {
  const input = el("promptInput");
  const text = input.value.trim();
  if (!text && !state.attachments.length) return;
  if (window.chatLearning?.baseOnly() && (text.startsWith("/") || state.attachments.length ||
      state.activeProjectId || ["code","ctf"].includes(state.mode) || el("forceVerifyToggle").checked)) {
    notify("Pi Seed only supports regular text. Switch to Auto for other tasks.");
    return;
  }
  if (state.streaming && state.activeController) state.activeController.abort();

  if (!state.welcomeNode) {
    state.welcomeNode = document.querySelector("#chatFeed .welcome-card");
  }
  if (state.liveVoiceMode) {
    state.awaitingVoiceRequest = true;
    stopLiveRecognition();
  }
  appendUserBubble(text || "[Attachment]");
  input.value = "";

  const myEpoch = state.sessionEpoch;
  const controller = new AbortController();
  state.activeController = controller;
  const pending = appendAssistantPending(state.mode);
  state.tasks = [];
  renderArtifactTasks(state.tasks);
  const payload = {
    message: text,
    session_id: state.sessionId,
    preferred_language: el("langSelect").value || null,
    multi_agent: el("multiAgentToggle").checked,
    verify: el("forceVerifyToggle").checked ? true : null,
    mode: state.mode,
    extended_thinking: el("extendedThinkingToggle").checked,
    response_style: el("responseStyleSelect").value,
    learn_chat: window.chatLearning?.enabled() || false,
    learn_facts: window.chatLearning?.factsEnabled() || false,
    learn_base: window.chatLearning?.baseEnabled() || false,
    base_only: window.chatLearning?.baseOnly() || false,
    project_id: state.activeProjectId || null,
    attachments: [...state.attachments],
  };
  state.attachments = [];
  renderAttachments();
  state.streaming = true;
  state.awaitingVoiceRequest = false;
  state.reasoning = payload.extended_thinking || payload.multi_agent;
  setStreamingControls(true);
  if (state.liveVoiceMode) updateVoiceCaption("Processing your request…");
  updateCoreState();

  try {
    if (CODE_COMMANDS.has(text.trim().split(/\s+/)[0])) {
      await runCodeSlashCommand(text, pending);
      return;
    }
    if (!state.auth.local_practice && /^\/web-basics\s+solve\s+(all|[1-9]|10)$/.test(text)) {
      payload.practice_choices = await practiceBrowserChoices();
    }
    if (!payload.attachments.length && text.startsWith("/web-basics")) {
      if (window.tutorLearning) Object.assign(payload, await window.tutorLearning.prepare(text));
    }
    const res = await apiFetch("/api/chat/stream", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
      signal: controller.signal,
    });
    let completed = null;
    let failed = false;
    await consumeSSE(res, (event) => {
      if (myEpoch !== state.sessionEpoch) return;
      if (event.event === "status") {
        pending.bubble.textContent = `${modeLabels[state.mode]} · ${event.stage}`;
      } else if (event.event === "plan") {
        state.reasoning = true;
        updateCoreState();
        state.tasks = event.tasks || [];
        renderTaskChecklist(pending.checklist, state.tasks);
        renderArtifactTasks(state.tasks);
      } else if (event.event === "task_update") {
        state.reasoning = true;
        updateCoreState();
        const index = state.tasks.findIndex((task) => task.step_id === event.task?.step_id);
        if (index >= 0) state.tasks[index] = event.task;
        else if (event.task) state.tasks.push(event.task);
        renderTaskChecklist(pending.checklist, state.tasks);
        renderArtifactTasks(state.tasks);
      } else if (event.event === "verification") {
        renderVerificationStatus(event);
      } else if (event.event === "terminal_approval") {
        setArtifactsOpen(true);
        renderTerminalResult(event.approval);
      } else if (event.event === "mcp_approval") {
        setArtifactsOpen(true);
        renderMCPApproval(event.approval);
      } else if (event.event === "artifact") {
        renderArtifactEvent(event);
      } else if (event.event === "delta") {
        pulseCore(0.18);
        if (!state.reasoning) updateCoreState();
        if (!pending.started) {
          pending.started = true;
          pending.bubble.textContent = "";
        }
        pending.buffer += event.text;
        pending.bubble.innerHTML = renderMarkdown(pending.buffer);
        el("chatFeed").scrollTop = el("chatFeed").scrollHeight;
      } else if (event.event === "complete") {
        completed = event.response;
      } else if (event.event === "error") {
        failed = true;
        pending.bubble.textContent = `Request error: ${event.message}`;
      }
    });
    if (myEpoch !== state.sessionEpoch) return;
    if (completed) {
      pending.row.remove();
      appendAssistantResponse(completed, text);
      if (completed.provider_used === "web-practice" || completed.provider_used === "local-practice") {
        el("chatFeed").lastElementChild.scrollIntoView({ block: "start" });
      }
      renderResponseArtifacts(completed);
      renderMemoryConsent(completed.pending_memory_proposals || []);
      if (state.liveVoiceMode && completed.answer) {
        void speakText(completed.answer, completed.language?.code || "en");
      }
    } else if (!failed) {
      pending.bubble.textContent = "The response stream ended before completion.";
    }
  } catch (err) {
    if (err.name === "AbortError") {
      if (myEpoch === state.sessionEpoch) {
        pending.bubble.textContent = pending.buffer ? `${pending.buffer}\n\n[Stopped by user]` : "Response cancelled.";
      }
      return;
    }
    if (myEpoch === state.sessionEpoch) pending.bubble.textContent = "Request error: " + err.message;
  } finally {
    if (state.activeController === controller) state.activeController = null;
    if (myEpoch === state.sessionEpoch) {
      state.streaming = false;
      state.reasoning = false;
      setStreamingControls(false);
      updateCoreState();
      if (state.liveVoiceMode && !state.voicePlaying) {
        window.setTimeout(resumeLiveListening, 350);
      }
    }
  }
}

// Any other /word is a skill, which the server looks up.
const CODE_COMMANDS = new Set(["/init", "/review", "/fix", "/test", "/compact"]);

const modeLabels = {
  critical: "Critical / Instant",
  balanced: "Balanced",
  deep: "Deep Pro",
  code: "Coding Agent",
  ctf: "CTF Solver",
};

async function runCodeSlashCommand(text, pending) {
  const [command, ...args] = text.trim().split(/\s+/);
  const routes = {
    "/init": ["/api/code/init", {}],
    "/review": ["/api/code/review", {}],
    "/test": ["/api/code/test", {}],
    "/compact": ["/api/code/compact", {
      session_id: state.sessionId,
      language: el("langSelect").value || "en",
    }],
  };
  let endpoint;
  let body;
  if (command === "/fix") {
    const issue = args.join(" ").trim();
    if (!issue) {
      pending.bubble.textContent = "Usage: /fix <issue>";
      return;
    }
    endpoint = "/api/code/fix";
    body = { content: issue };
  } else {
    [endpoint, body] = routes[command];
  }
  const response = await apiFetch(endpoint, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const result = await response.json();
  if (!response.ok) {
    pending.bubble.textContent = result.detail || `${command} failed.`;
    return;
  }
  if (command === "/init") {
    pending.bubble.textContent = "PCP.md generated from the workspace inventory and current rules.";
    appendArtifactDiff(result.path, result.diff);
    showArtifactCode(result.path, result.content);
    setArtifactsOpen(true);
  } else if (command === "/review") {
    pending.bubble.textContent = result.review || "Review completed.";
    if (result.diff) {
      appendArtifactDiff("git diff", result.diff);
      setArtifactsOpen(true);
    }
  } else if (command === "/fix") {
    renderFixProposal(pending.bubble, result);
  } else if (command === "/test") {
    pending.bubble.textContent = result.status === "approval_required"
      ? "Test execution is waiting for your approval."
      : `${result.status || "Tests finished"}${result.output ? `\n${result.output}` : ""}`;
    setArtifactsOpen(true);
    renderTerminalResult(result);
  } else {
    pending.bubble.textContent = `Conversation compacted.\n${result.summary}`;
  }
}

function renderFixProposal(container, proposal) {
  container.replaceChildren();
  const card = document.createElement("div");
  card.className = "fix-proposal";
  const heading = document.createElement("strong");
  heading.textContent = "Proposed changes (not yet applied)";
  card.appendChild(heading);
  for (const patch of proposal.patches || []) {
    const label = document.createElement("p");
    label.textContent = patch.path;
    const diff = document.createElement("pre");
    diff.textContent = patch.diff;
    card.append(label, diff);
  }
  const allow = document.createElement("button");
  allow.className = "btn-primary";
  allow.textContent = "Apply Fix";
  const reject = document.createElement("button");
  reject.className = "btn-ghost";
  reject.textContent = "Reject";
  allow.addEventListener("click", async () => {
    const response = await apiFetch(`/api/code/fix/${encodeURIComponent(proposal.approval_id)}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ approved: true }),
    });
    const result = await response.json();
    if (!response.ok) {
      container.textContent = result.detail || "Could not apply the proposed fix.";
      return;
    }
    container.textContent = "Fix applied after approval.";
    for (const item of result.applied || []) appendArtifactDiff(item.path, item.diff);
    setArtifactsOpen(true);
  });
  reject.addEventListener("click", async () => {
    await apiFetch(`/api/code/fix/${encodeURIComponent(proposal.approval_id)}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ approved: false }),
    });
    container.textContent = "Proposed fix rejected; no files were changed.";
  });
  card.append(allow, reject);
  container.appendChild(card);
}

async function loadProjects() {
  const response = await apiFetch("/api/projects");
  const data = await response.json();
  if (!response.ok) throw new Error(data.detail || "Could not load projects.");
  const select = el("projectSelect");
  select.replaceChildren(new Option("No project", ""));
  for (const project of data.projects || []) {
    select.add(new Option(project.name, project.id));
  }
  if (state.activeProjectId && (data.projects || []).some((p) => p.id === state.activeProjectId)) {
    select.value = state.activeProjectId;
  } else {
    state.activeProjectId = "";
    select.value = "";
  }
  renderProjectDetails((data.projects || []).find((p) => p.id === state.activeProjectId));
}

function renderProjectDetails(project) {
  el("projectInstructions").value = project?.instructions || "";
  const list = el("projectDocuments");
  list.replaceChildren();
  for (const projectDocument of project?.documents || []) {
    const item = document.createElement("div");
    item.className = "card-item project-doc";
    item.textContent = `${projectDocument.name} · ${projectDocument.chunks} indexed chunks`;
    list.appendChild(item);
  }
}

function selectProject() {
  state.activeProjectId = el("projectSelect").value;
  const key = state.activeProjectId || "";
  if (!state.projectSessions[key]) {
    state.projectSessions[key] = state.activeProjectId ? `project-${state.activeProjectId.slice(0, 16)}` : state.sessionId;
  }
  state.sessionId = state.projectSessions[key];
  el("sessionLabel").textContent = `Session: ${state.sessionId}`;
  loadProjects();
}

async function createProject() {
  const name = el("projectNameInput").value.trim();
  if (!name) return;
  const response = await apiFetch("/api/projects", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name, instructions: el("projectInstructions").value }),
  });
  const data = await response.json();
  if (!response.ok) {
    el("providerStatus").textContent = data.detail || "Project creation failed.";
    return;
  }
  state.activeProjectId = data.project.id;
  state.projectSessions[data.project.id] = `project-${data.project.id.slice(0, 16)}`;
  state.sessionId = state.projectSessions[data.project.id];
  el("projectNameInput").value = "";
  el("sessionLabel").textContent = `Session: ${state.sessionId}`;
  await loadProjects();
}

async function saveProjectInstructions() {
  if (!state.activeProjectId) return;
  const response = await apiFetch(`/api/projects/${encodeURIComponent(state.activeProjectId)}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ instructions: el("projectInstructions").value }),
  });
  const data = await response.json();
  if (response.ok) renderProjectDetails(data.project);
  else el("providerStatus").textContent = data.detail || "Could not save project instructions.";
}

async function uploadProjectFile(event) {
  const file = event.target.files?.[0];
  if (!file) return;
  if (!state.activeProjectId) {
    el("providerStatus").textContent = "Select a project before adding knowledge files.";
    event.target.value = "";
    return;
  }
  const form = new FormData();
  form.append("file", file);
  const response = await apiFetch(`/api/projects/${encodeURIComponent(state.activeProjectId)}/files`, {
    method: "POST",
    body: form,
  });
  const data = await response.json();
  el("providerStatus").textContent = response.ok
    ? `Indexed ${data.document.name} into project knowledge.`
    : (data.detail || "Project file indexing failed.");
  event.target.value = "";
  if (response.ok) await loadProjects();
}

async function consumeSSE(response, onEvent) {
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new Error(body.detail || `HTTP ${response.status}`);
  }
  if (!response.body) throw new Error("Streaming response body is unavailable.");

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  const dispatch = (block) => {
    const data = block
      .split(/\r?\n/)
      .filter((line) => line.startsWith("data:"))
      .map((line) => line.slice(5).trimStart())
      .join("\n");
    if (data) onEvent(JSON.parse(data));
  };

  while (true) {
    const { value, done } = await reader.read();
    buffer += decoder.decode(value || new Uint8Array(), { stream: !done });
    let boundary = /\r?\n\r?\n/.exec(buffer);
    while (boundary) {
      dispatch(buffer.slice(0, boundary.index));
      buffer = buffer.slice(boundary.index + boundary[0].length);
      boundary = /\r?\n\r?\n/.exec(buffer);
    }
    if (done) break;
  }
  if (buffer.trim()) dispatch(buffer);
}

function setArtifactsOpen(open) {
  const drawer = el("artifactsDrawer");
  const shell = document.querySelector(".app-shell");
  window.clearTimeout(drawerCloseTimer);
  if (open) {
    drawer.classList.remove("hidden");
    shell.classList.add("artifacts-open");
    requestAnimationFrame(() => drawer.classList.add("is-open"));
    if (!state.auth.owner) return;
    loadWorkspaceFiles();
    loadWorkspaceRules();
    loadProjectMemories();
  } else {
    drawer.classList.remove("is-open");
    drawerCloseTimer = window.setTimeout(() => {
      drawer.classList.add("hidden");
      shell.classList.remove("artifacts-open");
    }, 370);
  }
}

function renderTaskChecklist(target, tasks) {
  if (!target) return;
  target.replaceChildren();
  if (!tasks.length) {
    const empty = document.createElement("p");
    empty.className = "muted";
    empty.textContent = "No active plan.";
    target.appendChild(empty);
    return;
  }
  for (const task of tasks) {
    const row = document.createElement("div");
    row.className = "task-item";
    row.dataset.status = task.status || "pending";
    const icon = document.createElement("span");
    icon.className = "task-status";
    icon.textContent = ({ pending: "○", running: "◌", completed: "✓", failed: "!" })[task.status] || "○";
    const text = document.createElement("span");
    text.textContent = `${task.step_id}. ${task.task} · ${task.status} (attempt ${task.attempts || 0})`;
    row.append(icon, text);
    if (task.error) {
      const error = document.createElement("small");
      error.className = "muted";
      error.textContent = task.error;
      text.appendChild(error);
    }
    target.appendChild(row);
  }
}

function renderArtifactTasks(tasks) {
  renderTaskChecklist(el("taskChecklist"), tasks);
}

function renderVerificationStatus(event) {
  const logs = el("artifactLogs");
  const item = document.createElement("div");
  item.className = "card-item";
  item.textContent = `Verify: ${event.status} — ${event.feedback || ""}`;
  logs.prepend(item);
}

function renderArtifactEvent(event) {
  if (event.kind === "diff") {
    appendArtifactDiff(event.path || "Workspace edit", event.diff || "");
  } else if (event.kind === "code") {
    showArtifactCode(event.path || "generated.txt", event.content || "");
  } else if (event.kind === "log") {
    const log = document.createElement("pre");
    log.className = "artifact-code";
    log.textContent = event.text || "";
    el("artifactLogs").prepend(log);
  }
}

function renderResponseArtifacts(resp) {
  state.tasks = resp.task_checklist || state.tasks;
  renderArtifactTasks(state.tasks);
  state.workspaceChanges = resp.workspace_changes || [];
  el("artifactDiffs").replaceChildren();
  for (const change of state.workspaceChanges) {
    appendArtifactDiff(change.path, change.diff);
    showArtifactCode(change.path, change.content);
  }

  const logs = el("artifactLogs");
  logs.replaceChildren();
  for (const trace of resp.tool_traces || []) {
    const entry = document.createElement("pre");
    entry.className = "artifact-code";
    entry.textContent = `${trace.tool_name} · ${trace.success ? "completed" : "failed"} · ${trace.duration_ms}ms\n${trace.output_preview || trace.error || ""}`;
    logs.appendChild(entry);
  }

  if (!state.workspaceChanges.length) {
    const answer = String(resp.answer || "");
    const blocks = [...answer.matchAll(/```([A-Za-z0-9_+-]*)\s*\n([\s\S]*?)```/g)];
    const artifactBlock = blocks.find((match) =>
      ["html", "css", "js", "javascript", "svg", "mermaid", "mmd"].includes(match[1].toLowerCase())
    ) || blocks[0];
    if (artifactBlock) {
      const language = artifactBlock[1].toLowerCase() || "text";
      const extension = language === "javascript" ? "js" : language === "mmd" ? "mermaid" : language;
      showArtifactCode(`generated-artifact.${extension}`, artifactBlock[2].trim(), language);
    } else {
      showArtifactCode("report.md", answer, "markdown");
    }
  }
}

function appendArtifactDiff(path, diff) {
  const block = document.createElement("details");
  block.className = "trace-details";
  block.open = true;
  const summary = document.createElement("summary");
  summary.textContent = path;
  const pre = document.createElement("pre");
  pre.className = "artifact-code";
  pre.textContent = diff || "(No content changes)";
  block.append(summary, pre);
  el("artifactDiffs").appendChild(block);
}

function showArtifactCode(path, content, kind = "") {
  const artifactId = path || "generated-code.txt";
  const versions = state.artifactVersions[artifactId] || [];
  if (!versions.length || versions[versions.length - 1].content !== content) {
    const previous = versions[versions.length - 1]?.content || "";
    versions.push({
      version: versions.length + 1,
      content,
      kind,
      diff: versions.length ? makeArtifactDiff(previous, content) : "",
    });
    state.artifactVersions[artifactId] = versions;
  }
  state.activeArtifactId = artifactId;
  state.activeArtifactVersion = versions.length;
  el("artifactVersionSelect").replaceChildren(
    ...versions.map((item) => new Option(`v${item.version}`, String(item.version)))
  );
  el("artifactVersionSelect").value = String(state.activeArtifactVersion);
  paintArtifactVersion(artifactId, versions[versions.length - 1]);
}

function selectArtifactVersion() {
  const version = Number(el("artifactVersionSelect").value);
  const item = state.artifactVersions[state.activeArtifactId]?.[version - 1];
  if (!item) return;
  state.activeArtifactVersion = version;
  paintArtifactVersion(state.activeArtifactId, item);
}

function paintArtifactVersion(path, item) {
  const codeElement = el("artifactCode");
  codeElement.innerHTML = highlightCode(item.content);
  codeElement.dataset.path = path || "generated-code.txt";
  codeElement.dataset.content = item.content;
  updatePreview(path, item.content, item.kind);
  const diff = el("artifactVersionDiff");
  diff.replaceChildren();
  if (item.diff) {
    const pre = document.createElement("pre");
    pre.className = "artifact-code artifact-version-diff";
    pre.textContent = item.diff;
    diff.appendChild(pre);
  }
}

function makeArtifactDiff(before, after) {
  const oldLines = String(before).split("\n");
  const newLines = String(after).split("\n");
  let prefix = 0;
  while (prefix < oldLines.length && prefix < newLines.length && oldLines[prefix] === newLines[prefix]) prefix += 1;
  let suffix = 0;
  while (
    suffix < oldLines.length - prefix &&
    suffix < newLines.length - prefix &&
    oldLines[oldLines.length - 1 - suffix] === newLines[newLines.length - 1 - suffix]
  ) suffix += 1;
  const removed = oldLines.slice(prefix, oldLines.length - suffix);
  const added = newLines.slice(prefix, newLines.length - suffix);
  return [
    `@@ -${prefix + 1},${removed.length} +${prefix + 1},${added.length} @@`,
    ...removed.map((line) => `-${line}`),
    ...added.map((line) => `+${line}`),
  ].join("\n");
}

function highlightCode(content) {
  const escaped = escapeHtml(content);
  const tokenPattern = /(&quot;[^&\n]*?&quot;|&#39;[^&\n]*?&#39;|\/\/[^\n]*|#[^\n]*|\b(?:async|await|class|const|def|else|for|from|function|if|import|let|new|return|var|while)\b|\b\d+(?:\.\d+)?\b)/g;
  return escaped.replace(tokenPattern, (token) => {
    const type = token.startsWith("//") || token.startsWith("#")
      ? "comment"
      : token.startsWith("&quot;") || token.startsWith("&#39;")
        ? "string"
        : /^\d/.test(token)
          ? "number"
          : "keyword";
    return `<span class="syntax-${type}">${token}</span>`;
  });
}

function updatePreview(path, content, kind = "") {
  const iframe = el("artifactPreview");
  const extension = String(path || "").split(".").pop().toLowerCase();
  const mode = kind || extension;
  let preview = content || "";
  let scriptPolicy = "script-src 'none'";
  if (mode === "markdown" || mode === "md") {
    preview = `<main class="artifact-markdown">${renderMarkdown(content, false)}</main>`;
  } else if (mode === "mermaid" || mode === "mmd") {
    scriptPolicy = "script-src https://cdn.jsdelivr.net 'unsafe-inline'";
    preview = `<pre class="mermaid">${escapeHtml(content)}</pre><script type="module">import mermaid from 'https://cdn.jsdelivr.net/npm/mermaid@11/dist/mermaid.esm.min.mjs'; mermaid.initialize({startOnLoad:false,securityLevel:'strict'}); await mermaid.run();</script>`;
  } else if (mode === "svg" || extension === "svg") {
    preview = content.trim().startsWith("<svg")
      ? content
      : `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 640 400">${content}</svg>`;
  } else if (extension === "css" || mode === "css") {
    preview = `<style>${preview.replace(/<\/style/gi, "<\\/style")}</style><main>CSS preview</main>`;
  } else if (extension === "js" || mode === "js" || mode === "javascript") {
    scriptPolicy = "script-src 'unsafe-inline'";
    preview = `<main id="preview">JavaScript preview</main><script>${preview.replace(/<\/script/gi, "<\\/script")}</script>`;
  } else if (extension === "html" || mode === "html") {
    scriptPolicy = "script-src 'unsafe-inline'";
  }
  const csp = `<meta http-equiv="Content-Security-Policy" content="default-src 'none'; ${scriptPolicy}; style-src 'unsafe-inline'; img-src data: blob:; connect-src 'none'; form-action 'none'; base-uri 'none'">`;
  iframe.srcdoc = `<!doctype html><html><head>${csp}<meta charset="utf-8"></head><body>${preview}</body></html>`;
}

function renderMarkdown(markdown, copyButtons = true) {
  const mathExpressions = [];
  let insideCodeFence = false;
  const lines = [];
  let proseLines = [];
  const protectProseMath = () => {
    if (!proseLines.length) return;
    const protectedText = proseLines.join("\n").replace(
      /\$\$[\s\S]+?\$\$|\$(?!\$)[^$\r\n]+?\$/g,
      (math) => {
        const marker = `\u0000MATH${mathExpressions.length}\u0000`;
        mathExpressions.push(math);
        return marker;
      },
    );
    lines.push(...protectedText.split("\n"));
    proseLines = [];
  };
  for (const line of String(markdown).split(/\r?\n/)) {
    if (!insideCodeFence && /^\s*```[\w+-]*\s*$/.test(line)) {
      protectProseMath();
      lines.push(line);
      insideCodeFence = true;
      continue;
    }
    if (insideCodeFence) {
      lines.push(line);
      if (/^\s*```\s*$/.test(line)) insideCodeFence = false;
      continue;
    }
    proseLines.push(line);
  }
  protectProseMath();

  const inline = (text) => {
    const codeSpans = [];
    let safe = escapeHtml(text).replace(/`([^`]+)`/g, (_match, code) => {
      const marker = `\u0000${codeSpans.length}\u0000`;
      codeSpans.push(`<code>${code}</code>`);
      return marker;
    });
    safe = safe
      .replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>")
      .replace(/\*([^*]+)\*/g, "<em>$1</em>");
    return safe.replace(/\u0000(\d+)\u0000/g, (_match, index) => codeSpans[Number(index)]);
  };
  const output = [];
  const isList = (line) => /^\s*(?:[-*+]|\d+[.)])\s+/.test(line);
  const isTableSeparator = (line) =>
    /^\s*\|?\s*:?-{3,}:?\s*(?:\|\s*:?-{3,}:?\s*)+\|?\s*$/.test(line);
  const isBlockStart = (index) => {
    const line = lines[index] || "";
    return /^\s*```/.test(line) || /^#{1,6}\s+/.test(line) || /^\s*>/.test(line) ||
      isList(line) || (line.includes("|") && isTableSeparator(lines[index + 1] || ""));
  };
  const cells = (line) => {
    const value = line.trim().replace(/^\|/, "").replace(/\|$/, "");
    return value.split("|").map((cell) => cell.trim());
  };

  for (let index = 0; index < lines.length;) {
    const line = lines[index];
    if (!line.trim()) {
      index += 1;
      continue;
    }

    const fence = /^\s*```([\w+-]*)\s*$/.exec(line);
    if (fence) {
      const language = (fence[1] || "text").toLowerCase().replace(/[^a-z0-9_+-]/g, "");
      const codeLines = [];
      index += 1;
      while (index < lines.length && !/^\s*```\s*$/.test(lines[index])) {
        codeLines.push(lines[index]);
        index += 1;
      }
      if (index < lines.length) index += 1;
      const copyButton = copyButtons
        ? '<button class="code-copy-btn" type="button" data-copy-code>Copy</button>'
        : "";
      output.push(
        `<div class="code-block"><div class="code-block-header"><span>${escapeHtml(language)}</span>${copyButton}</div>` +
        `<pre><code class="language-${language}">${highlightCode(codeLines.join("\n"))}</code></pre></div>`,
      );
      continue;
    }

    const heading = /^(#{1,6})\s+(.+)$/.exec(line);
    if (heading) {
      const level = heading[1].length;
      output.push(`<h${level}>${inline(heading[2])}</h${level}>`);
      index += 1;
      continue;
    }

    if (/^\s*>/.test(line)) {
      const quoteLines = [];
      while (index < lines.length && /^\s*>/.test(lines[index])) {
        quoteLines.push(lines[index].replace(/^\s*>\s?/, ""));
        index += 1;
      }
      output.push(`<blockquote><p>${inline(quoteLines.join(" "))}</p></blockquote>`);
      continue;
    }

    if (line.includes("|") && isTableSeparator(lines[index + 1] || "")) {
      const headers = cells(line);
      index += 2;
      const rows = [];
      while (index < lines.length && lines[index].includes("|") && lines[index].trim()) {
        rows.push(cells(lines[index]));
        index += 1;
      }
      output.push(
        `<div class="markdown-table-wrap"><table><thead><tr>${headers.map((cell) => `<th>${inline(cell)}</th>`).join("")}</tr></thead>` +
        `<tbody>${rows.map((row) => `<tr>${headers.map((_header, cellIndex) => `<td>${inline(row[cellIndex] || "")}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`,
      );
      continue;
    }

    if (isList(line)) {
      const orderedMatch = /^\s*(\d+)[.)]\s+/.exec(line);
      const ordered = Boolean(orderedMatch);
      const tag = ordered ? "ol" : "ul";
      const startNum = orderedMatch ? Number(orderedMatch[1]) : 1;
      const startAttr = ordered && startNum !== 1 ? ` start="${startNum}"` : "";
      const items = [];
      while (index < lines.length && isList(lines[index]) && /^\s*\d+[.)]\s+/.test(lines[index]) === ordered) {
        items.push(lines[index].replace(/^\s*(?:[-*+]|\d+[.)])\s+/, ""));
        index += 1;
      }
      output.push(`<${tag}${startAttr}>${items.map((item) => `<li>${inline(item)}</li>`).join("")}</${tag}>`);
      continue;
    }

    const paragraph = [line];
    index += 1;
    while (index < lines.length && lines[index].trim() && !isBlockStart(index)) {
      paragraph.push(lines[index]);
      index += 1;
    }
    output.push(`<p>${inline(paragraph.join(" "))}</p>`);
  }
  return output.join("\n").replace(/\u0000MATH(\d+)\u0000/g, (_match, index) =>
    escapeHtml(mathExpressions[Number(index)]));
}

async function loadWorkspaceFiles() {
  const path = el("workspacePath").value || ".";
  const response = await apiFetch(`/api/workspace/files?path=${encodeURIComponent(path)}`);
  const data = await response.json();
  const container = el("workspaceFiles");
  container.replaceChildren();
  if (!response.ok) {
    el("workspaceStatus").textContent = data.detail || "Could not list workspace files.";
    return;
  }
  for (const file of data.files || []) {
    const button = document.createElement("button");
    button.className = "workspace-file-button";
    button.textContent = `${file.is_dir ? "▸ " : "📄 "}${file.name}`;
    button.addEventListener("click", () => {
      if (file.is_dir) {
        el("workspacePath").value = file.path;
        loadWorkspaceFiles();
      } else {
        openWorkspaceFile(file.path);
      }
    });
    container.appendChild(button);
  }
}

async function openWorkspaceFile(path) {
  const response = await apiFetch(`/api/workspace/file?path=${encodeURIComponent(path)}`);
  const data = await response.json();
  if (!response.ok) {
    el("workspaceStatus").textContent = data.detail || "Could not read file.";
    return;
  }
  el("workspaceFilePath").value = data.path;
  el("workspaceEditor").value = data.content;
  el("workspaceStatus").textContent = data.truncated ? "File preview truncated." : "Loaded.";
  showArtifactCode(data.path, data.content);
}

async function searchWorkspace() {
  const query = el("workspaceSearchInput").value.trim();
  if (!query) return;
  const response = await apiFetch(`/api/workspace/search?q=${encodeURIComponent(query)}`);
  const data = await response.json();
  const container = el("workspaceSearchResults");
  container.replaceChildren();
  if (!response.ok) {
    el("workspaceStatus").textContent = data.detail || "Search failed.";
    return;
  }
  for (const result of data.results || []) {
    const button = document.createElement("button");
    button.className = "workspace-file-button";
    button.textContent = `${result.path}:${result.line} ${result.text}`;
    button.addEventListener("click", () => openWorkspaceFile(result.path));
    container.appendChild(button);
  }
}

async function saveWorkspaceFile() {
  const path = el("workspaceFilePath").value.trim();
  if (!path) {
    el("workspaceStatus").textContent = "Choose a workspace file first.";
    return;
  }
  const response = await apiFetch("/api/workspace/file", {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ path, content: el("workspaceEditor").value }),
  });
  const data = await response.json();
  if (!response.ok) {
    el("workspaceStatus").textContent = data.detail || "Save failed.";
    return;
  }
  el("workspaceStatus").textContent = "Saved; unified diff captured.";
  el("workspaceDiff").textContent = data.diff;
  appendArtifactDiff(data.path, data.diff);
  showArtifactCode(data.path, data.content);
}

async function loadWorkspaceRules() {
  const response = await apiFetch("/api/workspace/rules");
  const data = await response.json();
  if (response.ok) el("workspaceRulesEditor").value = data.content || "";
}

async function saveWorkspaceRules() {
  const response = await apiFetch("/api/workspace/rules", {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ path: "PCP_RULES.md", content: el("workspaceRulesEditor").value }),
  });
  const data = await response.json();
  el("workspaceStatus").textContent = response.ok ? "PCP_RULES.md saved." : (data.detail || "Rules save failed.");
}

async function loadProjectMemories() {
  const response = await apiFetch("/api/workspace/memory");
  const data = await response.json();
  const container = el("projectMemories");
  container.replaceChildren();
  for (const memory of data.memories || []) {
    const entry = document.createElement("div");
    entry.className = "card-item";
    entry.textContent = memory.content;
    container.appendChild(entry);
  }
}

async function saveProjectMemory() {
  const content = el("projectMemoryInput").value.trim();
  if (!content) return;
  const response = await apiFetch("/api/workspace/memory", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ content }),
  });
  const data = await response.json();
  if (!response.ok) {
    el("workspaceStatus").textContent = data.detail || "Project memory save failed.";
    return;
  }
  el("projectMemoryInput").value = "";
  loadProjectMemories();
}

async function runTerminalCommand() {
  const command = el("terminalCommand").value.trim();
  if (!command) return;
  const response = await apiFetch("/api/workspace/terminal", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ command }),
  });
  const result = await response.json();
  renderTerminalResult(result);
}

function renderTerminalResult(result) {
  const container = el("terminalResult");
  container.replaceChildren();
  if (result.status === "approval_required") {
    const card = document.createElement("div");
    card.className = "approval-card";
    const message = document.createElement("p");
    message.textContent = result.message;
    const command = document.createElement("pre");
    command.textContent = result.command;
    const allow = document.createElement("button");
    allow.className = "btn-primary";
    allow.textContent = "Allow";
    const reject = document.createElement("button");
    reject.className = "btn-ghost";
    reject.textContent = "Reject";
    allow.addEventListener("click", () => resolveTerminalApproval(result.approval_id, true));
    reject.addEventListener("click", () => resolveTerminalApproval(result.approval_id, false));
    card.append(message, command, allow, reject);
    container.appendChild(card);
    return;
  }
  const output = document.createElement("pre");
  output.className = "artifact-code";
  output.textContent = `${result.status || "unknown"}${result.return_code == null ? "" : ` · exit ${result.return_code}`}\n${result.output || result.error || result.message || ""}`;
  container.appendChild(output);
}

function renderMCPApproval(approval) {
  const container = el("terminalResult");
  const card = document.createElement("div");
  card.className = "approval-card";
  const message = document.createElement("p");
  message.textContent = `MCP tool ${approval.server}.${approval.tool} requests permission.`;
  const args = document.createElement("pre");
  args.textContent = JSON.stringify(approval.arguments || {}, null, 2);
  const allow = document.createElement("button");
  allow.className = "btn-primary";
  allow.textContent = "Allow";
  const reject = document.createElement("button");
  reject.className = "btn-ghost";
  reject.textContent = "Reject";
  const decide = async (approved) => {
    allow.disabled = true;
    reject.disabled = true;
    const response = await apiFetch(`/api/mcp/approvals/${encodeURIComponent(approval.approval_id)}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ approved }),
    });
    const result = await response.json();
    message.textContent = response.ok
      ? `MCP call ${result.status}.`
      : (result.detail || "Could not resolve MCP permission.");
  };
  allow.addEventListener("click", () => decide(true));
  reject.addEventListener("click", () => decide(false));
  card.append(message, args, allow, reject);
  container.prepend(card);
}

async function resolveTerminalApproval(approvalId, approved) {
  const response = await apiFetch(`/api/workspace/terminal/${encodeURIComponent(approvalId)}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ approved }),
  });
  const result = await response.json();
  renderTerminalResult(result);
}

async function copyArtifact() {
  await navigator.clipboard.writeText(el("artifactCode").dataset.content || "");
}

function downloadArtifact() {
  const code = el("artifactCode");
  const blob = new Blob([code.dataset.content || ""], { type: "text/plain;charset=utf-8" });
  const anchor = document.createElement("a");
  anchor.href = URL.createObjectURL(blob);
  anchor.download = (code.dataset.path || "generated-code.txt").split(/[\\/]/).pop();
  anchor.click();
  URL.revokeObjectURL(anchor.href);
}

function appendUserBubble(text) {
  const row = document.createElement("div");
  row.className = "msg-row user";
  row.innerHTML = `<div class="msg-bubble">${escapeHtml(text)}</div>`;
  el("chatFeed").appendChild(row);
  el("chatFeed").scrollTop = el("chatFeed").scrollHeight;
}

function appendAssistantPending(mode) {
  const row = document.createElement("div");
  row.className = "msg-row assistant";
  const checklist = document.createElement("div");
  checklist.className = "task-checklist";
  row.appendChild(checklist);
  const bubble = document.createElement("div");
  bubble.className = "msg-bubble";
  bubble.textContent = `${modeLabels[mode]} · Connecting...`;
  row.appendChild(bubble);
  el("chatFeed").appendChild(row);
  el("chatFeed").scrollTop = el("chatFeed").scrollHeight;
  return { row, bubble, checklist, started: false, buffer: "" };
}

function appendAssistantResponse(resp, message = "") {
  if (resp.practice_example) resp.answer = verifyPracticeExample(resp);
  const row = document.createElement("div");
  row.className = "msg-row assistant";

  const v = resp.verification;
  const citations = resp.sources?.length ? resp.sources : (v?.sources || []);
  let confHtml = "";
  if (v) {
    const cls = v.confidence_band === "high" ? "conf-high" : v.confidence_band === "medium" ? "conf-medium" : "conf-low";
    confHtml = `<span class="conf-badge ${cls}">Confidence: ${Math.round(v.confidence_score * 100)}% (${v.confidence_band.toUpperCase()})</span>`;
  }

  const speakBtnId = "tts-" + Math.random().toString(36).slice(2, 8);
  const metaHtml = `
    <div class="meta-bar">
      ${confHtml}
      <span class="tag-pill">${escapeHtml(resp.language?.name || "English")}</span>
      <span class="tag-pill">Route: ${escapeHtml(resp.route?.primary_intent || "chat")}</span>
      ${resp.model_used ? `<span class="tag-pill">Model: ${escapeHtml(resp.model_used)}${
        resp.model_requested && resp.model_used !== resp.model_requested ? ` (${escapeHtml(resp.model_requested)} did not answer)` : ""
      }</span>` : ""}
      ${(resp.skills_used || []).map((name) => `<span class="tag-pill">Skill: ${escapeHtml(name)}</span>`).join("")}
      <span class="tag-pill">TTFT: ${resp.ttft_ms ?? resp.latency_ms} ms</span>
      <span class="tag-pill">Total: ${resp.latency_ms} ms</span>
      <button id="${speakBtnId}" class="chip" title="Read aloud via Neural TTS">🔊 Listen</button>
      <button type="button" class="chip js-copy-answer" title="Copy answer as Markdown">📋 Copy</button>
    </div>
  `;

  const detectedFlags = window.pcpCtfLab?.extractFlags ? window.pcpCtfLab.extractFlags(resp.answer || "") : [];
  const flagBarHtml = detectedFlags.length
    ? `<div class="flag-detected-bar">
        <div class="ctf-row">${detectedFlags.map((f) => `<span>🚩 <code>${escapeHtml(f)}</code></span>`).join(" ")}</div>
        <div class="ctf-row">
          <button type="button" class="chip js-copy-flag" data-flag="${escapeHtml(detectedFlags[0])}">Copy Flag</button>
          <button type="button" class="chip js-save-flag" data-flag="${escapeHtml(detectedFlags[0])}">Save to Tracker</button>
        </div>
      </div>`
    : "";

  let detailsHtml = "";
  if (citations.length) {
    detailsHtml += `<details class="trace-details" open><summary>Sources (${citations.length})</summary><ul>${citations
      .map((source) => !/^https?:\/\//i.test(source.url)
        ? `<li><span class="source-link">${escapeHtml(source.title)}</span></li>`
        : `<li><a class="source-link" href="${escapeHtml(source.url)}" target="_blank" rel="noopener noreferrer">${escapeHtml(source.title)}</a></li>`)
      .join("")}</ul></details>`;
  }
  if (resp.agent_steps?.length) {
    const stepLabel = resp.agent_steps.length === 1 ? "step" : "steps";
    detailsHtml += `<details class="trace-details"><summary>Multi-Agent Collaboration (${resp.agent_steps.length} ${stepLabel})</summary>${resp.agent_steps
      .map((a) => `<div class="trace-card"><strong>${escapeHtml(a.agent_name)}</strong> <span class="tag-pill">${a.duration_ms} ms</span><div>${escapeHtml(a.action)}</div><pre>${escapeHtml(a.output)}</pre></div>`)
      .join("")}</details>`;
  }
  if (resp.tool_traces?.length) {
    detailsHtml += `<details class="trace-details"><summary>Tool Calls (${resp.tool_traces.length})</summary>${resp.tool_traces
      .map((t) => `<div class="trace-card"><div class="ctf-row"><strong>${escapeHtml(t.tool_name)}</strong> <span class="conf-badge ${t.success ? "conf-high" : "conf-low"}">${t.success ? "OK" : "ERR"} · ${t.duration_ms}ms</span></div><pre>${escapeHtml(t.output_preview || t.error)}</pre></div>`)
      .join("")}</details>`;
  }
  if (resp.artifacts?.length) {
    detailsHtml += `<details class="trace-details" open><summary>Generated Files / Artifacts</summary>${resp.artifacts
      .map((p) => `<div><a class="source-link" href="/api/outputs/file?path=${encodeURIComponent(p)}" target="_blank">${escapeHtml(p)}</a></div>`)
      .join("")}</details>`;
  }
  const thoughtHtml = resp.internal_thinking
    ? `<details class="thought-process"><summary>Thought Process · ${Number(resp.thinking_seconds || 0).toFixed(1)}s</summary><pre>${escapeHtml(resp.internal_thinking)}</pre></details>`
    : "";
  row.innerHTML = `${thoughtHtml}<div class="msg-bubble markdown-body">${renderMarkdown(resp.answer)}</div>${flagBarHtml}${metaHtml}${detailsHtml}`;
  if (resp.tutor_feedback) window.tutorLearning?.attach(row, message, resp);
  if (resp.chat_learning) window.chatLearning?.record(row, resp.chat_learning);
  el("chatFeed").appendChild(row);
  const messageElement = row.querySelector(".markdown-body");
  if (typeof window.renderMathInElement === "function" && messageElement) {
    window.renderMathInElement(messageElement, {
      delimiters: [
        { left: "$$", right: "$$", display: true },
        { left: "$", right: "$", display: false },
      ],
      throwOnError: false,
    });
  }
  el("chatFeed").scrollTop = el("chatFeed").scrollHeight;

  if (resp.workspace_changes?.length) {
    state.workspaceChanges = resp.workspace_changes;
  }

  el(speakBtnId).addEventListener("click", () => {
    void speakText(resp.answer.slice(0, 1200), resp.language?.code || "en");
  });
  row.querySelector(".js-copy-answer")?.addEventListener("click", () => {
    void window.pcpCtfLab?.copyText(resp.answer || "", "Answer copied!");
  });
  row.querySelector(".js-copy-flag")?.addEventListener("click", (e) => {
    void window.pcpCtfLab?.copyText(e.currentTarget.dataset.flag, "Flag copied!");
  });
  row.querySelector(".js-save-flag")?.addEventListener("click", (e) => {
    window.pcpCtfLab?.saveFlag({
      title: (message || "Chat CTF Challenge").slice(0, 50),
      category: "Misc",
      flag: e.currentTarget.dataset.flag,
      notes: "Captured from Pi Core Power AI chat.",
    });
  });
}

function renderMemoryConsent(proposals) {
  const banner = el("memoryConsentBanner");
  if (!proposals.length) {
    banner.classList.add("hidden");
    return;
  }
  const p = proposals[0];
  banner.classList.remove("hidden");
  banner.innerHTML = `
    <span>🧠 <strong>Memory Permission:</strong> ${escapeHtml(p.prompt_text)}</span>
    <div>
      <button class="btn-primary" onclick="decideMemory('${p.proposal_id}', true)">Allow & Save</button>
      <button class="btn-ghost" onclick="decideMemory('${p.proposal_id}', false)">Decline</button>
    </div>
  `;
}

window.decideMemory = async (proposalId, approved) => {
  await apiFetch("/api/memory/consent", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ proposal_id: proposalId, approved }),
  });
  el("memoryConsentBanner").classList.add("hidden");
};

async function openMemoryModal() {
  const res = await apiFetch("/api/memory");
  const data = await res.json();
  el("modalTitle").textContent = `ChromaDB Long-Term Memory (${data.memories.length})`;
  const body = el("modalBody");
  body.innerHTML = data.memories.length
    ? data.memories
        .map(
          (m) => `
          <div class="card-item">
            <div><strong>[${escapeHtml(m.category)}]</strong> ${escapeHtml(m.content)}<br><small>Consent: ${escapeHtml(m.consent_type)}</small></div>
            <button class="btn-ghost" onclick="deleteMem('${m.id}')">Delete</button>
          </div>`
        )
        .join("")
    : "<p>No long-term memories stored yet. Chat learning has separate controls.</p>";
  el("modalBackdrop").classList.remove("hidden");
}

window.deleteMem = async (id) => {
  await apiFetch(`/api/memory/${id}`, { method: "DELETE" });
  openMemoryModal();
};

async function openToolsModal() {
  const res = await apiFetch("/api/tools");
  const data = await res.json();
  el("modalTitle").textContent = `Loaded Plugin Tools (${data.tools.length})`;
  el("modalBody").innerHTML = data.tools
    .map(
      (t) => `<div class="card-item"><div><strong>${escapeHtml(t.name)}</strong> (${escapeHtml(t.category)})<br><small>${escapeHtml(t.description)}</small></div></div>`
    )
    .join("");
  el("modalBackdrop").classList.remove("hidden");
}

function updateVoiceCaption(text) {
  const caption = el("liveVoiceCaptions");
  if (caption) caption.textContent = text;
}

function syncLiveVoiceUI() {
  const shell = document.querySelector(".app-shell");
  const button = el("liveVoiceBtn");
  shell?.classList.toggle("live-voice-mode", state.liveVoiceMode);
  if (!button) return;
  button.setAttribute("aria-pressed", String(state.liveVoiceMode));
  button.textContent = state.liveVoiceMode ? "Live Voice · On" : "Live Voice";
  button.title = state.liveVoiceMode
    ? "Stop hands-free Live Voice HUD"
    : "Start hands-free Live Voice HUD";
}

async function startMicrophoneMonitor() {
  if (state.microphoneStream && state.microphoneAnalyser) return true;
  const getUserMedia = navigator.mediaDevices?.getUserMedia;
  const AudioContextConstructor = window.AudioContext || window.webkitAudioContext;
  if (!getUserMedia || !AudioContextConstructor) {
    updateVoiceCaption("Live microphone analysis is unavailable in this browser.");
    return false;
  }
  try {
    const stream = await getUserMedia.call(navigator.mediaDevices, {
      audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
      video: false,
    });
    const context = new AudioContextConstructor();
    const analyser = context.createAnalyser();
    analyser.fftSize = 512;
    analyser.smoothingTimeConstant = 0.76;
    context.createMediaStreamSource(stream).connect(analyser);
    state.microphoneStream = stream;
    state.microphoneContext = context;
    state.microphoneAnalyser = analyser;
    state.microphoneSamples = new Uint8Array(analyser.fftSize);
    state.micListening = true;
    await context.resume();
    return true;
  } catch (error) {
    state.microphoneStream?.getTracks().forEach((track) => track.stop());
    state.microphoneStream = null;
    state.microphoneContext?.close().catch(() => {});
    state.microphoneContext = null;
    state.microphoneAnalyser = null;
    state.microphoneSamples = null;
    state.micListening = false;
    updateVoiceCaption(`Microphone access failed: ${error.name || "permission unavailable"}.`);
    return false;
  }
}

async function stopMicrophoneMonitor() {
  state.micListening = false;
  state.microphoneStream?.getTracks().forEach((track) => track.stop());
  state.microphoneStream = null;
  state.microphoneAnalyser = null;
  state.microphoneSamples = null;
  if (state.microphoneContext) {
    const context = state.microphoneContext;
    state.microphoneContext = null;
    try {
      await context.close();
    } catch {
      // The audio context may already be closed by the browser.
    }
  }
}

function stopLiveRecognition() {
  const recognition = state.liveVoiceRecognition;
  state.liveVoiceRecognition = null;
  if (!recognition) return;
  try {
    recognition.stop();
  } catch {
    // Recognition may have ended naturally between a result and this call.
  }
}

function startLiveRecognition() {
  const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!state.liveVoiceMode || state.streaming || state.voicePlaying || state.awaitingVoiceRequest ||
    state.liveVoiceRecognition || !SpeechRecognition) return;
  const recognition = new SpeechRecognition();
  const language = el("langSelect").value;
  recognition.lang = language === "hi" || language === "hinglish"
    ? "hi-IN"
    : language === "en" || !language
      ? "en-IN"
      : language;
  recognition.continuous = true;
  recognition.interimResults = true;
  state.liveVoiceRecognition = recognition;
  recognition.onstart = () => {
    el("micBtn").classList.add("recording");
    updateVoiceCaption("Listening — speak naturally.");
  };
  recognition.onresult = (event) => {
    let interim = "";
    const finalParts = [];
    for (let index = event.resultIndex || 0; index < event.results.length; index += 1) {
      const result = event.results[index];
      const transcript = result[0]?.transcript?.trim();
      if (!transcript) continue;
      if (result.isFinal) finalParts.push(transcript);
      else interim += `${transcript} `;
    }
    if (interim.trim()) updateVoiceCaption(`You: ${interim.trim()}`);
    const finalText = finalParts.join(" ").trim();
    if (!finalText || state.streaming || state.awaitingVoiceRequest) return;
    state.awaitingVoiceRequest = true;
    el("promptInput").value = finalText;
    updateVoiceCaption(`You: ${finalText}`);
    pulseCore(0.45);
    stopLiveRecognition();
    window.setTimeout(() => {
      if (!state.liveVoiceMode || !state.awaitingVoiceRequest || state.streaming) return;
      void sendMessage();
    }, 60);
  };
  recognition.onerror = (event) => {
    if (!state.liveVoiceMode) return;
    if (event.error === "not-allowed" || event.error === "service-not-allowed") {
      void stopLiveVoiceMode("Browser speech recognition permission was denied.");
    } else if (event.error !== "no-speech" && event.error !== "aborted") {
      updateVoiceCaption(`Voice recognition error: ${event.error}.`);
    }
  };
  recognition.onend = () => {
    el("micBtn").classList.remove("recording");
    if (state.liveVoiceRecognition === recognition) state.liveVoiceRecognition = null;
    if (state.liveVoiceMode && !state.streaming && !state.voicePlaying && !state.awaitingVoiceRequest) {
      window.setTimeout(startLiveRecognition, 380);
    }
  };
  try {
    recognition.start();
  } catch (error) {
    state.liveVoiceRecognition = null;
    updateVoiceCaption(`Could not start voice recognition: ${error.name || "unknown error"}.`);
  }
}

function resumeLiveListening() {
  if (!state.liveVoiceMode || state.streaming || state.voicePlaying || state.awaitingVoiceRequest) return;
  updateVoiceCaption("Listening — speak naturally.");
  startLiveRecognition();
}

async function toggleLiveVoiceMode() {
  if (state.liveVoiceMode) {
    await stopLiveVoiceMode();
    return;
  }
  const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!SpeechRecognition) {
    const msg = "Live Voice needs browser Speech Recognition (Chrome/Edge with mic enabled).";
    updateVoiceCaption(msg);
    notify(msg);
    return;
  }
  state.liveVoiceMode = true;
  syncLiveVoiceUI();
  updateVoiceCaption("Requesting microphone access…");
  const microphoneReady = await startMicrophoneMonitor();
  if (!state.liveVoiceMode) return;
  if (!microphoneReady) {
    const msg = "Live Voice is off — microphone permission is required.";
    await stopLiveVoiceMode(msg);
    notify(msg);
    return;
  }
  startLiveRecognition();
}

async function stopLiveVoiceMode(message = "Live Voice HUD standing by.") {
  state.liveVoiceMode = false;
  state.awaitingVoiceRequest = false;
  stopLiveRecognition();
  state.speechToken += 1;
  if (window.speechSynthesis) window.speechSynthesis.cancel();
  if (state.playbackAudio) {
    state.playbackAudio.pause();
    state.playbackAudio = null;
  }
  state.voicePlaying = false;
  state.speechMode = "";
  state.voiceAmplitude = 0;
  if (state.playbackContext) {
    const context = state.playbackContext;
    state.playbackContext = null;
    try {
      await context.close();
    } catch {
      // The browser may close the audio context while stopping playback.
    }
  }
  await stopMicrophoneMonitor();
  syncLiveVoiceUI();
  updateVoiceCaption(message);
  updateCoreState();
}

function finishSpeech(token) {
  if (token !== state.speechToken) return;
  state.voicePlaying = false;
  state.speechMode = "";
  state.speechBoundaryPeak = 0;
  state.voiceAmplitude = 0;
  state.playbackAnalyser = null;
  state.playbackSamples = null;
  state.playbackAudio = null;
  if (state.playbackContext) {
    const context = state.playbackContext;
    state.playbackContext = null;
    context.close().catch(() => {});
  }
  updateCoreState();
  if (state.liveVoiceMode) window.setTimeout(resumeLiveListening, 350);
}

function speechLanguage(language) {
  if (language === "hi" || language === "hinglish") return "hi-IN";
  if (language === "en" || !language) return "en-IN";
  return language;
}

async function speakText(text, language) {
  const spokenText = String(text || "").trim();
  if (!spokenText) return;
  if (state.liveVoiceRecognition) {
    state.awaitingVoiceRequest = true;
    stopLiveRecognition();
  }
  state.awaitingVoiceRequest = false;
  const token = ++state.speechToken;
  state.voicePlaying = true;
  state.speechMode = "pending";
  state.speechBoundaryStart = performance.now();
  state.speechBoundaryDuration = 240;
  state.speechBoundaryPeak = 0.28;
  updateCoreState();
  pulseCore(0.7);
  if (state.liveVoiceMode) updateVoiceCaption(spokenText);

  if (window.speechSynthesis && window.SpeechSynthesisUtterance) {
    window.speechSynthesis.cancel();
    const utterance = new SpeechSynthesisUtterance(spokenText.slice(0, 1600));
    utterance.lang = speechLanguage(language);
    state.speechMode = "synthesis";
    utterance.onstart = () => {
      if (token !== state.speechToken) return;
      state.voicePlaying = true;
      state.speechBoundaryStart = performance.now();
      state.speechBoundaryPeak = 0.38;
      updateCoreState();
    };
    utterance.onboundary = (event) => {
      if (token !== state.speechToken) return;
      const character = utterance.text.charAt(event.charIndex || 0).toLowerCase();
      const isVowel = /[aeiouаеёиоуыэюя]/i.test(character);
      state.speechBoundaryStart = performance.now();
      state.speechBoundaryDuration = Math.max(130, Math.min(440, (event.charLength || 4) * 55));
      state.speechBoundaryPeak = isVowel ? 0.98 : 0.56;
      pulseCore(isVowel ? 0.22 : 0.12);
    };
    utterance.onend = () => finishSpeech(token);
    utterance.onerror = () => finishSpeech(token);
    window.speechSynthesis.speak(utterance);
    return;
  }

  try {
    const response = await apiFetch("/api/voice/speak", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text: spokenText.slice(0, 1200), language: language || "en" }),
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.detail || "Speech generation failed.");
    const audio = new Audio(result.url);
    state.playbackAudio = audio;
    state.speechMode = "audio";
    const AudioContextConstructor = window.AudioContext || window.webkitAudioContext;
    if (AudioContextConstructor) {
      try {
        const context = new AudioContextConstructor();
        const analyser = context.createAnalyser();
        analyser.fftSize = 512;
        const source = context.createMediaElementSource(audio);
        source.connect(analyser);
        analyser.connect(context.destination);
        state.playbackContext = context;
        state.playbackAnalyser = analyser;
        state.playbackSamples = new Uint8Array(analyser.fftSize);
        await context.resume();
      } catch {
        state.playbackAnalyser = null;
        state.playbackSamples = null;
      }
    }
    audio.addEventListener("ended", () => finishSpeech(token), { once: true });
    audio.addEventListener("error", () => finishSpeech(token), { once: true });
    await audio.play();
  } catch (error) {
    finishSpeech(token);
    if (state.liveVoiceMode) updateVoiceCaption(`Could not play speech: ${error.message}`);
  }
}

function startVoiceInput() {
  if (state.liveVoiceMode) {
    void stopLiveVoiceMode();
    return;
  }
  const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!SpeechRecognition) {
    notify("Voice input is unavailable in this browser. Try Chrome or Edge.");
    return;
  }
  const recognition = new SpeechRecognition();
  recognition.lang = speechLanguage(el("langSelect").value);
  el("micBtn").classList.add("recording");
  notify("Listening… speak into your microphone.");
  void startMicrophoneMonitor();
  recognition.onresult = (event) => {
    el("promptInput").value = event.results[0][0].transcript;
    el("micBtn").classList.remove("recording");
  };
  recognition.onerror = (event) => {
    el("micBtn").classList.remove("recording");
    if (event.error && event.error !== "aborted") {
      notify(`Voice input error: ${event.error}`);
    }
  };
  recognition.onend = () => {
    el("micBtn").classList.remove("recording");
    if (!state.liveVoiceMode) void stopMicrophoneMonitor();
  };
  try {
    recognition.start();
  } catch (error) {
    el("micBtn").classList.remove("recording");
    void stopMicrophoneMonitor();
    const msg = `Could not start voice input: ${error.name || "unknown error"}.`;
    updateVoiceCaption(msg);
    notify(msg);
  }
}

function escapeHtml(str) {
  return String(str || "").replace(/[&<>"']/g, (m) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[m]));
}

init();
