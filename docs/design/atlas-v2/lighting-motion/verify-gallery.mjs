// Run the repository's unchanged gallery assertions on an available port.
// The standard verifier hardcodes 4323, which another local preview occupies.
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { spawn } from 'node:child_process';
import { once } from 'node:events';
import { mkdir, mkdtemp, readFile, rm, writeFile } from 'node:fs/promises';
import { createServer } from 'node:net';
import path from 'node:path';

const sourcePath = 'scripts/gallery/verify.mjs';
const source = await readFile(sourcePath, 'utf8');
assert.equal(source.match(/4323/g)?.length, 4, 'Reinspect the verifier before changing its port');
const reservation = createServer();
reservation.listen(0, '127.0.0.1');
await once(reservation, 'listening');
const port = reservation.address().port;
await new Promise((resolve, reject) => reservation.close(error => error ? reject(error) : resolve()));
const adapted = source.replaceAll('4323', String(port));
await mkdir('.superpowers', { recursive: true });
const temporary = await mkdtemp(path.resolve('.superpowers/gallery-port-'));
const target = path.join(temporary, 'verify.mjs');
const sha256 = text => createHash('sha256').update(text).digest('hex');
const report = {
  startedAt: new Date().toISOString(), sourcePath, sourceSha256: sha256(source),
  adaptedSha256: sha256(adapted), port,
  adaptation: 'Only replace the four hardcoded 4323 port literals; all assertions, server arguments and browser options are otherwise unchanged.',
};
try {
  await writeFile(target, adapted);
  const child = spawn(process.execPath, ['--experimental-strip-types', target], { stdio: 'inherit' });
  const [exitCode, signal] = await once(child, 'exit');
  report.exitCode = exitCode;
  report.signal = signal;
  process.exitCode = exitCode ?? 1;
} finally {
  report.finishedAt = new Date().toISOString();
  await writeFile('docs/design/atlas-v2/lighting-motion/gallery-port.json', JSON.stringify(report, null, 2) + '\n');
  await rm(temporary, { recursive: true, force: true });
}
