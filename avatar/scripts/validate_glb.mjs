#!/usr/bin/env node
// Validates an avatar GLB with the installed three GLTFLoader. Exits 0 when every
// applied check passes, 1 when any fails or the file cannot be loaded, 2 on bad usage.
//
// Usage:
//   node avatar/scripts/validate_glb.mjs avatar.glb [options]
//
// Options:
//   --clips a,b,c     required animation clip names (default idle,wave,typing,walk)
//   --loop a,b,c      clips that must loop: first and last keyframe of every track
//                     equal within 1e-3 (default idle,walk,typing; wave is a one-shot)
//   --morphs a,b,c    morph target names that must exist on some mesh (no default;
//                     the morph check runs only when this is given)
//   --max-mb N        file size limit in MB, 1 MB = 1024*1024 bytes (default 10)
//   --max-tris N      triangle limit over all meshes (default 60000)
//   --height-min M    minimum height in metres (default 1.7)
//   --height-max M    maximum height in metres (default 1.95)
//   --skip a,b        skip checks: size,tris,clips,loop,morphs,skin,nan,height
//   --json            print the report as JSON on stdout
//
// Units and axes: glTF is metres, Y up. Height is the bounding box extent along Y.
// Textures are not decoded (no DOM in Node); only their existence is loaded.
import { readFile, stat } from 'node:fs/promises';
import { resolve } from 'node:path';
import * as THREE from 'three';
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js';

const CHECKS = ['size', 'tris', 'clips', 'loop', 'morphs', 'skin', 'nan', 'height'];
const KEY_TOLERANCE = 1e-3;

function usage(message) {
  if (message) console.error(`validate_glb: ${message}`);
  console.error(
    'usage: node validate_glb.mjs file.glb [--clips a,b] [--loop a,b] [--morphs a,b] ' +
      '[--max-mb N] [--max-tris N] [--height-min M] [--height-max M] [--skip a,b] [--json]',
  );
  process.exit(2);
}

function list(value) {
  return value.split(',').map((s) => s.trim()).filter(Boolean);
}

function parseArgs(argv) {
  const opts = {
    file: null,
    clips: ['idle', 'wave', 'typing', 'walk'],
    loop: ['idle', 'walk', 'typing'],
    morphs: null,
    maxMb: 10,
    maxTris: 60000,
    heightMin: 1.7,
    heightMax: 1.95,
    skip: new Set(),
    json: false,
  };
  const needValue = (i, flag) => {
    if (i + 1 >= argv.length) usage(`${flag} needs a value`);
    return argv[i + 1];
  };
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    switch (a) {
      case '--clips': opts.clips = list(needValue(i++, a)); break;
      case '--loop': opts.loop = list(needValue(i++, a)); break;
      case '--morphs': opts.morphs = list(needValue(i++, a)); break;
      case '--max-mb': opts.maxMb = Number(needValue(i++, a)); break;
      case '--max-tris': opts.maxTris = Number(needValue(i++, a)); break;
      case '--height-min': opts.heightMin = Number(needValue(i++, a)); break;
      case '--height-max': opts.heightMax = Number(needValue(i++, a)); break;
      case '--skip': {
        for (const s of list(needValue(i++, a))) {
          if (!CHECKS.includes(s)) usage(`unknown check in --skip: ${s} (known: ${CHECKS.join(',')})`);
          opts.skip.add(s);
        }
        break;
      }
      case '--json': opts.json = true; break;
      default:
        if (a.startsWith('--')) usage(`unknown option ${a}`);
        if (opts.file) usage('only one GLB file may be given');
        opts.file = a;
    }
  }
  if (!opts.file) usage('no GLB file given');
  for (const [name, v] of [['--max-mb', opts.maxMb], ['--max-tris', opts.maxTris],
    ['--height-min', opts.heightMin], ['--height-max', opts.heightMax]]) {
    if (!Number.isFinite(v)) usage(`${name} must be a number`);
  }
  return opts;
}

// Skips image decoding: Node has no DOM, and validation does not need pixels.
const skipTextures = {
  name: 'validate-skip-textures',
  loadTexture() {
    return Promise.resolve(new THREE.Texture());
  },
};

function parseGltf(buffer) {
  const loader = new GLTFLoader();
  loader.register(() => skipTextures);
  return new Promise((resolvePromise, reject) => {
    loader.parse(buffer, '', resolvePromise, reject);
  });
}

function triangleCount(geometry) {
  const index = geometry.getIndex();
  const count = index ? index.count : geometry.getAttribute('position')?.count ?? 0;
  return Math.floor(count / 3);
}

function hasNaN(array) {
  for (let i = 0; i < array.length; i++) {
    if (Number.isNaN(array[i])) return true;
  }
  return false;
}

function collect(scene, animations) {
  const meshes = [];
  const skins = [];
  const bones = new Set();
  const matricesWithNaN = [];
  scene.traverse((obj) => {
    if (obj.isMesh) meshes.push(obj);
    if (obj.isSkinnedMesh && obj.skeleton) {
      skins.push(obj);
      for (const b of obj.skeleton.bones) bones.add(b.uuid);
    }
    if (hasNaN(obj.matrix.elements)) matricesWithNaN.push(obj.name || obj.type);
  });
  const attributeNaN = [];
  for (const mesh of meshes) {
    for (const [name, attr] of Object.entries(mesh.geometry.attributes)) {
      if (hasNaN(attr.array)) attributeNaN.push(`${mesh.name || 'mesh'}.${name}`);
    }
  }
  const trackNaN = [];
  for (const clip of animations) {
    for (const track of clip.tracks) {
      if (hasNaN(track.values) || hasNaN(track.times)) trackNaN.push(`${clip.name}:${track.name}`);
    }
  }
  return { meshes, skins, jointCount: bones.size, matricesWithNaN, attributeNaN, trackNaN };
}

