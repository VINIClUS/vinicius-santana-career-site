// rtk node docs/design/atlas-v2/refresh-generation.mjs [district-cnesdata district-limnopulse overview]
// Refreshes requested overview metadata exports in the retained disposable
// checkout after camera, interaction or label-anchor-only authoring changes.
import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { readFile, writeFile, readdir } from 'node:fs/promises';
import { createHash } from 'node:crypto';
import { isDeepStrictEqual } from 'node:util';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import sharp from 'sharp';

const root = fileURLToPath(new URL('../../../', import.meta.url));
const reportPath = path.join(root, 'docs/design/atlas-v2/generation.json');
const report = JSON.parse(await readFile(reportPath, 'utf8'));
const temporary = report.disposableWorktree;
const requestedIds = process.argv.slice(2).length ? process.argv.slice(2) : ['overview'];
assert.ok(requestedIds.every(id => ['district-cnesdata', 'district-limnopulse', 'overview'].includes(id)), 'Only the authorized final framing/anchor refresh scene IDs are supported');
const refresh = { startedAt: new Date().toISOString(), sourceOverlay: [], sourceChangesAgainstFullGeneration: [], runs: [], assets: [] };
const sha = bytes => createHash('sha256').update(bytes).digest('hex');
const differences = (before, after, prefix = '') => isDeepStrictEqual(before, after) ? [] : !before || !after || typeof before !== 'object' || typeof after !== 'object' ? [{ path: prefix, before, after }] : [...new Set([...Object.keys(before), ...Object.keys(after)])].flatMap(key => differences(before[key], after[key], prefix ? `${prefix}.${key}` : key));
const permittedChanges = new Set(['scripts/assets/harness.html', 'src/content/scenes/atlas-authoring.json', 'src/content/scenes/types.ts', 'src/content/scenes/index.ts', 'src/content/scenes/generated.json']);
const previousAuthoring = JSON.parse(await readFile(path.join(temporary, 'src/content/scenes/atlas-authoring.json'), 'utf8'));
const candidateAssets = {};
for (const directory of ['scenes', 'posters']) for (const filename of await readdir(path.join(root, 'public/assets', directory))) {
  const file = `public/assets/${directory}/${filename}`;
  candidateAssets[file] = await readFile(path.join(root, file));
}
async function command(args) {
  const startedAt = new Date().toISOString(), start = performance.now();
  return await new Promise((resolve, reject) => {
    const child = spawn('rtk', args, { cwd: temporary });
    let stdout = '', stderr = '';
    child.stdout.on('data', bytes => { stdout += bytes; });
    child.stderr.on('data', bytes => { stderr += bytes; });
    child.on('error', reject);
    child.on('close', code => resolve({ command: `rtk ${args.join(' ')}`, startedAt, seconds: (performance.now() - start) / 1000, exitCode: code, stdout, stderr }));
  });
}
async function pixels(before, after) {
  const a = await sharp(before).ensureAlpha().raw().toBuffer({ resolveWithObject: true });
  const b = await sharp(after).ensureAlpha().raw().toBuffer({ resolveWithObject: true });
  if (!isDeepStrictEqual(a.info, b.info)) return { sameDimensions: false, before: a.info, after: b.info };
  let changedPixels = 0, maxChannelDifference = 0, totalDelta = 0;
  for (let i = 0; i < a.data.length; i += 4) {
    let changed = false;
    for (let c = 0; c < 4; c++) { const delta = Math.abs(a.data[i + c] - b.data[i + c]); changed ||= delta > 0; totalDelta += delta; maxChannelDifference = Math.max(maxChannelDifference, delta); }
    changedPixels += Number(changed);
  }
  return { width: a.info.width, height: a.info.height, changedPixels, totalPixels: a.info.width * a.info.height, maxChannelDifference, meanAbsoluteChannelDifference: totalDelta / a.data.length };
}
try {
  for (const original of report.sourceOverlay) {
    const bytes = await readFile(path.join(root, original.path)), hash = sha(bytes), changed = hash !== original.sha256;
    refresh.sourceChangesAgainstFullGeneration.push({ path: original.path, changed, previousSha256: original.sha256, sha256: hash });
    assert.ok(!changed || permittedChanges.has(original.path), `Unexpected generation source change: ${original.path}`);
    await writeFile(path.join(temporary, original.path), bytes);
    refresh.sourceOverlay.push({ path: original.path, bytes: bytes.length, sha256: hash });
  }
  const authoring = JSON.parse(await readFile(path.join(temporary, 'src/content/scenes/atlas-authoring.json'), 'utf8'));
  refresh.authoringChanges = differences(previousAuthoring, authoring);
  assert.ok(refresh.authoringChanges.every(change => /^layouts\.(desktop\.camera\.frustum\.(left|right|top|bottom)|(?:desktop|mobile)\.interaction)$/.test(change.path) || /^regions\.(cnesdata|limnopulse)\.labelAnchor\.[012]$/.test(change.path)), 'Unexpected authoring change outside camera, interaction or label-anchor fields');
  const candidateMetadata = JSON.parse(await readFile(path.join(temporary, 'src/content/scenes/generated.json'), 'utf8'));
  refresh.candidateMetadataSha256 = sha(Buffer.from(JSON.stringify(candidateMetadata)));
  refresh.unchangedAssetChecks = [];
  for (const [file, candidate] of Object.entries(candidateAssets)) {
    if (file.includes('/overview-')) await writeFile(path.join(temporary, file), candidate);
    else {
      const current = await readFile(path.join(temporary, file));
      const equal = sha(current) === sha(candidate);
      refresh.unchangedAssetChecks.push({ path: file, equal });
      assert.ok(equal, `An asset outside the overview changed since full generation: ${file}`);
    }
  }
  refresh.snapshotAt = new Date().toISOString();
  const run = await command(['npm', 'run', 'assets:generate', '--', ...requestedIds]);
  refresh.runs.push(run);
  assert.equal(run.exitCode, 0, run.stderr);
  const generated = JSON.parse(await readFile(path.join(temporary, 'src/content/scenes/generated.json'), 'utf8'));
  refresh.metadataDifferencesAgainstCandidate = differences(candidateMetadata, generated);
  refresh.interactionMetadata = ['desktop', 'mobile'].map(variant => ({ variant, authored: authoring.layouts[variant].interaction, generated: generated.overview.layouts[variant].interaction, equal: isDeepStrictEqual(authoring.layouts[variant].interaction, generated.overview.layouts[variant].interaction) }));
  refresh.labelAnchorMetadata = ['cnesdata', 'limnopulse', 'infrastructure'].map(id => ({ id, authored: authoring.regions[id].labelAnchor, generated: generated[`district-${id}`].model.anchors.label, equal: isDeepStrictEqual(authoring.regions[id].labelAnchor, generated[`district-${id}`].model.anchors.label) }));
  for (const [file, candidate] of Object.entries(candidateAssets)) {
    const actual = await readFile(path.join(temporary, file));
    const entry = { path: file, candidateSha256: sha(candidate), generatedSha256: sha(actual), candidateBytes: candidate.length, generatedBytes: actual.length, equal: sha(candidate) === sha(actual) };
    if (!entry.equal && file.endsWith('.webp')) entry.pixels = await pixels(candidate, actual);
    refresh.assets.push(entry);
  }
  const partial = await command(['npm', 'run', 'assets:generate', '--', 'hub']);
  refresh.runs.push(partial);
  assert.equal(partial.exitCode, 0, partial.stderr);
  const partialMetadata = JSON.parse(await readFile(path.join(temporary, 'src/content/scenes/generated.json'), 'utf8'));
  refresh.partialUnrequestedMetadata = Object.keys(generated).filter(id => id !== 'hub').map(id => ({ id, equal: isDeepStrictEqual(generated[id], partialMetadata[id]), differences: differences(generated[id], partialMetadata[id]) }));
  refresh.passed = refresh.metadataDifferencesAgainstCandidate.length === 0 && refresh.assets.every(asset => asset.equal) && refresh.interactionMetadata.every(entry => entry.equal) && refresh.labelAnchorMetadata.every(entry => entry.equal) && refresh.partialUnrequestedMetadata.every(entry => entry.equal);
  assert.ok(refresh.passed, 'Final overview generation differs from the candidate snapshot');
} catch (error) { refresh.passed = false; refresh.failure = error.stack; process.exitCode = 1; console.error(error.stack); }
finally {
  refresh.finishedAt = new Date().toISOString();
  if (report.finalOverviewRefresh) (report.overviewRefreshHistory ??= []).push(report.finalOverviewRefresh);
  report.finalOverviewRefresh = refresh;
  report.passed &&= refresh.passed;
  report.interpretation = report.passed ? 'Full generation reproduced the first candidate exactly. The final camera/interaction/anchor-only export refresh also reproduced the final candidate assets and metadata exactly and preserved all unrequested metadata through hub-only partial generation. Detail GLBs, detail/failure posters and metadata remain byte-identical to baseline.' : 'Review the recorded differences; no output was copied back to the candidate.';
  await writeFile(reportPath, JSON.stringify(report, null, 2) + '\n');
}
console.log(`Final overview generation refresh ${refresh.passed ? 'passed' : 'needs review'}: ${reportPath}`);
