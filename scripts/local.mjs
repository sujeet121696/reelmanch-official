// `npm run local`: install packages, run the checks from
// .github/workflows/ci.yml, build the web UI, start the app.
// Stops at the first failure. Uses .venv directly, so it doesn't need to be activated.
import { spawnSync } from 'node:child_process'
import { existsSync } from 'node:fs'
import { join } from 'node:path'

const root = join(import.meta.dirname, '..')
const web = join(root, 'web')
const python = process.platform === 'win32' ? '.venv\\Scripts\\python.exe' : '.venv/bin/python'

// The app was called creator-ops until December 2026. Its old command no longer works.
const oldCommand = process.platform === 'win32' ? '.venv\\Scripts\\creator-ops.exe' : '.venv/bin/creator-ops'

const steps = [
  ...(existsSync(join(root, oldCommand))
    ? [['Remove the old creator-ops command', `${python} -m pip uninstall -q -y creator-ops`]]
    : []),
  ['Install Python packages', `${python} -m pip install -q -e ".[dev]"`],
  ['Lint Python', `${python} -m ruff check .`],
  ['Check types', `${python} -m mypy src api`],
  ['Test', `${python} -m pytest`],
  ['Install web packages', 'npm install --no-audit --no-fund', web],
  ['Lint web', 'npm run lint', web],
  ['Build web', 'npm run build', web],
  ['Start the app', `${python} -m reelmanch.cli serve`],
]

if (!existsSync(join(root, python))) {
  console.error('No .venv found. Do the one-time setup in README.md first.')
  process.exit(1)
}

for (const [name, command, cwd = root] of steps) {
  console.log(`\n== ${name}`)
  const { status } = spawnSync(command, { cwd, shell: true, stdio: 'inherit' })
  if (status !== 0) {
    console.error(`\nStopped at: ${name}`)
    process.exit(status ?? 1)
  }
}
