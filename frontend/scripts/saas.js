// Builds (or starts) the SaaS web app:  node scripts/saas.js build|start
// The normal `yarn build` still builds the single-company ERP.
const { spawnSync } = require('child_process');

const result = spawnSync(process.execPath, [require.resolve('@craco/craco/dist/bin/craco.js'), process.argv[2] || 'build'], {
  stdio: 'inherit',
  env: { ...process.env, REACT_APP_SAAS: 'true', GENERATE_SOURCEMAP: 'false' },
});
process.exit(result.status ?? 1);
