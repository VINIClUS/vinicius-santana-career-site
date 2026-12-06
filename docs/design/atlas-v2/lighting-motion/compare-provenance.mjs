// Read preserved inventories/metrics and current Git metadata; write evidence only.
import { readFile, writeFile } from 'node:fs/promises';
import { execFileSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
const directory = new URL('./', import.meta.url), repository = fileURLToPath(new URL('../../../../', import.meta.url));
const read = async file => JSON.parse(await readFile(new URL(file, directory), 'utf8'));
const baseline = await read('baseline/inventory.json'), previous = await read('candidate-before-mql-fix/inventory.json');
const before = await read('candidate/inventory.json'), after = await read('candidate/inventory-after.json');
const previousMetrics = await read('candidate-before-mql-fix/metrics.json'), correctedMetrics = await read('candidate/metrics.json');
const git = (...args) => execFileSync('rtk', ['proxy', 'git', ...args], { cwd: repository }).toString().trim();
const sources = inventory => new Map(inventory.source.map(value => [value.path, value]));
const a = sources(previous), b = sources(before);
const beforeBuilt = new Map(previous.built.map(value => [value.path, value])), afterBuilt = new Map(before.built.map(value => [value.path, value]));
const brief = inventory => ({ sourceLabel: inventory.sourceLabel, capturedAt: inventory.capturedAt, sourceHead: inventory.sourceHead, sourceManifestSha256: inventory.sourceManifestSha256, builtManifestSha256: inventory.builtManifestSha256 });
const report = {
  capturedAt: new Date().toISOString(), baseline: brief(baseline), firstCandidate: brief(previous), correctedPreRun: brief(before), correctedPostRun: brief(after), currentRepositoryHead: git('rev-parse', 'HEAD'),
  concurrentCommits: ['16c7e96', '72e1b93'].map(commit => ({ sha: git('rev-parse', commit), subject: git('show', '-s', '--format=%s', commit) })),
  reconciliation: 'Per the coordinator, the System View changes were authored/committed by separate concurrent work. Their file content was already present in the corrected pre-run source snapshot, when HEAD still named 773022d. Git HEAD advanced during the collection, but complete product-source and build hash manifests remained identical before/after. The later documentation commit does not change those product inputs. Do not attribute the concurrent System View code to Task C or describe the overall candidate as a one-file source delta.',
  productContentsFrozen: before.sourceManifestSha256 === after.sourceManifestSha256 && before.builtManifestSha256 === after.builtManifestSha256,
  sourceChangesSinceFirstCandidate: [...new Set([...a.keys(), ...b.keys()])].sort().filter(file => a.get(file)?.sha256 !== b.get(file)?.sha256).map(file => ({ path: file, previous: a.get(file) ?? null, corrected: b.get(file) ?? null })),
  directPageArtifactChanges: ['index.html', 'explore/index.html'].map(file => ({ path: file, previous: beforeBuilt.get(file) ?? null, corrected: afterBuilt.get(file) ?? null, equal: beforeBuilt.get(file)?.sha256 === afterBuilt.get(file)?.sha256 })),
  requestedJavaScriptChanges: [],
  causalityLimit: 'These are direct artifact/request hash and byte comparisons. They establish which HTML/bundles differ, not how much of any timing change was caused by a concurrent commit, the motion correction, scheduling or backend variability. No additional browser/benchmark run is part of this analysis.',
  subsequentWorkingTreeNotice: 'After collection, the coordinator reported additional concurrent System View/connector/test edits and is validating their coexistence separately. This evidence covers only the exact frozen product/build manifests recorded before and after the measurement; it does not automatically benchmark every subsequent working-tree state. The measured inventory files must not be refreshed to include later inputs.',
};
for (const route of ['/explore/', '/']) {
  const entries = (metrics, inventory) => {
    const builds = new Map(inventory.built.map(value => [value.path, value]));
    const paths = [...new Set(metrics.results.filter(value => value.route === route).flatMap(value => value.resources.javascript.resources.map(resource => new URL(resource.name).pathname)))].sort();
    return paths.map(file => ({ path: file, logicalBundle: file.replace(/\.[\w-]+\.js$/, '.js'), built: builds.get(file.slice(1)) ?? null }));
  };
  const old = entries(previousMetrics, previous), current = entries(correctedMetrics, before);
  const logicalNames = [...new Set([...old, ...current].map(value => value.logicalBundle))].sort();
  report.requestedJavaScriptChanges.push({ route, bundles: logicalNames.map(logicalBundle => {
    const oldEntries = old.filter(value => value.logicalBundle === logicalBundle), newEntries = current.filter(value => value.logicalBundle === logicalBundle);
    return { logicalBundle, previous: oldEntries, corrected: newEntries, equal: JSON.stringify(oldEntries.map(value => value.built?.sha256)) === JSON.stringify(newEntries.map(value => value.built?.sha256)) };
  }) });
}
await writeFile(new URL('source-provenance.json', directory), JSON.stringify(report, null, 2) + '\n');
console.log(JSON.stringify({ correctedPreRunHead: before.sourceHead, correctedPostRunHead: after.sourceHead, currentRepositoryHead: report.currentRepositoryHead, productContentsFrozen: report.productContentsFrozen, sourceChangedPaths: report.sourceChangesSinceFirstCandidate.map(value => value.path), html: report.directPageArtifactChanges.map(value => ({ path: value.path, equal: value.equal, previousBytes: value.previous?.bytes, correctedBytes: value.corrected?.bytes })), changedJavaScript: report.requestedJavaScriptChanges.map(value => ({ route: value.route, changedBundles: value.bundles.filter(bundle => !bundle.equal).map(bundle => bundle.logicalBundle) })) }, null, 2));
