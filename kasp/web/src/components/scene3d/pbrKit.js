/**
 * Procedural offline IBL (PMREMGenerator), PBR CanvasTextures, and engineering
 * pipe color-mode helpers for KASP 3D Digital Twin (Three.js r128 compatible).
 */

export function createProceduralIBL(THREE, renderer) {
  try {
    if (!THREE?.PMREMGenerator || !renderer || typeof renderer.getContext !== "function") {
      return null;
    }
    const gl = renderer.getContext();
    if (!gl) return null;

    const pmrem = new THREE.PMREMGenerator(renderer);
    if (typeof pmrem.compileEquirectangularShader === "function") {
      pmrem.compileEquirectangularShader();
    }

    const envScene = new THREE.Scene();
    envScene.background = new THREE.Color(0x8bb4e8);

    // Warm overhead sky panel
    const skyMat = new THREE.MeshBasicMaterial({ color: 0xeff6ff, side: THREE.DoubleSide });
    const skyPlane = new THREE.Mesh(new THREE.PlaneGeometry(40, 40), skyMat);
    skyPlane.position.set(0, 12, 0);
    skyPlane.rotation.x = Math.PI / 2;
    envScene.add(skyPlane);

    // Warm sun bounce card
    const sunMat = new THREE.MeshBasicMaterial({ color: 0xfff3c4, side: THREE.DoubleSide });
    const sunCard = new THREE.Mesh(new THREE.PlaneGeometry(14, 14), sunMat);
    sunCard.position.set(-14, 10, -14);
    sunCard.lookAt(0, 0, 0);
    envScene.add(sunCard);

    // Cool ground bounce
    const gndMat = new THREE.MeshBasicMaterial({ color: 0x475569, side: THREE.DoubleSide });
    const gndPlane = new THREE.Mesh(new THREE.PlaneGeometry(40, 40), gndMat);
    gndPlane.position.set(0, -8, 0);
    gndPlane.rotation.x = -Math.PI / 2;
    envScene.add(gndPlane);

    const envRT = pmrem.fromScene(envScene, 0.04);
    skyPlane.geometry.dispose();
    skyMat.dispose();
    sunCard.geometry.dispose();
    sunMat.dispose();
    gndPlane.geometry.dispose();
    gndMat.dispose();
    pmrem.dispose();

    return {
      envMap: envRT.texture,
      dispose: () => envRT.dispose(),
    };
  } catch {
    return null;
  }
}

function makeCanvasTexture(THREE, size, drawFn, repeatX = 1, repeatY = 1) {
  if (typeof document === "undefined" || !THREE?.CanvasTexture) return null;
  try {
    const canvas = document.createElement("canvas");
    canvas.width = size;
    canvas.height = size;
    const ctx = canvas.getContext("2d");
    if (!ctx) return null;
    drawFn(ctx, size);
    const tex = new THREE.CanvasTexture(canvas);
    tex.wrapS = THREE.RepeatWrapping;
    tex.wrapT = THREE.RepeatWrapping;
    if (tex.repeat && typeof tex.repeat.set === "function") {
      tex.repeat.set(repeatX, repeatY);
    }
    tex.needsUpdate = true;
    return tex;
  } catch {
    return null;
  }
}

export function createProceduralTextures(THREE) {
  // Deterministic PRNG so renders are reproducible across runs
  let seed = 1337;
  const rand = () => {
    seed = (seed * 16807) % 2147483647;
    return (seed - 1) / 2147483646;
  };

  const gravelBump = makeCanvasTexture(
    THREE,
    128,
    (ctx, s) => {
      ctx.fillStyle = "#808080";
      ctx.fillRect(0, 0, s, s);
      for (let i = 0; i < 650; i++) {
        const v = Math.floor(90 + rand() * 110);
        ctx.fillStyle = `rgb(${v},${v},${v})`;
        ctx.fillRect(rand() * s, rand() * s, 2 + rand() * 2, 2 + rand() * 2);
      }
    },
    18,
    18
  );

  const concreteBump = makeCanvasTexture(
    THREE,
    128,
    (ctx, s) => {
      ctx.fillStyle = "#b0b0b0";
      ctx.fillRect(0, 0, s, s);
      ctx.strokeStyle = "#484848";
      ctx.lineWidth = 2;
      ctx.strokeRect(0, 0, s / 2, s / 2);
      ctx.strokeRect(s / 2, 0, s / 2, s / 2);
      ctx.strokeRect(0, s / 2, s / 2, s / 2);
      ctx.strokeRect(s / 2, s / 2, s / 2, s / 2);
      for (let i = 0; i < 200; i++) {
        const v = Math.floor(150 + rand() * 55);
        ctx.fillStyle = `rgb(${v},${v},${v})`;
        ctx.fillRect(rand() * s, rand() * s, 2, 2);
      }
    },
    10,
    10
  );

  const asphaltBump = makeCanvasTexture(
    THREE,
    128,
    (ctx, s) => {
      ctx.fillStyle = "#686868";
      ctx.fillRect(0, 0, s, s);
      for (let i = 0; i < 900; i++) {
        const v = Math.floor(55 + rand() * 130);
        ctx.fillStyle = `rgb(${v},${v},${v})`;
        ctx.fillRect(rand() * s, rand() * s, 1.5, 1.5);
      }
    },
    14,
    14
  );

  const corrugatedBump = makeCanvasTexture(
    THREE,
    64,
    (ctx, s) => {
      for (let x = 0; x < s; x++) {
        const v = Math.floor(128 + 90 * Math.sin((x / 8) * Math.PI * 2));
        ctx.fillStyle = `rgb(${v},${v},${v})`;
        ctx.fillRect(x, 0, 1, s);
      }
    },
    6,
    2
  );

  const finTubeBump = makeCanvasTexture(
    THREE,
    64,
    (ctx, s) => {
      for (let y = 0; y < s; y++) {
        const v = y % 4 < 2 ? 215 : 55;
        ctx.fillStyle = `rgb(${v},${v},${v})`;
        ctx.fillRect(0, y, s, 1);
      }
    },
    4,
    8
  );

  const textures = { gravelBump, concreteBump, asphaltBump, corrugatedBump, finTubeBump };
  return {
    textures,
    dispose: () => {
      Object.values(textures).forEach((tex) => {
        try { tex?.dispose?.(); } catch {}
      });
    },
  };
}

/**
 * Resolve pipe tint hex color for engineering visualization modes.
 * Returns null in "cad" mode to restore the default material color.
 */
export function resolvePipeModeColor(lineKey, mode, pLines = {}) {
  if (!mode || mode === "cad") return null;
  const key = String(lineKey || "").toLowerCase();

  if (mode === "thermal") {
    if (/suction|cyclone|filter|mainline_inlet|pig_kicker_receiver/.test(key)) return 0x0ea5e9;
    if (/cooler_outlet|mainline_outlet|pig_kicker_launcher/.test(key)) return 0x10b981;
    if (/discharge|cooler_inlet|anti_surge|psv|esd|recycle/.test(key)) return 0xef4444;
    if (/fuel|util|drain|condensate/.test(key)) return 0x06b6d4;
    return 0xf59e0b;
  }

  if (mode === "velocity") {
    const evr = Number(pLines[lineKey]?.erosion_ratio_pct ?? NaN);
    if (!Number.isFinite(evr)) return 0x64748b;
    if (evr > 90) return 0xef4444;
    if (evr >= 65) return 0xf59e0b;
    return 0x10b981;
  }

  return null;
}
