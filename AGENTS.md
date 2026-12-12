# Verifying changes

For visual edits, run `npm ci` and `npm run dev -- --mode fixture` in
`web/`. Open the affected screen with its
[recorded data](web/README.md#fixture-mode).
Use local fixtures or the harness for interactive testing. Hosted previews
can reach production.

For changes to sign-in, playlist writes, scheduling, Activity or email, run
the affected journey through the [local harness](documentation/guides/testing-harness.md).
It exercises the API and worker with a disposable PostgreSQL database and fake
providers. Reserve that database for the harness because the tests empty its
application tables.

```sh
scripts/harness.sh setup --quick
scripts/harness.sh e2e -k '<affected test name>' --fail-on-skip
scripts/harness.sh down
```

Choose a test that covers the changed behavior and check that it ran. For a
dedicated suite outside normal discovery, pass its test file explicitly.
If CI gives that suite its own setup, use the same environment for both
`setup` and `e2e`.
Report the test, result and observed effect, such as how many writes fake
Spotify recorded after a worker restart. For browser tests, install Chromium
as described in the harness guide.

The harness runs on Linux. From macOS, use a Linux environment or check the
[Harness job](.github/workflows/ci.yml) at the PR head for the relevant test.
