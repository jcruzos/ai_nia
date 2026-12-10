import * as THREE from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";
import { VRMLoaderPlugin, VRMUtils } from "@pixiv/three-vrm";

const STATE_COLORS = {
  standby: 0x64748b,
  activating: 0xf59e0b,
  active: 0x10b981,
  listening: 0xec4899,
  thinking: 0x06b6d4,
  speaking: 0x6366f1,
  deactivating: 0xf59e0b,
};

const EMOTION_TO_VRM = {
  happy: { happy: 0.85, sad: 0, surprised: 0, relaxed: 0 },
  sad: { happy: 0, sad: 0.75, surprised: 0, relaxed: 0 },
  surprised: { happy: 0, sad: 0, surprised: 0.8, relaxed: 0 },
  thinking: { happy: 0, sad: 0, surprised: 0.15, relaxed: 0.4 },
  relaxed: { happy: 0.25, sad: 0, surprised: 0, relaxed: 0.7 },
  neutral: { happy: 0, sad: 0, surprised: 0, relaxed: 0.15 },
};

export class NiaAvatarStage {
  constructor(container, onStatusCallback = null) {
    this.container = container;
    this.onStatus = onStatusCallback;
    this.clock = new THREE.Clock();
    this.currentVrm = null;
    this.currentState = "standby";
    this.currentEmotion = "neutral";

    // Lip-sync via Web Audio API
    this.audioCtx = null;
    this.analyser = null;
    this.freqData = null;
    this.mouthOpen = 0;
    this.vowelShift = 0;

    // Blinking state
    this.nextBlinkAt = 2.0;
    this.blinkValue = 0;
    this.blinkClosing = false;

    this._initScene();
    this._initFallbackAvatar();
    this._initResize();
    this._animate();
  }

  _emitStatus(msg) {
    if (typeof this.onStatus === "function") {
      this.onStatus(msg);
    }
  }

  _initScene() {
    const w = Math.max(200, this.container.clientWidth || 420);
    const h = Math.max(240, this.container.clientHeight || 520);

    this.scene = new THREE.Scene();
    this.camera = new THREE.PerspectiveCamera(30, w / h, 0.1, 40);
    this.camera.position.set(0, 1.42, 1.55);

    this.renderer = new THREE.WebGLRenderer({
      antialias: true,
      alpha: true,
      powerPreference: "high-performance",
    });
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    this.renderer.setSize(w, h);
    this.renderer.outputColorSpace = THREE.SRGBColorSpace;
    this.container.appendChild(this.renderer.domElement);

    this.controls = new OrbitControls(this.camera, this.renderer.domElement);
    this.controls.target.set(0, 1.32, 0);
    this.controls.enableDamping = true;
    this.controls.enablePan = false;
    this.controls.minDistance = 0.7;
    this.controls.maxDistance = 3.6;
    this.controls.update();

    const hemiLight = new THREE.HemisphereLight(0xeef2ff, 0x1e293b, 1.15);
    this.scene.add(hemiLight);

    const keyLight = new THREE.DirectionalLight(0xffffff, 1.6);
    keyLight.position.set(1.2, 2.2, 2.0);
    this.scene.add(keyLight);

    const rimLight = new THREE.DirectionalLight(0x818cf8, 0.85);
    rimLight.position.set(-1.5, 1.8, -1.5);
    this.scene.add(rimLight);

    // Aura ring under the avatar reflecting current state
    const ringGeo = new THREE.RingGeometry(0.36, 0.41, 48);
    const ringMat = new THREE.MeshBasicMaterial({
      color: STATE_COLORS.standby,
      side: THREE.DoubleSide,
      transparent: true,
      opacity: 0.7,
    });
    this.stateRing = new THREE.Mesh(ringGeo, ringMat);
    this.stateRing.rotation.x = -Math.PI / 2;
    this.stateRing.position.y = 0.02;
    this.scene.add(this.stateRing);

    this.loader = new GLTFLoader();
    this.loader.register((parser) => new VRMLoaderPlugin(parser));
  }

