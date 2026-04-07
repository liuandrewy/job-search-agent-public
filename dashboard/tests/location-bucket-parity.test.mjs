import assert from 'node:assert/strict'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'

const __dirname = path.dirname(fileURLToPath(import.meta.url))
const repoRoot = path.resolve(__dirname, '..', '..')

const fixturePath = path.join(repoRoot, 'tests', 'fixtures', 'location_bucket_parity_cases.json')
const sourcePath = path.join(repoRoot, 'dashboard', 'src', 'lib', 'job-filters.ts')

async function main() {
  const moduleUrl = pathToFileURL(sourcePath).href
  const { assignLocationBucket } = await import(moduleUrl)

  const fixtureRaw = fs.readFileSync(fixturePath, 'utf8').replace(/^\ufeff/, '')
  const fixture = JSON.parse(fixtureRaw)

  for (const c of fixture.cases) {
    assert.equal(
      assignLocationBucket(c.location),
      c.expected_bucket,
      `Case failed: ${c.location}`
    )
  }

  // Explicit contract checks in addition to fixture parity.
  assert.equal(assignLocationBucket('Austin, TX / San Francisco, CA'), 'sf_ny')
  assert.equal(assignLocationBucket('United States'), null)
  assert.equal(assignLocationBucket('Seattle, Washington, United States'), 'seattle')

  console.log(`PASS: ${fixture.cases.length} shared location-bucket parity cases + contract checks`)
}

main().catch((err) => {
  console.error(err)
  process.exit(1)
})
