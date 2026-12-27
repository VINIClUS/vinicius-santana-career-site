#!/usr/bin/env node
// Validates an avatar GLB with the installed three GLTFLoader. Exits 0 when every
// applied check passes, 1 when any fails or the file cannot be loaded, 2 on bad usage.
//
// Usage:
//   node avatar/scripts/validate_glb.mjs avatar.glb [clip.glb ...] [options]
// The first file is the character (mesh, skeleton, clips). Every further file is an animation-only clip
// that must share its skeleton: same bone names, hierarchy and rest transforms.
//
// Options:
//   --lod 0|1|2       triangle budget: 150000 / 60000 / 15000 (default 0); LOD2 may drop bones
//   --animation-only  the first file is itself a clip without mesh (skips tris, skin, height)
//   --skeleton FILE   frozen bone list (default avatar/data/skeleton.json)
//   --clips a,b,c     required animation clip names, across all files (default idle_relaxed)
//   --loop a,b,c      clips that must exist and loop: first and last key of every track equal
//                     within 1e-3, q and -q being the same rotation (default: the --clips list)
//   --morphs a,b,c    morph target names that must exist on some mesh (no default;
//                     the morph check runs only when this is given)
//   --max-mb N        file size limit of each file in MB, 1 MB = 1024*1024 bytes (default 10)
//   --max-tris N      overrides the triangle budget of --lod
//   --height-min M    minimum height in metres (default 1.7)
//   --height-max M    maximum height in metres (default 1.95)
//   --skip a,b        skip checks: size,tris,joints,weights,clips,loop,morphs,skin,nan,height
//   --json            print the report as JSON on stdout
//
// Units and axes: glTF is metres, Y up. Height is the bounding box extent along Y.
// Textures are not decoded (no DOM in Node); only their existence is loaded.
import { readFile, stat } from 'node:fs/promises';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import * as THREE from 'three';
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js';

const CHECKS = ['size', 'tris', 'joints', 'weights', 'clips', 'loop', 'morphs', 'skin', 'nan', 'height'];
const LOD_TRIS = [150000, 60000, 15000];
const SKELETON = resolve(dirname(fileURLToPath(import.meta.url)), '../data/skeleton.json');
const KEY_TOLERANCE = 1e-3;

function usage(message) {
  if (message) console.error(`validate_glb: ${message}`);
  console.error(
    'usage: node validate_glb.mjs file.glb [clip.glb ...] [--lod 0|1|2] [--animation-only] [--skeleton F] ' +
      '[--clips a,b] [--loop a,b] [--morphs a,b] ' +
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
    extra: [],
    lod: 0,
    animationOnly: false,
    skeleton: SKELETON,
    clips: ['idle_relaxed'],
    loop: null,
    morphs: null,
    maxMb: 10,
    maxTris: null,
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
      case '--lod': opts.lod = Number(needValue(i++, a)); break;
      case '--animation-only': opts.animationOnly = true; break;
      case '--skeleton': opts.skeleton = needValue(i++, a); break;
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
        if (opts.file) opts.extra.push(a);
        else opts.file = a;
    }
  }
  if (!opts.file) usage('no GLB file given');
  if (![0, 1, 2].includes(opts.lod)) usage('--lod must be 0, 1 or 2');
  opts.maxTris ??= LOD_TRIS[opts.lod];
  opts.loop ??= opts.clips;
  if (opts.animationOnly) for (const c of ['tris', 'skin', 'height']) opts.skip.add(c);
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
  globalThis.self ??= globalThis; // three reads `self` while loading WebP maps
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
    const gap = (sign) => {
      let worst = 0;
      for (let k = 0; k < size; k++) {
        worst = Math.max(worst, Math.abs(track.values[k] - sign * track.values[(n - 1) * size + k]));
      }
      return worst;
    };
    const worst = track.name.endsWith('.quaternion') ? Math.min(gap(1), gap(-1)) : gap(1);
    if (worst > KEY_TOLERANCE) bad.push(`${track.name} (diff ${worst.toExponential(2)})`);
  }
  return bad;
}

async function load(path) {
  const raw = await readFile(path);
  const buffer = raw.buffer.slice(raw.byteOffset, raw.byteOffset + raw.byteLength);
  return parseGltf(buffer);
}