  _initFallbackAvatar() {
    this.fallbackGroup = new THREE.Group();
    this.fallbackGroup.position.set(0, 1.28, 0);

    // Torso
    const torsoMat = new THREE.MeshStandardMaterial({
      color: 0x1e293b,
      roughness: 0.45,
      metalness: 0.25,
    });
    const torso = new THREE.Mesh(
      new THREE.CylinderGeometry(0.18, 0.24, 0.44, 24),
      torsoMat
    );
    torso.position.y = -0.34;
    this.fallbackGroup.add(torso);

    // Collar glow
    this.collarMat = new THREE.MeshBasicMaterial({ color: 0x6366f1 });
    const collar = new THREE.Mesh(
      new THREE.TorusGeometry(0.175, 0.012, 12, 32),
      this.collarMat
    );
    collar.rotation.x = Math.PI / 2;
    collar.position.y = -0.14;
    this.fallbackGroup.add(collar);

    // Head
    const headMat = new THREE.MeshStandardMaterial({
      color: 0xf8fafc,
      roughness: 0.3,
      metalness: 0.1,
    });
    this.fallbackHead = new THREE.Group();
    const headMesh = new THREE.Mesh(
      new THREE.SphereGeometry(0.22, 32, 32),
      headMat
    );
    headMesh.scale.set(0.96, 1.05, 0.94);
    this.fallbackHead.add(headMesh);

    // Dark face visor
    const visorMat = new THREE.MeshStandardMaterial({
      color: 0x0f172a,
      roughness: 0.2,
      metalness: 0.5,
    });
    const visor = new THREE.Mesh(
      new THREE.SphereGeometry(0.205, 28, 24, -Math.PI * 0.36, Math.PI * 0.72, Math.PI * 0.28, Math.PI * 0.44),
      visorMat
    );
    visor.position.z = 0.025;
    visor.rotation.y = Math.PI / 2;
    this.fallbackHead.add(visor);

    // Eyes (blink & emotion color)
    this.eyeMat = new THREE.MeshBasicMaterial({ color: 0x38bdf8 });
    const eyeGeo = new THREE.CapsuleGeometry(0.018, 0.032, 6, 12);
    this.leftEye = new THREE.Mesh(eyeGeo, this.eyeMat);
    this.leftEye.position.set(-0.068, 0.025, 0.195);
    this.rightEye = new THREE.Mesh(eyeGeo, this.eyeMat);
    this.rightEye.position.set(0.068, 0.025, 0.195);
    this.fallbackHead.add(this.leftEye, this.rightEye);

    // Mouth (lip-sync)
    this.mouthMat = new THREE.MeshBasicMaterial({ color: 0x818cf8 });
    this.fallbackMouth = new THREE.Mesh(
      new THREE.BoxGeometry(0.07, 0.012, 0.02),
      this.mouthMat
    );
    this.fallbackMouth.position.set(0, -0.065, 0.198);
    this.fallbackHead.add(this.fallbackMouth);

    this.fallbackGroup.add(this.fallbackHead);
    this.scene.add(this.fallbackGroup);
  }

  _initResize() {
    if (typeof ResizeObserver === "undefined") return;
    this.resizeObserver = new ResizeObserver(() => {
      const w = Math.max(200, this.container.clientWidth || 420);
      const h = Math.max(240, this.container.clientHeight || 520);
      this.camera.aspect = w / h;
      this.camera.updateProjectionMatrix();
      this.renderer.setSize(w, h);
    });
    this.resizeObserver.observe(this.container);
  }

  setState(state) {
    this.currentState = state || "standby";
    const colorHex = STATE_COLORS[this.currentState] ?? STATE_COLORS.standby;
    this.stateRing.material.color.setHex(colorHex);
    if (this.collarMat) this.collarMat.color.setHex(colorHex);
    if (this.eyeMat) {
      this.eyeMat.color.setHex(
        this.currentState === "standby" ? 0x475569 : colorHex
      );
    }
  }

  setEmotion(emotion) {
    this.currentEmotion = (emotion || "neutral").toLowerCase();
  }

  setBackground(mode) {
    this.container.dataset.bg = mode;
  }

  resumeAudioContext() {
    if (this.audioCtx && this.audioCtx.state === "suspended") {
      this.audioCtx.resume().catch(() => {});
    }
  }

