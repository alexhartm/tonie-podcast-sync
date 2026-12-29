# tonie-podcast-sync

Choose podcast episodes for Creative Tonies, preview the playlist and verify the resulting Cloud chapters.

## Your first sync

Start by [installing TPS from PyPI](installation.md).

1. Run `tps init`. Sign in to the account that manages the Creative Tonie. Paste a podcast RSS URL for each desired target; leave other URLs blank.
2. Run `tps validate`, then `tps list` to confirm the target IDs.
3. Run `tps sync --dry-run` and check every title. The default **replaces existing chapters**. Use `wipe = false` to append instead.
4. Run `tps sync --tonie ID` with the selected ID. Wait for verification.
5. To refresh the box, remove the Tonie and hold an ear for about three seconds until the signal. Then place the Tonie on the box.

The wizard can save credentials as plain text in `.secrets.toml`. For unattended operation see [environment variables](configuration.md#credentials-and-environment).

Next: [combine feeds](configuration.md#examples), [schedule updates](automation.md) or [use Python](python.md).

This independent project uses the Tonie Cloud API and is distributed under the [MIT license](https://github.com/alexhartm/tonie-podcast-sync/blob/main/LICENSE).
