// rtk node docs/design/atlas-v2/lighting-motion/capture-inventory.mjs SOURCE_ROOT BUILD_ROOT SOURCE_LABEL OUTPUT_JSON [ARCHIVE_GIT_REPOSITORY] [--source-from-commit]
// Read-only source/build inventory; writes only the requested evidence JSON.
import { execFileSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import { mkdir, readFile, readdir, writeFile } from 'node:fs/promises';
import path from 'node:path';
import os from 'node:os';

const [sourceArg, buildArg, sourceLabel, outputArg, archiveRepositoryArg] = process.argv.slice(2);
if (![sourceArg, buildArg, sourceLabel, outputArg].every(Boolean)) throw new Error('SOURCE_ROOT BUILD_ROOT SOURCE_LABEL OUTPUT_JSON are required');
const sourceRoot = path.resolve(sourceArg), builtDirectory = path.resolve(buildArg), output = path.resolve(outputArg);
const sha = bytes => createHash('sha256').update(bytes).digest('hex');
const git = (...args) => execFileSync('rtk', ['proxy', 'git', ...args], { cwd: archiveRepositoryArg ? path.resolve(archiveRepositoryArg) : sourceRoot, maxBuffer: 30 * 1024 * 1024 });
const isProductInput = file => /^(?:src\/|public\/|scripts\/|\.github\/|(?:astro|vite|vitest)\.config\.|tsconfig(?:\.[^/]*)?\.json$|package(?:-lock)?\.json$|\.npmrc$)/.test(file);
const archiveReference = archiveRepositoryArg ? git('rev-parse', sourceLabel).toString().trim() : null;
const sourceFromCommit = process.argv.includes('--source-from-commit');
if (sourceFromCommit && !archiveReference) throw new Error('--source-from-commit requires an archive Git repository and an immutable commit label');
async function entry(root, file) {
  const bytes = await readFile(path.join(root, file));
  return { path: file, bytes: bytes.length, sha256: sha(bytes) };
}
async function walk(root, relative = '') {
  const entries = await readdir(path.join(root, relative), { withFileTypes: true });
  const files = [];
  for (const entry of entries) {
    const file = path.posix.join(relative, entry.name);
    if (entry.isDirectory()) files.push(...await walk(root, file));
    else if (entry.isFile()) files.push(file);
    else throw new Error(`Unexpected nonregular build entry: ${file}`);
  }
  return files.sort();
}
let files;
if (sourceFromCommit) {
  files = git('ls-tree', '-r', '--name-only', '-z', archiveReference).toString().split('\0').filter(isProductInput).sort();
} else if (archiveReference) {
  files = [];
  for (const item of await readdir(sourceRoot, { withFileTypes: true })) {
    if (item.isDirectory() && ['src', 'public', 'scripts', '.github'].includes(item.name)) files.push(...await walk(sourceRoot, item.name));
    else if (item.isFile() && isProductInput(item.name)) files.push(item.name);
  }
  files.sort();
} else files = [...new Set(git('ls-files', '--cached', '--others', '--exclude-standard', '-z').toString().split('\0').filter(Boolean))].filter(isProductInput).sort();
const source = sourceFromCommit ? files.map(file => {
  const bytes = git('show', `${archiveReference}:${file}`);
  return { path: file, bytes: bytes.length, sha256: sha(bytes) };
}) : await Promise.all(files.map(file => entry(sourceRoot, file)));
const built = await Promise.all((await walk(builtDirectory)).map(file => entry(builtDirectory, file)));
const productDiff = archiveReference ? '' : git('diff', 'HEAD', '--', ...files).toString();
let archiveVerification = null;
if (archiveReference && !sourceFromCommit) {
  const expected = Object.fromEntries(git('ls-tree', '-r', '-z', archiveReference).toString().split('\0').filter(Boolean).map(record => {
    const split = record.indexOf('\t');
    return [record.slice(split + 1), record.slice(0, split).split(' ')[2]];
  }).filter(([file]) => isProductInput(file)));
  const checks = await Promise.all(files.map(async file => {
    const bytes = await readFile(path.join(sourceRoot, file));
    const actualBlobSha1 = createHash('sha1').update(`blob ${bytes.length}\0`).update(bytes).digest('hex');
    return { path: file, expectedBlobSha1: expected[file] ?? null, actualBlobSha1, equal: expected[file] === actualBlobSha1 };
  }));
  const missingFiles = Object.keys(expected).filter(file => !files.includes(file));
  archiveVerification = { referenceCommit: archiveReference, method: 'Hash each actual archived product file as a Git blob and compare it with the immutable commit tree; also check missing and unexpected files.', checks, missingFiles, passed: missingFiles.length === 0 && checks.every(check => check.equal) };
}
const report = {
  capturedAt: new Date().toISOString(), sourceLabel, sourceRoot, builtDirectory,
  sourceMode: sourceFromCommit ? 'immutable-git-commit-objects' : archiveReference ? 'archived-files-verified-against-commit' : 'working-tree-files',
  sourceHead: archiveReference ?? git('rev-parse', 'HEAD').toString().trim(),
  sourceScope: 'All tracked and nonignored untracked src/, public/, scripts/, .github/, package manifests, Astro/Vite/Vitest config and TypeScript config inputs. Evidence/docs/tests are excluded from this product manifest.',
  sourceManifestSha256: sha(JSON.stringify(source)), builtManifestSha256: sha(JSON.stringify(built)),
  productTrackedDiffSha256: sha(productDiff),
  sourceStatus: sourceFromCommit ? 'The frozen serving directory retains dist only. Source hashes come from immutable Git commit objects; compare fresh build hashes with the preserved original build inventory to establish build provenance.' : archiveReference ? 'Source archive without Git metadata; exact commit-tree verification is recorded separately.' : git('status', '--short', '--', ...files).toString(),
  archiveVerification,
  scriptSha256: sha(await readFile(new URL(import.meta.url))),
  environment: { node: process.version, platform: os.platform(), release: os.release(), arch: os.arch(), cpu: os.cpus()[0]?.model, cpuCount: os.cpus().length },
  source, built,
};
await mkdir(path.dirname(output), { recursive: true });
await writeFile(output, JSON.stringify(report, null, 2) + '\n');
console.log(JSON.stringify({ output, sourceLabel, sourceFiles: source.length, builtFiles: built.length, sourceManifestSha256: report.sourceManifestSha256, builtManifestSha256: report.builtManifestSha256 }, null, 2));
if (archiveVerification?.passed === false) process.exitCode = 1;