  attachAudioElement(audioEl) {
    try {
      if (!this.audioCtx) {
        const AudioCtx = window.AudioContext || window.webkitAudioContext;
        this.audioCtx = new AudioCtx();
        this.analyser = this.audioCtx.createAnalyser();
        this.analyser.fftSize = 256;
        this.analyser.smoothingTimeConstant = 0.65;
        this.freqData = new Uint8Array(this.analyser.frequencyBinCount);
        this.analyser.connect(this.audioCtx.destination);
      }
      this.resumeAudioContext();
      const source = this.audioCtx.createMediaElementSource(audioEl);
      source.connect(this.analyser);
    } catch (_) {
      // Si el navegador bloquea MediaElementSource, el audio sigue reproduciéndose normal
    }
  }

  async loadVRM(url, label = "") {
    this._emitStatus(`Cargando ${label || "avatar VRM"}...`);
    return new Promise((resolve, reject) => {
      this.loader.load(
        url,
        (gltf) => {
          const vrm = gltf.userData.vrm;
          if (!vrm) {
            this._emitStatus("El archivo no contiene un modelo VRM válido.");
            reject(new Error("Invalid VRM"));
            return;
          }

          if (this.currentVrm) {
            this.scene.remove(this.currentVrm.scene);
            VRMUtils.deepDispose(this.currentVrm.scene);
            this.currentVrm = null;
          }

          VRMUtils.removeUnnecessaryVertices(gltf.scene);
          VRMUtils.removeUnnecessaryJoints(gltf.scene);
          VRMUtils.rotateVRM0(vrm);

          vrm.scene.traverse((obj) => {
            obj.frustumCulled = false;
          });

          // Evita T-pose rígida bajando los brazos a una postura natural
          if (vrm.humanoid) {
            const leftArm = vrm.humanoid.getNormalizedBoneNode("leftUpperArm");
            const rightArm = vrm.humanoid.getNormalizedBoneNode("rightUpperArm");
            if (leftArm) leftArm.rotation.z = 1.15;
            if (rightArm) rightArm.rotation.z = -1.15;
          }

          this.currentVrm = vrm;
          this.fallbackGroup.visible = false;
          this.scene.add(vrm.scene);

          // Ajustar cámara al torso superior/rostro según altura del VRM
          const box = new THREE.Box3().setFromObject(vrm.scene);
          const height = Math.max(0.5, box.max.y - box.min.y);
          const focusY = box.min.y + height * 0.78;
          this.controls.target.set(0, focusY, 0);
          this.camera.position.set(0, focusY + 0.05, Math.max(1.1, height * 0.92));
          this.controls.update();

          this._emitStatus(label ? `VRM activo: ${label}` : "VRM activo");
          resolve(vrm);
        },
        undefined,
        (err) => {
          this._emitStatus(`Error cargando VRM: ${err?.message || err}`);
          reject(err);
        }
      );
    });
  }

  _updateAudioEnergy(dt) {
    let targetOpen = 0;
    if (this.analyser && this.freqData && this.currentState === "speaking") {
      this.analyser.getByteFrequencyData(this.freqData);
      let sum = 0;
      const bins = Math.min(28, this.freqData.length);
      for (let i = 2; i < bins; i++) {
        sum += this.freqData[i];
      }
      const avg = sum / Math.max(1, bins - 2);
      targetOpen = Math.min(1, Math.max(0, (avg - 14) / 78));
    }
    const lerpRate = targetOpen > this.mouthOpen ? 18 : 12;
    this.mouthOpen += (targetOpen - this.mouthOpen) * Math.min(1, dt * lerpRate);
    this.vowelShift += dt * 7.5;
  }

