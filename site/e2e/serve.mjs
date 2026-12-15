// Starts the site for the browser tests: a fresh database made from the API tests' fixture
// (398 real homes, 539 sales), then the C# API serving the built site from it, with the test
// model. Run by Playwright (see playwright.config.ts); build the site first (npm run build).
//
// Database settings come from the usual PGHOST, PGPORT, PGUSER and PGPASSWORD, or the
// repository's .env. PG_BIN is the folder holding psql if it isn't on the PATH; DOTNET is
// the dotnet program if that isn't.
import { spawn, spawnSync } from 'node:child_process'
import { existsSync, readFileSync } from 'node:fs'
import { dirname, join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const root = resolve(dirname(fileURLToPath(import.meta.url)), '../..')
const fixture = join(root, 'api/HousePrices.Tests/fixture')
const database = 'houseprices_e2e'
export const port = 5299

const env = { ...process.env }
const dotEnv = join(root, '.env')
if (!env.PGUSER && existsSync(dotEnv)) {
  for (const line of readFileSync(dotEnv, 'utf8').split(/\r?\n/)) {
    const [key, ...rest] = line.split('=')
    if (/^PG(HOST|PORT|USER|PASSWORD)$/.test(key.trim())) env[key.trim()] = rest.join('=').trim().replace(/^"|"$/g, '')
  }
}
if (!existsSync(join(root, 'api/HousePrices.Api/wwwroot/index.html'))) {
  throw new Error('Build the site first: npm run build')
}

const psql = env.PG_BIN ? join(env.PG_BIN, 'psql') : 'psql'
const run = (db, ...args) => {
  const done = spawnSync(psql, ['-q', '-v', 'ON_ERROR_STOP=1', '-d', db, ...args], { env, stdio: 'inherit' })
  if (done.status !== 0) throw new Error(`psql failed: ${args.join(' ')}`)
}
run('postgres', '-c', `drop database if exists ${database} with (force)`, '-c', `create database ${database}`)
run(database, '-f', join(fixture, 'database.sql'), '-f', join(root, 'src/houseprices/ask.sql'))

const homes = [
  `Host=${env.PGHOST ?? 'localhost'}`,
  `Port=${env.PGPORT ?? 5432}`,
  `Username=${env.PGUSER}`,
  `Password=${env.PGPASSWORD ?? ''}`,
  `Database=${database}`,
].join(';')
const api = spawn(
  env.DOTNET ?? 'dotnet',
  ['run', '--project', join(root, 'api/HousePrices.Api'), '--no-launch-profile'],
  {
    env: {
      ...env,
      ASPNETCORE_URLS: `http://localhost:${port}`,
      ConnectionStrings__Homes: homes,
      ModelFolder: fixture,
      // No AI and no map tiles: the tests stand in for them in the browser.
      ANTHROPIC_API_KEY: '',
      OsMaps__Key: '',
    },
    stdio: 'inherit',
  },
)
for (const signal of ['SIGINT', 'SIGTERM']) process.on(signal, () => api.kill(signal))
api.on('exit', (code) => process.exit(code ?? 0))