function checkLoop(clip) {
  const bad = [];
  for (const track of clip.tracks) {
    const n = track.times.length;
    if (n < 2) continue;
    const size = track.values.length / n;
    let worst = 0;
    for (let k = 0; k < size; k++) {
      worst = Math.max(worst, Math.abs(track.values[k] - track.values[(n - 1) * size + k]));
    }
    if (worst > KEY_TOLERANCE) bad.push(`${track.name} (diff ${worst.toExponential(2)})`);
  }
  return bad;
}

async function main() {
  const opts = parseArgs(process.argv.slice(2));
  const path = resolve(opts.file);
  const checks = [];
  const add = (name, pass, detail, skipped = false) => checks.push({ name, pass, skipped, detail });
  const applies = (name) => !opts.skip.has(name);

  let fileBytes;
  try {
    fileBytes = (await stat(path)).size;
  } catch (err) {
    console.error(`validate_glb: cannot read ${path}: ${err.message}`);
    process.exit(1);
  }

  if (applies('size')) {
    const limit = opts.maxMb * 1024 * 1024;
    add('size', fileBytes <= limit, `${(fileBytes / 1024 / 1024).toFixed(2)} MB (limit ${opts.maxMb} MB)`);
  } else add('size', true, 'skipped', true);

  let gltf;
  try {
    const raw = await readFile(path);
    const buffer = raw.buffer.slice(raw.byteOffset, raw.byteOffset + raw.byteLength);
    gltf = await parseGltf(buffer);
  } catch (err) {
    add('load', false, `GLTFLoader failed: ${err?.message ?? err}`);
    return finish(checks, opts);
  }
  add('load', true, 'parsed');

  const animations = gltf.animations ?? [];
  const info = collect(gltf.scene, animations);

  if (applies('tris')) {
    let tris = 0;
    for (const mesh of info.meshes) tris += triangleCount(mesh.geometry);
    add('tris', tris <= opts.maxTris, `${tris} triangles (limit ${opts.maxTris})`);
    info.triangles = tris;
  } else add('tris', true, 'skipped', true);

  if (applies('clips')) {
    const names = new Set(animations.map((c) => c.name));
    const missing = opts.clips.filter((c) => !names.has(c));
    add('clips', missing.length === 0,
      missing.length ? `missing ${missing.join(', ')}` : `has ${opts.clips.join(', ')}`);
  } else add('clips', true, 'skipped', true);

  if (applies('loop')) {
    const problems = [];
    for (const name of opts.loop) {
      const clip = animations.find((c) => c.name === name);
      if (!clip) continue; // reported by the clips check
      for (const bad of checkLoop(clip)) problems.push(`${name} ${bad}`);
    }
    add('loop', problems.length === 0,
      problems.length ? problems.slice(0, 5).join('; ') : `${opts.loop.join(', ')} loop cleanly`);
  } else add('loop', true, 'skipped', true);

  if (applies('morphs') && opts.morphs) {
    const have = new Set();
    for (const mesh of info.meshes) {
      for (const name of Object.keys(mesh.morphTargetDictionary ?? {})) have.add(name);
    }
    const missing = opts.morphs.filter((m) => !have.has(m));
    add('morphs', missing.length === 0,
      missing.length ? `missing ${missing.join(', ')}` : `has ${opts.morphs.join(', ')}`);
  } else add('morphs', true, opts.morphs ? 'skipped' : 'not requested (no --morphs)', true);

  if (applies('skin')) {
    add('skin', info.skins.length > 0,
      `${info.skins.length} SkinnedMesh, ${info.jointCount} joints`);
  } else add('skin', true, 'skipped', true);
  info.joints = info.jointCount;

  if (applies('nan')) {
    const found = [...info.attributeNaN, ...info.trackNaN, ...info.matricesWithNaN];
    add('nan', found.length === 0, found.length ? `NaN in ${found.slice(0, 5).join(', ')}` : 'none');
  } else add('nan', true, 'skipped', true);

  if (applies('height')) {
    const box = new THREE.Box3().setFromObject(gltf.scene);
    const height = box.max.y - box.min.y;
    info.height = height;
    add('height', height >= opts.heightMin && height <= opts.heightMax,
      `${height.toFixed(3)} m (range ${opts.heightMin}-${opts.heightMax})`);
  } else add('height', true, 'skipped', true);

  return finish(checks, opts, info, fileBytes);
}

function finish(checks, opts, info = {}, fileBytes = 0) {
  const failed = checks.filter((c) => !c.pass);
  if (opts.json) {
    console.log(JSON.stringify({
      file: opts.file,
      pass: failed.length === 0,
      bytes: fileBytes,
      triangles: info.triangles ?? null,
      joints: info.joints ?? null,
      height: info.height ?? null,
      checks,
    }, null, 2));
  } else {
    for (const c of checks) {
      const tag = c.skipped ? 'SKIP' : c.pass ? 'PASS' : 'FAIL';
      console.log(`${tag} ${c.name.padEnd(7)} ${c.detail}`);
    }
    if (info.joints !== undefined) console.log(`INFO joints ${info.joints}`);
    console.log(failed.length ? `RESULT FAIL (${failed.length} failed)` : 'RESULT PASS');
  }
  process.exit(failed.length ? 1 : 0);
}

main().catch((err) => {
  console.error(`validate_glb: ${err?.stack ?? err}`);
  process.exit(1);
});
