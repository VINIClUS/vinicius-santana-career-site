import { spawn } from 'node:child_process';
import { appendFileSync } from 'node:fs';
import { writeFile } from 'node:fs/promises';
const output = 'docs/design/atlas-v2/lighting-motion';
const report = { startedAt: new Date().toISOString(), checks: [] };
const requested = process.argv.slice(2);
const reportName = requested.length ? `checks-${requested.join('-')}.json` : 'checks.json';
const browserArgs = files => ['proxy', 'env', 'EXPLORER_BASE_URL=http://127.0.0.1:4324', 'npm', 'run', 'test:explorer', '--', ...files.map(file => `tests/browser/${file}.spec.ts`), '--workers=1', '--retries=0', '--reporter=list,./docs/design/atlas-v2/lighting-motion/collect-evidence.mjs'];
// Separate complete file groups keep each execution bounded; together they cover the suite.
const commands = [
  ['unit', ['npm', 'test']],
  ['build', ['npm', 'run', 'build']],
  ['smoke', ['npm', 'run', 'smoke']],
  ['browser-pages', browserArgs(['compatibility', 'explorer', 'home-preview', 'infrastructure-3d', 'infrastructure', 'integrated-system-view', 'limnopulse'])],
  ['browser-atlas', browserArgs(['ambient-motion', 'ambient-motion-preference', 'observatory-3d', 'observatory', 'release-integration', 'visual-alignment'])],
  ['gallery', ['proxy', 'node', 'docs/design/atlas-v2/lighting-motion/verify-gallery.mjs']],
].filter(([name]) => !requested.length || requested.includes(name));
if (requested.some(name => !commands.some(([command]) => command === name))) throw new Error('Unknown verification group');
for (const [name, args] of commands) {
  const start = performance.now();
  await writeFile(`${output}/${name}.log`, '');
  const result = await new Promise(resolve => {
    const child = spawn('rtk', args); let log = '';
    const collect = value => {
      log += value; appendFileSync(`${output}/${name}.log`, value);
      if (name.startsWith('browser') && /[✓✘]/u.test(String(value))) process.stdout.write(value);
    };
    child.stdout.on('data', collect);
    child.stderr.on('data', collect);
    child.on('close', exitCode => resolve({ exitCode, log }));
  });
  await writeFile(`${output}/${name}.log`, result.log);
  report.checks.push({ name, command: `rtk ${args.join(' ')}`, exitCode: result.exitCode, seconds: (performance.now() - start) / 1000, log: `${name}.log` });
  await writeFile(`${output}/${reportName}`, JSON.stringify(report, null, 2) + '\n');
  console.log(`${name}: exit ${result.exitCode}`);
  if (result.exitCode !== 0) { console.error(result.log.slice(-12000)); process.exitCode = 1; break; }
}
report.finishedAt = new Date().toISOString();
report.passed = report.checks.length === commands.length && report.checks.every(check => check.exitCode === 0);
await writeFile(`${output}/${reportName}`, JSON.stringify(report, null, 2) + '\n');