// Rest transform and parent of every skeleton bone, from the glTF node tree as written.
function restPose(json, names) {
  const nodes = json.nodes ?? [];
  const parent = new Map();
  nodes.forEach((n, i) => (n.children ?? []).forEach((c) => parent.set(c, i)));
  const out = new Map();
  nodes.forEach((n, i) => {
    if (!names.has(n.name)) return;
    const up = nodes[parent.get(i)]?.name;
    out.set(n.name, {
      parent: names.has(up) ? up : null,
      values: [...(n.translation ?? [0, 0, 0]), ...(n.rotation ?? [0, 0, 0, 1]), ...(n.scale ?? [1, 1, 1])],
    });
  });
  return out;
}

function skeletonProblems(json, skeleton, lod) {
  const problems = [];
  const names = new Set(skeleton.bones.map((b) => b.name));
  const pose = restPose(json, names);
  const missing = [...names].filter((n) => !pose.has(n));
  if (missing.length && lod < 2) problems.push(`missing bones ${missing.slice(0, 5).join(', ')}`);
  for (const bone of skeleton.bones) {
    const got = pose.get(bone.name);
    if (got && lod < 2 && got.parent !== bone.parent) {
      problems.push(`${bone.name} under ${got.parent}, not ${bone.parent}`);
    }
  }
  const order = skeleton.joint_order;
  for (const skin of json.skins ?? []) {
    const joints = skin.joints.map((i) => json.nodes[i].name);
    const want = lod < 2 ? order : order.filter((n) => joints.includes(n));
    if (joints.join() !== want.join()) {
      const extra = joints.filter((j) => !names.has(j));
      problems.push(extra.length ? `unknown joints ${extra.slice(0, 5).join(', ')}`
        : `joint list differs from the skeleton (${joints.length}/${want.length})`);
    }
  }
  return { problems, pose };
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
    const sizes = [fileBytes];
    for (const f of opts.extra) sizes.push((await stat(resolve(f))).size);
    const limit = opts.maxMb * 1024 * 1024;
    add('size', sizes.every((v) => v <= limit),
      `${sizes.map((v) => (v / 1024 / 1024).toFixed(2)).join(', ')} MB (limit ${opts.maxMb} MB each)`);
  } else add('size', true, 'skipped', true);

  let gltf;
  const clips = [];
  try {
    gltf = await load(path);
    for (const f of opts.extra) clips.push({ file: f, gltf: await load(resolve(f)) });
  } catch (err) {
    add('load', false, `GLTFLoader failed: ${err?.message ?? err}`);
    return finish(checks, opts);
  }
  add('load', true, `parsed ${1 + clips.length} file(s)`);

  const skeleton = JSON.parse(await readFile(resolve(opts.skeleton), 'utf8'));
  if (applies('joints')) {
    const base = skeletonProblems(gltf.parser.json, skeleton, opts.lod);
    const problems = [...base.problems];
    for (const clip of clips) {
      const other = skeletonProblems(clip.gltf.parser.json, skeleton, opts.lod);
      problems.push(...other.problems.map((p) => `${clip.file}: ${p}`));
      for (const [name, got] of other.pose) {
        const ref = base.pose.get(name);
        if (!ref) continue;
        const off = got.values.some((v, k) => Math.abs(v - ref.values[k]) > 1e-4);
        if (off) problems.push(`${clip.file}: rest transform of ${name} differs from the character`);
      }
    }
    add('joints', problems.length === 0,
      problems.length ? problems.slice(0, 5).join('; ') : `${skeleton.bones.length} bones of ${skeleton.version} ${skeleton.hash}`);
  } else add('joints', true, 'skipped', true);

  if (applies('weights')) {
    const bad = (gltf.parser.json.meshes ?? [])
      .filter((m) => m.primitives.some((p) => 'WEIGHTS_1' in p.attributes || 'JOINTS_1' in p.attributes))
      .map((m) => m.name);
    add('weights', bad.length === 0, bad.length ? `more than 4 influences on ${bad.join(', ')}` : 'at most 4 influences');
  } else add('weights', true, 'skipped', true);

  const animations = [gltf, ...clips.map((c) => c.gltf)].flatMap((g) => g.animations ?? []);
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
      if (!clip) {
        problems.push(`${name} is missing`);
        continue;
      }
      // the same id may come from the character and from its clip file: check every copy
      for (const copy of animations.filter((c) => c.name === name)) {
        for (const bad of checkLoop(copy)) problems.push(`${name} ${bad}`);
      }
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