  _updateBlink(elapsed, dt) {
    if (this.currentState === "standby") {
      this.blinkValue += (1.0 - this.blinkValue) * Math.min(1, dt * 8);
      return;
    }

    if (elapsed >= this.nextBlinkAt && !this.blinkClosing && this.blinkValue < 0.05) {
      this.blinkClosing = true;
    }

    if (this.blinkClosing) {
      this.blinkValue = Math.min(1, this.blinkValue + dt * 14);
      if (this.blinkValue >= 1) {
        this.blinkClosing = false;
      }
    } else if (this.blinkValue > 0) {
      this.blinkValue = Math.max(0, this.blinkValue - dt * 10);
      if (this.blinkValue <= 0) {
        this.nextBlinkAt = elapsed + 2.4 + Math.random() * 3.2;
      }
    }
  }

  _applyExpressionsToVrm(vrm, elapsed) {
    const em = vrm.expressionManager;
    if (!em) return;

    // Parpadeo
    em.setValue("blink", this.blinkValue);

    // Emociones
    const targets = EMOTION_TO_VRM[this.currentEmotion] || EMOTION_TO_VRM.neutral;
    for (const [key, val] of Object.entries(targets)) {
      const current = em.getValue(key) ?? 0;
      em.setValue(key, current + (val - current) * 0.12);
    }

    // Lip-sync en vocales
    const open = this.mouthOpen;
    if (open > 0.02) {
      const wAa = 0.55 + 0.45 * Math.max(0, Math.sin(this.vowelShift));
      const wOh = 0.45 * Math.max(0, Math.cos(this.vowelShift * 0.7));
      const wIh = 0.35 * Math.max(0, Math.sin(this.vowelShift * 1.3 + 1.0));
      em.setValue("aa", Math.min(1, open * wAa));
      em.setValue("oh", Math.min(1, open * wOh));
      em.setValue("ih", Math.min(1, open * wIh));
      em.setValue("ee", 0);
      em.setValue("ou", 0);
    } else {
      for (const v of ["aa", "ih", "ou", "ee", "oh"]) {
        const cur = em.getValue(v) ?? 0;
        if (cur > 0.001) em.setValue(v, cur * 0.75);
      }
    }
  }

  _animate() {
    requestAnimationFrame(() => this._animate());
    const dt = Math.min(0.05, this.clock.getDelta());
    const elapsed = this.clock.elapsedTime;

    this._updateAudioEnergy(dt);
    this._updateBlink(elapsed, dt);

    if (this.currentVrm) {
      // Animación idle de respiración y micro-movimiento de cabeza
      if (this.currentVrm.humanoid) {
        const spine = this.currentVrm.humanoid.getNormalizedBoneNode("spine");
        const head = this.currentVrm.humanoid.getNormalizedBoneNode("head");
        if (spine) {
          spine.rotation.x = Math.sin(elapsed * 1.4) * 0.015;
        }
        if (head) {
          const swayScale = this.currentState === "standby" ? 0.25 : 1.0;
          head.rotation.y = Math.sin(elapsed * 0.7) * 0.04 * swayScale;
          head.rotation.x =
            (this.currentState === "thinking" ? -0.06 : 0) +
            Math.cos(elapsed * 1.1) * 0.02 * swayScale;
          head.rotation.z = Math.sin(elapsed * 0.5) * 0.02 * swayScale;
        }
      }
      this._applyExpressionsToVrm(this.currentVrm, elapsed);
      this.currentVrm.update(dt);
    } else if (this.fallbackGroup.visible) {
      const floatAmp = this.currentState === "standby" ? 0.006 : 0.018;
      this.fallbackGroup.position.y = 1.28 + Math.sin(elapsed * 1.7) * floatAmp;
      this.fallbackHead.rotation.y = Math.sin(elapsed * 0.65) * 0.08;
      this.fallbackHead.rotation.x =
        (this.currentState === "thinking" ? -0.08 : 0) +
        Math.cos(elapsed * 1.1) * 0.03;

      const eyeScaleY = Math.max(0.12, 1.0 - this.blinkValue * 0.88);
      this.leftEye.scale.y = eyeScaleY;
      this.rightEye.scale.y = eyeScaleY;

      const mouthScaleY = 1.0 + this.mouthOpen * 4.5;
      this.fallbackMouth.scale.y = mouthScaleY;
      this.fallbackMouth.scale.x = 1.0 - this.mouthOpen * 0.2;
    }

    this.controls.update();
    this.renderer.render(this.scene, this.camera);
  }
}
