# Code signing policy

**Ultron's Windows installer is not signed yet.** This page says how it will be done once it is.

Free code signing provided by [SignPath.io](https://signpath.io), certificate by [SignPath Foundation](https://signpath.org). *(Applies from the first signed release on.)*

## Who does what

| Role | Who |
|---|---|
| Authors (committers) | [shaanisalive01-lab](https://github.com/shaanisalive01-lab) |
| Reviewers of changes from others | [shaanisalive01-lab](https://github.com/shaanisalive01-lab) |
| Approvers of each signature | [shaanisalive01-lab](https://github.com/shaanisalive01-lab) |

Much of the code is written with an AI coding assistant, at the owner's request. It can't approve a signature.

## What is signed

- Only the Windows installer and `Ultron.exe`, built by [GitHub Actions](../.github/workflows/build.yml) from this repository and a version tag. Nothing built on somebody's own computer.
- The tests, also on a real Windows desktop, run on every change before a release.
- Every signature is approved by hand.
- Files of other projects inside the installer, such as Python and Electron, keep their own signatures or have none.

## Privacy

See the [privacy policy](../PRIVACY.md).

## Something wrong with a signed file?

[Open an issue](https://github.com/shaanisalive01-lab/F.R.I.D.A.Y/issues), or write to support@signpath.io.
