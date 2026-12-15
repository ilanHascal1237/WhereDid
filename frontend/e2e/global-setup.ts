import { execFileSync } from 'node:child_process'
import { BACKEND_DIR, backendEnv, pythonBin } from './env'

/**
 * Load the fixed dataset before any test runs. The web servers are already
 * up by now; that's fine because the API reads everything per request (the
 * mascot cache is only filled on the first Mascot request) and the seed's
 * player ids are fixed, so even a reused server sees identical data.
 */
export default function globalSetup() {
  execFileSync(pythonBin(), ['scripts/seed_e2e.py'], {
    cwd: BACKEND_DIR,
    env: backendEnv(),
    stdio: 'inherit',
  })
}
